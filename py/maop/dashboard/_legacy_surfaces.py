"""Retired legacy-surface API gate (ADR-032).

The governance-focused product no longer serves the old memory/search, skill
market and self-evolution APIs. The routes stay in code for a reversible
rollback, but every request is rejected with HTTP 410 unless the operator
explicitly sets ``MAOP_LEGACY_SURFACES_ENABLED=1``.

This is an app-level FastAPI dependency rather than route edits: one exact
matcher covers both ``/api/...`` and its ``/api/v1/...`` alias, for every HTTP
method, without duplicating decorators across routers.
"""

from __future__ import annotations

import os
import re

from fastapi import HTTPException
from starlette.requests import HTTPConnection

_RETIRED_DETAIL = (
    "This legacy MAOP surface has been retired. Set MAOP_LEGACY_SURFACES_ENABLED=1 "
    "to temporarily restore it."
)

# Paths relative to /api (after the /api/v1 alias prefix is normalised).
_RETIRED_PATTERNS = (
    re.compile(r"^/api/memory(?:/|$)"),
    re.compile(r"^/api/neural(?:/|$)"),
    re.compile(r"^/api/evolution(?:/|$)"),
    re.compile(r"^/api/evolve(?:/|$)"),
    re.compile(r"^/api/vector(?:/|$)"),
    re.compile(r"^/api/graph(?:/|$)"),
    re.compile(r"^/api/knowledge(?:/|$)"),
    re.compile(r"^/api/knowledge-graph(?:/|$)"),
    re.compile(r"^/api/chat/memory(?:/|$)"),
    re.compile(r"^/api/mcp/marketplace/tools(?:/|$)"),
    # Agent-scoped memory / self-upgrade / self-evolution controls.
    re.compile(
        r"^/api/agents/(?:upgrade/status|[^/]+/(?:memory|evolve|evolution-status|upgrade(?:/check)?))(?:/|$)"
    ),
)


def _normalized_api_path(path: str) -> str:
    """Strip the /api/v1 alias prefix so both API versions share one gate."""
    if path.startswith("/api/v1/"):
        return "/api/" + path[len("/api/v1/"):]
    return path


def is_legacy_surface_api(path: str) -> bool:
    """Return True when *path* is one of the retired legacy API surfaces."""
    normalized = _normalized_api_path(path)
    return any(pattern.search(normalized) for pattern in _RETIRED_PATTERNS)


def legacy_surfaces_enabled() -> bool:
    """Read the rollback switch at request time (no import-time freezing)."""
    # Literal name (not the constant) so the env-drift gate can see this read.
    return os.getenv("MAOP_LEGACY_SURFACES_ENABLED", "").strip().lower() in {
        "1", "true", "yes", "on",
    }


def reject_retired_legacy_surface(connection: HTTPConnection) -> None:
    """FastAPI dependency: return 410 for retired surfaces unless rolled back.

    ``HTTPConnection`` is a Request for HTTP routes and a WebSocket for the WS
    endpoint. App-level dependencies run on both; return immediately for WS so
    the handshake never fails with a missing-argument TypeError.
    """
    if legacy_surfaces_enabled():
        return
    if connection.scope.get("type") == "websocket":
        return
    if is_legacy_surface_api(connection.url.path):
        raise HTTPException(
            status_code=410,
            detail=_RETIRED_DETAIL,
            headers={"X-MAOP-Legacy-Surface": "retired"},
        )
