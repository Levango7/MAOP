"""SQLite fallback persistence for the signed MAOS TenantManager.

MAOS 5.2.4 only persists tenants when PostgreSQL is configured. This MAOP
adapter attaches a write-through SQLite store only when ``manager._pg`` is
absent, and also replaces the TTL reload source with that store. Signed MAOS
files are not modified.

The TTL reload in ``tenant_service`` makes another worker's create/suspend/
delete visible after at most ``MAOP_TENANT_RELOAD_TTL_S`` seconds. SQLite is
still a single-host fallback, not a distributed lease: the write transaction
only serializes writers on the same host (where the database file lives).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from maop.core.backends.db_utils import sqlite_connect

logger = logging.getLogger(__name__)

_DB_LOCK = threading.RLock()
_INIT_LOCK_BUDGET_S = 15.0
_INIT_ATTEMPT_TIMEOUT_S = 2.0
_INIT_RETRY_SLEEP_S = 0.05


class TenantSqliteStore:
    """Small write-through JSON snapshot store keyed by tenant_id."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from maop.core.backends.db_utils import get_db_path

            path = get_db_path("tenant_registry")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        """Create the registry table even when several workers start together.

        SQLite can return SQLITE_BUSY immediately from the WAL journal-mode
        switch while another worker is opening the same new file. Retry that
        transient lock error within a bounded budget; every other error is
        the caller's to handle unchanged.
        """
        deadline = time.monotonic() + _INIT_LOCK_BUDGET_S
        while True:
            try:
                with _DB_LOCK, sqlite_connect(self.path, timeout=_INIT_ATTEMPT_TIMEOUT_S) as conn:
                    conn.execute(
                        "CREATE TABLE IF NOT EXISTS tenant_registry ("
                        "tenant_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                        "usage TEXT NOT NULL DEFAULT '{}', updated REAL NOT NULL)"
                    )
                return
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                transient = "locked" in message or "busy" in message
                if not transient or time.monotonic() >= deadline:
                    raise
                time.sleep(_INIT_RETRY_SLEEP_S)

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        """Hold SQLite's write reservation across a load→mutate→write cycle.

        ``BEGIN IMMEDIATE`` waits for any other process's writer before the
        snapshot is read, so two workers cannot both read the same old state
        and overwrite one another. The caller owns the yield body; an
        exception there rolls the transaction back.
        """
        with _DB_LOCK, sqlite_connect(self.path, timeout=10.0) as conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def save_tenant(
        self,
        tenant: Any,
        usage: Any = None,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        if not isinstance(tenant, dict):
            tenant = tenant.model_dump(mode="json")
        if usage is None:
            usage_payload: dict[str, Any] = {}
        elif isinstance(usage, dict):
            usage_payload = usage
        else:
            usage_payload = usage.model_dump(mode="json")
        tid = str(tenant["tenant_id"])
        sql = (
            "INSERT INTO tenant_registry (tenant_id, payload, usage, updated) "
            "VALUES (?, ?, ?, julianday('now')) "
            "ON CONFLICT(tenant_id) DO UPDATE SET payload=excluded.payload, "
            "usage=excluded.usage, updated=excluded.updated"
        )
        params = (tid, json.dumps(tenant, ensure_ascii=False), json.dumps(usage_payload))
        if conn is not None:
            conn.execute(sql, params)
            return
        with _DB_LOCK, sqlite_connect(self.path, timeout=10.0) as own:
            own.execute(sql, params)

    def delete_tenant(
        self, tenant_id: str, *, conn: sqlite3.Connection | None = None,
    ) -> None:
        sql = "DELETE FROM tenant_registry WHERE tenant_id = ?"
        if conn is not None:
            conn.execute(sql, (tenant_id,))
            return
        with _DB_LOCK, sqlite_connect(self.path, timeout=10.0) as own:
            own.execute(sql, (tenant_id,))

    def load_rows(
        self, *, conn: sqlite3.Connection | None = None,
    ) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        sql = "SELECT tenant_id, payload, usage FROM tenant_registry ORDER BY tenant_id"
        if conn is not None:
            rows = conn.execute(sql).fetchall()
        else:
            with _DB_LOCK, sqlite_connect(self.path, timeout=10.0) as own:
                rows = own.execute(sql).fetchall()
        out: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
                usage = json.loads(row["usage"] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                logger.warning(
                    "[tenant-sqlite] skipping corrupt row tenant_id=%s: %s",
                    row["tenant_id"], exc,
                )
                continue
            if isinstance(payload, dict):
                out.append((payload, usage if isinstance(usage, dict) else {}))
        return out


def load_into_manager(
    manager: Any, store: TenantSqliteStore, *, conn: sqlite3.Connection | None = None,
) -> None:
    """Replace the manager's in-memory tenants/usages with the SQLite snapshot.

    When ``conn`` is supplied it belongs to the caller's write transaction so
    the reload observes the state protected by the same write reservation.
    """
    from maop.enterprise.tenant import Tenant, TenantUsage

    rows = store.load_rows(conn=conn)
    with manager._lock:
        manager._tenants.clear()
        manager._usage.clear()
        for payload, usage in rows:
            try:
                tenant = Tenant.model_validate(payload)
                usage_model = TenantUsage.model_validate(usage) if usage else TenantUsage()
            except (ValueError, TypeError) as exc:
                logger.warning("[tenant-sqlite] invalid tenant payload skipped: %s", exc)
                continue
            manager._tenants[tenant.tenant_id] = tenant
            manager._usage[tenant.tenant_id] = usage_model


def _save_current(
    manager: Any, store: TenantSqliteStore, tenant_id: str, *,
    conn: sqlite3.Connection | None = None,
) -> None:
    tenant = manager.get_tenant(tenant_id)
    if tenant is not None:
        store.save_tenant(tenant, manager.get_usage(tenant_id), conn=conn)


def _wrap_mutation(manager: Any, store: TenantSqliteStore, method_name: str) -> None:
    original = getattr(manager, method_name)

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with manager._lock:
            # One SQLite write transaction covers the reload, the in-memory
            # mutation and its write-through. Other workers' writers wait on
            # BEGIN IMMEDIATE instead of racing through the same snapshot.
            # Storage errors propagate: reporting a mutation as successful
            # after its durable write failed would make lifecycle state lie.
            try:
                with store._write_transaction() as conn:
                    load_into_manager(manager, store, conn=conn)
                    result = original(*args, **kwargs)
                    if method_name == "delete_tenant":
                        if result and args:
                            store.delete_tenant(str(args[0]), conn=conn)
                    elif result:
                        tenant_id = getattr(result, "tenant_id", None) or (args[0] if args else "")
                        if tenant_id:
                            _save_current(manager, store, str(tenant_id), conn=conn)
            except (sqlite3.Error, OSError):
                # The transaction has rolled back. Reload the last committed
                # snapshot so the failed mutation is not left visible in this
                # worker's in-memory manager either (best effort on a dead DB).
                try:
                    load_into_manager(manager, store)
                except (sqlite3.Error, OSError) as reload_exc:
                    logger.warning(
                        "[tenant-sqlite] reload after failed transaction failed: %s",
                        reload_exc,
                    )
                raise
            return result

    setattr(manager, method_name, wrapped)


def attach_sqlite_fallback(manager: Any) -> TenantSqliteStore | None:
    """Attach SQLite persistence to a PG-less TenantManager (idempotent)."""
    if getattr(manager, "_pg", None) is not None:
        return None
    existing = getattr(manager, "_maop_tenant_store", None)
    if existing is not None:
        return existing
    try:
        store = TenantSqliteStore()
        load_into_manager(manager, store)
    except (sqlite3.Error, OSError) as exc:
        logger.warning("[tenant-sqlite] disabled (store unavailable): %s", exc)
        return None
    manager._maop_tenant_store = store
    for name in (
        "create_tenant", "update_tenant", "suspend_tenant",
        "activate_tenant", "delete_tenant",
    ):
        _wrap_mutation(manager, store, name)
    return store


__all__ = [
    "TenantSqliteStore",
    "attach_sqlite_fallback",
    "load_into_manager",
]
