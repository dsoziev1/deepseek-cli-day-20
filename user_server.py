#!/usr/bin/env python3
"""Day 20 MCP server — Users + profiles + role assignment (RBAC).

Creates users with VERIFIED email in the dedicated day20-db connection, sets the
profile (app_metadata: role/department/title), assigns/removes roles, blocks,
reads effective permissions, deletes. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase
import rbaclib as rb

logger = mcpbase.make_logger("users")


def _ensure_conn():
    rb.ensure_ropg_setup(a0.client(), a0.cfg())


def _role_ids(roles: list[str]) -> list[str]:
    return [a0.find_role(r)["id"] for r in roles]


def user_create(args: dict) -> dict:
    _ensure_conn()
    profile = args.get("profile") or {}
    if args.get("role"):
        profile.setdefault("role", args["role"])
    u = rb.create_user(a0.client(), args["email"], args.get("name") or args["email"],
                       profile=profile, password=args.get("password", rb.DEFAULT_PASSWORD))
    out = {"user_id": u["user_id"], "email": u["email"], "name": u.get("name"),
           "email_verified": u.get("email_verified"), "profile": u.get("app_metadata") or {}}
    # assign roles: explicit list, else the role matching the short `role` (day20-<role>)
    to_assign = args.get("assign_roles") or ([f"day20-{args['role']}"] if args.get("role") else [])
    if to_assign:
        try:
            rb.assign_roles(a0.client(), u["user_id"], _role_ids(to_assign))
            out["assigned_roles"] = to_assign
        except Exception as e:  # noqa: BLE001 — role may not exist yet
            out["assign_warning"] = str(e)
    return out


def user_set_profile(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.set_profile(a0.client(), u["user_id"], args["profile"])
    nu = a0.client().request("GET", f"/users/{u['user_id']}", {"fields": "user_id,email,app_metadata"})
    return {"user_id": nu["user_id"], "email": nu.get("email"), "profile": nu.get("app_metadata") or {}}


def user_assign_roles(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.assign_roles(a0.client(), u["user_id"], _role_ids(args["roles"]))
    return {"user_id": u["user_id"], "assigned": args["roles"]}


def user_remove_roles(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.remove_roles(a0.client(), u["user_id"], _role_ids(args["roles"]))
    return {"user_id": u["user_id"], "removed": args["roles"]}


def user_roles(args: dict) -> dict:
    u = a0.find_user(args["user"])
    roles = rb.user_roles(a0.client(), u["user_id"])
    return {"user_id": u["user_id"], "roles": [r["name"] for r in roles]}


def user_permissions(args: dict) -> dict:
    u = a0.find_user(args["user"])
    perms = a0.client().request("GET", f"/users/{u['user_id']}/permissions", {"per_page": 100})
    return {"user_id": u["user_id"], "permissions": [
        {"permission": p["permission_name"], "api": p["resource_server_identifier"]} for p in perms]}


def user_block(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.set_blocked(a0.client(), u["user_id"], True)
    return {"user_id": u["user_id"], "blocked": True}


def user_unblock(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.set_blocked(a0.client(), u["user_id"], False)
    return {"user_id": u["user_id"], "blocked": False}


def user_get(args: dict) -> dict:
    u = a0.find_user(args["user"])
    roles = rb.user_roles(a0.client(), u["user_id"])
    return {"user_id": u["user_id"], "email": u.get("email"), "name": u.get("name"),
            "blocked": u.get("blocked", False), "profile": u.get("app_metadata") or {},
            "roles": [r["name"] for r in roles]}


def user_list(args: dict) -> dict:
    users = rb.list_users(a0.client())
    return {"count": len(users), "users": [
        {"user_id": u["user_id"], "email": u.get("email"), "blocked": u.get("blocked", False),
         "role": (u.get("app_metadata") or {}).get("role")} for u in users]}


def user_delete(args: dict) -> dict:
    u = a0.find_user(args["user"])
    rb.delete_user(a0.client(), u["user_id"])
    return {"deleted": u["user_id"], "email": u.get("email")}


_U = {"type": "string", "description": "user_id (auth0|...) или email."}
_ROLES = {"type": "array", "items": {"type": "string"}, "description": "Имена ролей или их id."}

TOOLS = [
    mcpbase.Tool("user_create", "Создать пользователя с ПОДТВЕРЖДЁННОЙ почтой (в day20-db) + профиль "
                 "(role/department/title) + опц. роли.",
                 {"type": "object", "properties": {"email": {"type": "string"}, "name": {"type": "string"},
                  "role": {"type": "string"}, "profile": {"type": "object"},
                  "assign_roles": _ROLES, "password": {"type": "string"}},
                  "required": ["email"], "additionalProperties": False}, user_create, read_only=False),
    mcpbase.Tool("user_set_profile", "Обновить профиль (app_metadata) пользователя.",
                 {"type": "object", "properties": {"user": _U, "profile": {"type": "object"}},
                  "required": ["user", "profile"], "additionalProperties": False}, user_set_profile, read_only=False),
    mcpbase.Tool("user_assign_roles", "Назначить роли пользователю.",
                 {"type": "object", "properties": {"user": _U, "roles": _ROLES},
                  "required": ["user", "roles"], "additionalProperties": False}, user_assign_roles, read_only=False),
    mcpbase.Tool("user_remove_roles", "Снять роли у пользователя.",
                 {"type": "object", "properties": {"user": _U, "roles": _ROLES},
                  "required": ["user", "roles"], "additionalProperties": False}, user_remove_roles, read_only=False),
    mcpbase.Tool("user_roles", "Роли пользователя.",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_roles),
    mcpbase.Tool("user_permissions", "Эффективные permissions пользователя (через роли).",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_permissions),
    mcpbase.Tool("user_block", "Заблокировать пользователя.",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_block, read_only=False),
    mcpbase.Tool("user_unblock", "Разблокировать пользователя.",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_unblock, read_only=False),
    mcpbase.Tool("user_get", "Карточка пользователя (профиль + роли + статус).",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_get),
    mcpbase.Tool("user_list", "Список day20-пользователей.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, user_list),
    mcpbase.Tool("user_delete", "Удалить пользователя.",
                 {"type": "object", "properties": {"user": _U}, "required": ["user"],
                  "additionalProperties": False}, user_delete, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-users", TOOLS, logger), logger, default_port=8806)
