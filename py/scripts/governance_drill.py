#!/usr/bin/env python3
"""Reproducible in-process MAOP governance drill.

This is a deterministic acceptance drill, NOT a real external CLI dogfood run.
The HTTP routes, RBAC middleware state, DelegationLedger SQLite state machine,
scope enforcement and audit/run-event paths are real. Only the CLI/Dispatcher
execution boundary is replaced by a deterministic in-process stub so the drill
can run offline and yield the same outcomes on any machine.

Scenarios:
  completed            — operator submits scopes=["write"], local stub succeeds
  rejected             — pending delegation rejected by a different admin actor
  self_approval_denied — submitter cannot approve own delegation (SoD)
  tenant_blocked       — suspended tenant gate rejects before ledger mutation
  manual_cancel        — admin cancels a dispatched delegation
  crash_recovery       — startup reconciliation fails a leftover dispatched row
  budget_denied        — real Dispatcher budget gate returns exit_code=-6

Run:
  cd py
  PYTHONPATH=. python3 scripts/governance_drill.py \\
      --output-dir ../../dogfood-evidence/2026-12-21-governance-drill

The output directory receives ``governance-drill.json`` and a copy of the
synthetic ledger DB named ``drill-ledger.db`` with its SHA-256 in the report.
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
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch
from uuid import uuid4


class _StubDispatcher:
    """Deterministic replacement for the external CLI/Dispatcher boundary."""

    calls: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, config: Any = None) -> None:
        self.config = config

    async def dispatch(self, **kwargs: Any) -> Any:
        type(self).calls.append(kwargs)
        from types import SimpleNamespace

        return SimpleNamespace(result=SimpleNamespace(
            stdout="drill-ok", exit_code=0, error="", stderr="", ok=True,
            usage={"prompt_tokens": 12, "completion_tokens": 3}, model="auto",
        ))


def _app() -> Any:
    from fastapi import FastAPI

    from maop.dashboard.routers import engine_router

    app = FastAPI()

    @app.middleware("http")
    async def _drill_state(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = [
            part.strip() for part in request.headers.get("X-Drill-Roles", "admin").split(",")
            if part.strip()
        ]
        request.state.auth_identity = request.headers.get("X-Drill-Actor", "")
        request.state.tenant_id = request.headers.get("X-Drill-Tenant", "")
        return await call_next(request)

    app.include_router(engine_router.router)
    return app


def _new_ledger(root: Path) -> Any:
    from maop.core.agent.delegation.ledger import DelegationLedger

    return DelegationLedger(root / "drill-ledger.db")


def _record_scenario(scenarios: list[dict[str, Any]], sid: str, observed: dict[str, Any]) -> None:
    scenarios.append({"id": sid, "passed": True, "observed": observed})


async def _budget_scenario() -> dict[str, Any]:
    """Exercise the real Dispatcher budget gate without running any real CLI."""
    from maop.config.settings import MAOPSettings
    from maop.core.cost_tracker import BudgetStatus, CostTracker
    from maop.delegate import dispatch_core as dc
    from maop.delegate.dispatcher import Dispatcher
    from maop.model.schema import BudgetConfig

    agent = MagicMock()
    agent.name = "claude"
    agent.cli = "echo"
    agent.driver = "cli"
    agent.cli_args = ""
    agent.capabilities = []
    agent.timeout_s = 10
    agent.model = "claude-3"
    agent.wrapper = ""
    agent.command = ""
    agent.provider = ""
    config = MagicMock()
    config.agents = [agent]
    config.workflows = []
    config.budget = BudgetConfig(hard_stop=True)

    async def _never_run_driver(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("budget gate allowed a driver call")

    over = BudgetStatus(
        daily_limit_usd=5.0, monthly_limit_usd=100.0,
        daily_spent_usd=6.0, monthly_spent_usd=0.0,
        daily_over_budget=True, monthly_over_budget=False,
    )
    settings = MAOPSettings(
        budget_daily_limit_usd=5.0, budget_monthly_limit_usd=100.0,
        budget_unpriced_policy="allow", budget_daily_call_limit=0,
        budget_daily_wall_seconds=0.0,
    )
    with patch("maop.config.settings.get_settings", return_value=settings), \
         patch.object(CostTracker, "budget_status", return_value=over), \
         patch.dict(dc._DRIVERS, {"cli": _never_run_driver}):
        result = await Dispatcher(MAOP_config=config).dispatch(
            agent="claude", task="governance drill budget probe", trace_id=uuid4().hex,
        )
    if result.result.exit_code != -6:
        raise AssertionError(f"expected budget denial -6, got {result.result.exit_code}")
    if "Budget EXCEEDED" not in (result.result.error or ""):
        raise AssertionError(f"unexpected budget error: {result.result.error!r}")
    return {
        "exit_code": result.result.exit_code,
        "error": result.result.error,
        "settings_daily_limit_usd": 5.0,
        "budget_status_daily_spent_usd": 6.0,
    }


def run_drill(output_dir: Path) -> dict[str, Any]:
    """Run the drill in a fresh temporary data dir and write evidence artifacts."""
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="maop-governance-drill-", ignore_cleanup_errors=True
    ) as tmp:
        os.environ["MAOP_ENV"] = "test"
        os.environ["MAOP_DATA_DIR"] = tmp
        from fastapi.testclient import TestClient

        from maop.core.agent.delegation.spec import DelegationSpec
        from maop.dashboard.routers import engine_router
        ledger_path = Path(tmp) / "drill-ledger.db"
        ledger = _new_ledger(Path(tmp))
        app = _app()
        client = TestClient(app)
        scenarios: list[dict[str, Any]] = []

        with ExitStack() as stack:
            stack.enter_context(patch.object(engine_router, "_get_ledger", lambda: ledger))
            stack.enter_context(patch.object(engine_router, "_engine_instance", None))
            stack.enter_context(patch("maop.delegate.dispatch_core.Dispatcher", _StubDispatcher))
            # A stale instance would have been built with another executor; reset safely.
            engine_router._engine_instance = None

            # 1) completed: real API + RBAC + AgentCard scope validation + real Engine
            #    with only the external Dispatcher boundary stubbed.
            resp = client.post(
                "/api/engine/delegate",
                headers={"X-Drill-Roles": "operator", "X-Drill-Actor": "alice"},
                json={
                    "delegator": "drill", "delegatee_app": "kilo", "task": "drill completed",
                    "scopes": ["write"],
                },
            )
            if resp.status_code != 200:
                raise AssertionError(f"completed submit failed: {resp.status_code} {resp.text}")
            did = resp.json()["delegation_id"]
            row = ledger.get(did)
            if row["status"] != "completed":
                raise AssertionError(f"completed row status {row['status']}")
            if _StubDispatcher.calls[-1].get("agent") != "kilo":
                raise AssertionError("stubbed Dispatcher was not called with kilo")
            _record_scenario(scenarios, "completed", {
                "http_status": resp.status_code,
                "delegation_id": did,
                "ledger_status": row["status"],
                "requested_by": row["requested_by"],
            })

            # 2) rejected: no scopes => pending approval, decided by a different admin.
            resp = client.post(
                "/api/engine/delegate",
                headers={"X-Drill-Roles": "operator", "X-Drill-Actor": "alice"},
                json={
                    "delegator": "drill", "delegatee_app": "kilo", "task": "drill rejected",
                    "scopes": [],
                },
            )
            if resp.status_code != 200:
                raise AssertionError(f"rejected submit failed: {resp.status_code}")
            rejected_id = resp.json()["delegation_id"]
            resp = client.post(
                f"/api/engine/delegate/{rejected_id}/reject",
                headers={"X-Drill-Roles": "admin", "X-Drill-Actor": "bob"},
            )
            if resp.status_code != 200:
                raise AssertionError(f"reject failed: {resp.status_code} {resp.text}")
            row = ledger.get(rejected_id)
            if row["approval_state"] != "rejected" or row["status"] != "canceled":
                raise AssertionError(f"rejected row {row['approval_state']}/{row['status']}")
            _record_scenario(scenarios, "rejected", {
                "http_status": resp.status_code,
                "delegation_id": rejected_id,
                "approval_state": row["approval_state"],
                "ledger_status": row["status"],
                "decided_by": row["decided_by"],
            })

            # 3) separation of duties: the submitter cannot approve own pending row.
            resp = client.post(
                "/api/engine/delegate",
                headers={"X-Drill-Roles": "operator", "X-Drill-Actor": "alice"},
                json={
                    "delegator": "drill", "delegatee_app": "kilo", "task": "drill sod",
                    "scopes": [],
                },
            )
            sod_id = resp.json()["delegation_id"]
            resp = client.post(
                f"/api/engine/delegate/{sod_id}/approve",
                headers={"X-Drill-Roles": "admin", "X-Drill-Actor": "alice"},
            )
            if resp.status_code != 403 or "separation of duties" not in resp.text:
                raise AssertionError(f"SoD gate not enforced: {resp.status_code} {resp.text}")
            row = ledger.get(sod_id)
            if row["approval_state"] != "pending":
                raise AssertionError("self-approval mutated the pending row")
            _record_scenario(scenarios, "self_approval_denied", {
                "http_status": resp.status_code,
                "delegation_id": sod_id,
                "approval_state": row["approval_state"],
            })

            # 4) tenant lifecycle gate: suspended tenant must fail before ledger write.
            before_rows = len(ledger.list_recent(limit=200))
            with patch.object(
                engine_router, "_tenant_block_reason",
                lambda tenant: "tenant 'suspended-co' is suspended" if tenant else "",
            ):
                resp = client.post(
                    "/api/engine/delegate",
                    headers={
                        "X-Drill-Roles": "operator", "X-Drill-Actor": "alice",
                        "X-Drill-Tenant": "suspended-co",
                    },
                    json={
                        "delegator": "drill", "delegatee_app": "kilo",
                        "task": "drill tenant blocked", "scopes": ["write"],
                    },
                )
            after_rows = len(ledger.list_recent(limit=200))
            if resp.status_code != 403 or "suspended" not in resp.text:
                raise AssertionError(f"tenant gate not enforced: {resp.status_code} {resp.text}")
            if after_rows != before_rows:
                raise AssertionError("blocked tenant request still wrote a row")
            _record_scenario(scenarios, "tenant_blocked", {
                "http_status": resp.status_code,
                "ledger_rows_before": before_rows,
                "ledger_rows_after": after_rows,
                "error": resp.json().get("error", ""),
            })

            # 5) manual cancel of a dispatched delegation by an admin.
            cancel_id = "drill-cancel-" + uuid4().hex[:8]
            ledger.record(DelegationSpec(
                delegation_id=cancel_id, delegator="drill", delegatee_app="kilo",
                task="cancel me", scopes=["read"],
            ), status="dispatched", requested_by="alice")
            resp = client.post(
                f"/api/engine/delegate/{cancel_id}/cancel",
                headers={"X-Drill-Roles": "admin", "X-Drill-Actor": "bob"},
            )
            if resp.status_code != 200:
                raise AssertionError(f"cancel failed: {resp.status_code} {resp.text}")
            row = ledger.get(cancel_id)
            if row["status"] != "canceled":
                raise AssertionError(f"cancel row status {row['status']}")
            _record_scenario(scenarios, "manual_cancel", {
                "http_status": resp.status_code,
                "delegation_id": cancel_id,
                "ledger_status": row["status"],
                "cancel_signal": resp.json().get("cancel_signal"),
            })

            # 6) crash recovery: leftover dispatched row is reconciled to failed.
            crash_id = "drill-crash-" + uuid4().hex[:8]
            spec = DelegationSpec(
                delegation_id=crash_id, delegator="drill", delegatee_app="kilo",
                task="crash me", scopes=["write"], idempotency_key="drill-crash-key",
            )
            ledger.record(spec, status="dispatched", requested_by="alice")
            reconciled = ledger.reconcile_dispatched_on_startup()
            row = ledger.get(crash_id)
            if reconciled < 1 or row["status"] != "failed" or row["idempotency_key"]:
                raise AssertionError(
                    f"crash recovery failed: reconciled={reconciled} "
                    f"status={row['status']} key={row['idempotency_key']!r}"
                )
            _record_scenario(scenarios, "crash_recovery", {
                "reconciled_rows": reconciled,
                "delegation_id": crash_id,
                "ledger_status": row["status"],
                "idempotency_key": row["idempotency_key"],
            })

        # 7) real Dispatcher budget gate (no external CLI):
        _record_scenario(scenarios, "budget_denied", asyncio.run(_budget_scenario()))

        # Persist synthetic DB + report after all scenarios.
        target_db = output_dir / "drill-ledger.db"
        shutil.copyfile(ledger_path, target_db)
        db_bytes = target_db.read_bytes()
        report: dict[str, Any] = {
            "schema_version": 1,
            "kind": "deterministic_in_process_governance_drill",
            "external_cli_executed": False,
            "disclaimer": (
                "This is an offline acceptance drill, not real external-CLI dogfood. "
                "The external Dispatcher boundary is stubbed for API scenarios; the "
                "budget scenario invokes the real Dispatcher with a patched CostTracker."
            ),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "git_commit": _git("rev-parse", "HEAD"),
            "git_branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "all_passed": True,
            "scenario_count": len(scenarios),
            "scenarios": scenarios,
            "ledger": {
                "file": target_db.name,
                "bytes": len(db_bytes),
                "sha256": hashlib.sha256(db_bytes).hexdigest(),
                "synthetic": True,
            },
            "reproduce": (
                "cd py && PYTHONPATH=. python3 scripts/governance_drill.py "
                "--output-dir <this-dir>"
            ),
        }
        report_path = output_dir / "governance-drill.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        # Windows keeps SQLite handles locked until pooled connections close;
        # close them before TemporaryDirectory teardown (with ignore fallback).
        client.close()
        from maop.core.backends.db_utils import close_all_pools
        close_all_pools()
        gc.collect()
        return report


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(Path(__file__).resolve().parents[2]), *args],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    report = run_drill(args.output_dir)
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
