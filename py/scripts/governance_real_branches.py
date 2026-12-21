#!/usr/bin/env python3
"""Run real non-CLI governance branches through the real FastAPI routes/ledger.

Unlike the deterministic drill, this runner does NOT stub the CLI/Dispatcher or
Engine for the branches it exercises. Those branches never execute an agent:
rejected, self_approval_denied, manual_cancel and crash_recovery only need the
real HTTP handlers, RBAC state and DelegationLedger state machine. The separate
``governance_real_dogfood.py`` runner records the one real completed CLI sample.

Run:
  cd py
  PYTHONPATH=. python3 scripts/governance_real_branches.py \\
      --output-dir ../dogfood-evidence/2026-12-21-real-branches
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4


def _app() -> Any:
    from fastapi import FastAPI

    from maop.dashboard.routers import engine_router

    app = FastAPI()

    @app.middleware("http")
    async def _state(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = [
            part.strip() for part in request.headers.get("X-Branch-Roles", "admin").split(",")
            if part.strip()
        ]
        request.state.auth_identity = request.headers.get("X-Branch-Actor", "")
        request.state.tenant_id = request.headers.get("X-Branch-Tenant", "")
        return await call_next(request)

    app.include_router(engine_router.router)
    return app


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(Path(__file__).resolve().parents[2]), *args],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _row_summary(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    return {
        "status": row.get("status"),
        "approval_state": row.get("approval_state"),
        "requested_by": row.get("requested_by"),
        "decided_by": row.get("decided_by"),
        "idempotency_key": row.get("idempotency_key"),
    }


def run_branches(output_dir: Path) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="maop-real-branches-", ignore_cleanup_errors=True
    ) as tmp:
        os.environ["MAOP_ENV"] = "test"
        os.environ["MAOP_DATA_DIR"] = tmp
        from fastapi.testclient import TestClient

        from maop.core.agent.delegation.ledger import DelegationLedger
        from maop.core.agent.delegation.spec import DelegationSpec
        from maop.dashboard.routers import engine_router

        ledger_path = Path(tmp) / "real-branches-ledger.db"
        ledger = DelegationLedger(ledger_path)
        client = TestClient(_app())
        scenarios: list[dict[str, Any]] = []

        def submit_pending(task: str, actor: str = "alice") -> str:
            resp = client.post(
                "/api/engine/delegate",
                headers={"X-Branch-Roles": "operator", "X-Branch-Actor": actor},
                json={
                    "delegator": "branch-drill", "delegatee_app": "kilo",
                    "task": task, "scopes": [],
                },
            )
            if resp.status_code != 200:
                raise AssertionError(f"pending submit failed: {resp.status_code} {resp.text}")
            return resp.json()["delegation_id"]

        with patch.object(engine_router, "_get_ledger", lambda: ledger):
            # 1) real rejection through the real API.
            rejected_id = submit_pending("real branch reject")
            resp = client.post(
                f"/api/engine/delegate/{rejected_id}/reject",
                headers={"X-Branch-Roles": "admin", "X-Branch-Actor": "bob"},
            )
            row = ledger.get(rejected_id)
            if resp.status_code != 200 or row["approval_state"] != "rejected" or row["status"] != "canceled":
                raise AssertionError(f"rejected branch failed: {resp.status_code} {row}")
            scenarios.append({
                "id": "rejected", "passed": True,
                "observed": {
                    "http_status": resp.status_code, "delegation_id": rejected_id,
                    "decided_by": row["decided_by"], **_row_summary(row),
                },
            })

            # 2) real separation-of-duties rejection (same actor submits + approves).
            sod_id = submit_pending("real branch self approval")
            resp = client.post(
                f"/api/engine/delegate/{sod_id}/approve",
                headers={"X-Branch-Roles": "admin", "X-Branch-Actor": "alice"},
            )
            row = ledger.get(sod_id)
            if resp.status_code != 403 or "separation of duties" not in resp.text:
                raise AssertionError(f"SoD branch failed: {resp.status_code} {resp.text}")
            if row["approval_state"] != "pending":
                raise AssertionError("SoD denial mutated the pending row")
            scenarios.append({
                "id": "self_approval_denied", "passed": True,
                "observed": {
                    "http_status": resp.status_code, "delegation_id": sod_id,
                    **_row_summary(row),
                },
            })

            # 3) real cancel route on a dispatched ledger row.
            cancel_id = "real-cancel-" + uuid4().hex[:8]
            ledger.record(DelegationSpec(
                delegation_id=cancel_id, delegator="branch-drill",
                delegatee_app="kilo", task="cancel me", scopes=["read"],
            ), status="dispatched", requested_by="alice")
            resp = client.post(
                f"/api/engine/delegate/{cancel_id}/cancel",
                headers={"X-Branch-Roles": "admin", "X-Branch-Actor": "bob"},
            )
            row = ledger.get(cancel_id)
            if resp.status_code != 200 or row["status"] != "canceled":
                raise AssertionError(f"cancel branch failed: {resp.status_code} {row}")
            scenarios.append({
                "id": "manual_cancel", "passed": True,
                "observed": {
                    "http_status": resp.status_code, "delegation_id": cancel_id,
                    "cancel_signal": resp.json().get("cancel_signal"), **_row_summary(row),
                },
            })

            # 4) real startup reconciliation of a leftover dispatched row.
            crash_id = "real-crash-" + uuid4().hex[:8]
            ledger.record(DelegationSpec(
                delegation_id=crash_id, delegator="branch-drill",
                delegatee_app="kilo", task="crash me", scopes=["write"],
                idempotency_key="real-crash-key",
            ), status="dispatched", requested_by="alice")
            reconciled = ledger.reconcile_dispatched_on_startup()
            row = ledger.get(crash_id)
            if reconciled < 1 or row["status"] != "failed" or row["idempotency_key"]:
                raise AssertionError(f"crash recovery branch failed: {reconciled} {row}")
            scenarios.append({
                "id": "crash_recovery", "passed": True,
                "observed": {
                    "reconciled_rows": reconciled, "delegation_id": crash_id,
                    **_row_summary(row),
                },
            })

            # 5) real tenant lifecycle gate through the real API and
            # execution_block_reason; the enterprise registry is an in-memory fixture.
            from types import SimpleNamespace

            from maop.dashboard.services import tenant_service

            class _SuspendedRegistry:
                def list_tenants(self) -> list[Any]:
                    return [SimpleNamespace(tenant_id="suspended-co")]

                def get_tenant(self, tenant_id: str) -> Any:
                    if tenant_id != "suspended-co":
                        return None
                    return SimpleNamespace(
                        tenant_id="suspended-co",
                        status=SimpleNamespace(value="suspended"),
                    )

            before_rows = len(ledger.list_recent(limit=500))
            with patch.object(tenant_service, "try_get_manager", lambda: _SuspendedRegistry()):
                resp = client.post(
                    "/api/engine/delegate",
                    headers={
                        "X-Branch-Roles": "operator", "X-Branch-Actor": "alice",
                        "X-Branch-Tenant": "suspended-co",
                    },
                    json={
                        "delegator": "branch-drill", "delegatee_app": "kilo",
                        "task": "real branch tenant blocked", "scopes": ["write"],
                    },
                )
            after_rows = len(ledger.list_recent(limit=500))
            if resp.status_code != 403 or "suspended" not in resp.text or after_rows != before_rows:
                raise AssertionError(
                    f"tenant branch failed: {resp.status_code} {resp.text} "
                    f"rows={before_rows}->{after_rows}"
                )
            scenarios.append({
                "id": "tenant_blocked", "passed": True,
                "observed": {
                    "http_status": resp.status_code,
                    "registry_fixture": True,
                    "ledger_rows_before": before_rows, "ledger_rows_after": after_rows,
                    "error": resp.json().get("error", ""),
                },
            })

        # 6) real Dispatcher budget gate reading a real over-budget cost_entries row.
        from maop.config.settings import MAOPSettings
        from maop.core.cost_tracker import CostTracker
        from maop.delegate import dispatch_core as dc
        from maop.delegate.dispatcher import Dispatcher
        from maop.model.schema import BudgetConfig

        tracker = CostTracker(root_dir=Path(tmp), daily_limit_usd=5.0, monthly_limit_usd=100.0)
        tracker.record(
            session_id="branch-budget-seed", agent="seed", model="gpt-4o",
            prompt_tokens=100, completion_tokens=100, cost_usd=6.0,
        )
        budget_agent = MagicMock()
        for attr, value in {
            "name": "claude", "cli": "echo", "driver": "cli", "cli_args": "",
            "capabilities": [], "timeout_s": 10, "model": "claude-3",
            "wrapper": "", "command": "", "provider": "",
        }.items():
            setattr(budget_agent, attr, value)
        budget_config = MagicMock()
        budget_config.agents = [budget_agent]
        budget_config.workflows = []
        budget_config.budget = BudgetConfig(hard_stop=True)

        async def _never_run_driver(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("budget gate allowed a driver call")

        budget_settings = MAOPSettings(
            budget_daily_limit_usd=5.0, budget_monthly_limit_usd=100.0,
            budget_unpriced_policy="allow", budget_daily_call_limit=0,
            budget_daily_wall_seconds=0.0,
        )
        with patch("maop.config.settings.get_settings", return_value=budget_settings), \
             patch.dict(dc._DRIVERS, {"cli": _never_run_driver}):
            dispatch_result = asyncio.run(Dispatcher(MAOP_config=budget_config).dispatch(
                agent="claude", task="real branch budget deny", trace_id=uuid4().hex,
            ))
        if dispatch_result.result.exit_code != -6 or "Budget EXCEEDED" not in (dispatch_result.result.error or ""):
            raise AssertionError(
                f"budget branch failed: {dispatch_result.result.exit_code} "
                f"{dispatch_result.result.error}"
            )
        scenarios.append({
            "id": "budget_denied", "passed": True,
            "observed": {
                "exit_code": dispatch_result.result.exit_code,
                "error": dispatch_result.result.error,
                "seeded_cost_usd": 6.0, "daily_limit_usd": 5.0,
                "tracker_db_sha256": hashlib.sha256(
                    Path(tracker.db_path).read_bytes()
                ).hexdigest(),
            },
        })

        target_db = output_dir / "real-branches-ledger.db"
        shutil.copyfile(ledger_path, target_db)
        db_bytes = target_db.read_bytes()
        cost_db = Path(tmp) / "maop.db"
        cost_db_info: dict[str, Any] = {}
        if cost_db.exists():
            target_cost_db = output_dir / "real-branches-cost.db"
            shutil.copyfile(cost_db, target_cost_db)
            cost_bytes = target_cost_db.read_bytes()
            cost_db_info = {
                "file": target_cost_db.name, "bytes": len(cost_bytes),
                "sha256": hashlib.sha256(cost_bytes).hexdigest(), "synthetic": False,
            }
        report: dict[str, Any] = {
            "schema_version": 1,
            "kind": "real_governance_branch_evidence",
            "external_cli_executed": False,
            "completed_sample": "see docs/audits/real-dogfood-2026-12-21.md (separate real opencode run)",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "git_commit": _git("rev-parse", "HEAD"),
            "git_branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "all_passed": True,
            "scenario_count": len(scenarios),
            "scenarios": scenarios,
            "ledger": {
                "file": target_db.name, "bytes": len(db_bytes),
                "sha256": hashlib.sha256(db_bytes).hexdigest(), "synthetic": False,
            },
            "cost_db": cost_db_info,
            "not_attested_here": [
                "completed (separate real opencode sample)",
                "real multi-tenant/quota traffic",
                "multiple external CLI adapters (only one completed sample in real-dogfood)",
            ],
            "reproduce": (
                "cd py && PYTHONPATH=. python3 scripts/governance_real_branches.py "
                "--output-dir <this-dir>"
            ),
        }
        (output_dir / "real-branches.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        # Windows keeps SQLite handles locked until pooled connections close;
        # close them before TemporaryDirectory teardown (with ignore fallback).
        client.close()
        from maop.core.backends.db_utils import close_all_pools
        close_all_pools()
        gc.collect()
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    report = run_branches(args.output_dir)
    print(json.dumps({
        "all_passed": report["all_passed"],
        "scenario_count": report["scenario_count"],
        "scenarios": [s["id"] for s in report["scenarios"]],
        "ledger_sha256": report["ledger"]["sha256"],
        "output_dir": str(args.output_dir.resolve()),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
