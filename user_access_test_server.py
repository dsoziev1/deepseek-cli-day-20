#!/usr/bin/env python3
"""Day 20 MCP server — User access testing (config + real ROPG token).

Hybrid:
  • user_access_check  — config truth: the user's effective permissions (via roles)
    per API, plus roles and blocked status. Cheap, scales to all users.
  • user_access_login  — REAL login (ROPG password-realm) to an API audience and
    read the token's `permissions` claim (proves the RBAC pipeline). Requires the
    API to have RBAC + add-permissions-to-token (api_enable_rbac).
Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase
import rbaclib as rb

logger = mcpbase.make_logger("uaccess")


def user_access_check(args: dict) -> dict:
    u = a0.find_user(args["user"])
    roles = rb.user_roles(a0.client(), u["user_id"])
    perms = a0.client().request("GET", f"/users/{u['user_id']}/permissions", {"per_page": 100})
    by_api: dict[str, list] = {}
    for p in perms:
        by_api.setdefault(p["resource_server_identifier"], []).append(p["permission_name"])
    if args.get("api"):
        ident = a0.find_api(args["api"])["identifier"]
        by_api = {ident: sorted(by_api.get(ident, []))}
    return {"tested_via": "config (roles -> permissions)", "user_id": u["user_id"],
            "email": u.get("email"), "blocked": u.get("blocked", False),
            "roles": [r["name"] for r in roles],
            "permissions_by_api": {k: sorted(v) for k, v in by_api.items()},
            "total_permissions": len(perms)}


def ropg_ensure_setup(args: dict) -> dict:
    st = rb.ensure_ropg_setup(a0.client(), a0.cfg())
    return {"ready": True, "ropg_app": st["app_id"], "connection": rb.DB_CONN}


def user_access_login(args: dict) -> dict:
    u = a0.find_user(args["user"])
    api = a0.find_api(args["api"])
    audience = api["identifier"]
    st = rb.ensure_ropg_setup(a0.client(), a0.cfg())
    res = rb.ropg_login(a0.cfg(), st, u.get("email") or args["user"], audience,
                        password=args.get("password", rb.DEFAULT_PASSWORD))
    if not res.get("ok"):
        return {"tested_via": "real ROPG token", "ok": False, "user": u.get("email"),
                "audience": audience, "error": res.get("error"),
                "hint": "Юзер заблокирован/нет пароля, или у API не включён RBAC (api_enable_rbac)."}
    # config side for comparison
    cfg_perms = a0.client().request("GET", f"/users/{u['user_id']}/permissions", {"per_page": 100})
    expected = sorted(p["permission_name"] for p in cfg_perms
                      if p["resource_server_identifier"] == audience)
    got = sorted(res.get("permissions", []))
    return {"tested_via": "real ROPG token (permissions claim)", "ok": True,
            "user": u.get("email"), "audience": audience,
            "token_permissions": got, "expected_from_roles": expected,
            "matches": got == expected, "token_scope": res.get("scope", "")}


_U = {"type": "string", "description": "user_id или email."}
_API = {"type": "string", "description": "API id или audience identifier."}

TOOLS = [
    mcpbase.Tool("user_access_check", "Проверить доступ пользователя ПО КОНФИГУ (роли→permissions), опц. по одному API.",
                 {"type": "object", "properties": {"user": _U, "api": _API}, "required": ["user"],
                  "additionalProperties": False}, user_access_check),
    mcpbase.Tool("user_access_login", "Проверить доступ РЕАЛЬНЫМ входом (ROPG): получить токен для API "
                 "и прочитать claim permissions; сверить с конфигом.",
                 {"type": "object", "properties": {"user": _U, "api": _API, "password": {"type": "string"}},
                  "required": ["user", "api"], "additionalProperties": False}, user_access_login),
    mcpbase.Tool("ropg_ensure_setup", "Подготовить ROPG (app day20-ropg + connection day20-db).",
                 {"type": "object", "properties": {}, "additionalProperties": False}, ropg_ensure_setup, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-user-access-test", TOOLS, logger), logger, default_port=8808)
