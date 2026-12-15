"""前后端 API 契约检查 —— 前端调用的 /api/* 是否在后端存在。

Runs in CI to catch path mismatches between the Vue frontend and the
FastAPI backend. A mismatch is invisible to unit tests: the frontend tests
mock whatever path the frontend itself writes, so a wrong path is validated
against itself. Only comparing the two real route sets catches it.

## 为什么需要这个检查（2026-09-23）

真实渲染验证时发现 `/operate/alerts` 页面报
``Unexpected token '<', "<!DOCTYPE "... is not valid JSON``。
排查结果：**后端有实现，前端调错了路径** ——
前端 `/api/alerts/rules`，后端 `/api/audit/alert/rules`。

同类错配共 19 处（告警规则 / 审计规则 / SSO 提供商），
其中 SSO 是多了 ``/v1/`` 前缀。

更麻烦的是：未注册的 API 路径会被 SPA 兜底路由接住返回
``200 + index.html``（见 ``_register_routes.register_static_routes``），
**所以只检查 HTTP 状态码完全发现不了**，必须看 content-type。

## 检查内容

1. 解析后端：``APIRouter(prefix=...)`` + 各 ``@router.<method>`` 装饰器
   （含别名导入 ``from ... import audit as audit_router``）
2. 解析前端：``api.get/post/put/delete`` 的字面量与模板字符串调用
   （``${expr}`` 归一为路径参数占位）
3. 比对方法 + 路径模板，报告前端调用但后端不存在者
4. 解析 README.md 中的 ``/api/*`` 引用（完整 URL、内联代码、散文裸路径
   三式），用同一后端路由集验证存在性；README 描述端点时不写方法，
   故方法无关（任一同路径路由即算命中，也接受前缀族引用）

## 与根 scripts/doc_reconcile.py 的关系（2026-09-29）

根 ``scripts/doc_reconcile.py`` 只做 README 的 ``/api/*`` 示例校验，且用
**朴素子串匹配**——看不见 FastAPI ``prefix`` 组合（``/api/cost/summary``
被误报不存在），且 CI lint job 的 ``working-directory: py`` 使该文件
从未被执行过。其能力已并入本脚本（第 4 项），原文件已删除。

## 已知盲区（脚本会显式打印，不静默）

- 纯变量调用（如 ``api.get(url)``）无法静态解析。当前 5 处 / 272 处，
  解析覆盖率 98%。若该数字上升，说明前端新增了动态拼接调用，
  需要人工确认那些路径。

Usage: python scripts/check_api_contract.py
Exit: 0 = 通过（无新增错配）；1 = 发现未登记的前端→后端错配或 README 死引用
"""

from __future__ import annotations

import pathlib
import re
import sys

# 仓库根：py/scripts/check_api_contract.py → py/ → <repo>
REPO = pathlib.Path(__file__).resolve().parent.parent.parent
BACKEND = REPO / "py" / "maop"
FRONTEND = REPO / "dashboard-enterprise" / "src"
README = REPO / "README.md"

# ── 已知「前端调用但后端无实现」的端点 ────────────────────────────────
# 这些是**功能未实现**（非路径错配），需要产品决策，故登记豁免。
# 语义：新增错配会让 CI 失败；修好一项后请从本表删除（脚本会提示）。
# key = (METHOD, 路径)，路径中路径参数写作 {}
KNOWN_MISSING: dict[tuple[str, str], str] = {
    # ── 真实功能缺口 ───────────────────────────────────────────────
    # 2026-09-23 已实现的 7 项已全部从本表移除：
    #   DELETE /api/model-gateway/usage        （clear_daily_usage，清内存+SQLite）
    #   PUT    /api/mcp/servers/{}             （hub.update_server，保留 id）
    #   PUT    /api/model-gateway/permissions/{}（复用 add_permission 的 upsert）
    #   GET    /api/mcp/topology               （servers/tools/agents/edges 聚合）
    #   GET    /api/mcp/stats                  （MCPCallStats 按小时分桶，call_tool 采集）
    #   PUT    /api/mcp/tools/{}               （mcp_tool_limits 表 + call_tool 真实限流）
    #   GET    /api/hooks/{}/history           （hook_logs 表 + response_code 结构化字段）
    #
    # ── 假阳性（动态拼接，非真实错配）──────────────────────────────
    ("POST", "/api/control/{}"):
        "假阳性：ControlPanel.vue 用 `/api/control/${action}` 动态派发，"
        "action 取值来自 control.py 已注册的 run/pause/resume/stop 等。"
        "静态解析无法得知运行时取值。",
}

