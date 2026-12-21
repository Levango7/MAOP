#!/usr/bin/env python3
"""Run one REAL adapter delegation for dogfood evidence (no CLI/Dispatcher stub).

This uses the actual FastAPI route, RBAC/identity middleware state, DelegationLedger,
Engine, Dispatcher and configured external CLI adapter. It records an attempt even
when the adapter fails (quota/provider/timeout), because that failure is evidence
about whether a real dogfood run was actually achievable.

It does NOT fabricate success and does NOT turn a failed attempt into a passed
scenario. Review the ``adapter_success`` field in the JSON report.

Example:
  cd py
  PYTHONPATH=. python3 scripts/governance_real_dogfood.py \\
      --adapter opencode --task "Read token.txt and reply with its line." \\
      --workdir /tmp/maop-dogfood-work --timeout 60 \\
      --output-dir ../dogfood-evidence/2026-12-21-real-opencode-attempt
"""

from __future__ import annotations

import argparse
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
from unittest.mock import patch


def _app() -> Any:
    from fastapi import FastAPI

    from maop.dashboard.routers import engine_router

    app = FastAPI()

    @app.middleware("http")
    async def _identity(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["operator"]
        request.state.auth_identity = "dogfood-runner"
        request.state.tenant_id = ""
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


def _error_excerpt(body: dict[str, Any]) -> str:
    result = body.get("result") or {}
    if isinstance(result, dict):
        for step in result.get("steps") or []:
            if isinstance(step, dict) and step.get("error"):
                return str(step["error"])[:800]
        if result.get("error"):
            return str(result["error"])[:800]
    if body.get("error"):
        return str(body["error"])[:800]
    if body.get("detail"):
        return str(body["detail"])[:800]
    return ""


def run_attempt(
    *, adapter: str, task: str, workdir: str, scope_name: str,
    timeout: int, output_dir: Path, capture_output: bool = False,
) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="maop-real-dogfood-") as tmp:
        os.environ["MAOP_ENV"] = "test"
        os.environ["MAOP_DATA_DIR"] = tmp
        from fastapi.testclient import TestClient

        from maop.core.agent.delegation.ledger import DelegationLedger
        from maop.dashboard.routers import engine_router

        ledger_path = Path(tmp) / "real-dogfood-ledger.db"
        ledger = DelegationLedger(ledger_path)
        app = _app()
        engine_router._engine_instance = None
        payload = {
            "delegator": "dogfood", "delegatee_app": adapter, "task": task,
            "scopes": [scope_name], "workdir": workdir, "timeout": timeout,
        }
        with patch.object(engine_router, "_get_ledger", lambda: ledger):
            response = TestClient(app).post("/api/engine/delegate", json=payload)
        try:
            body = response.json()
        except ValueError:
            body = {"error": response.text[:800]}
        did = str(body.get("delegation_id") or "")
        row = ledger.get(did) if did else None
        output_text = ""
        result = body.get("result") if isinstance(body, dict) else None
        if isinstance(result, dict):
            steps = result.get("steps") or []
            if steps and isinstance(steps[0], dict):
                output_text = str(steps[0].get("output") or "")
        if capture_output and output_text:
            (output_dir / "artifact-output.txt").write_text(output_text, encoding="utf-8")
        target_db = output_dir / "real-dogfood-ledger.db"
        shutil.copyfile(ledger_path, target_db)
        db_bytes = target_db.read_bytes()
        report: dict[str, Any] = {
            "schema_version": 1,
            "kind": "real_adapter_dogfood_attempt",
            "external_cli_executed": True,
            "adapter_success": bool(row and row.get("status") == "completed"),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "git_commit": _git("rev-parse", "HEAD"),
            "git_branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "adapter": adapter,
            "scopes": [scope_name],
            "timeout_s": timeout,
            "workdir": workdir,
            "task_sha256": hashlib.sha256(task.encode("utf-8")).hexdigest(),
            "http_status": response.status_code,
            "api_status": body.get("status"),
            "delegation_id": did,
            "ledger_status": row.get("status") if row else None,
            "approval_state": row.get("approval_state") if row else None,
            "artifact_id": row.get("artifact_id") if row else None,
            "artifact_output_captured": bool(output_text),
            "artifact_output_sha256": (
                hashlib.sha256(output_text.encode("utf-8")).hexdigest()
                if output_text else None
            ),
            "artifact_output_excerpt": output_text[:1000] if capture_output else "",
            "usage_json": row.get("usage_json") if row else None,
            "requested_by": row.get("requested_by") if row else None,
            "error_excerpt": _error_excerpt(body if isinstance(body, dict) else {}),
            "ledger": {
                "file": target_db.name, "bytes": len(db_bytes),
                "sha256": hashlib.sha256(db_bytes).hexdigest(), "synthetic": False,
            },
            "note": (
                "One real adapter attempt through the real engine/dispatcher. "
                "adapter_success=false is a real blocked/failed dogfood attempt, "
                "not a passing dogfood scenario."
            ),
            "reproduce": (
                "cd py && PYTHONPATH=. python3 scripts/governance_real_dogfood.py "
                f"--adapter {adapter} --task <task> --workdir <workdir> "
                f"--timeout {timeout} --output-dir <this-dir>"
            ),
        }
        (output_dir / "real-dogfood.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--scope", default="read", choices=["read"])
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument(
        "--capture-output", action="store_true",
        help="Also write the adapter's result text to artifact-output.txt (may contain sensitive data)",
    )
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    workdir = str(Path(args.workdir).resolve())
    if not Path(workdir).is_dir():
        raise SystemExit(f"workdir does not exist: {workdir}")
    report = run_attempt(
        adapter=args.adapter, task=args.task, workdir=workdir,
        scope_name=args.scope, timeout=args.timeout, output_dir=args.output_dir,
        capture_output=args.capture_output,
    )
    print(json.dumps({
        "adapter": report["adapter"],
        "adapter_success": report["adapter_success"],
        "http_status": report["http_status"],
        "ledger_status": report["ledger_status"],
        "error_excerpt": report["error_excerpt"][:240],
        "ledger_sha256": report["ledger"]["sha256"],
        "output_dir": str(args.output_dir.resolve()),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
