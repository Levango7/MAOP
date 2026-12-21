"""The deterministic governance drill must remain reproducible from a clean temp dir."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_governance_drill_runs_all_scenarios_and_hashes_ledger(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    out = tmp_path / "drill-out"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo) + os.pathsep + env.get("PYTHONPATH", "")
    env["MAOP_ENV"] = "test"
    result = subprocess.run(
        [sys.executable, str(repo / "scripts" / "governance_drill.py"), "--output-dir", str(out)],
        cwd=str(repo), env=env, capture_output=True, text=True, timeout=180, check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    report = json.loads((out / "governance-drill.json").read_text(encoding="utf-8"))
    assert report["all_passed"] is True
    assert report["scenario_count"] == 7
    assert report["external_cli_executed"] is False
    assert [s["id"] for s in report["scenarios"]] == [
        "completed", "rejected", "self_approval_denied", "tenant_blocked",
        "manual_cancel", "crash_recovery", "budget_denied",
    ]
    ledger_path = out / report["ledger"]["file"]
    assert ledger_path.stat().st_size == report["ledger"]["bytes"]
    import hashlib

    assert hashlib.sha256(ledger_path.read_bytes()).hexdigest() == report["ledger"]["sha256"]
