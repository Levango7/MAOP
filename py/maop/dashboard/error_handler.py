"""MAOP Dashboard — Unified exception handling decorator for router endpoints.

Eliminates the repeated try/except pattern across 15+ router files.
Usage::

    from maop.dashboard.error_handler import handle_api_errors

    @router.get("/api/example")
    @handle_api_errors("example operation")
    async def api_example():
        ...

    @router.get("/api/example2")
    @handle_api_errors
    async def api_example2():
        ...

Unified error responses (2026-07-24): all errors flowing through
``handle_api_errors`` — including ``HTTPException`` — are now rendered
with the ``ErrorSchema`` shape via ``error_response()``. Existing
endpoints that returned ad-hoc ``{"error": "..."}`` payloads continue
to work; callers may opt into the unified schema by raising
``HTTPException`` or by returning ``error_response(...)`` directly.
"""

import functools
import logging
import re
import types
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)


# P0-9: 4xx 错误脱敏 — 防止 exc.detail 泄露内部信息（文件路径、堆栈、内部 ID 等）。
# 对 4xx detail 进行长度截断 + 敏感模式移除，保留对客户端有用的安全信息。
_SENSITIVE_PATTERN = re.compile(
    r"(?:[/\\][\w./\\-]+|0x[0-9a-fA-F]+|<object at 0x[0-9a-fA-F]+>|Traceback[\s\S]*|File \"[^\"]+\")"
)
_MAX_DETAIL_LEN = 200


def _sanitize_detail(detail: Any) -> str:
    """对 4xx 错误 detail 进行脱敏处理。

    - 截断超长消息（防止堆栈/大对象泄露）
    - 移除文件路径、内存地址、堆栈轨迹等敏感模式
    """
    text = str(detail) if detail is not None else ""
    if len(text) > _MAX_DETAIL_LEN:
        text = text[:_MAX_DETAIL_LEN] + "..."
    text = _SENSITIVE_PATTERN.sub("[redacted]", text)
    return text


class ErrorSchema(BaseModel):
    """Unified error response schema.

    Every field besides ``status`` defaults to an empty string so the
    payload is always JSON-serializable and backward compatible with
    callers that only read ``error``.
    """
    status: str = "error"
    error: str = ""
    code: str = ""
    detail: str = ""
    request_id: str = ""


def error_response(
    error: str,
    code: str = "",
    detail: str = "",
    status_code: int = 400,
) -> JSONResponse:
    """Return a unified ``JSONResponse`` using the ``ErrorSchema`` shape.

    All optional fields default to empty strings so the body always
    contains the full set of keys (``status``, ``error``, ``code``,
    ``detail``, ``request_id``) for consistent client-side parsing.
    """
    payload = ErrorSchema(error=error, code=code, detail=detail).model_dump()
    return JSONResponse(status_code=status_code, content=payload)


def handle_api_errors(
    operation: str | Callable[..., Any] = "",
    *,
    error_value: Any = None,
) -> Any:
    """Decorator that catches all exceptions in dashboard API endpoints.

    Can be used with or without arguments::

        @handle_api_errors
        async def api_foo(): ...

        @handle_api_errors("foo operation")
        async def api_bar(): ...

    All caught errors (including ``HTTPException``) are returned as a
    unified ``ErrorSchema`` JSON body via ``error_response()``. The HTTP
    status code is preserved from ``HTTPException`` when present
    (defaulting to 500 for unexpected errors). When ``error_value`` is
    supplied, it is returned as-is for endpoints that prefer a
    non-error fallback value (e.g. an empty list).
    """
    func: Callable[..., Any] | None = None
    op_name: str = ""

    if callable(operation):
        func = operation
        op_name = ""
    else:
        op_name = operation

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        # Capture HTTPException and error_response in the closure so the
        # types.FunctionType rebuild below (which rebinds globals to
        # fn.__globals__) can still resolve them at call time.
        _HTTPException = HTTPException
        _error_response = error_response
        # Capture logger in the closure too: the types.FunctionType rebuild below
        # rebinds wrapper.__globals__ to fn.__globals__ (the endpoint module),
        # which does NOT define `logger`. Referencing a closure cell avoids the
        # NameError that previously turned every handled error into a 500.
        _logger = logger
        # P0-9: 捕获 _sanitize_detail 到闭包中，避免 types.FunctionType 重建后不可见
        _sanitize = _sanitize_detail
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await fn(*args, **kwargs)
            except _HTTPException as exc:
                op = op_name or fn.__name__
                # B4: 5xx 错误脱敏——不向客户端泄露内部错误细节；
                # 4xx 保留 detail 以便客户端据此修正请求。
                # 503 例外（ADR-031）：它是显式的「服务暂不可用」语义，文案由
                # 端点常量/受控消息控制（如 LLM 子 agent 停用提示），必须可读；
                # 未捕获异常仍走下方 except Exception → 500 脱敏，不泄露堆栈。
                if exc.status_code >= 500 and exc.status_code != 503:
                    _logger.warning("%s raised HTTPException %d: %s", op, exc.status_code, exc.detail)
                    return _error_response(
                        error="Internal server error",
                        code=f"HTTP_{exc.status_code}",
                        status_code=exc.status_code,
                    )
                _logger.warning("%s raised HTTPException: %s", op, exc.detail)
                # P0-9: 4xx 也进行脱敏，防止 exc.detail 泄露内部信息
                return _error_response(
                    error=_sanitize(exc.detail),
                    code=f"HTTP_{exc.status_code}",
                    status_code=exc.status_code,
                )
            except Exception:
                op = op_name or fn.__name__
                _logger.exception("%s failed", op)
                if error_value is not None:
                    return error_value
                # B4: 5xx 脱敏——返回固定文案而非暴露内部操作名/栈细节。
                return _error_response(
                    error="Internal server error",
                    code="INTERNAL",
                    status_code=500,
                )
        wrapper = types.FunctionType(  # type: ignore
            wrapper.__code__,  # type: ignore
            fn.__globals__,
            name=wrapper.__name__,
            argdefs=wrapper.__defaults__,  # type: ignore
            closure=wrapper.__closure__,  # type: ignore
        )
        functools.update_wrapper(wrapper, fn)
        return wrapper

    if func is not None:
        return decorator(func)
    return decorator
