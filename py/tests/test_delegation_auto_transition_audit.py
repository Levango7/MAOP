"""Audit events for automatic delegation reconciliation and stale sweeps."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec


def _make(
    ledger: DelegationLedger,
    did: str,
    *,
    status: str = "dispatched",
    key: str = "k1",
    timeout: int = 300,
    tenant: str = "tenant-a",
    scopes: list[str] | None = None,
) -> str:
    spec = DelegationSpec(
        delegation_id=did,
        delegator="zcode",
        delegatee_app="kilo",
        task=f"task for {did}",
        scopes=["read"] if scopes is None else scopes,
        timeout=timeout,
        idempotency_key=key,
        trace_id=f"trace-{did}",
    )
    return ledger.record(spec, status=status, tenant_id=tenant, requested_by="alice")


def _age_updated(ledger: DelegationLedger, did: str, seconds_ago: int) -> None:
    with sqlite3.connect(ledger._db_path) as conn:
        conn.execute(
            "UPDATE delegation_ledger SET updated = datetime('now', ?) "
            "WHERE delegation_id = ?",
            (f"-{seconds_ago} seconds", did),
        )


def _recorder(tmp_path: Path) -> tuple[DelegationLedger, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def sink(trigger: str, previous_status: str, row: dict[str, Any]) -> None:
        calls.append(
            {
                "trigger": trigger,
                "from": previous_status,
                "id": row["delegation_id"],
                "to": row["status"],
                "tenant": row.get("tenant_id") or "",
            }
        )

    return DelegationLedger(tmp_path / "ledger.db", auto_transition_sink=sink), calls


def test_startup_dispatched_audit_is_per_changed_row_and_not_repeated(tmp_path: Path) -> None:
    ledger, calls = _recorder(tmp_path)
    _make(ledger, "orphan", tenant="tenant-a")
    _make(ledger, "wait", status="compiled", key="k2")
    _make(ledger, "done", status="completed", key="k3")

    assert ledger.reconcile_dispatched_on_startup() == 1
    assert calls == [
        {"trigger": "startup_reconcile", "from": "dispatched", "id": "orphan",
         "to": "failed", "tenant": "tenant-a"}
    ]
    assert ledger.get("wait")["status"] == "compiled"
    assert ledger.get("done")["status"] == "completed"

    assert ledger.reconcile_dispatched_on_startup() == 0
    assert len(calls) == 1


def test_startup_ready_audit_covers_failed_and_canceled_branches(tmp_path: Path) -> None:
    ledger, calls = _recorder(tmp_path)
    _make(ledger, "notreq", status="compiled", key="k1")
    _make(ledger, "approved", status="compiled", key="k2", scopes=[])
    assert ledger.transition_if_pending("approved", "approved", "", actor="alice")
    _make(ledger, "waiting", status="compiled", key="k3", scopes=[])
    _make(ledger, "rejected", status="compiled", key="k4", scopes=[])
    assert ledger.transition_if_pending("rejected", "rejected", "", actor="bob")
    _make(ledger, "running", key="k5")

    assert ledger.reconcile_ready_on_startup() == 3
    by_id = {c["id"]: c for c in calls}
    assert set(by_id) == {"notreq", "approved", "rejected"}
    assert all(c["trigger"] == "startup_reconcile" and c["from"] == "compiled" for c in calls)
    assert by_id["notreq"]["to"] == by_id["approved"]["to"] == "failed"
    assert by_id["rejected"]["to"] == "canceled"
    assert all(c["tenant"] == "tenant-a" for c in calls)
    assert ledger.get("waiting")["status"] == "compiled"
    assert ledger.get("running")["status"] == "dispatched"

    assert ledger.reconcile_ready_on_startup() == 0
    assert len(calls) == 3


def test_stale_dispatched_audit_marks_only_expired_rows(tmp_path: Path) -> None:
    ledger, calls = _recorder(tmp_path)
    _make(ledger, "stale", key="k1", timeout=300)
    _make(ledger, "fresh", key="k2", timeout=300)
    _make(ledger, "short", key="k3", timeout=10)
    _age_updated(ledger, "stale", 600)
    _age_updated(ledger, "fresh", 60)
    _age_updated(ledger, "short", 120)

    assert ledger.sweep_stale_dispatched(grace_seconds=60) == 2
    assert {c["id"]: c["to"] for c in calls} == {"stale": "failed", "short": "failed"}
    assert all(c["trigger"] == "stale_sweep" and c["from"] == "dispatched" for c in calls)
    assert ledger.get("fresh")["status"] == "dispatched"

    assert ledger.sweep_stale_dispatched(grace_seconds=60) == 0
    assert len(calls) == 2


def test_stale_ready_audit_marks_only_expired_rows(tmp_path: Path) -> None:
    ledger, calls = _recorder(tmp_path)
    _make(ledger, "old-notreq", status="compiled", key="k1")
    _make(ledger, "old-approved", status="compiled", key="k2", scopes=[])
    assert ledger.transition_if_pending("old-approved", "approved", "", actor="alice")
    _make(ledger, "old-pending", status="compiled", key="k3", scopes=[])
    _make(ledger, "old-rejected", status="compiled", key="k4", scopes=[])
    assert ledger.transition_if_pending("old-rejected", "rejected", "", actor="bob")
    _make(ledger, "fresh-notreq", status="compiled", key="k5")
    for did in ("old-notreq", "old-approved", "old-pending", "old-rejected"):
        _age_updated(ledger, did, 600)
    _age_updated(ledger, "fresh-notreq", 60)

    assert ledger.sweep_stale_ready(grace_seconds=60) == 3
    by_id = {c["id"]: c for c in calls}
    assert set(by_id) == {"old-notreq", "old-approved", "old-rejected"}
    assert all(c["trigger"] == "stale_sweep" and c["from"] == "compiled" for c in calls)
    assert by_id["old-notreq"]["to"] == by_id["old-approved"]["to"] == "failed"
    assert by_id["old-rejected"]["to"] == "canceled"
    assert ledger.get("old-pending")["status"] == "compiled"

    assert ledger.sweep_stale_ready(grace_seconds=60) == 0
    assert len(calls) == 3


def test_audit_sink_failure_does_not_rollback_or_stop_other_rows(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[str] = []

    def failing_sink(trigger: str, previous_status: str, row: dict[str, Any]) -> None:
        calls.append(row["delegation_id"])
        raise RuntimeError("audit store unavailable")

    ledger = DelegationLedger(tmp_path / "ledger.db", auto_transition_sink=failing_sink)
    _make(ledger, "one", key="k1")
    _make(ledger, "two", key="k2")

    with caplog.at_level("WARNING"):
        assert ledger.reconcile_dispatched_on_startup() == 2

    assert ledger.get("one")["status"] == "failed"
    assert ledger.get("two")["status"] == "failed"
    assert set(calls) == {"one", "two"}
    assert "automatic transition audit failed" in caplog.text


def test_actual_emitter_writes_run_event_without_task_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.core.backends.db_utils import get_db_path
    from maop.core.run_events import fetch_run_events
    from maop.dashboard.services.delegation_governance import emit_automatic_transition

    monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
    ledger = DelegationLedger(
        get_db_path("delegation_ledger"),
        auto_transition_sink=emit_automatic_transition,
    )
    _make(ledger, "auto-evt", tenant="tenant-a")

    assert ledger.reconcile_dispatched_on_startup() == 1

    events = [e for e in fetch_run_events("trace-auto-evt") if e["kind"] == "auto_transition"]
    assert len(events) == 1
    payload = events[0]["payload"]
    assert payload["delegation_id"] == "auto-evt"
    assert payload["tenant_id"] == "tenant-a"
    assert payload["actor"] == "system"
    assert payload["trigger"] == "startup_reconcile"
    assert payload["from_status"] == "dispatched"
    assert payload["to_status"] == "failed"
    assert payload["result"] == "failure"
    assert "task" not in payload
    assert "task for auto-evt" not in str(payload)


def test_factory_injects_automatic_transition_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.dashboard.services import delegation_store
    from maop.dashboard.services.delegation_governance import emit_automatic_transition

    monkeypatch.setattr(
        "maop.core.backends.db_utils.get_db_path", lambda *args, **kwargs: tmp_path / "ledger.db"
    )
    ledger = delegation_store.get_delegation_ledger()
    assert ledger._auto_transition_sink is emit_automatic_transition


def test_auto_transition_event_mirrors_to_enterprise_hash_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("maop.enterprise.audit", reason="enterprise audit store required")
    from maop.config.edition import Edition, reset_edition, set_edition
    from maop.core.backends.db_utils import get_db_path
    from maop.dashboard.services import observability_service as obs
    from maop.dashboard.services.delegation_governance import emit_automatic_transition

    set_edition(Edition.ENTERPRISE)
    try:
        monkeypatch.setenv("MAOP_DATA_DIR", str(tmp_path))
        monkeypatch.setattr(obs, "_enterprise_logger", None)
        ledger = DelegationLedger(
            get_db_path("delegation_ledger"),
            auto_transition_sink=emit_automatic_transition,
        )
        _make(ledger, "audit-evt", tenant="tenant-a")

        assert ledger.reconcile_dispatched_on_startup() == 1

        audit = obs._enterprise_logger
        assert audit is not None
        events = [
            e for e in audit._events
            if e.category == "delegation" and e.detail == "auto_transition"
        ]
        assert len(events) == 1
        event = events[0]
        assert event.actor == "system"
        assert event.tenant_id == "tenant-a"
        assert event.result == "failure"
        assert event.metadata["trigger"] == "startup_reconcile"
        assert event.metadata["from_status"] == "dispatched"
        assert event.metadata["to_status"] == "failed"
        assert event.metadata["result"] == "failure"
        ok, message = audit._sqlite.verify_chain()
        assert ok, message
    finally:
        reset_edition()
