"""Append-only run events: the per-run source of truth (M1).

Before this module a run existed only as an in-memory ``LoopResult`` plus
text lines in ``logs/MAOP-structured.log``, so "what happened in run X"
could not be answered once the process exited — ``delegations`` had the
right columns but was only ever written by tests.

Events are appended, never updated, and keyed by ``trace_id``, the id
``MaopLoop`` already threads through routing decisions, memory and cost.
UI projections and statistics read this table instead of scraping logs.

Bookkeeping must never kill a run, so storage failures are logged rather
than raised; readers fail to an empty list for the same reason.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from maop.core.backends.db_utils import get_db_path, get_pool, sqlite_connect

logger = logging.getLogger(__name__)

#: Text fields longer than this are truncated before storage, so one chatty
#: agent cannot grow ``maop.db`` without bound.
MAX_TEXT = 2000

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trace_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  agent TEXT DEFAULT '',
  step INTEGER DEFAULT 0,
  status TEXT DEFAULT '',
  duration_ms INTEGER DEFAULT 0,
  payload TEXT DEFAULT '{}',
  timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_run_events_trace ON run_events(trace_id, seq);
CREATE INDEX IF NOT EXISTS idx_run_events_timestamp ON run_events(timestamp);
CREATE INDEX IF NOT EXISTS idx_run_events_kind_timestamp
  ON run_events(kind, timestamp);
"""

#: run_events schema is idempotent DDL (CREATE ... IF NOT EXISTS) that
#: persists in the DB file. Ensuring it once per db_path per process
#: removes a redundant executescript on every write/read. The ledger
#: is never deleted/recreated in-process (prune deletes rows, not the
#: file), so the cache cannot go stale.
_schema_ready: set[str] = set()
_schema_lock = threading.Lock()


