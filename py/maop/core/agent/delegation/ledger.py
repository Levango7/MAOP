"""DelegationLedger — 委托链持久化（谁在什么权限下做了什么决定，可回溯）。

与旧 ``delegations`` 表（执行日志）不同，本表记录**治理链**：每次委托的
delegator/delegatee、scopes（授权范围）、approval_state（审批状态）、
artifact_id/owner（产物 hash 与归属应用）、parent_delegation_id（父链）。
沿 parent 链可回溯任意一次跨应用委托的完整授权与产物路径。

SQL 安全：所有查询均使用参数绑定（? 占位符）；DDL 为常量字符串
（表名/列名硬编码，无用户输入拼接），用 executescript 执行。
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from maop.core.agent.delegation.spec import DelegationSpec
from maop.core.backends.db_utils import sqlite_connect

logger = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS delegation_ledger (
  delegation_id TEXT PRIMARY KEY,
  parent_delegation_id TEXT,
  delegator TEXT,
  delegatee_app TEXT,
  delegatee_subagent TEXT,
  task TEXT,
  scopes TEXT,
  approval_state TEXT,
  status TEXT,
  artifact_id TEXT,
  artifact_owner TEXT,
  trace_id TEXT,
  timeout INT,
  depends_on TEXT,
  workdir TEXT,
  dag_id TEXT,
  node_id TEXT,
  idempotency_key TEXT,
  tenant_id TEXT,
  usage_json TEXT,
  requested_by TEXT DEFAULT '',
  decided_by TEXT DEFAULT '',
  decided_at TEXT DEFAULT '',
  decision_reason TEXT DEFAULT '',
  created TEXT DEFAULT (datetime('now')),
  updated TEXT DEFAULT (datetime('now'))
);
"""

# 终态不可再迁移（与 a2a 终态守卫同原则）
_TERMINAL = frozenset({"completed", "failed", "canceled"})

AutoTransitionSink = Callable[[str, str, dict[str, Any]], None]


