"""Nightly verdict（T2.3 记账口径）：分类逻辑单测 + nightly.yml 接线守卫。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "py" / "scripts"
NIGHTLY = REPO / ".github" / "workflows" / "nightly.yml"
sys.path.insert(0, str(SCRIPTS))

import nightly_verdict as nv


def _job(name: str, conclusion: str, runner: str = "GitHub Actions 1", steps: int = 3) -> dict:
    return {
        "name": name,
        "conclusion": conclusion,
        "runner_name": runner,
        "steps": [{"name": f"s{i}"} for i in range(steps)],
    }


def test_all_green_and_skipped_is_pass() -> None:
    report = nv.classify(
        [_job("Flaky Test Detection (x)", "success"), _job("soak", "success"), _job("drift", "skipped")]
    )
    assert report["verdict"] == nv.PASS
    assert report["ok"] == 2
    assert report["skipped"] == 1


def test_never_started_cancel_is_infra_partial() -> None:
    """macos 排队形态：runner_name 空 + steps 空 ⇒ 未验证，不算测试假红。"""
    report = nv.classify(
        [
            _job("Flaky Test Detection (macos-latest, py3.13)", "cancelled", runner="", steps=0),
            _job("Flaky Test Detection (ubuntu-26.04, py3.13)", "success"),
        ]
    )
    assert report["verdict"] == nv.INFRA
    assert report["infra_cancelled"] == ["Flaky Test Detection (macos-latest, py3.13)"]


def test_ran_then_cancelled_is_fail() -> None:
    """真跑过才被取消（典型=超时）不是 infra，必须判 FAIL。"""
    report = nv.classify(
        [_job("Flaky Test Detection (windows-latest, py3.12)", "cancelled", runner="Gh 7", steps=5)]
    )
    assert report["verdict"] == nv.FAIL
    assert report["ran_then_cancelled"] == ["Flaky Test Detection (windows-latest, py3.12)"]


def test_failure_is_fail() -> None:
    report = nv.classify([_job("Flaky Test Detection (ubuntu)", "failure")])
    assert report["verdict"] == nv.FAIL
    assert report["failed"] == ["Flaky Test Detection (ubuntu)"]


def test_unknown_conclusion_is_fail_closed() -> None:
    report = nv.classify([_job("mystery", "")])
    assert report["verdict"] == nv.FAIL
    assert "mystery (no-conclusion)" in report["failed"]


def test_self_job_is_excluded() -> None:
    report = nv.classify(
        [_job(nv.SELF_NAME, "success"), _job("Flaky Test Detection (x)", "success")]
    )
    assert report["ok"] == 1, "verdict 作业自己不能被计入"


def test_render_lists_unverified_legs() -> None:
    report = nv.classify(
        [_job("Flaky Test Detection (macos-latest, py3.13)", "cancelled", runner="", steps=0)]
    )
    text = nv.render(report)
    assert "INFRA-PARTIAL" in text
    assert "未验证" in text


def test_main_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = [
        _job("Flaky Test Detection (macos-latest, py3.13)", "cancelled", runner="", steps=0),
        _job("Flaky Test Detection (ubuntu-26.04, py3.13)", "success"),
    ]
    monkeypatch.setattr(nv, "fetch_jobs", lambda *a, **k: jobs)
    assert nv.main(["--repo", "o/r", "--run-id", "1", "--token", "t"]) == 0

    monkeypatch.setattr(nv, "fetch_jobs", lambda *a, **k: [_job("x", "failure")])
    assert nv.main(["--repo", "o/r", "--run-id", "1", "--token", "t"]) == 1


def test_nightly_verdict_job_is_wired() -> None:
    data = yaml.safe_load(NIGHTLY.read_text(encoding="utf-8"))
    jobs = data.get("jobs") or {}
    assert "nightly-verdict" in jobs, "nightly.yml 必须有 nightly-verdict 作业"
    job = jobs["nightly-verdict"]
    needs = set(job.get("needs") or [])
    assert {"slow-suite", "full-e2e", "soak-test", "flaky-detection", "required-checks-drift"} <= needs
    assert job.get("if") == "always()", "上游红/取消时也必须产出 verdict"
    body = "\n".join(str(step.get("run") or "") for step in job.get("steps") or [])
    assert "nightly_verdict.py" in body
    permissions = data.get("permissions") or {}
    assert permissions.get("actions") == "read", "读本 run 作业列表需要 actions: read"
