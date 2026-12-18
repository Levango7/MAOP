"""委托记分牌生成器的口径钉子（批次 2.3 报告必须可复算、口径不漂）。"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "py" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import delegation_scorecard as ds

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec


def _ledger(tmp_path: Path) -> DelegationLedger:
    return DelegationLedger(tmp_path / "maop.db")


def _record(ledger: DelegationLedger, *, scopes: list[str], tenant: str = "", **kwargs) -> str:
    spec = DelegationSpec(delegatee_app="kilo", task="t", scopes=scopes, **kwargs)
    return ledger.record(spec, tenant_id=tenant)


def test_rates_and_cost_buckets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _ledger(tmp_path)
    rejected = _record(ledger, scopes=[])
    ledger.set_approval(rejected, "rejected")
    ledger.mark_status(rejected, "canceled")

    priced = _record(ledger, scopes=["read"])
    ledger.mark_status(priced, "completed", usage={"model": "priced-model", "prompt_tokens": 1000})

    unpriced = _record(ledger, scopes=["read"])
    ledger.mark_status(unpriced, "completed", usage={"model": "unknown-model"})

    failed = _record(ledger, scopes=["read"])
    ledger.mark_status(failed, "failed")

    monkeypatch.setattr(ds, "usage_cost_usd", lambda usage: 0.002 if usage.get("model") == "priced-model" else None)
    rows = ds.load_rows(tmp_path / "maop.db", 30)
    report = ds.summarize(rows, days=30)

    assert report["total"] == 4
    assert report["terminal"] == {"completed": 2, "failed": 1, "canceled": 1, "total": 4}
    # 失败率分母是终态（4），不是总数以外的口径
    assert report["failure_rate"] == pytest.approx(0.25)
    # 拦截率只看已决审批：1 rejected / (0 approved + 1 rejected)
    assert report["approval"]["rejected"] == 1
    assert report["approval"]["rejection_rate"] == pytest.approx(1.0)
    # 人工介入率：只有 scopes 空的那笔需要审批
    assert report["approval"]["intervention_rate"] == pytest.approx(0.25)
    # 成本三态分开计数，未计价不进金额
    assert report["cost"] == {
        "usd": 0.002,
        "priced": 1,
        "unpriced": 1,
        "usage_missing": 2,
        "usage_invalid": 0,
    }
    assert report["by_app"][0]["app"] == "kilo"
    assert report["by_app"][0]["total"] == 4


def test_window_and_tenant_filters(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    fresh = _record(ledger, scopes=["read"], tenant="t1")
    old = _record(ledger, scopes=["read"], tenant="t2")
    with ledger._conn() as conn:
        conn.execute("UPDATE delegation_ledger SET created = datetime('now', '-40 days') WHERE delegation_id = ?", (old,))

    assert len(ds.load_rows(tmp_path / "maop.db", 30)) == 1
    assert len(ds.load_rows(tmp_path / "maop.db", 30, "t1")) == 1
    assert len(ds.load_rows(tmp_path / "maop.db", 30, "t2")) == 0
    assert len(ds.load_rows(tmp_path / "maop.db", 60)) == 2
    assert fresh


def test_orphan_uses_strict_timeout_plus_grace(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    stale = _record(ledger, scopes=["read"], timeout=300)
    ledger.mark_status(stale, "dispatched")
    fresh = _record(ledger, scopes=["read"], timeout=300)
    ledger.mark_status(fresh, "dispatched")

    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    with ledger._conn() as conn:
        # 361 秒 > 300+60 ⇒ 孤儿；359 秒 ≤ 360 ⇒ 不算（严格大于）
        conn.execute(
            "UPDATE delegation_ledger SET updated = '2026-01-01 11:53:59' WHERE delegation_id = ?",
            (stale,),
        )
        conn.execute(
            "UPDATE delegation_ledger SET updated = '2026-01-01 11:54:01' WHERE delegation_id = ?",
            (fresh,),
        )

    report = ds.summarize(ds.load_rows(tmp_path / "maop.db", 30), days=30, now=now)
    assert report["orphans"] == 1


def test_zero_terminal_rates_are_none(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _record(ledger, scopes=[])  # pending_approval，不是终态
    report = ds.summarize(ds.load_rows(tmp_path / "maop.db", 30), days=30)
    assert report["failure_rate"] is None
    assert report["approval"]["rejection_rate"] is None
    assert report["approval"]["intervention_rate"] == pytest.approx(1.0)
    text = ds.render_markdown(report)
    assert "n/a" in text and "失败率" in text


def test_invalid_usage_json_is_counted_separately(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    bad = _record(ledger, scopes=["read"])
    ledger.mark_status(bad, "completed", usage={"model": "m"})
    with ledger._conn() as conn:
        conn.execute("UPDATE delegation_ledger SET usage_json = 'not-json' WHERE delegation_id = ?", (bad,))
    report = ds.summarize(ds.load_rows(tmp_path / "maop.db", 30), days=30)
    assert report["cost"]["usage_invalid"] == 1
    assert report["cost"]["usd"] == 0.0


def test_main_json_and_markdown_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = _ledger(tmp_path)
    done = _record(ledger, scopes=["read"])
    ledger.mark_status(done, "completed")

    assert ds.main(["--db", str(tmp_path / "maop.db"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 1
    assert payload["terminal"]["completed"] == 1

    out = tmp_path / "scorecard.md"
    assert ds.main(["--db", str(tmp_path / "maop.db"), "--out", str(out)]) == 0
    assert "# 委托治理记分牌" in out.read_text(encoding="utf-8")


def test_days_argument_rejects_out_of_range() -> None:
    with pytest.raises(SystemExit):
        ds.main(["--days", "0"])
