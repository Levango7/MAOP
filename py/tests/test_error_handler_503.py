"""B4 脱敏的反向钉：503 保留可读 detail，其余 5xx 仍脱敏。

背景（ADR-031）：`POST /api/subagent/spawn` 在自研 LLM 子 agent 停用时回
503 + 可读停用提示；但 error_handler 的 B4 规则把**所有** 5xx 的 detail 一律
替换成 "Internal server error"，503 的提示因此到不了用户。503 是显式的
「服务暂不可用」语义、文案由端点常量控制（不是内部堆栈），白名单保留；
500/502 等仍必须脱敏——本文件同时钉住两个方向，防止白名单扩大成泄露口。
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

from maop.dashboard.error_handler import handle_api_errors


def _make_app() -> TestClient:
    app = FastAPI()

    @app.get("/off")
    @handle_api_errors("off")
    async def off() -> dict[str, str]:
        raise HTTPException(503, "MAOP 自研 LLM 子 agent 已按 ADR-031 停用")

    @app.get("/boom")
    @handle_api_errors("boom")
    async def boom() -> dict[str, str]:
        raise HTTPException(500, "secret internal detail /etc/passwd")

    @app.get("/badgateway")
    @handle_api_errors("badgateway")
    async def badgateway() -> dict[str, str]:
        raise HTTPException(502, "upstream http://10.0.0.5:9300 refused")

    return TestClient(app)


def test_503_keeps_actionable_detail() -> None:
    client = _make_app()
    resp = client.get("/off")
    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["code"] == "HTTP_503"
    assert "ADR-031" in body["error"], body


def test_500_is_still_masked() -> None:
    client = _make_app()
    resp = client.get("/boom")
    assert resp.status_code == 500, resp.text
    body = resp.json()
    assert body["error"] == "Internal server error"
    assert "/etc/passwd" not in resp.text


def test_502_is_still_masked() -> None:
    """白名单必须恰为 503：别的 5xx（上游地址等）仍不得泄露。"""
    client = _make_app()
    resp = client.get("/badgateway")
    assert resp.status_code == 502, resp.text
    body = resp.json()
    assert body["error"] == "Internal server error"
    assert "10.0.0.5" not in resp.text
