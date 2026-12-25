"""Subprocess worker for tenant SQLite cross-process regression tests.

Not collected by pytest (leading underscore). Each worker runs in its own
interpreter against the same MAOP_DATA_DIR as the parent test.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def _marker(root: Path, name: str) -> None:
    (root / name).write_text("1", encoding="utf-8")


def _wait_for_file(path: Path, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(f"timed out waiting for {path.name}")
        time.sleep(0.002)


def main() -> int:
    root = Path(sys.argv[1])
    mode = sys.argv[2]
    worker = sys.argv[3]
    os.environ.setdefault("MAOP_ENV", "test")
    os.environ["PYTEST_CURRENT_TEST"] = "tenant-sqlite-cross-process"

    if mode == "init":
        _marker(root, f"ready-{worker}")
        _wait_for_file(root / "go")
        try:
            from maop.dashboard.services.tenant_sqlite import TenantSqliteStore

            TenantSqliteStore()
            outcome = "ok"
        except Exception as exc:
            outcome = type(exc).__name__ + ":" + str(exc)[:160]
    elif mode == "create":
        from maop.enterprise.tenant import TenantManager, TenantQuota

        from maop.config.edition import Edition, set_edition
        from maop.dashboard.services.tenant_sqlite import attach_sqlite_fallback

        set_edition(Edition.ENTERPRISE)
        manager = TenantManager()
        store = attach_sqlite_fallback(manager)
        if store is None:
            outcome = "no-store"
        else:
            _marker(root, f"ready-{worker}")
            _wait_for_file(root / "go")
            try:
                manager.create_tenant("acme", "Acme Corp", plan="starter", quota=TenantQuota())
                outcome = "ok"
            except ValueError:
                outcome = "exists"
            except Exception as exc:
                outcome = type(exc).__name__ + ":" + str(exc)[:160]
    else:
        raise SystemExit(f"unknown mode: {mode}")

    (root / f"outcome-{worker}.json").write_text(json.dumps(outcome), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
