#!/usr/bin/env python3
"""Day 20 MCP server — Roles + role permissions (RBAC).

Roles are GLOBAL in Auth0 (tenant-wide) — namespace names `day20-*`. Role
permissions = (resource_server_identifier + permission_name) pairs attached via
POST /roles/{id}/permissions. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("roles")


def _perm_body(api: str, permissions: list[str]) -> dict:
    ident = a0.find_api(api)["identifier"]
    return {"permissions": [{"resource_server_identifier": ident, "permission_name": p}
                            for p in permissions]}


def role_create(args: dict) -> dict:
    try:
        r = a0.find_role(args["name"])
        return {"id": r["id"], "name": r["name"], "existed": True}
    except ValueError:
        pass
    r = a0.client().request("POST", "/roles", body={
        "name": args["name"], "description": args.get("description", args["name"])})
    return {"id": r["id"], "name": r["name"], "existed": False}


def role_add_permissions(args: dict) -> dict:
    r = a0.find_role(args["role"])
    a0.client().request("POST", f"/roles/{r['id']}/permissions", body=_perm_body(args["api"], args["permissions"]))
    return role_permissions({"role": r["id"]})


def role_remove_permissions(args: dict) -> dict:
    r = a0.find_role(args["role"])
    a0.client().request("DELETE", f"/roles/{r['id']}/permissions", body=_perm_body(args["api"], args["permissions"]))
    return role_permissions({"role": r["id"]})


def role_permissions(args: dict) -> dict:
    r = a0.find_role(args["role"])
    perms = a0.client().request("GET", f"/roles/{r['id']}/permissions", {"per_page": 100})
    return {"role": r["name"], "id": r["id"], "permissions": [
        {"permission": p["permission_name"], "api": p["resource_server_identifier"]} for p in perms]}


def role_get(args: dict) -> dict:
    r = a0.find_role(args["role"])
    return {"id": r["id"], "name": r["name"], "description": r.get("description")}


def role_list(args: dict) -> dict:
    roles = a0.client().request("GET", "/roles", {"per_page": 100})
    items = [{"id": r["id"], "name": r["name"], "description": r.get("description")} for r in roles]
    return {"count": len(items), "roles": items}


def role_delete(args: dict) -> dict:
    r = a0.find_role(args["role"])
    a0.client().request("DELETE", f"/roles/{r['id']}")
    return {"deleted": r["id"], "name": r["name"]}


_ROLE = {"type": "string", "description": "имя роли (day20-...) или id (rol_...)."}
_API = {"type": "string", "description": "API id или audience identifier."}
_PERMS = {"type": "array", "items": {"type": "string"}, "description": "Скопы-permissions, напр. ['read:invoices']."}

TOOLS = [
    mcpbase.Tool("role_create", "Создать роль (идемпотентно). Роли глобальные — неймспейс day20-*.",
                 {"type": "object", "properties": {"name": {"type": "string"}, "description": {"type": "string"}},
                  "required": ["name"], "additionalProperties": False}, role_create, read_only=False),
    mcpbase.Tool("role_add_permissions", "Дать роли permissions (скопы) конкретного API.",
                 {"type": "object", "properties": {"role": _ROLE, "api": _API, "permissions": _PERMS},
                  "required": ["role", "api", "permissions"], "additionalProperties": False},
                 role_add_permissions, read_only=False),
    mcpbase.Tool("role_remove_permissions", "Снять у роли permissions API.",
                 {"type": "object", "properties": {"role": _ROLE, "api": _API, "permissions": _PERMS},
                  "required": ["role", "api", "permissions"], "additionalProperties": False},
                 role_remove_permissions, read_only=False),
    mcpbase.Tool("role_permissions", "Permissions роли.",
                 {"type": "object", "properties": {"role": _ROLE}, "required": ["role"],
                  "additionalProperties": False}, role_permissions),
    mcpbase.Tool("role_get", "Карточка роли.",
                 {"type": "object", "properties": {"role": _ROLE}, "required": ["role"],
                  "additionalProperties": False}, role_get),
    mcpbase.Tool("role_list", "Список ролей.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, role_list),
    mcpbase.Tool("role_delete", "Удалить роль.",
                 {"type": "object", "properties": {"role": _ROLE}, "required": ["role"],
                  "additionalProperties": False}, role_delete, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-roles", TOOLS, logger), logger, default_port=8807)
