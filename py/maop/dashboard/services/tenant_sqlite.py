"""SQLite fallback persistence for the signed MAOS TenantManager.

MAOS 5.2.4 only persists tenants when PostgreSQL is configured. This MAOP
adapter attaches a write-through SQLite store only when ``manager._pg`` is
absent, and also replaces the TTL reload source with that store. Signed MAOS
files are not modified.

The TTL reload in ``tenant_service`` makes another worker's create/suspend/
delete visible after at most ``MAOP_TENANT_RELOAD_TTL_S`` seconds. SQLite is
still a single-host fallback, not a distributed lease: concurrent writers can
still race between their read-modify-write windows.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DB_LOCK = threading.RLock()


class TenantSqliteStore:
    """Small write-through JSON snapshot store keyed by tenant_id."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from maop.core.backends.db_utils import get_db_path

            path = get_db_path("tenant_registry")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS tenant_registry ("
                "tenant_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                "usage TEXT NOT NULL DEFAULT '{}', updated REAL NOT NULL)"
            )

    def save_tenant(self, tenant: Any, usage: Any = None) -> None:
        if not isinstance(tenant, dict):
            tenant = tenant.model_dump(mode="json")
        if usage is None:
            usage_payload: dict[str, Any] = {}
        elif isinstance(usage, dict):
            usage_payload = usage
        else:
            usage_payload = usage.model_dump(mode="json")
        tid = str(tenant["tenant_id"])
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "INSERT INTO tenant_registry (tenant_id, payload, usage, updated) "
                "VALUES (?, ?, ?, julianday('now')) "
                "ON CONFLICT(tenant_id) DO UPDATE SET payload=excluded.payload, "
                "usage=excluded.usage, updated=excluded.updated",
                (tid, json.dumps(tenant, ensure_ascii=False), json.dumps(usage_payload)),
            )

    def delete_tenant(self, tenant_id: str) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute("DELETE FROM tenant_registry WHERE tenant_id = ?", (tenant_id,))

    def load_rows(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                "SELECT tenant_id, payload, usage FROM tenant_registry ORDER BY tenant_id"
            ).fetchall()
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


def load_into_manager(manager: Any, store: TenantSqliteStore) -> None:
    """Replace the manager's in-memory tenants/usages with the SQLite snapshot."""
    from maop.enterprise.tenant import Tenant, TenantUsage

    rows = store.load_rows()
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


def _save_current(manager: Any, store: TenantSqliteStore, tenant_id: str) -> None:
    tenant = manager.get_tenant(tenant_id)
    if tenant is not None:
        store.save_tenant(tenant, manager.get_usage(tenant_id))


def _wrap_mutation(manager: Any, store: TenantSqliteStore, method_name: str) -> None:
    original = getattr(manager, method_name)

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with manager._lock:
            # Pull other workers' committed rows first; SQLite is the fallback
            # source of truth when no PG backend exists.
            try:
                load_into_manager(manager, store)
            except (sqlite3.Error, OSError) as exc:
                logger.warning("[tenant-sqlite] pre-mutation reload failed: %s", exc)
            result = original(*args, **kwargs)
            try:
                if method_name == "delete_tenant":
                    if result and args:
                        store.delete_tenant(str(args[0]))
                elif result:
                    tenant_id = getattr(result, "tenant_id", None) or (args[0] if args else "")
                    if tenant_id:
                        _save_current(manager, store, str(tenant_id))
            except (sqlite3.Error, OSError, KeyError) as exc:
                logger.warning("[tenant-sqlite] write-through failed: %s", exc)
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