# 解析前端调用：模板字符串 / 单引号 / 双引号
_CALL = re.compile(
    r"api\.(get|post|put|delete)\(\s*(?:`([^`]*)`|'([^']*)'|\"([^\"]*)\")",
    re.IGNORECASE | re.DOTALL,
)
# 任意 api.xxx( 调用（用于统计盲区）
_ANY_CALL = re.compile(r"api\.(get|post|put|delete)\(", re.IGNORECASE)
# 后端：APIRouter(prefix="...")；或拆分模块声明的 ROUTER_PREFIX 常量
# （register(router) 形态：模块本身不建 APIRouter，前缀由调用方提供）
_PREFIX = re.compile(r"APIRouter\([^)]*?prefix\s*=\s*[\"']([^\"']*)[\"']", re.DOTALL)
_ROUTER_PREFIX_CONST = re.compile(r"ROUTER_PREFIX\s*=\s*[\"']([^\"']*)[\"']")
# 后端：@router.<method>("...")
_DECORATOR = re.compile(
    r"@\w+\.(get|post|put|delete|patch)\(\s*[\"']([^\"']*)[\"']"
)
# 后端：router.add_api_route("/sub", handler, methods=["GET"])
# （2026-12-16：动态注册形态，纯装饰器扫描覆盖不到——delegation_stats 用
#  add_api_route 保证注册顺序先于 /delegations/{id}）
_ADD_ROUTE = re.compile(
    r"\.add_api_route\(\s*[\"']([^\"']*)[\"'][^)]*?methods\s*=\s*\[([^\]]*)\]",
    re.DOTALL,
)
# README 中的 /api/* 引用：完整 URL 式、内联代码式、散文裸路径式
# （裸路径排除前导 \w 以免命中 URL 尾部，URL 由第一条正则负责）
_README_URL_RE = re.compile(r"https?://\S+?(/api/[^\s`\"')\]]+)")
_README_CODE_RE = re.compile(r"`(/api/[A-Za-z0-9_/{}.$\-]+)`")
_README_BARE_RE = re.compile(r"(?<![\w`])/api/[A-Za-z0-9_/{}.$\-]+")


def _normalize(path: str) -> str:
    """去查询串，把路径参数与模板插值统一成 {}。"""
    path = path.split("?")[0]
    path = re.sub(r"\$\{[^}]*\}", "{}", path)
    path = re.sub(r"\{[^}]+\}", "{}", path)
    return path.rstrip("/") or "/"


