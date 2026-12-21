"""Real non-CLI governance branches stay reproducible through the actual routes/ledger."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def test_real_branch_runner_records_four_branches_and_ledger_hash(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    out = tmp_path / "branches"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo) + os.pathsep + env.get("PYTHONPATH", "")
    env["MAOP_ENV"] = "test"
    result = subprocess.run(
        [sys.executable, str(repo / "scripts" / "governance_real_branches.py"),
         "--output-dir", str(out)],
        cwd=str(repo), env=env, capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    report = json.loads((out / "real-branches.json").read_text(encoding="utf-8"))
    assert report["all_passed"] is True
    assert report["external_cli_executed"] is False
    assert report["scenario_count"] == 6
    assert [s["id"] for s in report["scenarios"]] == [
        "rejected", "self_approval_denied", "manual_cancel", "crash_recovery",
        "tenant_blocked", "budget_denied",
    ]
    ledger_bytes = (out / report["ledger"]["file"]).read_bytes()
    assert len(ledger_bytes) == report["ledger"]["bytes"]
    assert hashlib.sha256(ledger_bytes).hexdigest() == report["ledger"]["sha256"]
