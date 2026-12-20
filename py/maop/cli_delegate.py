"""maop delegate — 治理层委托命令（薄 HTTP 客户端）。

对接 /api/engine 的委托规格 / 审批 / 委托链 / 多步 DAG 端点（切片 1-11）。
本模块只做 HTTP 调用与输出格式化，**不改任何治理语义**：审批状态机
（只 pending 可批）、scope 准入校验、幂等键、编队健康校验全部由服务端裁决。

为什么需要它：十一个切片交付的治理能力此前只有 HTTP API + dashboard 可达，
终端里想提交一笔委托必须手写 curl；本地 agent（kilo/codebuddy 等 delegator）
也无法直接调用。本命令组把控制平面变成可被 agent/人类直接使用的形态。

连接配置（每个子命令都接受）：
  --base-url  MAOP dashboard 地址（默认 env MAOP_DASHBOARD_URL 或
              http://127.0.0.1:9079）
  --api-key   X-API-Key 凭据（默认 env MAOP_API_KEY；个人版 owner 模式可免）
  --json      输出原始 JSON（脚本消费用）

示例：
  maop delegate submit --app kilo --task "fix the bug" --scopes read,write
  maop delegate submit --app codebuddy --task "review PR" --approval
  maop delegate list --limit 20
  maop delegate show <delegation_id>
  maop delegate approve <delegation_id>
  maop delegate reject <delegation_id>
  maop delegate cancel <delegation_id>    # 取消执行中的委托（孤儿 dispatched 兜底）
  maop delegate dag submit --nodes-file dag.json
  maop delegate dag show <dag_id>
  maop delegate dag approve <dag_id>

dag.json 形态（直接对应服务端 DelegationDAGNode）：
  {"nodes": [
    {"node_id": "plan",  "delegatee_app": "kilo", "task": "decompose: {task}"},
    {"node_id": "exec",  "delegatee_app": "codebuddy", "task": "do: {{plan}}",
     "depends_on": ["plan"], "scopes": ["read", "write"]}
  ], "workdir": "", "trace_id": ""}
也接受裸数组 [{...}, {...}]。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

from maop.config.settings import get_settings

DEFAULT_BASE_URL = "http://127.0.0.1:9079"

logger = logging.getLogger(__name__)


def _die(msg: str, code: int = 1) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)
    raise SystemExit(code)


def _client(args: argparse.Namespace, timeout: float) -> Any:
    """构造 httpx.Client（测试可替换本函数注入 MockTransport）。"""
    import httpx

    headers: dict[str, str] = {}
    if getattr(args, "api_key", ""):
        headers["X-API-Key"] = args.api_key
    return httpx.Client(
        base_url=args.base_url.rstrip("/"), headers=headers, timeout=timeout
    )


def _request(
    args: argparse.Namespace,
    method: str,
    path: str,
    *,
    timeout: float,
    **kwargs: Any,
) -> Any:
    """发一次请求并解码 JSON；网络/HTTP 错误统一转 stderr + exit 1。

    执行类请求（submit 直接执行 / approve / dag approve）在服务端是**同步**
    等 agent 跑完才返回——HTTP timeout 必须覆盖委托执行窗口（否则客户端先
    断开而服务端仍在执行）。查询类请求用短 timeout。
    """
    import httpx

    effective = getattr(args, "http_timeout", 0) or timeout
    try:
        with _client(args, effective) as client:
            resp = client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        _die(
            f"cannot reach MAOP dashboard at {args.base_url}: {exc}"
            + (
                "（执行类请求若被客户端超时断开，服务端可能仍在执行；"
                "可用 --http-timeout 加大等待或改用 --approval 两段式）"
                if method != "GET"
                else ""
            )
        )
    if resp.status_code >= 400:
        detail = resp.text[:300]
        try:
            payload = resp.json()
            # 两种错误形态：FastAPI 原生 {detail} 与 handle_api_errors 的
            # ErrorSchema {status,error,code,detail}（HTTPException.detail 落在
            # error 字段，detail 常为空串）。
            detail = (
                payload.get("detail")
                or payload.get("error")
                or payload.get("message")
                or detail
            )
        except (ValueError, AttributeError) as exc:
            logger.debug("[delegate] error response body is not JSON: %s", exc)
        _die(f"HTTP {resp.status_code}: {detail}")
    try:
        return resp.json()
    except ValueError:
        _die(f"invalid JSON response from {path}: {resp.text[:200]}")


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _render_exec_result(data: dict[str, Any]) -> bool:
    """打印执行产物摘要；返回执行是否成功（非执行类响应视为成功）。"""
    status = data.get("status", "")
    if status not in ("ok", "error"):
        return True
    result = data.get("result") or {}
    steps = result.get("steps") or []
    produced = ""
    if steps:
        produced = str(steps[0].get("output") or steps[0].get("error") or "")
    if produced.strip():
        print(f"     output: {produced.strip()[:300]}")
    return str(status) == "ok"


def _split_csv(raw: str) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


# ── 单笔委托 ─────────────────────────────────────────────────────


def _cmd_submit(args: argparse.Namespace) -> None:
    body = {
        "delegator": args.delegator,
        "delegatee_app": args.app,
        "delegatee_subagent": args.subagent,
        "task": args.task,
        "scopes": _split_csv(args.scopes),
        "approval_required": args.approval,
        "timeout": args.timeout,
        "depends_on": _split_csv(args.depends_on),
        "parent_delegation_id": args.parent,
        "workdir": args.workdir,
        "trace_id": args.trace_id,
        "idempotency_key": args.idempotency_key,
    }
    data = _request(
        args,
        "POST",
        "/api/engine/delegate",
        json=body,
        timeout=max(args.timeout + 60, 60),
    )
    if args.json:
        _print_json(data)
        return
    delegation_id = data.get("delegation_id", "?")
    status = data.get("status", "?")
    approval = data.get("approval_state") or data.get("approval")
    line = f"[OK] 委托已创建: {delegation_id}  status={status}"
    if approval:
        line += f"  approval={approval}"
    print(line)
    if status == "pending_approval":
        print(
            f"     待审批 — 批准: maop delegate approve {delegation_id}"
            f" / 拒绝: maop delegate reject {delegation_id}"
        )
    elif not _render_exec_result(data):
        _die(f"delegation {delegation_id} execution failed (see output above)")


def _cmd_list(args: argparse.Namespace) -> None:
    data = _request(
        args, "GET", "/api/engine/delegations", params={"limit": args.limit}, timeout=30
    )
    if args.json:
        _print_json(data)
        return
    rows = data.get("delegations") or []
    if not rows:
        print("(no delegations)")
        return
    print(f"{'delegation_id':<14} {'app':<11} {'status':<13} {'approval':<11} task")
    for row in rows:
        task = (row.get("task") or "").replace("\n", " ")[:48]
        print(
            f"{row.get('delegation_id', '?'):<14} "
            f"{row.get('delegatee_app', ''):<11} "
            f"{row.get('status', ''):<13} "
            f"{row.get('approval_state', ''):<11} {task}"
        )


def _cmd_show(args: argparse.Namespace) -> None:
    data = _request(
        args, "GET", f"/api/engine/delegations/{args.delegation_id}", timeout=30
    )
    if args.json:
        _print_json(data)
        return
    row = data.get("delegation") or {}
    print(f"delegation: {row.get('delegation_id', args.delegation_id)}")
    fields = (
        "delegator",
        "delegatee_app",
        "delegatee_subagent",
        "status",
        "approval_state",
        "tenant_id",
        "artifact_id",
        "artifact_owner",
        "trace_id",
        "dag_id",
        "node_id",
        "created",
        "updated",
    )
    for key in fields:
        value = row.get(key)
        if value:
            print(f"  {key}: {value}")
    task = row.get("task") or ""
    if task:
        print(f"  task: {task[:200]}")
    usage_raw = row.get("usage_json") or ""
    if usage_raw:
        try:
            usage = json.loads(usage_raw)
        except ValueError as exc:
            logger.debug("[delegate] invalid usage_json for %s: %s", args.delegation_id, exc)
            usage = {}
        parts: list[str] = []
        # usage_protocol 的真实键是 prompt/completion；兼容早期展示键 input/output。
        for label, keys in (
            ("input", ("prompt_tokens", "input_tokens")),
            ("output", ("completion_tokens", "output_tokens")),
        ):
            value = next((usage[k] for k in keys if usage.get(k) is not None), None)
            if value is not None:
                parts.append(f"{label}={value}")
        if usage.get("total_tokens") is not None:
            parts.append(f"total={usage['total_tokens']}")
        if usage.get("model"):
            parts.append(f"model={usage['model']}")
        if parts:
            print(f"  usage: {' '.join(parts)}")
    cost_usd = data.get("cost_usd")
    if cost_usd is not None:
        print(f"  cost: ${cost_usd:.6f}")
    elif usage_raw:
        print("  cost: 未计价（模型未登记定价）")
    chain = data.get("chain") or []
    if chain:
        print("authorization chain (root → leaf):")
        for node in chain:
            print(
                f"  {node.get('delegation_id', '?')}  "
                f"parent={node.get('parent_delegation_id') or '-'}  "
                f"app={node.get('delegatee_app', '')}  "
                f"status={node.get('status', '')}"
            )


def _cmd_action(args: argparse.Namespace, action: str) -> None:
    data = _request(
        args,
        "POST",
        f"/api/engine/delegate/{args.delegation_id}/{action}",
        timeout=900,  # approve 会同步执行到底；reject 立即返回，共用无害
    )
    if args.json:
        _print_json(data)
        return
    print(
        f"[OK] {action} {data.get('delegation_id', args.delegation_id)}: "
        f"status={data.get('status', '?')}"
    )
    if not _render_exec_result(data):
        _die(f"{action} {args.delegation_id} execution failed (see output above)")


# ── 多步委托 DAG ─────────────────────────────────────────────────


def _load_nodes_file(path: str) -> tuple[list[dict[str, Any]], str, str]:
    """读 dag.json → (nodes, workdir, trace_id)。两种形态：裸数组或 {nodes:...}。"""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as exc:
        _die(f"cannot read nodes file {path}: {exc}")
    except ValueError as exc:
        _die(f"nodes file {path} is not valid JSON: {exc}")
    workdir = ""
    trace_id = ""
    nodes = raw
    if isinstance(raw, dict):
        nodes = raw.get("nodes")
        workdir = str(raw.get("workdir", "") or "")
        trace_id = str(raw.get("trace_id", "") or "")
    if not isinstance(nodes, list) or not nodes:
        _die(f"nodes file {path} must contain a non-empty array (or {{'nodes': [...]}})")
    return nodes, workdir, trace_id  # type: ignore[return-value]


def _cmd_dag_submit(args: argparse.Namespace) -> None:
    nodes, workdir, trace_id = _load_nodes_file(args.nodes_file)
    body = {
        "delegator": args.delegator,
        "nodes": nodes,
        "workdir": args.workdir or workdir,
        "trace_id": args.trace_id or trace_id,
        "idempotency_key": args.idempotency_key,
    }
    data = _request(
        args,
        "POST",
        "/api/engine/delegate-dag",
        json=body,
        timeout=900,  # 全节点已声明 scopes 时服务端会立即拓扑执行
    )
    if args.json:
        _print_json(data)
        return
    dag_id = data.get("dag_id", "?")
    node_ids = data.get("node_ids") or [
        node.get("node_id", "?") for node in (data.get("nodes") or [])
    ]
    print(
        f"[OK] 委托 DAG 已创建: {dag_id}  "
        f"status={data.get('status', '?')}  nodes={', '.join(node_ids)}"
    )
    if data.get("status") == "pending_approval":
        print(f"     待审批 — 批准: maop delegate dag approve {dag_id}")


def _cmd_dag_show(args: argparse.Namespace) -> None:
    data = _request(
        args, "GET", f"/api/engine/delegate-dags/{args.dag_id}", timeout=30
    )
    if args.json:
        _print_json(data)
        return
    print(f"dag: {args.dag_id}")
    for node in data.get("nodes") or []:
        print(
            f"  {node.get('node_id', '?'):<12} {node.get('delegatee_app', ''):<11} "
            f"status={node.get('status', ''):<13} "
            f"approval={node.get('approval_state', ''):<10} "
            f"depends_on={node.get('depends_on') or '-'}"
        )


def _cmd_dag_approve(args: argparse.Namespace) -> None:
    data = _request(
        args,
        "POST",
        f"/api/engine/delegate-dag/{args.dag_id}/approve",
        timeout=3600,  # 整链审批后拓扑执行全部节点（每节点 timeout 默认 300s）
    )
    if args.json:
        _print_json(data)
        return
    print(f"[OK] dag approve {args.dag_id}: status={data.get('status', '?')}")


# ── 入口 ─────────────────────────────────────────────────────────


def cmd_delegate(argv: list[str]) -> None:
    """`maop delegate` 命令组入口（由 cli.main 分发的嵌套命令）。"""
    # env 直读收敛在 maop.config.settings（MAOP_DASHBOARD_URL / MAOP_API_KEY）；
    # config-drift 棘轮对直读逐行计数（不剥注释），新增直读会被判红。
    settings = get_settings()

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--base-url",
        default=settings.dashboard_url or DEFAULT_BASE_URL,
        help=f"MAOP dashboard base URL (default: env MAOP_DASHBOARD_URL or {DEFAULT_BASE_URL})",
    )
    common.add_argument(
        "--api-key",
        default=settings.api_key,
        help="X-API-Key credential (default: env MAOP_API_KEY; omit in personal owner mode)",
    )
    common.add_argument(
        "--json", action="store_true", help="Print raw JSON instead of human output"
    )
    common.add_argument(
        "--http-timeout",
        type=float,
        default=0,
        dest="http_timeout",
        help=(
            "HTTP client timeout in seconds (0 = auto: queries 30s; execute-path "
            "requests size to delegate timeout / 900s / 3600s)"
        ),
    )

    parser = argparse.ArgumentParser(
        prog="maop delegate",
        description="治理层委托命令：委托规格 / 审批 / 委托链 / 多步 DAG（HTTP 客户端）",
    )
    sub = parser.add_subparsers(dest="op", required=True)

    p_submit = sub.add_parser(
        "submit", parents=[common], help="提交一笔委托（scopes 为空则进入待审批）"
    )
    p_submit.add_argument("--app", required=True, help="目标应用（kilo/codebuddy/cline/...）")
    p_submit.add_argument("--subagent", default="", help="目标 subagent（空 = 应用默认执行面）")
    p_submit.add_argument("--task", default="", help="任务文本（可含模板变量）")
    p_submit.add_argument(
        "--scopes", default="", help="请求权限声明，逗号分隔；仅 read 且显式 workdir 时用只读副本，其余仅准入；空 = 待审批"
    )
    p_submit.add_argument("--approval", action="store_true", help="即使声明了 scopes 也强制人工审批")
    p_submit.add_argument("--timeout", type=int, default=300, help="执行超时秒数（默认 300）")
    p_submit.add_argument("--depends-on", default="", help="依赖的委托 id，逗号分隔")
    p_submit.add_argument("--parent", default="", help="父委托 id（委托链）")
    p_submit.add_argument("--workdir", default="", help="执行工作目录")
    p_submit.add_argument("--trace-id", default="", help="追踪 id（生命周期事件关联）")
    p_submit.add_argument("--idempotency-key", default="", help="幂等键（重复提交不重复执行）")
    p_submit.add_argument("--delegator", default="cli", help="委托方标识（默认 cli）")
    p_submit.set_defaults(func=_cmd_submit)

    p_list = sub.add_parser("list", parents=[common], help="最近的委托列表")
    p_list.add_argument("--limit", type=int, default=50, help="条数上限 1-200（默认 50）")
    p_list.set_defaults(func=_cmd_list)

    p_show = sub.add_parser("show", parents=[common], help="委托详情 + 授权链")
    p_show.add_argument("delegation_id")
    p_show.set_defaults(func=_cmd_show)

    p_approve = sub.add_parser("approve", parents=[common], help="批准待审批委托并执行")
    p_approve.add_argument("delegation_id")
    p_approve.set_defaults(func=lambda a: _cmd_action(a, "approve"))

    p_reject = sub.add_parser("reject", parents=[common], help="拒绝待审批委托（终态，不执行）")
    p_reject.add_argument("delegation_id")
    p_reject.set_defaults(func=lambda a: _cmd_action(a, "reject"))

    p_cancel = sub.add_parser(
        "cancel", parents=[common],
        help="取消执行中的委托（dispatched → canceled；孤儿兜底）",
    )
    p_cancel.add_argument("delegation_id")
    p_cancel.set_defaults(func=lambda a: _cmd_action(a, "cancel"))

    p_dag = sub.add_parser("dag", help="多步委托 DAG（节点/依赖/整链审批）")
    dag_sub = p_dag.add_subparsers(dest="dag_op", required=True)

    p_dag_submit = dag_sub.add_parser(
        "submit", parents=[common], help="从 JSON 文件提交一个委托 DAG"
    )
    p_dag_submit.add_argument(
        "--nodes-file", required=True, help="DAG 定义 JSON（裸数组或 {nodes:[...]}）"
    )
    p_dag_submit.add_argument("--delegator", default="cli", help="委托方标识（默认 cli）")
    p_dag_submit.add_argument(
        "--idempotency-key",
        default="",
        help="DAG 级幂等键（重复提交返回同一 dag_id，不重复执行）",
    )
    p_dag_submit.add_argument("--workdir", default="", help="覆盖文件里的 workdir")
    p_dag_submit.add_argument("--trace-id", default="", help="覆盖文件里的 trace_id")
    p_dag_submit.set_defaults(func=_cmd_dag_submit)

    p_dag_show = dag_sub.add_parser("show", parents=[common], help="DAG 全部节点状态")
    p_dag_show.add_argument("dag_id")
    p_dag_show.set_defaults(func=_cmd_dag_show)

    p_dag_approve = dag_sub.add_parser(
        "approve", parents=[common], help="批准整个 DAG（全部节点待审批）并拓扑执行"
    )
    p_dag_approve.add_argument("dag_id")
    p_dag_approve.set_defaults(func=_cmd_dag_approve)

    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:  # pragma: no cover - argparse `required=True` 已挡住
        parser.print_help()
        raise SystemExit(2)
    func(args)
