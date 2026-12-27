#!/usr/bin/env python3
"""委托记分牌生成器：把 delegation_ledger 折成「30 日治理记分牌」（markdown / json）。

为什么需要：批次 2.3 的验收物是「30 天后产出 委托数 / 审批拦截率 / 成本曲线 /
失败率 / 人工介入率 报告」。手工从账本数数既慢又容易口径漂移，本脚本把口径
固化成可复算的一条命令，任何人拿到同一个库都得到同一个报告。

口径（全部打印在报告头部，避免「数字对但定义各说各话」）：

- **失败率** = failed / 终态(completed+failed+canceled)；终态为 0 时输出 n/a。
  进行中的委托（compiled/dispatched/pending_approval）不进分母。
- **审批拦截率** = rejected / (approved+rejected)；没有已决审批时 n/a。
  `not_required`（scopes 已声明、无需审批）不进分母——它没有被拦截的前提。
- **人工介入率** = (pending+approved+rejected) / 总委托数：需要人看过审批的占比。
- **成本**：usage 快照按 models.yaml 现算（复用 ``usage_cost_usd``）。三种情况分开计数，
  绝不混写：priced（已计价）/ unpriced（有 usage 但模型未登记定价，金额未知）/
  usage_missing（无 usage 快照）。未计价不是 $0。
- **孤儿** = status=dispatched 且 updated 已超过 timeout+grace（与
  ``DelegationLedger.sweep_stale_dispatched`` 同口径；这里只统计不清理）。
- **legacy_unscoped 旧入口调用**：``run_events`` 里 ``kind='run.policy' AND
  status='legacy_unscoped'`` 的窗口内计数（旧 DAG / bridge 省略 ``scopes`` 走兼容
  路径的次数；达到阈值前用于决定何时把 ``MAOP_LEGACY_SCOPES_REQUIRED`` 默认翻 1）。
  读不到 ``run_events`` 表时输出 n/a（不是 0）；该表没有租户列，所以这项是
  **全局口径**（不受 ``--tenant`` 过滤）。

窗口：``created >= now - days``（UTC）。``--tenant`` 非空时只统计该租户。

用法（仓根或 py/ 下均可）::

    python py/scripts/delegation_scorecard.py                     # 默认库，30 天
    python py/scripts/delegation_scorecard.py --days 7 --json     # 机器可读
    python py/scripts/delegation_scorecard.py --db /path/maop.db --tenant t1
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# 可移植定位：scripts 的上一级即 py/ 目录，插入 sys.path 使 maop 可导入。
_PY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PY_DIR))

from maop.core.agent.delegation.pricing import usage_cost_usd
from maop.core.backends.db_utils import get_db_path, sqlite_connect

_TERMINAL = ("completed", "failed", "canceled")
_APPROVAL_KEYS = ("not_required", "pending", "approved", "rejected")


def _positive_days(value: str) -> int:
    days = int(value)
    if days < 1 or days > 3650:
        raise argparse.ArgumentTypeError("--days 必须在 1..3650 之间")
    return days


def load_rows(db_path: str | Path, days: int, tenant_id: str = "") -> list[dict[str, Any]]:
    """读窗口内账本行（两段内联字面量 SQL + 绑定参数；表不存在时给出可操作的报错）。

    窗口修饰符由 SQLite 的 printf 在库内生成（``printf('-%d days', ?)``），
    天数以绑定参数传入；租户过滤走 ``tenant_id = ?``。SQL 文本全为字面量，
    不存在任何 Python 侧拼接。
    """
    try:
        with sqlite_connect(db_path) as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger "
                    "WHERE created >= datetime('now', printf('-%d days', ?)) "
                    "AND tenant_id = ? "
                    "ORDER BY rowid ASC",
                    (int(days), tenant_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM delegation_ledger "
                    "WHERE created >= datetime('now', printf('-%d days', ?)) "
                    "ORDER BY rowid ASC",
                    (int(days),),
                ).fetchall()
    except sqlite3.OperationalError as exc:
        raise SystemExit(
            f"读账本失败（{db_path}）：{exc}。先跑一笔委托让服务建表，"
            "或用 --db 指向正确的 maop.db。"
        ) from exc
    return [dict(row) for row in rows]


def load_legacy_unscoped_count(db_path: str | Path, days: int) -> int | None:
    """Count ``run.policy/legacy_unscoped`` events in the window (``None`` = unreadable).

    旧入口（``/api/dag/execute``、``/api/bridge/call``）省略 ``scopes`` 时写这个事件。
    读不到 ``run_events`` 表（表不存在 / per-module DB 指向了 ledger 库）返回 ``None``，
    与 0 区分——读不到不是「没有调用」。表没有租户列，因此是全局口径。
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat(timespec="seconds")
    try:
        with sqlite_connect(db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM run_events "
                "WHERE kind = 'run.policy' AND status = 'legacy_unscoped' "
                "AND timestamp >= ?",
                (cutoff,),
            ).fetchone()
    except sqlite3.Error:
        return None
    return int(row[0]) if row is not None else 0


