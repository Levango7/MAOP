"""maop delegate CLI 测试 —— httpx.MockTransport 真跑客户端，不打网络。

覆盖：submit payload 映射（scopes 逗号拆分/默认 delegator/审批开关）、
pending 提示、list/show/approve/reject 的方法与路径、DAG 文件两种形态、
HTTP 错误与网络错误退出码、--json 原始输出、MAOP_DASHBOARD_URL 环境变量。
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from maop import cli_delegate


def _invoke(
    monkeypatch: Any,
    handler: Any,
    argv: list[str],
    captured: dict[str, Any] | None = None,
) -> int:
    """注入 MockTransport 执行命令；返回退出码（正常完成 = 0）。"""

    def fake_client(args: Any, timeout: float) -> httpx.Client:
        if captured is not None:
            captured.setdefault("base_url", args.base_url)
            captured["timeout"] = timeout
        headers: dict[str, str] = {}
        if getattr(args, "api_key", ""):
            headers["X-API-Key"] = args.api_key
        return httpx.Client(
            base_url=args.base_url,
            headers=headers,
            timeout=timeout,
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(cli_delegate, "_client", fake_client)
    try:
        cli_delegate.cmd_delegate(argv)
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)


def test_submit_builds_payload_and_prints_id(monkeypatch, capsys) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        captured["api_key"] = request.headers.get("x-api-key")
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "delegation_id": "dlg-1",
                "approval_state": "not_required",
            },
        )

    rc = _invoke(
        monkeypatch,
        handler,
        [
            "submit",
            "--app",
            "kilo",
            "--task",
            "fix the bug",
            "--scopes",
            "read, write",
            "--api-key",
            "k1",
            "--timeout",
            "120",
        ],
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert captured["method"] == "POST"
    assert captured["path"] == "/api/engine/delegate"
    body = captured["body"]
    assert body["delegatee_app"] == "kilo"
    assert body["task"] == "fix the bug"
    assert body["scopes"] == ["read", "write"]
    assert body["delegator"] == "cli"  # CLI 默认委托方
    assert body["timeout"] == 120
    assert captured["api_key"] == "k1"
    assert "dlg-1" in out


def test_submit_pending_prints_approve_hint(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "pending_approval", "delegation_id": "dlg-2"},
        )

    rc = _invoke(monkeypatch, handler, ["submit", "--app", "kilo", "--task", "t"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "pending_approval" in out
    assert "maop delegate approve dlg-2" in out


def test_submit_approval_flag_maps_to_body(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"status": "completed", "delegation_id": "d"})

    rc = _invoke(
        monkeypatch,
        handler,
        ["submit", "--app", "kilo", "--task", "t", "--scopes", "read", "--approval"],
    )
    assert rc == 0
    assert captured["body"]["approval_required"] is True


def test_list_sends_limit_and_renders_rows(monkeypatch, capsys) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["limit"] = request.url.params.get("limit")
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "delegations": [
                    {
                        "delegation_id": "dlg-a",
                        "delegatee_app": "kilo",
                        "status": "completed",
                        "approval_state": "not_required",
                        "task": "do things",
                    }
                ],
                "count": 1,
            },
        )

    rc = _invoke(monkeypatch, handler, ["list", "--limit", "7"])
    out = capsys.readouterr().out
    assert rc == 0
    assert captured["path"] == "/api/engine/delegations"
    assert captured["limit"] == "7"
    assert "dlg-a" in out and "kilo" in out


def test_show_prints_chain(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/engine/delegations/dlg-root"
        return httpx.Response(
            200,
            json={
                "delegation": {
                    "delegation_id": "dlg-leaf",
                    "parent_delegation_id": "dlg-root",
                    "delegatee_app": "kilo",
                    "status": "completed",
                    "approval_state": "approved",
                },
                "chain": [
                    {"delegation_id": "dlg-root", "parent_delegation_id": None},
                    {"delegation_id": "dlg-leaf", "parent_delegation_id": "dlg-root"},
                ],
            },
        )

    rc = _invoke(monkeypatch, handler, ["show", "dlg-root"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "dlg-leaf" in out
    assert "authorization chain" in out


def test_show_prints_tenant_usage_and_cost(monkeypatch, capsys) -> None:
    """B+C 展示：show 输出 tenant_id、usage（真实协议键 prompt/completion + model）、cost。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "delegation": {
                    "delegation_id": "dlg-u",
                    "status": "completed",
                    "tenant_id": "tenant-a",
                    "usage_json": (
                        '{"prompt_tokens": 100, "completion_tokens": 23, '
                        '"total_tokens": 123, "model": "m1"}'
                    ),
                },
                "chain": [],
                "cost_usd": 0.000123,
            },
        )

    rc = _invoke(monkeypatch, handler, ["show", "dlg-u"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "tenant_id: tenant-a" in out
    assert "usage: input=100 output=23 total=123 model=m1" in out
    assert "cost: $0.000123" in out


def test_show_accepts_legacy_input_output_keys(monkeypatch, capsys) -> None:
    """早期展示键（input/output）仍兼容（两个键族都识别）。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "delegation": {
                    "delegation_id": "dlg-old",
                    "status": "completed",
                    "usage_json": '{"input_tokens": 10, "output_tokens": 5}',
                },
                "chain": [],
            },
        )

    rc = _invoke(monkeypatch, handler, ["show", "dlg-old"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "usage: input=10 output=5" in out


def test_show_unpriced_usage_prints_explicit_label(monkeypatch, capsys) -> None:
    """有 usage 但 API 未给 cost_usd（模型未登记定价）⇒ 明确显示未计价，不谎报 $0。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "delegation": {
                    "delegation_id": "dlg-np",
                    "status": "completed",
                    "usage_json": '{"prompt_tokens": 10, "model": "unknown-model"}',
                },
                "chain": [],
            },
        )

    rc = _invoke(monkeypatch, handler, ["show", "dlg-np"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "cost: 未计价" in out


def test_show_tolerates_bad_usage_json(monkeypatch, capsys) -> None:
    """坏 usage_json 不崩、也不编造：只是不输出 usage 行。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "delegation": {
                    "delegation_id": "dlg-bad",
                    "status": "completed",
                    "usage_json": "not-json",
                },
                "chain": [],
            },
        )

    rc = _invoke(monkeypatch, handler, ["show", "dlg-bad"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "usage:" not in out


def test_approve_and_reject_hit_right_paths(monkeypatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        return httpx.Response(
            200, json={"status": "completed", "delegation_id": "dlg-x"}
        )

    assert _invoke(monkeypatch, handler, ["approve", "dlg-x"]) == 0
    assert _invoke(monkeypatch, handler, ["reject", "dlg-x"]) == 0
    assert seen == [
        "POST /api/engine/delegate/dlg-x/approve",
        "POST /api/engine/delegate/dlg-x/reject",
    ]


def test_http_error_exits_nonzero(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "delegation not found"})

    rc = _invoke(monkeypatch, handler, ["show", "nope"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "HTTP 404" in err
    assert "delegation not found" in err


def test_error_schema_shape_surfaces_error_field(monkeypatch, capsys) -> None:
    """handle_api_errors 的 ErrorSchema 把 HTTPException.detail 放在 error 字段。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={
                "status": "error",
                "error": "delegation DAG has no pending nodes (already approved/rejected)",
                "code": "",
                "detail": "",
                "request_id": "",
            },
        )

    rc = _invoke(monkeypatch, handler, ["dag", "approve", "dag-x"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "HTTP 409" in err
    assert "no pending nodes" in err


def test_network_error_exits_nonzero(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    rc = _invoke(monkeypatch, handler, ["list"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "cannot reach MAOP dashboard" in err


def test_dag_submit_from_file(monkeypatch, tmp_path, capsys) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"status": "pending_approval", "dag_id": "dag-1", "node_ids": ["plan", "exec"]},
        )

    dag_file = tmp_path / "dag.json"
    dag_file.write_text(
        json.dumps(
            {
                "nodes": [
                    {"node_id": "plan", "delegatee_app": "kilo", "task": "decompose"},
                    {
                        "node_id": "exec",
                        "delegatee_app": "codebuddy",
                        "task": "do it",
                        "depends_on": ["plan"],
                    },
                ],
                "workdir": "/tmp/work",
            }
        ),
        encoding="utf-8",
    )
    rc = _invoke(
        monkeypatch,
        handler,
        ["dag", "submit", "--nodes-file", str(dag_file), "--idempotency-key", "dk-cli"],
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert captured["path"] == "/api/engine/delegate-dag"
    body = captured["body"]
    assert [n["node_id"] for n in body["nodes"]] == ["plan", "exec"]
    assert body["nodes"][1]["depends_on"] == ["plan"]
    assert body["workdir"] == "/tmp/work"  # 文件里的 workdir 生效
    assert body["idempotency_key"] == "dk-cli"
    assert "dag-1" in out
    assert "maop delegate dag approve dag-1" in out


def test_dag_submit_accepts_bare_array(monkeypatch, tmp_path) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"status": "completed", "dag_id": "dag-2"})

    dag_file = tmp_path / "dag-bare.json"
    dag_file.write_text(
        json.dumps([{"node_id": "only", "delegatee_app": "kilo", "task": "t"}]),
        encoding="utf-8",
    )
    rc = _invoke(monkeypatch, handler, ["dag", "submit", "--nodes-file", str(dag_file)])
    assert rc == 0
    assert captured["body"]["nodes"][0]["node_id"] == "only"


def test_dag_submit_bad_file_exits_nonzero(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("must not be called")

    rc = _invoke(monkeypatch, handler, ["dag", "submit", "--nodes-file", "missing.json"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "cannot read nodes file" in err


def test_json_flag_prints_raw_json(monkeypatch, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "ok", "delegations": [], "count": 0},
        )

    rc = _invoke(monkeypatch, handler, ["list", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    payload = json.loads(out)  # 严格 JSON，无人类可读前缀
    assert payload["count"] == 0


def test_base_url_from_settings(monkeypatch) -> None:
    """settings（MAOP_DASHBOARD_URL 的收敛读取点）作为 --base-url 默认值。"""
    from types import SimpleNamespace

    monkeypatch.setattr(
        cli_delegate,
        "get_settings",
        lambda: SimpleNamespace(dashboard_url="http://127.0.0.1:19999", api_key=""),
    )
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["host"] = request.url.host
        captured["port"] = request.url.port
        return httpx.Response(200, json={"status": "ok", "delegations": [], "count": 0})

    assert _invoke(monkeypatch, handler, ["list"]) == 0
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 19999