def _returning_rows(conn: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Run a constant UPDATE ... RETURNING * statement and return changed rows."""
    return [dict(row) for row in conn.execute(sql + " RETURNING *", params).fetchall()]


class DelegationLedger:
    """委托链账本（线程安全，sqlite 后端）。"""

    def __init__(
        self, db_path: str | Path, *,
        auto_transition_sink: AutoTransitionSink | None = None,
    ) -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._auto_transition_sink = auto_transition_sink
        self._init_schema()

    def _conn(self) -> Any:
        return sqlite_connect(self._db_path)

    def _init_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(_DDL)  # DDL 为常量字符串，无用户输入拼接
            # 旧库升级（切片 6）：补 dag_id/node_id 两列。列名为代码常量、
            # ALTER 语句字面量（不用 f-string 拼接），幂等。
            existing = {
                row[1]
                for row in conn.execute("PRAGMA table_info(delegation_ledger)").fetchall()
            }
            if "dag_id" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN dag_id TEXT")
            if "node_id" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN node_id TEXT")
            if "idempotency_key" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN idempotency_key TEXT")
            # 旧库升级（B+C）：租户隔离 + usage 成本快照两列，幂等。
            if "tenant_id" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN tenant_id TEXT")
            if "usage_json" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN usage_json TEXT")
            if "requested_by" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN requested_by TEXT DEFAULT ''")
            if "decided_by" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN decided_by TEXT DEFAULT ''")
            if "decided_at" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN decided_at TEXT DEFAULT ''")
            if "decision_reason" not in existing:
                conn.execute("ALTER TABLE delegation_ledger ADD COLUMN decision_reason TEXT DEFAULT ''")
            # DB 级幂等：并发 check-then-insert 也只有一个赢家（tenant 内）。
            # 旧库若已有重复键，索引建不起来；记 warning 而不改历史数据。
            try:
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_delegation_idempotency "
                    "ON delegation_ledger (tenant_id, idempotency_key) "
                    "WHERE idempotency_key IS NOT NULL AND idempotency_key != ''"
                )
            except sqlite3.IntegrityError:
                logger.warning(
                    "[delegation] duplicate idempotency keys block unique index; "
                    "clean delegation_ledger before relying on DB-level idempotency"
                )

    def _insert_row(
        self, conn: Any, spec: DelegationSpec, *, status: str,
        tenant_id: str, requested_by: str,
    ) -> None:
        approval_state = "pending" if spec.requires_approval() else "not_required"
        conn.execute(
            "INSERT INTO delegation_ledger (delegation_id, parent_delegation_id, "
            "delegator, delegatee_app, delegatee_subagent, task, scopes, "
            "approval_state, status, artifact_id, artifact_owner, trace_id, "
            "timeout, depends_on, workdir, dag_id, node_id, idempotency_key, tenant_id, "
            "requested_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                spec.delegation_id, spec.parent_delegation_id, spec.delegator,
                spec.delegatee_app, spec.delegatee_subagent, spec.task,
                json.dumps(spec.scopes), approval_state, status, "", "",
                spec.trace_id, spec.timeout, json.dumps(spec.depends_on),
                spec.workdir, spec.dag_id, spec.node_id, spec.idempotency_key,
                tenant_id, requested_by,
            ),
        )

    def record(
        self, spec: DelegationSpec, *, status: str = "compiled",
        tenant_id: str = "", requested_by: str = ""
    ) -> str:
        """登记一条委托（初始状态 compiled）。返回 delegation_id。

        ``tenant_id`` 由调用方从认证上下文传入（空串 = 个人版单租户）。
        ``requested_by`` 是提交委托的认证主体（来自 request.state，不是 body）。
        """
        with self._lock, self._conn() as conn:
            self._insert_row(
                conn, spec, status=status, tenant_id=tenant_id,
                requested_by=requested_by,
            )
        return spec.delegation_id

    def record_or_get(
        self, spec: DelegationSpec, *, status: str = "compiled",
        tenant_id: str = "", requested_by: str = ""
    ) -> tuple[bool, dict | None]:
        """原子登记；唯一键冲突时返回已存在行（并发安全）。"""
        try:
            self.record(spec, status=status, tenant_id=tenant_id, requested_by=requested_by)
        except sqlite3.IntegrityError:
            if not spec.idempotency_key:
                raise
            existing = self.find_by_idempotency_key(spec.idempotency_key, tenant_id)
            if existing is None:
                raise
            return False, existing
        return True, None

    def record_many(
        self, specs: list[DelegationSpec], *, status: str = "compiled",
        tenant_id: str = "", requested_by: str = ""
    ) -> list[str]:
        """一个事务登记整条 DAG；任一插入失败则全部回滚。"""
        with self._lock, self._conn() as conn:
            for spec in specs:
                self._insert_row(
                    conn, spec, status=status, tenant_id=tenant_id,
                    requested_by=requested_by,
                )
        return [spec.delegation_id for spec in specs]

    def record_many_or_get(
        self, specs: list[DelegationSpec], *, status: str = "compiled",
        tenant_id: str = "", requested_by: str = ""
    ) -> tuple[bool, dict | None]:
        """整链原子登记；首节点唯一键冲突时返回已有行。"""
        try:
            self.record_many(
                specs, status=status, tenant_id=tenant_id, requested_by=requested_by
            )
        except sqlite3.IntegrityError:
            key = next((s.idempotency_key for s in specs if s.idempotency_key), "")
            if not key:
                raise
            existing = self.find_by_idempotency_key(key, tenant_id)
            if existing is None:
                raise
            return False, existing
        return True, None

    def find_by_idempotency_key(self, key: str, tenant_id: str | None = None) -> dict | None:
        """按幂等键查已有委托（空键返回 None，不参与幂等）。

        ``tenant_id`` 非空时只在同租户内查找——幂等键是租户内唯一的。
        两分支均为**字面 SQL + 参数绑定**（不拼接任何变量）。
        """
        if not key:
            return None
        with self._lock, self._conn() as conn:
            if tenant_id:
                row = conn.execute(
                    "SELECT * FROM delegation_ledger WHERE idempotency_key = ? "
                    "AND tenant_id = ? ORDER BY rowid ASC LIMIT 1",
                    (key, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM delegation_ledger WHERE idempotency_key = ? "
                    "ORDER BY rowid ASC LIMIT 1",
                    (key,),
                ).fetchone()
        return dict(row) if row is not None else None

    def list_by_dag(self, dag_id: str, tenant_id: str | None = None) -> list[dict]:
        """取同一委托 DAG 的全部节点（按登记顺序；dag_id 为空返回空）。"""
        if not dag_id:
            return []
        with self._lock, self._conn() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger WHERE dag_id = ? AND tenant_id = ? "
                    "ORDER BY rowid ASC",
                    (dag_id, tenant_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger WHERE dag_id = ? ORDER BY rowid ASC",
                    (dag_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def mark_status(
        self,
        delegation_id: str,
        status: str,
        *,
        artifact_output: str | None = None,
        artifact_owner: str = "",
        usage: dict[str, Any] | None = None,
    ) -> None:
        """推进状态；完成时登记产物（内容 hash + 归属应用）与 usage 快照。终态不可再改。

        ``usage`` 可携带 ``model`` 等非整型上下文（成本换算按模型定价）。
        """
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT status FROM delegation_ledger WHERE delegation_id = ?",
                (delegation_id,),
            ).fetchone()
            if row is None or row["status"] in _TERMINAL:
                return
            artifact_id = (
                hashlib.sha256(artifact_output.encode("utf-8")).hexdigest()[:16]
                if artifact_output is not None
                else ""
            )
            usage_json = json.dumps(usage) if usage else ""
            conn.execute(
                "UPDATE delegation_ledger SET status = ?, artifact_id = ?, "
                "artifact_owner = ?, usage_json = CASE WHEN ? != '' THEN ? ELSE usage_json END, "
                "updated = datetime('now') WHERE delegation_id = ?",
                (status, artifact_id, artifact_owner, usage_json, usage_json, delegation_id),
            )

    def set_approval(self, delegation_id: str, approval_state: str) -> None:
        """审批状态推进（pending → approved/rejected）。

        ⚠️ 非 CAS：并发调用可能重复推进。**审批/拒绝端点必须用
        transition_if_pending**（状态机唯一赢家）；本方法只保留给迁移/测试等
        明确需要无条件写的场景。
        """
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE delegation_ledger SET approval_state = ?, updated = datetime('now') "
                "WHERE delegation_id = ?",
                (approval_state, delegation_id),
            )

    def transition_if_pending(
        self, delegation_id: str, target: str, tenant_id: str | None = None,
        *, actor: str = "", reason: str = "",
    ) -> bool:
        """CAS：仅当 approval_state='pending' 时原子推进到 target（approved/rejected）。

        返回 True 表示本次调用赢得状态迁移（唯一赢家可继续执行/取消）。
        WHERE approval_state='pending' 就是原子判据——并发 approve 不再可能
        双执行（此前 get→check→set 存在检查-使用竞态）。target 经白名单校验
        后参数绑定进 SQL（不是拼接）。
        """
        if target not in {"approved", "rejected"}:
            raise ValueError(f"invalid approval target: {target}")
        with self._lock, self._conn() as conn:
            if tenant_id:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET approval_state = ?, "
                    "decided_by = ?, decided_at = datetime('now'), decision_reason = ?, "
                    "updated = datetime('now') "
                    "WHERE delegation_id = ? AND approval_state = 'pending' AND tenant_id = ?",
                    (target, actor, reason[:2000], delegation_id, tenant_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET approval_state = ?, "
                    "decided_by = ?, decided_at = datetime('now'), decision_reason = ?, "
                    "updated = datetime('now') "
                    "WHERE delegation_id = ? AND approval_state = 'pending'",
                    (target, actor, reason[:2000], delegation_id),
                )
            return bool(cur.rowcount == 1)

    def approve_pending_in_dag(
        self, dag_id: str, tenant_id: str | None = None,
        *, actor: str = "", reason: str = "",
    ) -> int:
        """整链 CAS：把该 DAG 所有 pending 节点原子推进到 approved，返回赢得行数。

        返回 0 表示没有任何节点从 pending 迁移成功（并发 DAG 审批的败者）。
        """
        with self._lock, self._conn() as conn:
            if tenant_id:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET approval_state = 'approved', "
                    "decided_by = ?, decided_at = datetime('now'), decision_reason = ?, "
                    "updated = datetime('now') "
                    "WHERE dag_id = ? AND approval_state = 'pending' AND tenant_id = ?",
                    (actor, reason[:2000], dag_id, tenant_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET approval_state = 'approved', "
                    "decided_by = ?, decided_at = datetime('now'), decision_reason = ?, "
                    "updated = datetime('now') "
                    "WHERE dag_id = ? AND approval_state = 'pending'",
                    (actor, reason[:2000], dag_id),
                )
            return int(cur.rowcount)

    # ── stale dispatched 收敛（2026-12-15）────────────────────────────
    # 背景：执行期间进程被杀/协程被取消时，委托永远停在 dispatched，且仍占着
    # idempotency_key（同键重试被 duplicate 永久阻塞）。三个收敛入口：
    #   · cancel_dispatched          人工取消（CAS，dispatched→canceled）
    #   · reconcile_dispatched_on_startup  重启对账（单进程模型下执行上下文已消失）
    #   · sweep_stale_dispatched     周期清扫（updated + timeout + grace 已过）
    # 三者都清空 idempotency_key（'' 不参与幂等，见 find_by_idempotency_key）。

    def cancel_dispatched(self, delegation_id: str, tenant_id: str | None = None) -> bool:
        """CAS：仅 ``dispatched`` 可取消（→ canceled 终态）。返回是否赢得迁移。

        并发取消/完成竞争时只有一方 rowcount=1；重复取消返回 False。
        """
        with self._lock, self._conn() as conn:
            if tenant_id:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET status = 'canceled', idempotency_key = '', "
                    "updated = datetime('now') "
                    "WHERE delegation_id = ? AND status = 'dispatched' AND tenant_id = ?",
                    (delegation_id, tenant_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE delegation_ledger SET status = 'canceled', idempotency_key = '', "
                    "updated = datetime('now') "
                    "WHERE delegation_id = ? AND status = 'dispatched'",
                    (delegation_id,),
                )
            return bool(cur.rowcount == 1)

    def reconcile_dispatched_on_startup(self) -> int:
        """启动对账：重启时 dispatched 的执行上下文已全部消失 ⇒ 收敛为 failed。

        只动 ``status='dispatched'``——``compiled`` / ``pending_approval`` 是合法
        长期态（等审批可能持续数天），不在此收敛。返回收敛行数。
        """
        with self._lock, self._conn() as conn:
            rows = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'failed', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'dispatched'"
            )
        self._notify_auto_transitions(
            rows, trigger="startup_reconcile", previous_status="dispatched"
        )
        return len(rows)

    def reconcile_ready_on_startup(self) -> int:
        """启动对账：已批准/无需审批但仍停在 compiled 的委托 ⇒ 未送达执行。

        审批 CAS 之后到 ``_execute_spec`` 写入 dispatched 之间若进程死亡，行会
        永远停在 compiled 且 approval_state 已不是 pending，无法再次批准。启动时
        已没有旧执行上下文，这类行收敛为 failed 并清空幂等键以便重试。
        """
        with self._lock, self._conn() as conn:
            failed = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'failed', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'compiled' "
                "AND approval_state IN ('approved', 'not_required')"
            )
            rejected = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'canceled', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'compiled' "
                "AND approval_state = 'rejected'"
            )
        self._notify_auto_transitions(
            failed, trigger="startup_reconcile", previous_status="compiled"
        )
        self._notify_auto_transitions(
            rejected, trigger="startup_reconcile", previous_status="compiled"
        )
        return len(failed) + len(rejected)

    def sweep_stale_dispatched(self, grace_seconds: int = 60) -> int:
        """周期清扫：``updated + timeout + grace`` 已过仍 dispatched ⇒ 执行器已死。

        正常路径由 engine 的 ``asyncio.wait_for(timeout)`` 保证终态必被写入；
        写入缺失只可能是执行器已死。``updated`` 在进入 dispatched 时写入，即
        执行开始时刻。返回收敛行数。
        """
        with self._lock, self._conn() as conn:
            rows = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'failed', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'dispatched' "
                "AND julianday('now') - julianday(updated) "
                "> (COALESCE(timeout, 0) + ?) / 86400.0",
                (int(grace_seconds),),
            )
        self._notify_auto_transitions(
            rows, trigger="stale_sweep", previous_status="dispatched"
        )
        return len(rows)

    def sweep_stale_ready(self, grace_seconds: int = 60) -> int:
        """周期清扫：超时仍停在 compiled 的已批准/无需审批委托 ⇒ failed。"""
        with self._lock, self._conn() as conn:
            failed = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'failed', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'compiled' "
                "AND approval_state IN ('approved', 'not_required') "
                "AND julianday('now') - julianday(updated) "
                "> (COALESCE(timeout, 0) + ?) / 86400.0",
                (int(grace_seconds),),
            )
            rejected = _returning_rows(
                conn,
                "UPDATE delegation_ledger SET status = 'canceled', idempotency_key = '', "
                "updated = datetime('now') WHERE status = 'compiled' "
                "AND approval_state = 'rejected' "
                "AND julianday('now') - julianday(updated) "
                "> (COALESCE(timeout, 0) + ?) / 86400.0",
                (int(grace_seconds),),
            )
        self._notify_auto_transitions(
            failed, trigger="stale_sweep", previous_status="compiled"
        )
        self._notify_auto_transitions(
            rejected, trigger="stale_sweep", previous_status="compiled"
        )
        return len(failed) + len(rejected)

    def _notify_auto_transitions(
        self, rows: list[dict[str, Any]], *, trigger: str, previous_status: str,
    ) -> None:
        """Best-effort notify the auto-transition audit sink after DB commit."""
        sink = self._auto_transition_sink
        if sink is None:
            return
        for row in rows:
            try:
                sink(trigger, previous_status, row)
            except (ImportError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
                logger.warning(
                    "[delegation] automatic transition audit failed for %s: %s",
                    row.get("delegation_id"), exc,
                )

    def get(self, delegation_id: str, tenant_id: str | None = None) -> dict | None:
        """按 id 取一条；``tenant_id`` 非空且不匹配时视为不存在（跨租户 404）。"""
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM delegation_ledger WHERE delegation_id = ?",
                (delegation_id,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        if tenant_id and (result.get("tenant_id") or "") != tenant_id:
            return None
        return result

    def chain(self, delegation_id: str, tenant_id: str | None = None) -> list[dict]:
        """沿 parent 链回溯到根（返回从根到当前的有序链）。

        ``tenant_id`` 非空时：跨租户的 id 直接视为不存在；链在租户边界处截断。
        """
        chain: list[dict] = []
        current = delegation_id
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            row = self.get(current, tenant_id)
            if row is None:
                break
            chain.append(row)
            current = row.get("parent_delegation_id") or ""
        chain.reverse()
        return chain

    def stats(
        self, tenant_id: str | None = None, requested_by: str | None = None,
    ) -> dict[str, Any]:
        """委托统计（治理记分牌数据源）：总数 / 按状态 / 待审批数。

        ``tenant_id`` 非空时只统计该租户（与委托链读口径一致）。
        ``requested_by`` 非 None 时再按提交人过滤（owner-only 读模式）。
        """
        if requested_by is not None:
            with self._lock, self._conn() as conn:
                if tenant_id:
                    rows = conn.execute(
                        "SELECT status, approval_state FROM delegation_ledger "
                        "WHERE tenant_id = ? AND requested_by = ?",
                        (tenant_id, requested_by),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT status, approval_state FROM delegation_ledger "
                        "WHERE requested_by = ?",
                        (requested_by,),
                    ).fetchall()
            by_status: dict[str, int] = {}
            pending = 0
            for row in rows:
                status = str(row[0])
                by_status[status] = by_status.get(status, 0) + 1
                if row[1] == "pending":
                    pending += 1
            return {
                "total": sum(by_status.values()),
                "by_status": by_status,
                "completed": by_status.get("completed", 0),
                "failed": by_status.get("failed", 0),
                "dispatched": by_status.get("dispatched", 0),
                "pending_approval": pending,
            }
        with self._lock, self._conn() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT status, COUNT(*) AS n FROM delegation_ledger "
                    "WHERE tenant_id = ? GROUP BY status",
                    (tenant_id,),
                ).fetchall()
                pending = conn.execute(
                    "SELECT COUNT(*) FROM delegation_ledger "
                    "WHERE approval_state = 'pending' AND tenant_id = ?",
                    (tenant_id,),
                ).fetchone()[0]
            else:
                rows = conn.execute(
                    "SELECT status, COUNT(*) AS n FROM delegation_ledger GROUP BY status"
                ).fetchall()
                pending = conn.execute(
                    "SELECT COUNT(*) FROM delegation_ledger "
                    "WHERE approval_state = 'pending'"
                ).fetchone()[0]
        by_status = {str(r[0]): int(r[1]) for r in rows}
        return {
            "total": sum(by_status.values()),
            "by_status": by_status,
            "completed": by_status.get("completed", 0),
            "failed": by_status.get("failed", 0),
            "dispatched": by_status.get("dispatched", 0),
            "pending_approval": int(pending),
        }

    def list_recent(
        self, limit: int = 50, tenant_id: str | None = None,
        requested_by: str | None = None,
    ) -> list[dict]:
        with self._lock, self._conn() as conn:
            if requested_by is not None:
                if tenant_id:
                    rows = conn.execute(
                        "SELECT * FROM delegation_ledger "
                        "WHERE tenant_id = ? AND requested_by = ? "
                        "ORDER BY rowid DESC LIMIT ?",
                        (tenant_id, requested_by, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM delegation_ledger WHERE requested_by = ? "
                        "ORDER BY rowid DESC LIMIT ?",
                        (requested_by, limit),
                    ).fetchall()
            elif tenant_id:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger WHERE tenant_id = ? "
                    "ORDER BY rowid DESC LIMIT ?",
                    (tenant_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger ORDER BY rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]


__all__ = ["DelegationLedger"]
