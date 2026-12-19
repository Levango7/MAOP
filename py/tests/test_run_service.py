"""``run_service._summarize`` 读侧投影测试（D3 读侧汇总小片）。

钉死：``summary.usage`` 取自 ``run.usage`` 事件（整单 run.cost 求和），
而 ``summary.cost`` 仍是**最后一个** ``run.cost`` 事件（单节点明细，
向后兼容不变）。无 ``run.usage`` 时 ``usage`` 回落空 dict。
"""

from __future__ import annotations

from typing import Any

from maop.dashboard.services.run_service import _summarize


def _ev(seq: int, kind: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "trace_id": "tr-1",
        "seq": seq,
        "kind": kind,
        "agent": "codex",
        "step": 0,
        "status": "ok",
        "duration_ms": 10,
        "timestamp": 1757000000.0 + seq,
        "payload": payload or {},
    }


def test_summarize_usage_is_whole_run_total() -> None:
    events = [
        _ev(1, "run.started", {"task": "refactor auth"}),
        _ev(2, "run.cost", {"estimated_cost": 0.02, "tokens_in": 100}),
        _ev(3, "run.cost", {"estimated_cost": 0.03, "tokens_in": 150}),
        _ev(
            4,
            "run.usage",
            {
                "cost_usd": 0.05,
                "tokens_in": 250,
                "tokens_out": 0,
                "cost_events": 2,
                "source": "run.cost-sum",
            },
        ),
    ]
    s = _summarize("tr-1", events)
    assert s["usage"]["cost_usd"] == 0.05
    assert s["usage"]["cost_events"] == 2
    assert s["usage"]["source"] == "run.cost-sum"
    # cost 仍是最后一个 run.cost（单节点明细），不被 usage 覆盖
    assert s["cost"]["estimated_cost"] == 0.03


def test_summarize_usage_absent_falls_back_empty() -> None:
    events = [
        _ev(1, "run.started", {"task": "t"}),
        _ev(2, "run.cost", {"estimated_cost": 0.02}),
    ]
    s = _summarize("tr-1", events)
    assert s["usage"] == {}
    assert s["cost"]["estimated_cost"] == 0.02


def test_summarize_no_events() -> None:
    s = _summarize("tr-empty", [])
    assert s["usage"] == {}
    assert s["cost"] == {}
    assert s["status"] == "incomplete"