def parse_backend() -> set[tuple[str, str]]:
    """解析后端全部路由为 (METHOD, 路径模板) 集合。"""
    routes: set[tuple[str, str]] = set()
    for f in BACKEND.rglob("*.py"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        prefixes = (
            _PREFIX.findall(text) or _ROUTER_PREFIX_CONST.findall(text) or [""]
        )
        for method, sub in _DECORATOR.findall(text):
            for prefix in prefixes:
                full = (prefix.rstrip("/") + "/" + sub.lstrip("/")).rstrip("/") or "/"
                routes.add((method.upper(), _normalize(full)))
        for sub, methods in _ADD_ROUTE.findall(text):
            for method in re.findall(r"[\"'](\w+)[\"']", methods):
                for prefix in prefixes:
                    full = (prefix.rstrip("/") + "/" + sub.lstrip("/")).rstrip("/") or "/"
                    routes.add((method.upper(), _normalize(full)))
    return routes


def parse_frontend() -> tuple[set[tuple[str, str]], int, list[str]]:
    """解析前端调用，返回 (路由集合, 无法解析的调用数, 样例)。"""
    calls: set[tuple[str, str]] = set()
    unresolved = 0
    samples: list[str] = []
    for f in FRONTEND.rglob("*.vue"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        total = len(_ANY_CALL.findall(text))
        resolved = 0
        for m in _CALL.finditer(text):
            raw = m.group(2) or m.group(3) or m.group(4) or ""
            if raw.startswith("/api"):
                calls.add((m.group(1).upper(), _normalize(raw)))
                resolved += 1
        missing = total - resolved
        if missing > 0:
            unresolved += missing
            for mm in re.finditer(
                r"api\.(get|post|put|delete)\(\s*([^`'\"]\S*)", text, re.IGNORECASE
            ):
                if len(samples) < 8:
                    samples.append(f"{f.name}: api.{mm.group(1)}({mm.group(2)[:30]}")
    return calls, unresolved, samples


def parse_readme() -> list[str]:
    """解析 README.md 中的 /api/* 引用，返回去重排序后的路径列表。"""
    if not README.is_file():
        return []
    text = README.read_text(encoding="utf-8", errors="ignore")
    refs = {_normalize(m.group(1)) for m in _README_URL_RE.finditer(text)}
    refs |= {_normalize(m.group(1)) for m in _README_CODE_RE.finditer(text)}
    refs |= {_normalize(m.group(0)) for m in _README_BARE_RE.finditer(text)}
    return sorted(refs)


def readme_path_covered(path: str, backend: set[tuple[str, str]]) -> bool:
    """README 端点引用是否在后端存在（方法无关，接受前缀族引用）。"""
    base = _normalize(path).rstrip("/")
    for _method, bp in backend:
        b = bp.rstrip("/")
        if b == base or b.startswith(base + "/"):
            return True
    return False


def is_covered(method: str, path: str, backend: set[tuple[str, str]]) -> bool:
    """前端路径是否被后端某条路由覆盖（支持路径参数与前缀省略）。"""
    norm = _normalize(path)
    if (method, norm) in backend:
        return True
    base = norm.rstrip("/")
    for bm, bp in backend:
        if bm != method:
            continue
        b = bp.rstrip("/")
        if b == base:
            return True
        # 前端省略了路径参数（如 '/api/agents/' 对应 '/api/agents/{}'）
        if b.startswith(base + "/") and "{}" in b:
            return True
    return False


def main() -> int:
    if not BACKEND.is_dir() or not FRONTEND.is_dir():
        print(f"FAIL: 目录不存在 —— backend={BACKEND} frontend={FRONTEND}")
        return 1

    backend = parse_backend()
    frontend, unresolved, samples = parse_frontend()

    print(f"后端路由: {len(backend)}")
    print(f"前端调用: {len(frontend)}")
    total_calls = len(frontend) + unresolved
    print(f"解析覆盖率: {len(frontend)}/{total_calls} "
          f"({len(frontend) * 100 // max(total_calls, 1)}%)")
    if unresolved:
        print(f"  ⚠ 无法静态解析的调用: {unresolved} 处（纯变量形式，需人工确认）")
        for s in samples:
            print(f"      {s}")

    readme_refs = parse_readme()
    readme_missing = [
        p for p in readme_refs if not readme_path_covered(p, backend)
    ]
    if readme_refs:
        status = (
            f"，其中 {len(readme_missing)} 处后端不存在"
            if readme_missing else "，全部命中后端"
        )
        print(f"README /api/* 引用: {len(readme_refs)} 处{status}")

    missing = sorted(
        (m, p) for m, p in frontend if not is_covered(m, p, backend)
    )

    new = [x for x in missing if x not in KNOWN_MISSING]
    fixed = [x for x in KNOWN_MISSING if x not in missing]

    print()
    if new:
        print(f"FAIL: {len(new)} 处前端调用了后端不存在的端点：")
        for method, path in new:
            print(f"  {method:<7} {path}")
        print()
        print("修法二选一：")
        print("  a) 改前端路径，指向后端真实端点")
        print("  b) 若确属功能未实现，加入本脚本的 KNOWN_MISSING 并写明原因")
        print()
        print("提示：未注册的 /api/* 会被 SPA 兜底返回 200 + HTML，")
        print("      前端 res.json() 报 \"Unexpected token '<'\" —— 只查状态码发现不了。")

    if readme_missing:
        print(f"FAIL: README 引用了后端不存在的端点 {len(readme_missing)} 处：")
        for p in readme_missing:
            print(f"        {p}")
        print("  照抄 README 的 curl 示例会拿到 SPA 兜底 200 + HTML，")
        print("  请修正文档或补齐实现。")
        print()

    if fixed:
        print(f"NOTE: {len(fixed)} 处已登记的缺失端点现已可用，请从 KNOWN_MISSING 删除：")
        for method, path in sorted(fixed):
            print(f"  {method:<7} {path}")

    if new or readme_missing:
        return 1

    if missing:
        print(f"OK: 无新增错配。已知未实现端点 {len(missing)} 处（已登记豁免）。")
    else:
        print("OK: 前端调用与 README 引用的端点全部在后端存在。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
