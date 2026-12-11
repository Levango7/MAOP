"""Regression tests for SSO public-endpoint auth exemption.

P0-3 made ``AuthMiddleware`` exact-match all ``public_paths`` and
prefix-match only an opt-in ``prefix_public_paths`` allowlist. The
dashboard middleware stack listed the SSO login/callback/metadata
sub-trees as *exact* public paths, so the dynamic sub-routes
(``/api/sso/oidc/1/login``, ``/api/sso/saml/1/acs``,
``/api/sso/providers/1/metadata``) fell back to requiring auth —
breaking the SSO login entry point for unauthenticated users.

These tests pin the intended public surface:
  * exact: ``/enabled``, ``/authorize``, ``/callback``, ``/config``
  * prefix: ``/oidc/*``, ``/saml/*`` login/callback/acs sub-trees
  * regex: ``/providers/{id}/metadata`` only (NOT the providers CRUD)

and assert the admin-guarded providers CRUD / validate routes still
require authentication at the middleware layer.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from maop.core.security.auth import APIKeyStore, AuthConfig, AuthManager
from maop.core.security.middleware import AuthMiddleware

# Mirrors the SSO entries in dashboard/_middleware_stack.py.
PUBLIC_PATHS = [
    "/", "/api/health", "/api/prometheus",
    "/style.css", "/favicon.svg",
    "/api/docs", "/openapi.json",
    "/api/auth/status", "/api/auth/login",
    "/api/csp-report",
    "/api/alerts/webhook",
    "/api/stream",
    "/api/sso/enabled",
    "/api/sso/authorize",
    "/api/sso/callback",
    "/api/sso/config",
]
PUBLIC_PREFIX_PATHS = [
    "/api/stream",
    "/api/sso/oidc",
    "/api/sso/saml",
]
PUBLIC_PATH_PATTERNS = [
    r"^/api/sso/providers/\d+/metadata$",
]


def _build_app(tmp_path):
    app = FastAPI()
    store = APIKeyStore(tmp_path / "auth.db")
    manager = AuthManager(AuthConfig(enabled=True), key_store=store)
    app.state.auth_manager = manager
    app.add_middleware(
        AuthMiddleware,
        enabled=True,
        public_paths=PUBLIC_PATHS,
        public_prefix_paths=PUBLIC_PREFIX_PATHS,
        public_path_patterns=PUBLIC_PATH_PATTERNS,
    )

    @app.get("/api/sso/enabled")
    async def enabled():
        return {"ok": True}

    @app.get("/api/sso/authorize")
    async def authorize():
        return {"ok": True}

    @app.get("/api/sso/callback")
    async def callback():
        return {"ok": True}

    @app.get("/api/sso/config")
    async def config():
        return {"ok": True}

    @app.get("/api/sso/oidc/{provider_id}/login")
    async def oidc_login(provider_id: int):
        return {"ok": True}

    @app.get("/api/sso/oidc/{provider_id}/callback")
    async def oidc_callback(provider_id: int):
        return {"ok": True}

    @app.get("/api/sso/saml/{provider_id}/login")
    async def saml_login(provider_id: int):
        return {"ok": True}

    @app.post("/api/sso/saml/{provider_id}/acs")
    async def saml_acs(provider_id: int):
        return {"ok": True}

    @app.get("/api/sso/providers/{provider_id}/metadata")
    async def metadata(provider_id: int):
        return {"ok": True}

    @app.post("/api/sso/providers")
    async def create_provider():
        return {"ok": True}

    @app.get("/api/sso/providers")
    async def list_providers():
        return {"ok": True}

    @app.get("/api/sso/providers/{provider_id}")
    async def get_provider(provider_id: int):
        return {"ok": True}

    @app.post("/api/sso/providers/{provider_id}/test")
    async def test_provider(provider_id: int):
        return {"ok": True}

    @app.get("/api/sso/validate")
    async def validate():
        return {"ok": True}

    return app


def test_sso_public_endpoints_bypass_auth(tmp_path):
    with TestClient(_build_app(tmp_path)) as client:
        public = [
            "/api/sso/enabled",
            "/api/sso/authorize",
            "/api/sso/callback",
            "/api/sso/config",
            "/api/sso/oidc/1/login",
            "/api/sso/oidc/1/callback",
            "/api/sso/saml/1/login",
            "/api/sso/providers/1/metadata",
        ]
        for p in public:
            r = client.get(p)
            assert r.status_code == 200, f"{p} -> {r.status_code}"
        r = client.post("/api/sso/saml/1/acs")
        assert r.status_code == 200


def test_sso_admin_routes_still_require_auth(tmp_path):
    with TestClient(_build_app(tmp_path)) as client:
        protected = [
            ("post", "/api/sso/providers"),
            ("get", "/api/sso/providers"),
            ("get", "/api/sso/providers/1"),
            ("post", "/api/sso/providers/1/test"),
            ("get", "/api/sso/validate"),
        ]
        for method, p in protected:
            r = client.request(method, p)
            assert r.status_code == 401, f"{method} {p} -> {r.status_code}"
