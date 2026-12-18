"""StepResult.usage 透传钉子（DAG 逐节点成本的地基）。

链路：executor 返回值（MaopResult.usage，来自 [USAGE] 协议行/原生 usage 出口）
→ Engine 的 StepResult.usage → ``_execute_dag`` 写节点账本 usage_json。
这里钉住中间一层：executor 给了 usage 必须出现在 StepResult 上；没给必须是 None。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from maop.engine import Engine, StepType, WorkflowStep


def _agent_step() -> WorkflowStep:
    return WorkflowStep(id="s1", type=StepType.AGENT, agent="kilo", task="do it")


@pytest.mark.asyncio
async def test_agent_step_captures_executor_usage() -> None:
    async def executor(**_kwargs):
        return SimpleNamespace(
            output="ok", exit_code=0, error="",
            usage={"model": "m", "prompt_tokens": 7, "completion_tokens": 3},
        )

    engine = Engine(step_executor=executor)
    result = await engine.run(steps=[_agent_step()])
    sr = next(s for s in result.steps if s.id == "s1")
    assert sr.usage == {"model": "m", "prompt_tokens": 7, "completion_tokens": 3}


@pytest.mark.asyncio
async def test_executor_without_usage_yields_none() -> None:
    async def executor(**_kwargs):
        return SimpleNamespace(output="ok", exit_code=0, error="")

    engine = Engine(step_executor=executor)
    result = await engine.run(steps=[_agent_step()])
    assert next(s for s in result.steps if s.id == "s1").usage is None


@pytest.mark.asyncio
async def test_fallback_attempt_usage_replaces_failed_attempt() -> None:
    """fallback 成功时 usage 必须取 fallback 那次的（不能把失败尝试的计费算进来）。"""
    calls: list[str] = []

    async def executor(*, step, **_kwargs):
        calls.append(step.agent)
        if step.agent == "primary":
            return SimpleNamespace(
                output="", exit_code=1, error="boom",
                usage={"model": "failed-model"},
            )
        return SimpleNamespace(
            output="ok", exit_code=0, error="",
            usage={"model": "fallback-model"},
        )

    step = WorkflowStep(
        id="s1", type=StepType.AGENT, agent="primary", task="t", fallback_to="backup",
    )
    engine = Engine(step_executor=executor)
    result = await engine.run(steps=[step])
    sr = next(s for s in result.steps if s.id == "s1")
    assert calls == ["primary", "backup"]
    assert sr.usage == {"model": "fallback-model"}
