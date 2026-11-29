"""DelegationSpec + DelegationLedger 钉测：委托规格与委托链可追溯。

验证治理控制平面的数据基础：委托规格的权限/审批判定、委托链的
登记/状态推进/产物归属/parent 链回溯，且终态不可再迁移。
"""

from __future__ import annotations

import pytest

from maop.core.agent.delegation.ledger import DelegationLedger
from maop.core.agent.delegation.spec import DelegationSpec


@pytest.fixture
def ledger(tmp_path):
    return DelegationLedger(tmp_path / "ledger.db")


def _spec(**kw) -> DelegationSpec:
    base = {
        "delegator": "zcode", "delegatee_app": "kilo", "task": "audit backends",
        "scopes": ["read"], "timeout": 300, "trace_id": "t-1",
    }
    base.update(kw)
    return DelegationSpec(**base)


# ── 规格：权限与审批判定 ─────────────────────────────────────


def test_spec_defaults_carry_governance_fields():
    s = _spec(parent_delegation_id="parent-1")
    assert s.delegator == "zcode"
    assert s.delegatee_app == "kilo"
    assert s.delegatee_subagent == ""  # 空 = 应用默认执行面
    assert s.parent_delegation_id == "parent-1"
    assert s.scopes == ["read"]


def test_approval_required_when_scopes_undeclared():
    """scopes 为空 = 未声明权限范围 ⇒ 跨应用委托默认需审批。"""
    assert _spec(scopes=[]).requires_approval() is True


def test_approval_not_required_with_scopes_and_no_explicit_flag():
    assert _spec(scopes=["read"], approval_required=False).requires_approval() is False


def test_approval_required_explicit_flag_wins():
    assert _spec(scopes=["read"], approval_required=True).requires_approval() is True


# ── 账本：登记/状态/产物/审批 ────────────────────────────────


def test_record_and_get(ledger):
    s = _spec()
    did = ledger.record(s)
    row = ledger.get(did)
    assert row is not None
    assert row["delegator"] == "zcode"
    assert row["delegatee_app"] == "kilo"
    assert row["status"] == "compiled"
    assert row["approval_state"] == "not_required"
    assert row["artifact_id"] == ""


def test_record_pending_when_approval_required(ledger):
    did = ledger.record(_spec(scopes=[]))
    assert ledger.get(did)["approval_state"] == "pending"


def test_mark_status_records_artifact_and_terminal_guard(ledger):
    did = ledger.record(_spec())
    ledger.mark_status(did, "dispatched")
    ledger.mark_status(did, "completed", artifact_output="report-body", artifact_owner="kilo")
    row = ledger.get(did)
    assert row["status"] == "completed"
    assert row["artifact_owner"] == "kilo"
    assert len(row["artifact_id"]) == 16  # sha256[:16]
    # 终态不可再迁移
    ledger.mark_status(did, "failed")
    assert ledger.get(did)["status"] == "completed"


def test_set_approval(ledger):
    did = ledger.record(_spec(scopes=[]))
    ledger.set_approval(did, "approved")
    assert ledger.get(did)["approval_state"] == "approved"


def test_chain_reverses_to_root(ledger):
    root = ledger.record(_spec(task="root-task"))
    child = ledger.record(_spec(task="child-task", parent_delegation_id=root))
    grand = ledger.record(_spec(task="grand-task", parent_delegation_id=child))
    chain = ledger.chain(grand)
    assert [r["task"] for r in chain] == ["root-task", "child-task", "grand-task"]
    assert chain[0]["delegator"] == "zcode"
    assert chain[-1]["parent_delegation_id"] == child


def test_chain_handles_missing_parent(ledger):
    orphan = ledger.record(_spec(parent_delegation_id="no-such-parent"))
    chain = ledger.chain(orphan)
    assert len(chain) == 1  # 父不存在时链终止，不死循环


def test_list_recent(ledger):
    for i in range(3):
        ledger.record(_spec(task=f"t{i}"))
    recent = ledger.list_recent(limit=2)
    assert len(recent) == 2
    assert recent[0]["task"] == "t2"  # 倒序最新在前
