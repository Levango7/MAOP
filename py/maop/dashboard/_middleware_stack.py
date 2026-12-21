"""Middleware stack configuration for the MAOP dashboard server.

Extracted from ``server.py``.  Each ``setup_*`` / ``register_*`` function
configures one layer of the FastAPI middleware stack or an exception
handler.  ``_normalize_api_path`` and ``_global_exception_handler`` are
kept module-level so tests can import them directly.

Re-exported by ``server.py`` for backward compatibility.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

from fastapi import FastAPI
from fastapi import Request as _Req
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse as _JResp

from maop.config.edition import FeatureFlag, has_feature
from maop.config.settings import get_settings as _get_settings

logger = logging.getLogger(__name__)

# ── Enterprise API 404 Guard helpers ────────────────────────────────
# OPS-7 fix: a version-prefixed path such as /api/v1/tenant/... previously
# bypassed the guard because it does not start with "/api/tenant". Normalize
# away an optional /vN segment so both forms are treated identically.
_API_VERSION_RE = re.compile(r"^/api/v\d+/")

# In personal edition, enterprise-only API paths return 404 instead of
# leaking route existence or causing confusing 500 errors.
_ENTERPRISE_API_PREFIXES = (
    "/api/tenant",
    "/api/sso",
    "/api/rbac",
    "/api/n8n",
    "/api/licenses",
    "/api/quotas",
)


def _normalize_api_path(path: str) -> str:
    return _API_VERSION_RE.sub("/api/", path, count=1)


# ── Global Exception Handler ──────────────────────────────────────
# Catches unhandled exceptions: logs full details server-side,
# returns generic message to client (no internal info leakage).
async def _global_exception_handler(request: _Req, exc: Exception) -> Any:
    logger.error("Unhandled exception on %s %s: %s", request.method, request.url.path, exc)
    return _JResp(status_code=500, content={"status": "error", "error": "Internal server error"})


def register_exception_handler(app: FastAPI) -> None:
    """Register the global exception handler on ``app``."""
    app.exception_handler(Exception)(_global_exception_handler)


# ── CORS ───────────────────────────────────────────────────────────
def setup_cors(app: FastAPI, is_prod_env: bool) -> list[str]:
    """Configure CORS middleware.  Returns the resolved origin list (used
    by ``server.py`` ``__main__`` for startup logging)."""
    from maop.config.settings import CORS_DEV_EXTRA_ORIGINS

    _cors_origins = os.environ.get("MAOP_CORS_ORIGINS", "").split(",")
    _cors_origins = [o.strip() for o in _cors_origins if o.strip()]
    if not _cors_origins:
        # Fallback (env unset or empty): use the settings default origins
        # plus the dashboard local dev fallback origins.  All default
        # strings live in config/settings.py — no hard-coded URLs here.
        _cors_origins = _get_settings().cors_origin_list() + list(CORS_DEV_EXTRA_ORIGINS)
    # Fail-closed: reject wildcard origins. With allow_credentials=True a "*"
    # origin lets any site make authenticated cross-origin requests, so in production
    # we refuse and fall back to an empty allow-list.
    if "*" in _cors_origins:
        if is_prod_env:
            logger.warning("CORS allow_origins is wildcard '*' in production — rejecting; falling back to empty allow-list")
            _cors_origins = []
        else:
            logger.warning("CORS allow_origins contains '*' — any origin will be allowed (non-production only)")
    # #9 fix: CORS narrowed — explicit methods/headers instead of wildcard
    app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"], allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Trace-Id", "X-Request-Id"])
    return _cors_origins


def _quota_path_patterns() -> list[tuple[str, str]]:
    """Enterprise quota rules plus the governance engine write endpoints."""
    from maop.enterprise.quota_middleware import _DEFAULT_PATH_PATTERNS

    return [
        *_DEFAULT_PATH_PATTERNS,
        (r"^/api/engine/", "api_calls"),
        (r"^/api/dag/(execute|auto-split)$", "api_calls"),
        (r"^/api/bridge/call$", "api_calls"),
    ]


# ── Rate Limit + Auth + CSP Middleware ─────────────────────────────
def setup_security_middleware(app: FastAPI) -> dict[str, Any]:
    """Register RateLimit / Quota / Auth / CSP middleware.

    Returns a dict with the resolved config flags (used by ``server.py``
    ``__main__`` for startup logging and re-exported as module-level
    names for e2e tests that read ``server._auth_enabled``).
    """
    from maop.core.security.middleware import (
        AuditMiddleware,
        AuthMiddleware,
        CSPMiddleware,
        RateLimitMiddleware,
    )

    _rl_enabled = os.environ.get("MAOP_RATE_LIMIT", os.environ.get("MAOP_RATE_LIMIT_ENABLED", "1")) == "1"
    _rl_rate = float(os.environ.get("MAOP_RATE_LIMIT_RPS", "30"))
    _rl_burst = int(os.environ.get("MAOP_RATE_LIMIT_BURST", "60"))
    app.add_middleware(RateLimitMiddleware, rate=_rl_rate, burst=_rl_burst, enabled=_rl_enabled)
    # ── Quota Middleware (Enterprise only, lazy-loaded) ───────────────
    # 注册顺序: 在 Auth 之前注册,使执行顺序为 CSP → Auth → Quota → RateLimit → CORS.
    # 这样 Auth 先注入 request.state.tenant_id,Quota 才能拿到租户上下文.
    # 中间件内部通过 has_feature(FeatureFlag.TENANT_ISOLATION) 守卫,Personal 版 no-op.
    # quota_manager=None 触发惰性加载(首次请求时从 routers.quotas 获取单例).
    try:
        from maop.enterprise.quota_middleware import QuotaMiddleware
        _quota_mw_enabled = os.environ.get("MAOP_QUOTA_MIDDLEWARE", "1") == "1"
        _quota_patterns = _quota_path_patterns()
        app.add_middleware(
            QuotaMiddleware, quota_manager=None, enabled=_quota_mw_enabled,
            path_patterns=_quota_patterns,
        )
        logger.info("[server] QuotaMiddleware registered (enabled=%s)", _quota_mw_enabled)
    except ImportError as _e:
        logger.warning("[server] QuotaMiddleware not registered (import error: %s)", _e)
    # C-P0-1 fix: production defaults to auth enabled for safety
    # 配置统一由 settings.py 的 MAOPSettings.auth_enabled 提供（支持 MAOP_AUTH_ENABLED
    # 和 MAOP_AUTH 两个 env alias），消除 server.py 直接读 os.getenv 的双真相源问题。
    _env_is_prod = os.environ.get("MAOP_ENV", "").strip().lower() == "production"
    _auth_enabled = _get_settings().auth_enabled
    if _env_is_prod and not _auth_enabled:
        logger.warning("[security] MAOP_AUTH=0 in production — all write endpoints exposed!")
    app.add_middleware(
        AuthMiddleware,
        enabled=_auth_enabled,
        public_paths=[
            "/", "/api/health", "/api/prometheus",
            "/style.css", "/favicon.svg",
            "/api/docs", "/openapi.json",
            "/api/auth/status", "/api/auth/login",
            "/api/csp-report",
            "/api/alerts/webhook",  # Alertmanager webhook receiver (server-to-server, no auth)
            "/api/stream",  # P0 fix: SSE token validated via _check_sse_token in handler
            # SSO 公开端点（PRD 4.1）：单一路径精确匹配。
            "/api/sso/enabled",
            "/api/sso/authorize",  # 单 IdP 登录跳转（向后兼容）
            "/api/sso/callback",  # 单 IdP OAuth 回调（向后兼容）
            "/api/sso/config",  # 登录页非敏感配置（与 /enabled 同口径）
            "/api/v1/sso/enabled",
            "/api/v1/sso/authorize",
            "/api/v1/sso/callback",
            "/api/v1/sso/config",
        ],
        # SSO 动态子路径（/oidc/{id}/login|callsback、/saml/{id}/login|acs）
        # 需前缀匹配。P0-3 后精确匹配默认，这些子树必须显式 opt-in
        # 前缀豁免，否则 /api/sso/oidc/1/login 被 401，SSO 登录入口失效。
        public_prefix_paths=[
            "/api/stream",
            "/api/sso/oidc",  # /oidc/{id}/login + /callback
            "/api/sso/saml",  # /saml/{id}/login + /acs
            "/api/v1/sso/oidc",
            "/api/v1/sso/saml",
        ],
        # SAML SP Metadata：IdP 端拉取，须未认证可访问。用正则全匹配
        # 只豁免 /providers/{id}/metadata，不波及同前缀下的 providers
        # CRUD（create/list/get/update/delete/test 由 require_admin 守卫，
        # 且中间件层仍要求认证）。
        public_path_patterns=[
            r"^/api/sso/providers/\d+/metadata$",
            r"^/api/v1/sso/providers/\d+/metadata$",
        ],
    )
    # 生产栈此前只定义了 AuditMiddleware 却没有 add_middleware，导致
    # “所有写操作有审计”的口头声明没有 HTTP 访问记录。它排在 Auth 之后
    # 添加（外层），响应返回后再读 request.state，因此能带上认证身份/角色/租户。
    app.add_middleware(AuditMiddleware, enabled=True)
    # CSP & security headers (Content-Security-Policy, X-Frame-Options, etc.)
    _csp_enabled = os.environ.get("MAOP_CSP", "1") == "1"
    _csp_report_only = os.environ.get("MAOP_CSP_REPORT_ONLY", "0") == "1"
    _csp_report_uri = os.environ.get("MAOP_CSP_REPORT_URI", "") or None
    _csp_connect_src = os.environ.get("MAOP_CSP_CONNECT_SRC", "") or "'self'"
    app.add_middleware(
        CSPMiddleware,
        enabled=_csp_enabled,
        report_only=_csp_report_only,
        report_uri=_csp_report_uri,
        connect_src=_csp_connect_src,
    )

    # ── 可观测性中间件（2026-11-10 补装）──────────────────────────────
    # MetricsMiddleware / TraceContextMiddleware 此前**从未被安装**：全仓只有
    # 它们的定义、observability/__init__ 的导出、以及测试——没有任何
    # app.add_middleware。而两者 docstring 都写着 "Installed via
    # app.add_middleware(...)"，属**文档声明了、代码没做**。后果：真实流量的
    # HTTP 请求数/延迟不进 /api/prometheus；请求头里的 traceparent/W3C trace
    # context 永不被提取（分布式追踪在 HTTP 边界断链）。
    #
    # 装在这个位置是有意的：Starlette 的 add_middleware 是**前置插入**，最后
    # 添加的最外层、最先执行。安全栈现有注册顺序使执行顺序为
    # CSP → Auth → Quota → RateLimit → CORS；可观测性在其后再添加 ⇒ 执行顺序
    # 变为 TraceContext → Metrics → CSP → Auth → …。这样指标能覆盖被鉴权拒绝的
    # 请求（401 恰恰是最该被看到的），trace 上下文也包住整条链路。
    #
    # 两者都按"绝不成为新故障点"实现：Metrics 用 try/finally 且记录本身有兜底；
    # TraceContext 在 tracing 关闭时短路、opentelemetry 缺失时静默降级。
    try:
        from maop.core.observability.metrics import MetricsMiddleware
        from maop.core.observability.tracing import TraceContextMiddleware

        # 开关走 settings（与同函数的 auth_enabled 同口径）：本仓 config-drift
        # 棘轮要求环境变量读取收敛到 maop/config/settings.py，不在此处直读。
        _http_metrics_enabled = _get_settings().http_metrics
        app.add_middleware(MetricsMiddleware, enabled=_http_metrics_enabled)
        # 不传 enabled ⇒ 跟随 tracing_enabled()（该类 docstring 的既定语义）
        app.add_middleware(TraceContextMiddleware)
        logger.info(
            "[server] 可观测性中间件已注册 (http_metrics=%s, trace_context=auto)",
            _http_metrics_enabled,
        )
    except ImportError as _e:
        # 可观测性装不上不该挡住服务启动
        logger.warning("[server] 可观测性中间件未注册 (import error: %s)", _e)

    return {
        "auth_enabled": _auth_enabled,
        "rl_enabled": _rl_enabled,
        "rl_rate": _rl_rate,
        "rl_burst": _rl_burst,
        "csp_enabled": _csp_enabled,
        "csp_report_only": _csp_report_only,
        "csp_connect_src": _csp_connect_src,
    }


# ── Enterprise API 404 Guard ────────────────────────────────────────
def setup_enterprise_guard(app: FastAPI) -> None:
    """In personal edition, register a middleware that returns 404 (or a
    soft 200 hint for grants/tenant-list) for enterprise-only API paths."""
    if not has_feature(FeatureFlag.MULTI_USER):
        @app.middleware("http")
        async def enterprise_api_guard(request: _Req, call_next: Any) -> Any:
            path = _normalize_api_path(request.url.path)
            # 判定是否为 enterprise-only API 路径（含 version-prefixed 变体）。
            is_grants = path.startswith("/api/rbac/grants")
            is_tenant_list = path.startswith("/api/tenant/list")
            is_enterprise_api = (
                is_grants
                or is_tenant_list
                or any(path.startswith(p) for p in _ENTERPRISE_API_PREFIXES)
            )
            # Blackboard tenant management API is available in all editions
            if path.startswith("/api/tenant-blackboard"):
                return await call_next(request)
            if not is_enterprise_api:
                return await call_next(request)
            # 先放行让 AuthMiddleware 处理认证；未认证请求由 AuthMiddleware
            # 返回 401（而非此处 404），避免泄露端点存在性并符合 RBAC 语义。
            response = await call_next(request)
            if response.status_code == 401:
                return response
            # 认证通过后，personal edition 对 enterprise API 返回软降级响应。
            if is_grants:
                return _JResp(content={"grants": [], "hint": "Enterprise only"})
            if is_tenant_list:
                return _JResp(content={"tenants": [], "hint": "Enterprise only"})
            return _JResp(status_code=404, content={"status": "error", "error": "Not found", "hint": "This endpoint requires MAOP Enterprise edition"})
