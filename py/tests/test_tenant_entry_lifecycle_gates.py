"""Tenant lifecycle gate contract for the chat and ``maop run`` entries."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.tenant.context import current_tenant, tenant_context
from maop.dashboard.routers.chat import ChatRequestBody
from maop.dashboard.services import tenant_service


class _ChatEngineSpy:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    async def chat(self, request: Any) -> Any:
        from maop.core.agent.llm_chat.chat_engine import ChatResponse

        self.requests.append(request)
        return ChatResponse(session_id=request.session_id, content="ok")

    async def chat_stream(self, request: Any) -> Any:
        self.requests.append(request)
        yield "data: ok\n\n"


def _chat_app(tenant_id: str, engine: Any, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from maop.dashboard.routers import chat as chat_mod

    monkeypatch.setattr(chat_mod, "_get_engine", lambda: engine)
    monkeypatch.setattr(chat_mod, "require_admin", lambda request: None)
    app = FastAPI()

    @app.middleware("http")
    async def _inject_identity(request: Any, call_next: Any) -> Any:
        request.state.auth_roles = ["admin"]
        request.state.tenant_id = tenant_id
        return await call_next(request)

    app.include_router(chat_mod.router)
    return TestClient(app)


def _body() -> dict[str, Any]:
    return {"message": "hello", "session_id": "s1", "agent": "claude"}


@pytest.mark.parametrize(
    ("path", "extra"),
    [
        ("/api/chat", {}),
        ("/api/chat", {"stream": True}),
        ("/api/chat/stream", {}),
    ],
)
def test_chat_rejects_blocked_tenant_before_engine_runs(
    path: str,
    extra: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    class _NeverEngine:
        async def chat(self, request: Any) -> Any:
            called.append("chat")
            raise AssertionError("blocked tenant reached engine")

        async def chat_stream(self, request: Any) -> Any:
            called.append("chat_stream")
            yield "data: nope\n\n"

    monkeypatch.setattr(
        tenant_service,
        "execution_block_reason",
        lambda tenant_id: "tenant 'acme' is suspended" if tenant_id == "acme" else None,
    )
    client = _chat_app("acme", _NeverEngine(), monkeypatch)

    response = client.post(path, json={**_body(), **extra})

    assert response.status_code == 403, response.text
    assert "suspended" in response.text
    assert called == []


@pytest.mark.parametrize(
    ("path", "extra"),
    [
        ("/api/chat", {}),
        ("/api/chat", {"stream": True}),
        ("/api/chat/stream", {}),
    ],
)
def test_chat_identity_comes_only_from_auth_state(
    path: str,
    extra: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _ChatEngineSpy()
    seen_gate_ids: list[str] = []
    monkeypatch.setattr(
        tenant_service,
        "execution_block_reason",
        lambda tenant_id: seen_gate_ids.append(tenant_id) or None,
    )
    client = _chat_app("acme", engine, monkeypatch)

    response = client.post(
        path,
        json={**_body(), **extra, "tenant_id": "someone-else"},
    )

    assert response.status_code == 200, response.text
    assert seen_gate_ids == ["acme"]
    assert engine.requests and engine.requests[0].tenant_id == "acme"


def test_chat_body_model_cannot_declare_a_tenant() -> None:
    assert {f for f in ChatRequestBody.model_fields if "tenant" in f.lower()} == set()
    parsed = ChatRequestBody(**{**_body(), "tenant_id": "evil"})
    assert not hasattr(parsed, "tenant_id")


@pytest.mark.asyncio
async def test_chat_engine_propagates_and_restores_tenant_for_non_stream(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.core.agent.llm_chat.chat_engine import ChatEngine, ChatRequest
    from maop.memory.manager import ConsolidationTrigger, MemoryManagerConfig

    engine = ChatEngine(
        root_dir=tmp_path,
        config=MemoryManagerConfig(consolidation=ConsolidationTrigger(auto_trigger=False)),
    )
    seen: list[str] = []

    async def _fake_call(agent: str, messages: list[dict[str, Any]], request: Any) -> str:
        seen.append(current_tenant())
        return "answer"

    monkeypatch.setattr(engine, "_call_llm", _fake_call)
    request = ChatRequest(session_id="s1", message="hi", stream=False, tenant_id="acme")

    with tenant_context("outer"):
        response = await engine.chat(request)
        assert current_tenant() == "outer"

    assert response.content == "answer"
    assert seen == ["acme"]
    assert current_tenant() == ""


@pytest.mark.asyncio
async def test_chat_engine_propagates_and_restores_tenant_for_stream(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from maop.core.agent.llm_chat.chat_engine import ChatEngine, ChatRequest
    from maop.memory.manager import ConsolidationTrigger, MemoryManagerConfig

    engine = ChatEngine(
        root_dir=tmp_path,
        config=MemoryManagerConfig(consolidation=ConsolidationTrigger(auto_trigger=False)),
    )
    seen: list[str] = []

    async def _fake_stream(agent: str, messages: list[dict[str, Any]], request: Any) -> Any:
        seen.append(current_tenant())
        yield "token"

    monkeypatch.setattr(engine, "_stream_llm", _fake_stream)
    request = ChatRequest(session_id="s1", message="hi", stream=True, tenant_id="acme")

    with tenant_context("outer"):
        chunks = [chunk async for chunk in engine.chat_stream(request)]
        assert current_tenant() == "outer"

    assert chunks and seen == ["acme"]
    assert current_tenant() == ""


def _loop_result() -> Any:
    return SimpleNamespace(
        trace_id="trace-1",
        turns=1,
        tokens_used=0,
        tokens_source="estimated",
        execution=SimpleNamespace(stdout="ok", error="", agent="agent"),
        block_reason="",
        success=True,
    )


def test_cmd_run_blocks_before_loop_is_constructed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from maop import cli_run

    initialized: list[Any] = []

    class _NeverLoop:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            initialized.append((args, kwargs))

        async def run(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("blocked tenant reached MaopLoop.run")

    monkeypatch.setattr(
        tenant_service,
        "execution_block_reason",
        lambda tenant_id: "tenant 'acme' is suspended" if tenant_id == "acme" else None,
    )
    monkeypatch.setattr("maop.maop_loop.MaopLoop", _NeverLoop)

    with pytest.raises(SystemExit) as exc_info:
        cli_run.cmd_run("task", tenant_id="acme")

    assert exc_info.value.code == 1
    assert initialized == []
    assert "tenant 'acme' is suspended" in capsys.readouterr().err


def test_cmd_run_propagates_tenant_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from maop import cli, cli_run

    seen: list[str] = []

    class _RecordingLoop:
        def __init__(self, root_dir: str) -> None:
            self.root_dir = root_dir

        async def run(self, task: str, *, agent: str, max_turns: Any) -> Any:
            seen.append(current_tenant())
            return _loop_result()

    monkeypatch.setattr(tenant_service, "execution_block_reason", lambda tenant_id: None)
    monkeypatch.setattr("maop.maop_loop.MaopLoop", _RecordingLoop)
    monkeypatch.setattr(cli, "_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(cli_run, "unknown_agent_warning", lambda agent, root: None)
    monkeypatch.setattr(cli_run, "cli_availability_error", lambda agent, root: None)

    with tenant_context("outer"):
        cli_run.cmd_run("task", tenant_id="acme")
        assert current_tenant() == "outer"

    assert seen == ["acme"]
    assert current_tenant() == ""
    assert "[OK] run" in capsys.readouterr().out


def test_operator_command_passes_non_empty_tenant_to_cli() -> None:
    from maop.operator.spec import MaopTaskSpec, command_for

    spec = MaopTaskSpec(
        name="task",
        namespace="ns",
        agent="claude",
        prompt="check",
        tenant="acme",
        max_turns=3,
    )
    assert command_for(spec, pin_agent=True, apply_turn_budget=True) == [
        "maop",
        "run",
        "--agent",
        "claude",
        "--max-turns",
        "3",
        "--tenant-id",
        "acme",
        "--task",
        "check",
    ]
