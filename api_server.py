#!/usr/bin/env python3
"""Day 19 MCP server #1 — Backend APIs (Auth0 resource servers) + their scopes.

Creates a Backend API and adds scopes (10 by default), reads existing APIs and
their scopes, updates or deletes them. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("api")

_DEFAULT_RESOURCES = ["orders", "invoices", "users", "reports", "settings"]


def _norm_scopes(scopes) -> list[dict]:
    """Accept ['read:x', ...] or [{'value','description'}, ...] → list of dicts."""
    out = []
    for s in scopes or []:
        if isinstance(s, str):
            out.append({"value": s, "description": s.replace(":", " ").replace("_", " ")})
        elif isinstance(s, dict) and s.get("value"):
            out.append({"value": s["value"], "description": s.get("description") or s["value"]})
    return out


def _default_10() -> list[dict]:
    return [{"value": f"{a}:{r}", "description": f"{a} {r}"}
            for r in _DEFAULT_RESOURCES for a in ("read", "write")][:10]


def api_create(args: dict) -> dict:
    name = args["name"]
    identifier = args.get("identifier") or f"https://{name.lower().replace(' ', '-')}.api"
    scopes = _norm_scopes(args.get("scopes")) or _default_10()
    rs = a0.client().request("POST", "/resource-servers", body={
        "name": name, "identifier": identifier, "scopes": scopes, "signing_alg": "RS256"})
    return {"id": rs["id"], "name": rs["name"], "identifier": rs["identifier"],
            "scopes": [s["value"] for s in rs.get("scopes", [])]}


def api_list(args: dict) -> dict:
    servers = a0.client().request("GET", "/resource-servers", {"per_page": 100})
    items = [{"id": s["id"], "name": s.get("name"), "identifier": s.get("identifier"),
              "scopes": [sc["value"] for sc in s.get("scopes", [])],
              "is_system": s.get("is_system", False)}
             for s in servers]
    return {"count": len(items), "apis": items}


def api_get(args: dict) -> dict:
    s = a0.find_api(args["api"])
    return {"id": s["id"], "name": s.get("name"), "identifier": s.get("identifier"),
            "scopes": [sc["value"] for sc in s.get("scopes", [])],
            "token_lifetime": s.get("token_lifetime")}


def api_update(args: dict) -> dict:
    s = a0.find_api(args["api"])
    fields = args.get("fields") or {}
    a0.client().request("PATCH", f"/resource-servers/{s['id']}", body=fields)
    return api_get({"api": s["id"]})


def api_enable_rbac(args: dict) -> dict:
    """Enable RBAC + put permissions into the access token. REQUIRED so a USER's
    token carries a `permissions` claim (otherwise user-access tests see nothing)."""
    s = a0.find_api(args["api"])
    a0.client().request("PATCH", f"/resource-servers/{s['id']}", body={
        "enforce_policies": True, "token_dialect": "access_token_authz"})
    return {"api": s["identifier"], "rbac_enabled": True,
            "token_dialect": "access_token_authz"}


def api_add_scopes(args: dict) -> dict:
    s = a0.find_api(args["api"])
    cur = {sc["value"]: sc for sc in s.get("scopes", [])}
    for sc in _norm_scopes(args["scopes"]):
        cur[sc["value"]] = sc
    a0.client().request("PATCH", f"/resource-servers/{s['id']}", body={"scopes": list(cur.values())})
    return api_get({"api": s["id"]})


def api_remove_scopes(args: dict) -> dict:
    s = a0.find_api(args["api"])
    drop = set(args["scopes"])
    kept = [sc for sc in s.get("scopes", []) if sc["value"] not in drop]
    a0.client().request("PATCH", f"/resource-servers/{s['id']}", body={"scopes": kept})
    return api_get({"api": s["id"]})


def api_delete(args: dict) -> dict:
    s = a0.find_api(args["api"])
    a0.client().request("DELETE", f"/resource-servers/{s['id']}")
    return {"deleted": s["id"], "identifier": s.get("identifier")}


_API = {"type": "string", "description": "API id (rs_...) или audience identifier."}
_SCOPES = {"type": "array", "description": "Скопы: ['read:orders', ...] или [{value,description}, ...].",
           "items": {"type": ["string", "object"]}}

TOOLS = [
    mcpbase.Tool("api_create", "Создать Backend API (resource server) со скопами (по умолчанию 10). "
                 "Аргументы: name, identifier? (иначе сгенерируется), scopes? (иначе 10 read/write).",
                 {"type": "object", "properties": {
                     "name": {"type": "string"}, "identifier": {"type": "string"}, "scopes": _SCOPES},
                  "required": ["name"], "additionalProperties": False}, api_create, read_only=False),
    mcpbase.Tool("api_list", "Список всех API и их скопов.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, api_list),
    mcpbase.Tool("api_get", "Получить один API (по id или identifier) с его скопами.",
                 {"type": "object", "properties": {"api": _API}, "required": ["api"],
                  "additionalProperties": False}, api_get),
    mcpbase.Tool("api_enable_rbac", "Включить RBAC у API + класть permissions в access token "
                 "(обязательно, чтобы токен ПОЛЬЗОВАТЕЛЯ нёс claim permissions).",
                 {"type": "object", "properties": {"api": _API}, "required": ["api"],
                  "additionalProperties": False}, api_enable_rbac, read_only=False),
    mcpbase.Tool("api_update", "Обновить поля API (name, token_lifetime, ...).",
                 {"type": "object", "properties": {"api": _API, "fields": {"type": "object"}},
                  "required": ["api", "fields"], "additionalProperties": False}, api_update, read_only=False),
    mcpbase.Tool("api_add_scopes", "Добавить скопы к API (слияние с существующими).",
                 {"type": "object", "properties": {"api": _API, "scopes": _SCOPES},
                  "required": ["api", "scopes"], "additionalProperties": False}, api_add_scopes, read_only=False),
    mcpbase.Tool("api_remove_scopes", "Удалить указанные скопы у API.",
                 {"type": "object", "properties": {"api": _API,
                  "scopes": {"type": "array", "items": {"type": "string"}}},
                  "required": ["api", "scopes"], "additionalProperties": False}, api_remove_scopes, read_only=False),
    mcpbase.Tool("api_delete", "Удалить API.",
                 {"type": "object", "properties": {"api": _API}, "required": ["api"],
                  "additionalProperties": False}, api_delete, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-api", TOOLS, logger), logger, default_port=8801)