def _ensure_schema(conn: sqlite3.Connection, db_path: str | Path) -> None:
    """Run SCHEMA_DDL the first time *db_path* is touched in this process."""
    key = str(db_path)
    if key in _schema_ready:
        return
    with _schema_lock:
        if key in _schema_ready:
            return
        conn.executescript(SCHEMA_DDL)
        _schema_ready.add(key)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clip_value(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + f"…(截断，原长 {len(value)})"
    if isinstance(value, dict):
        return {key: _clip_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clip_value(item) for item in value]
    return value


def _payload_json(payload: dict[str, Any] | None) -> str:
    return json.dumps(_clip_value(payload or {}), ensure_ascii=False, default=str)


def record_run_event(
    trace_id: str,
    kind: str,
    *,
    agent: str = "",
    step: int = 0,
    status: str = "",
    duration_ms: int = 0,
    payload: dict[str, Any] | None = None,
) -> bool:
    """Append one event for *trace_id*; ``False`` means it was not stored."""
    if not trace_id:
        logger.warning("[run_events] dropping %s event without trace_id", kind)
        return False
    db_path = get_db_path("run_events", legacy_fallback="maop")
    pool = get_pool(db_path)
    conn: sqlite3.Connection | None = None
    try:
        conn = pool.acquire()
        _ensure_schema(conn, db_path)
        last = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM run_events WHERE trace_id = ?",
            (trace_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO run_events (trace_id, seq, kind, agent, step, status,"
            " duration_ms, payload, timestamp) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                trace_id, int(last) + 1, kind, agent[:200], step, status[:200],
                int(duration_ms), _payload_json(payload), _now(),
            ),
        )
        conn.commit()
        return True
    except (sqlite3.Error, OSError) as exc:
        logger.warning("[run_events] failed to store %s for %s: %s", kind, trace_id, exc)
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:  # silent-ok: best-effort-cleanup — 回滚失败不改变已失败写入的语义
                pass
        return False
    finally:
        if conn is not None:
            pool.release(conn)


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    try:
        payload = json.loads(row["payload"] or "{}")
    except json.JSONDecodeError:
        logger.warning("[run_events] corrupt payload on event id=%s", row["id"])
        payload = {}
    return {
        "trace_id": row["trace_id"],
        "seq": row["seq"],
        "kind": row["kind"],
        "agent": row["agent"],
        "step": row["step"],
        "status": row["status"],
        "duration_ms": row["duration_ms"],
        "timestamp": row["timestamp"],
        "payload": payload,
    }


def fetch_run_events(trace_id: str, *, limit: int = 500) -> list[dict[str, Any]]:
    """Return one run's events in write order (empty when nothing was stored)."""
    db_path = get_db_path("run_events", legacy_fallback="maop")
    pool = get_pool(db_path)
    conn: sqlite3.Connection | None = None
    try:
        conn = pool.acquire()
        _ensure_schema(conn, db_path)
        rows = conn.execute(
            "SELECT * FROM run_events WHERE trace_id = ? ORDER BY seq LIMIT ?",
            (trace_id, int(limit)),
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("[run_events] read failed for %s: %s", trace_id, exc)
        return []
    finally:
        if conn is not None:
            pool.release(conn)
    return [_row_to_event(row) for row in rows]


def fetch_recent_runs(limit: int = 20) -> list[dict[str, Any]]:
    """Summarize the newest runs, one entry per trace_id, newest first."""
    db_path = get_db_path("run_events", legacy_fallback="maop")
    pool = get_pool(db_path)
    conn: sqlite3.Connection | None = None
    try:
        conn = pool.acquire()
        _ensure_schema(conn, db_path)
        traces = conn.execute(
            "SELECT trace_id, MIN(timestamp) AS started_at, MAX(timestamp) AS updated_at"
            " FROM run_events GROUP BY trace_id"
            " ORDER BY MAX(id) DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        if not traces:
            return []
        # 一次取回全部候选 trace 的事件，替代逐 trace 的 N+1 查询。
        placeholders = ",".join("?" * len(traces))
        trace_ids = [t["trace_id"] for t in traces]
        # placeholders 仅由 "?" 字面量构成（数量=trace 数），无注入面。
        rows = conn.execute(
            f"SELECT * FROM run_events WHERE trace_id IN ({placeholders})"  # nosec B608 — placeholders 是 "?" 字面量，非数据
            " ORDER BY trace_id, seq",
            trace_ids,
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("[run_events] recent-run read failed: %s", exc)
        return []
    finally:
        if conn is not None:
            pool.release(conn)

    events_by_trace: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        bucket = events_by_trace.setdefault(row["trace_id"], [])
        if len(bucket) < 500:  # 与 fetch_run_events 的默认 limit 对齐
            bucket.append(_row_to_event(row))

    summaries: list[dict[str, Any]] = []
    for trace in traces:
        events = events_by_trace.get(trace["trace_id"], [])
        started = next((e for e in events if e["kind"] == "run.started"), None)
        finished = next((e for e in events if e["kind"] == "run.finished"), None)
        steps = [e for e in events if e["kind"] == "run.step"]
        agent = (finished or started or {}).get("agent", "") or ""
        summaries.append({
            "trace_id": trace["trace_id"],
            "task": str((started or {}).get("payload", {}).get("task", "")),
            "agent": agent,
            "steps": len(steps),
            "event_count": len(events),
            "duration_ms": int((finished or {}).get("duration_ms", 0) or 0),
            "success": bool((finished or {}).get("payload", {}).get("success", False)) if finished else None,
            "started_at": trace["started_at"],
            "updated_at": trace["updated_at"],
            "status": "finished" if finished else "incomplete",
        })
    return summaries


#: One ``run.step`` event is one delegation attempt — the row the
#: ``delegations`` table was supposed to hold but never did (no production
#: writer ever called ``insert_delegation``).
STEP_KIND = "run.step"

#: Whole-run usage aggregation (D3): one row per trace_id summing the
#: per-node ``run.cost`` events written during a DAG run, so "what did
#: this whole run cost" has a single queryable answer on the spine.
USAGE_KIND = "run.usage"


def record_run_usage(trace_id: str) -> bool:
    """Aggregate this run's ``run.cost`` events into one ``run.usage`` row.

    The DAG path previously left only per-node ``run.cost`` events, so the
    whole-run total was not on the event spine (D3). This appends one
    ``run.usage`` row summing ``estimated_cost`` and token counts across
    every ``run.cost`` row for *trace_id*.

    Idempotent: a second call for the same trace_id is a no-op (returns
    False). ``run_events`` is append-only, so a duplicate ``run.usage``
    row would double the whole-run total — the GAP-5 double-billing lesson.
    """
    if not trace_id:
        return False
    db_path = get_db_path("run_events", legacy_fallback="maop")
    pool = get_pool(db_path)
    conn: sqlite3.Connection | None = None
    try:
        conn = pool.acquire()
        _ensure_schema(conn, db_path)
        # 查重+聚合+写入在同一事务内完成，防并发重跑双写。
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute(
            "SELECT 1 FROM run_events WHERE trace_id = ? AND kind = ?",
            (trace_id, USAGE_KIND),
        ).fetchone() is not None:
            conn.rollback()
            return False
        rows = conn.execute(
            "SELECT payload FROM run_events"
            " WHERE trace_id = ? AND kind = ?",
            (trace_id, "run.cost"),
        ).fetchall()
        total = 0.0
        tokens_in = 0
        tokens_out = 0
        priced = 0
        for row in rows:
            payload = json.loads(row["payload"] or "{}")
            total += float(payload.get("estimated_cost", 0.0) or 0.0)
            tokens_in += int(payload.get("tokens_in", 0) or 0)
            tokens_out += int(payload.get("tokens_out", 0) or 0)
            if payload.get("priced"):
                priced += 1
        last = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM run_events WHERE trace_id = ?",
            (trace_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO run_events (trace_id, seq, kind, agent, step, status,"
            " duration_ms, payload, timestamp) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                trace_id, int(last) + 1, USAGE_KIND, "", 0, "",
                0, _payload_json({
                    "cost_usd": round(total, 6),
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "cost_events": len(rows),
                    "priced_events": priced,
                    "unpriced_events": len(rows) - priced,
                    # 口径标注：聚合自 run.cost 事件的 estimated_cost 求和，
                    # 含估算成分（tokens_source 可能为 estimated/mixed），
                    # 非实测 usage —— 消费侧不应把它当实测值引用。
                    "source": "run.cost-sum",
                }), _now(),
            ),
        )
        conn.commit()
        return True
    except (sqlite3.Error, OSError) as exc:
        logger.warning("[run_events] run.usage aggregation failed: %s", exc)
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:  # silent-ok: best-effort-cleanup — 回滚失败不改变已失败写入的语义
                pass
        return False
    finally:
        if conn is not None:
            pool.release(conn)

#: Days of history ``prune_run_events`` keeps when the caller has no opinion.
DEFAULT_RETENTION_DAYS = 30


def agent_rollup(since: str | None = None) -> list[dict[str, Any]]:
    """Per-agent attempt totals, read from the event spine.

    ``since`` is compared lexicographically against the seconds-precision
    timestamps written here, so callers must format it with
    ``timespec="seconds"``; ``None`` means all history.
    """
    sql = (
        "SELECT agent, COUNT(*) AS total,"
        " SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS successes,"
        " AVG(duration_ms) AS avg_duration_ms"
        " FROM run_events WHERE kind = ? AND agent <> ?"
    )
    params: list[Any] = [STEP_KIND, ""]
    if since is not None:
        sql += " AND timestamp >= ?"
        params.append(since)
    sql += " GROUP BY agent"
    db_path = get_db_path("run_events", legacy_fallback="maop")
    try:
        with sqlite_connect(db_path) as conn:
            _ensure_schema(conn, db_path)
            rows = conn.execute(sql, tuple(params)).fetchall()
    except sqlite3.Error as exc:
        logger.warning("[run_events] agent rollup failed: %s", exc)
        return []
    rollup: list[dict[str, Any]] = []
    for row in rows:
        total = int(row["total"] or 0)
        successes = int(row["successes"] or 0)
        rollup.append({
            "agent": row["agent"],
            "total": total,
            "successes": successes,
            "success_rate": (successes / total) if total else 0.0,
            "avg_duration_ms": int(row["avg_duration_ms"] or 0),
        })
    return rollup


def recent_steps(limit: int = 20, since: str | None = None) -> list[dict[str, Any]]:
    """Newest delegation attempts, flattened for the live panel."""
    return _select_steps(
        "SELECT * FROM run_events WHERE kind = ? AND agent <> ?",
        [STEP_KIND, ""],
        since=since,
        limit=limit,
    )


def failed_steps(limit: int = 50, since: str | None = None) -> list[dict[str, Any]]:
    """Newest *failed* attempts with their error text, for the failures feed."""
    return _select_steps(
        "SELECT * FROM run_events WHERE kind = ? AND agent <> ? AND status = 'failed'",
        [STEP_KIND, ""],
        since=since,
        limit=limit,
    )


def _select_steps(
    base_sql: str, params: list[Any], *, since: str | None, limit: int
) -> list[dict[str, Any]]:
    """Shared SELECT-and-project for the step feeds (one mapping, two filters)."""
    sql = base_sql
    if since is not None:
        sql += " AND timestamp >= ?"
        params.append(since)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    db_path = get_db_path("run_events", legacy_fallback="maop")
    try:
        with sqlite_connect(db_path) as conn:
            _ensure_schema(conn, db_path)
            rows = conn.execute(sql, tuple(params)).fetchall()
    except sqlite3.Error as exc:
        logger.warning("[run_events] step read failed: %s", exc)
        return []
    return [_step_projection(row) for row in rows]


def _step_projection(row: sqlite3.Row) -> dict[str, Any]:
    event = _row_to_event(row)
    payload = event["payload"]
    return {
        "agent": event["agent"],
        "task": str(payload.get("task", "")),
        "exit_code": int(payload.get("exit_code", 0) or 0),
        "duration_ms": event["duration_ms"],
        "timestamp": event["timestamp"],
        "status": event["status"],
        "trace_id": event["trace_id"],
        "error": str(payload.get("error", "") or ""),
        "stderr": str(payload.get("stderr", "") or ""),
        "routing_key": str(payload.get("routing_key", "") or ""),
    }


def hourly_rollup(since: str) -> list[dict[str, Any]]:
    """Hourly attempt totals and success counts, oldest hour first."""
    db_path = get_db_path("run_events", legacy_fallback="maop")
    try:
        with sqlite_connect(db_path) as conn:
            _ensure_schema(conn, db_path)
            rows = conn.execute(
                "SELECT strftime('%Y-%m-%dT%H:00:00', timestamp) AS hour, COUNT(*) AS total,"
                " SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS successes,"
                " AVG(duration_ms) AS avg_duration_ms"
                " FROM run_events WHERE kind = ? AND timestamp >= ?"
                " GROUP BY hour ORDER BY hour",
                (STEP_KIND, since),
            ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("[run_events] hourly rollup failed: %s", exc)
        return []
    return [
        {
            "hour": row["hour"],
            "total": int(row["total"] or 0),
            "successes": int(row["successes"] or 0),
            "avg_duration_ms": int(row["avg_duration_ms"] or 0),
        }
        for row in rows
    ]


def prune_run_events(older_than_days: int = DEFAULT_RETENTION_DAYS) -> int:
    """Delete events older than the retention window; returns rows removed.

    A bounded window is deliberate: ``run_events`` is append-only, so without a
    prune one chatty agent grows ``maop.db`` forever — while the window still has
    to stay wide enough that a run is reviewable after the fact.
    """
    days = max(int(older_than_days), 1)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(
        timespec="seconds"
    )
    db_path = get_db_path("run_events", legacy_fallback="maop")
    try:
        with sqlite_connect(db_path) as conn:
            _ensure_schema(conn, db_path)
            cursor = conn.execute(
                "DELETE FROM run_events WHERE timestamp < ?", (cutoff,)
            )
            return int(cursor.rowcount or 0)
    except sqlite3.Error as exc:
        logger.warning("[run_events] prune failed: %s", exc)
        return 0


class RunEventsPruner:
    """Periodic ``prune_run_events`` scheduler (mirrors DbBackup).

    ``run_events`` is append-only; without an automatic prune the DB
    grows forever. Previously pruning was only reachable via the manual
    maintenance endpoint, so deployments that never hit it accumulated
    history unboundedly.
    """

    def __init__(self, interval_s: float = 86400.0) -> None:
        self._interval_s = interval_s
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True

        def _loop() -> None:
            while self._running:
                try:
                    prune_run_events()
                except Exception as exc:
                    logger.warning("[run_events] prune scheduler error: %s", exc)
                time.sleep(self._interval_s)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()
        logger.info("[run_events] Prune scheduler started (interval=%ds)", int(self._interval_s))

    def stop(self) -> None:
        self._running = False
