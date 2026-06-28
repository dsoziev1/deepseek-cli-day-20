#!/usr/bin/env python3
"""Shared Auth0 helpers for the Day 19 MCP servers (lazy client, JWT decode, token)."""

from __future__ import annotations

import base64
import json

import httpx

from auth0_client import Auth0Client
from config import load_config

_cfg = None
_client: Auth0Client | None = None


def cfg():
    global _cfg
    if _cfg is None:
        _cfg = load_config()
    return _cfg


def client() -> Auth0Client:
    global _client
    if _client is None:
        _client = Auth0Client(cfg())
    return _client


def find_api(id_or_identifier: str) -> dict:
    """Resolve a resource server by its id (rs_...) or its audience identifier."""
    c = client()
    servers = c.request("GET", "/resource-servers", {"per_page": 100})
    for s in servers:
        if id_or_identifier in (s.get("identifier"), s.get("id"), s.get("name")):
            return s
    raise ValueError(f"API not found: {id_or_identifier}")


def find_role(id_or_name: str) -> dict:
    """Resolve a role by id (rol_...) or by exact name."""
    c = client()
    if id_or_name.startswith("rol_"):
        return c.request("GET", f"/roles/{id_or_name}")
    roles = c.request("GET", "/roles", {"name_filter": id_or_name, "per_page": 100})
    for r in roles:
        if r.get("name") == id_or_name:
            return r
    raise ValueError(f"role not found: {id_or_name}")


def find_user(id_or_email: str) -> dict:
    """Resolve a user by user_id (auth0|...) or by exact email."""
    c = client()
    if "|" in id_or_email:
        return c.request("GET", f"/users/{id_or_email}")
    found = c.request("GET", "/users-by-email", {"email": id_or_email})
    if found:
        return found[0]
    raise ValueError(f"user not found: {id_or_email}")


def get_token(client_id: str, client_secret: str, audience: str) -> dict:
    """Client-credentials token for an API audience. Returns the raw token response."""
    r = httpx.post(f"https://{cfg().domain}/oauth/token", timeout=30, json={
        "grant_type": "client_credentials", "client_id": client_id,
        "client_secret": client_secret, "audience": audience})
    if r.status_code != 200:
        raise ValueError(f"token request failed: HTTP {r.status_code} {r.text[:200]}")
    return r.json()


def decode_jwt(token: str) -> dict:
    """Decode a JWT payload WITHOUT verifying signature (for inspection/testing)."""
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def token_scopes(token: str) -> list[str]:
    claims = decode_jwt(token)
    return sorted((claims.get("scope") or "").split())
