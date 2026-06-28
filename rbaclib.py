#!/usr/bin/env python3
"""Day 20 RBAC / user library (ported from day18 simlib).

Provides the primitives several MCP servers share:
  • user lifecycle on a dedicated DB connection `day20-db` (create with verified
    email + password, profile app_metadata, roles, block, delete, list);
  • REAL user login via Resource Owner Password Grant (password-realm) to an API
    audience, so the access token carries the real `permissions` claim (requires
    the API to have RBAC + "add permissions to access token" enabled).

Isolated, deletable resources:
  • a dedicated regular-web app `day20-ropg` (password-realm grant);
  • a dedicated DB connection `day20-db` with that app AND the M2M client enabled.
State (app id/secret + conn id) cached in `.day20_state.json` (gitignored).
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx

from auth0_client import Auth0Client
from config import Auth0Config

DB_CONN = "day20-db"
ROPG_APP = "day20-ropg"
USER_PREFIX = "day20-"
DEFAULT_PASSWORD = "Str0ng!FinFlow#2026"
PASSWORD_REALM_GRANT = "http://auth0.com/oauth/grant-type/password-realm"

_STATE_PATH = Path(__file__).resolve().parent / ".day20_state.json"


def load_state() -> dict:
    if _STATE_PATH.is_file():
        return json.loads(_STATE_PATH.read_text())
    return {}


def save_state(state: dict) -> None:
    _STATE_PATH.write_text(json.dumps(state, indent=2))


# --- setup: dedicated ROPG app + DB connection ------------------------------
def ensure_ropg_setup(client: Auth0Client, cfg: Auth0Config) -> dict:
    """Idempotently create the ROPG app and the `day20-db` connection (with the
    ROPG app AND the M2M client enabled). Returns the cached state."""
    state = load_state()

    if not state.get("app_id"):
        clients = client.request("GET", "/clients", {"fields": "client_id,name", "per_page": 100})
        existing = next((c for c in clients if c.get("name") == ROPG_APP), None)
        if existing:
            rot = client.request("POST", f"/clients/{existing['client_id']}/rotate-secret")
            state["app_id"] = existing["client_id"]
            state["app_secret"] = rot.get("client_secret")
        else:
            app = client.request("POST", "/clients", body={
                "name": ROPG_APP, "app_type": "regular_web",
                "grant_types": ["client_credentials", "password", PASSWORD_REALM_GRANT],
                "description": "Day20 ROPG login app for user-access testing",
            })
            state["app_id"] = app["client_id"]
            state["app_secret"] = app["client_secret"]
        save_state(state)

    if not state.get("conn_id"):
        conns = client.request("GET", "/connections", {"name": DB_CONN})
        existing = conns[0] if conns else None
        if existing:
            state["conn_id"] = existing["id"]
        else:
            conn = client.request("POST", "/connections", body={
                "name": DB_CONN, "strategy": "auth0",
                "enabled_clients": [state["app_id"], cfg.client_id],
            })
            state["conn_id"] = conn["id"]
        save_state(state)

    return state


# --- user lifecycle ---------------------------------------------------------
def create_user(client: Auth0Client, email: str, name: str, profile: dict | None = None,
                password: str = DEFAULT_PASSWORD) -> dict:
    """Create a user with VERIFIED email + password in the day20-db connection.
    profile → app_metadata (role/department/title)."""
    return client.request("POST", "/users", body={
        "email": email, "name": name, "password": password,
        "connection": DB_CONN, "email_verified": True,
        "app_metadata": profile or {},
    })


def set_profile(client: Auth0Client, user_id: str, profile: dict) -> dict:
    """Merge fields into app_metadata (one GET+PATCH)."""
    u = client.request("GET", f"/users/{user_id}", {"fields": "app_metadata"})
    meta = u.get("app_metadata") or {}
    meta.update(profile)
    return client.request("PATCH", f"/users/{user_id}", body={"app_metadata": meta})


def assign_roles(client: Auth0Client, user_id: str, role_ids: list[str]) -> None:
    client.request("POST", f"/users/{user_id}/roles", body={"roles": role_ids})


def remove_roles(client: Auth0Client, user_id: str, role_ids: list[str]) -> None:
    client.request("DELETE", f"/users/{user_id}/roles", body={"roles": role_ids})


def user_roles(client: Auth0Client, user_id: str) -> list[dict]:
    return client.request("GET", f"/users/{user_id}/roles", {"per_page": 100})


def set_blocked(client: Auth0Client, user_id: str, blocked: bool) -> None:
    client.request("PATCH", f"/users/{user_id}", body={"blocked": blocked})


def delete_user(client: Auth0Client, user_id: str) -> None:
    client.request("DELETE", f"/users/{user_id}")


def list_users(client: Auth0Client) -> list[dict]:
    """All day20 users (email prefix). Plain list endpoint (not the lagging `q=` index)."""
    out, page = [], 0
    while True:
        users = client.request("GET", "/users", {
            "per_page": 100, "page": page, "sort": "created_at:1",
            "fields": "user_id,email,name,blocked,app_metadata"})
        if not users:
            break
        out.extend(u for u in users if (u.get("email") or "").startswith(USER_PREFIX))
        if len(users) < 100:
            break
        page += 1
    return out


# --- REAL user login via ROPG to an API audience ----------------------------
def ropg_login(cfg: Auth0Config, state: dict, email: str, audience: str,
               password: str = DEFAULT_PASSWORD, scope: str = "openid") -> dict:
    """Real login for an API audience. Returns {status, ok, token?, claims?, error?}.
    The access token's `permissions` claim reflects the user's RBAC permissions
    for that API (if the API has RBAC + add-permissions-to-token enabled)."""
    with httpx.Client(timeout=30) as h:
        r = h.post(f"https://{cfg.domain}/oauth/token", json={
            "grant_type": PASSWORD_REALM_GRANT, "realm": DB_CONN,
            "username": email, "password": password,
            "client_id": state["app_id"], "client_secret": state["app_secret"],
            "audience": audience, "scope": scope})
    if r.status_code != 200:
        return {"status": r.status_code, "ok": False, "error": r.text[:300]}
    tok = r.json()
    claims = _decode_jwt(tok["access_token"])
    return {"status": 200, "ok": True, "token_type": tok.get("token_type"),
            "expires_in": tok.get("expires_in"),
            "scope": tok.get("scope", ""), "permissions": claims.get("permissions", []),
            "claims": {k: claims.get(k) for k in ("iss", "aud", "azp", "exp", "gty")}}


def _decode_jwt(token: str) -> dict:
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))