def _parse_utc(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _usage_cost(row: dict[str, Any]) -> tuple[float | None, str]:
    """返回 (cost, 分类)；分类 ∈ priced / unpriced / missing / invalid。"""
    raw = row.get("usage_json") or ""
    if not raw:
        return None, "missing"
    try:
        usage = json.loads(raw)
    except (TypeError, ValueError):
        return None, "invalid"
    if not isinstance(usage, dict):
        return None, "invalid"
    cost = usage_cost_usd(usage)
    return (cost, "priced") if cost is not None else (None, "unpriced")


def summarize(
    rows: list[dict[str, Any]],
    *,
    days: int,
    grace_seconds: int = 60,
    now: datetime | None = None,
    legacy_unscoped: int | None = None,
) -> dict[str, Any]:
    """把账本行折成报告字典（纯函数，便于逐条钉口径）。"""
    now = now or datetime.now(timezone.utc)
    total = len(rows)
    by_status: dict[str, int] = {}
    approval = {key: 0 for key in _APPROVAL_KEYS}
    cost = {"usd": 0.0, "priced": 0, "unpriced": 0, "missing": 0, "invalid": 0}
    by_app: dict[str, dict[str, Any]] = {}
    orphans = 0
    dag_ids: set[str] = set()
    dag_nodes = 0

    for row in rows:
        status = str(row.get("status") or "")
        by_status[status] = by_status.get(status, 0) + 1
        state = str(row.get("approval_state") or "")
        if state in approval:
            approval[state] += 1

        app = str(row.get("delegatee_app") or "(default)")
        bucket = by_app.setdefault(
            app, {"app": app, "total": 0, "completed": 0, "failed": 0, "rejected": 0, "usd": 0.0}
        )
        bucket["total"] += 1
        if status == "completed":
            bucket["completed"] += 1
        elif status == "failed":
            bucket["failed"] += 1
        if state == "rejected":
            bucket["rejected"] += 1

        if row.get("dag_id"):
            dag_nodes += 1
            dag_ids.add(str(row["dag_id"]))

        value, kind = _usage_cost(row)
        cost[kind] += 1
        if value is not None:
            cost["usd"] += value
            bucket["usd"] += value

        if status == "dispatched":
            updated = _parse_utc(str(row.get("updated") or ""))
            timeout = int(row.get("timeout") or 0)
            if updated is not None and (now - updated).total_seconds() > timeout + grace_seconds:
                orphans += 1

    terminal_total = sum(by_status.get(key, 0) for key in _TERMINAL)
    decided = approval["approved"] + approval["rejected"]
    needs_human = approval["pending"] + decided
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days,
        "window_start": (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": total,
        "by_status": dict(sorted(by_status.items())),
        "terminal": {
            "completed": by_status.get("completed", 0),
            "failed": by_status.get("failed", 0),
            "canceled": by_status.get("canceled", 0),
            "total": terminal_total,
        },
        "failure_rate": (by_status.get("failed", 0) / terminal_total) if terminal_total else None,
        "approval": {
            **approval,
            "rejection_rate": (approval["rejected"] / decided) if decided else None,
            "intervention_rate": (needs_human / total) if total else None,
        },
        "cost": {
            "usd": round(cost["usd"], 6),
            "priced": cost["priced"],
            "unpriced": cost["unpriced"],
            "usage_missing": cost["missing"],
            "usage_invalid": cost["invalid"],
        },
        "orphans": orphans,
        "legacy_unscoped": legacy_unscoped,
        "dag": {"delegations": dag_nodes, "dags": len(dag_ids)},
        "by_app": sorted(by_app.values(), key=lambda item: (-item["total"], item["app"])),
    }


def _fmt_rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_markdown(report: dict[str, Any]) -> str:
    approval = report["approval"]
    cost = report["cost"]
    legacy = report.get("legacy_unscoped")
    if legacy is None:
        legacy_line = "- legacy_unscoped 旧入口调用：n/a（run_events 表不可读）"
    else:
        legacy_line = (
            f"- legacy_unscoped 旧入口调用：**{legacy}** 次"
            "（全局口径；run_events 无租户列，不受 --tenant 过滤）"
        )
    lines = [
        "# 委托治理记分牌（自动生成）",
        "",
        (
            f"- 生成时间：{report['generated_at']}；窗口：最近 {report['window_days']} 天"
            f"（起始 {report['window_start']}）"
        ),
        (
            f"- 总委托：**{report['total']}**；终态 {report['terminal']['total']}"
            f"（completed {report['terminal']['completed']} / failed {report['terminal']['failed']}"
            f" / canceled {report['terminal']['canceled']}）"
        ),
        f"- 失败率：**{_fmt_rate(report['failure_rate'])}**（failed / 终态；进行中不进分母）",
        (
            f"- 审批：not_required {approval['not_required']} / pending {approval['pending']}"
            f" / approved {approval['approved']} / rejected {approval['rejected']}"
            f"；拦截率 **{_fmt_rate(approval['rejection_rate'])}**（rejected / 已决审批）"
            f"；人工介入率 **{_fmt_rate(approval['intervention_rate'])}**（需审批 / 总数）"
        ),
        (
            f"- 成本：**${cost['usd']:.6f}**（priced {cost['priced']} 笔）"
            f"；未计价 {cost['unpriced']} 笔、无 usage {cost['usage_missing']} 笔"
            f"、usage 损坏 {cost['usage_invalid']} 笔——未计价不是 $0"
        ),
        (
            f"- 孤儿 dispatched：**{report['orphans']}**"
            "（updated 超过 timeout+grace，只统计不清理）"
        ),
        legacy_line,
        f"- DAG：{report['dag']['delegations']} 个节点 / {report['dag']['dags']} 个 DAG",
        "",
        "## 按应用",
        "",
        "| 应用 | 总数 | completed | failed | rejected | 成本 USD |",
        "|---|---|---|---|---|---|",
    ]
    for item in report["by_app"]:
        lines.append(
            f"| {item['app']} | {item['total']} | {item['completed']} | {item['failed']}"
            f" | {item['rejected']} | {item['usd']:.6f} |"
        )
    if not report["by_app"]:
        lines.append("| （窗口内无委托） | 0 | 0 | 0 | 0 | 0.000000 |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="委托治理记分牌（30 日窗口可配置）")
    parser.add_argument("--db", default="", help="maop.db 路径（默认按 MAOP_DATA_DIR 解析）")
    parser.add_argument("--days", type=_positive_days, default=30, help="统计窗口天数（默认 30）")
    parser.add_argument("--tenant", default="", help="只统计该租户（默认全部）")
    parser.add_argument("--grace-seconds", type=int, default=60, help="孤儿宽限秒（默认 60）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而非 markdown")
    parser.add_argument("--out", default="", help="写入文件（默认 stdout）")
    args = parser.parse_args(argv)

    db_path = Path(args.db) if args.db else get_db_path(legacy_fallback="maop")
    rows = load_rows(db_path, args.days, args.tenant)
    legacy_unscoped = load_legacy_unscoped_count(db_path, args.days)
    report = summarize(
        rows,
        days=args.days,
        grace_seconds=args.grace_seconds,
        legacy_unscoped=legacy_unscoped,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_markdown(report)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"written: {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
