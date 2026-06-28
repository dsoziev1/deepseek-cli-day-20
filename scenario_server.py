#!/usr/bin/env python3
"""Day 20 MCP server — Scenario provisioning (deterministic bulk + cleanup).

`scenario_provision` builds the whole FinFlow scenario (APIs+RBAC, roles+perms,
apps, M2M grants, 30 users+profiles+roles) idempotently in plain code (one tool
call, 429-aware, consistent list endpoints). Agents orchestrate at a high level
and do the interesting testing/auditing. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase
import rbaclib as rb
import scenario_spec as spec

logger = mcpbase.make_logger("scenario")

_M2M_AUTH = {"non_interactive": (["client_credentials"], None),
             "spa": (["authorization_code", "refresh_token"], "none"),
             "native": (["authorization_code", "refresh_token"], "none"),
             "regular_web": (["authorization_code", "refresh_token", "client_credentials"], None)}


def _ensure_api(c, existing, s) -> dict:
    rs = existing.get(s["identifier"])
    if not rs:
        rs = c.request("POST", "/resource-servers", body={
            "name": s["name"], "identifier": s["identifier"], "signing_alg": "RS256",
            "scopes": [{"value": v, "description": v} for v in s["scopes"]]})
    # ensure RBAC + permissions-in-token
    c.request("PATCH", f"/resource-servers/{rs['id']}", body={
        "enforce_policies": True, "token_dialect": "access_token_authz"})
    return {"id": rs["id"], "identifier": s["identifier"]}


def _ensure_role(c, existing, name, desc) -> str:
    r = existing.get(name)
    if r:
        return r["id"]
    return c.request("POST", "/roles", body={"name": name, "description": desc})["id"]


def _role_perms(c, role_id, api_identifier, perms) -> None:
    cur = c.request("GET", f"/roles/{role_id}/permissions", {"per_page": 100})
    have = {(p["resource_server_identifier"], p["permission_name"]) for p in cur}
    missing = [{"resource_server_identifier": api_identifier, "permission_name": p}
               for p in perms if (api_identifier, p) not in have]
    if missing:
        c.request("POST", f"/roles/{role_id}/permissions", body={"permissions": missing})


def _ensure_app(c, existing, s) -> dict:
    cl = existing.get(s["name"])
    if cl:
        return {"client_id": cl["client_id"], "name": s["name"], "app_type": s["app_type"], "existed": True}
    grants, auth = _M2M_AUTH[s["app_type"]]
    body = {"name": s["name"], "app_type": s["app_type"], "grant_types": grants, "description": s.get("desc", "")}
    if auth:
        body["token_endpoint_auth_method"] = auth
    created = c.request("POST", "/clients", body=body)
    out = {"client_id": created["client_id"], "name": s["name"], "app_type": s["app_type"], "existed": False}
    if created.get("client_secret"):
        out["client_secret"] = created["client_secret"]
    return out


def _ensure_grant(c, client_id, api_identifier, scopes) -> None:
    grants = c.request("GET", "/client-grants", {"client_id": client_id, "per_page": 100})
    g = next((x for x in grants if x.get("audience") == api_identifier), None)
    if g:
        c.request("PATCH", f"/client-grants/{g['id']}", body={"scope": scopes})
    else:
        c.request("POST", "/client-grants", body={
            "client_id": client_id, "audience": api_identifier, "scope": scopes})


def scenario_provision(args: dict) -> dict:
    c = a0.client()
    cfg = a0.cfg()
    existing_apis = {s["identifier"]: s for s in c.request("GET", "/resource-servers", {"per_page": 100})}
    existing_roles = {r["name"]: r for r in c.request("GET", "/roles", {"per_page": 100})}
    existing_clients = {cl["name"]: cl for cl in c.request("GET", "/clients", {"per_page": 100, "fields": "client_id,name,app_type"})}
    existing_users = {u["email"]: u for u in rb.list_users(c)}

    manifest = {"apis": {}, "roles": {}, "clients": {}, "users": {"created": 0, "existed": 0}}

    # 1) APIs (+RBAC)
    for s in spec.APIS:
        manifest["apis"][s["name"]] = _ensure_api(c, existing_apis, s)
    logger.info("provision: %d APIs ready", len(spec.APIS))

    # 2) roles (+permissions)
    for name, r in spec.ROLES.items():
        rid = _ensure_role(c, existing_roles, name, r["desc"])
        manifest["roles"][name] = rid
        for api_key, perms in r["perms"].items():
            _role_perms(c, rid, spec.API_BY_KEY[api_key]["identifier"], perms)
    logger.info("provision: %d roles ready", len(spec.ROLES))

    manifest["skipped"] = []

    # 3) ROPG setup (creates day20-ropg client + day20-db connection) so users can be created
    try:
        rb.ensure_ropg_setup(c, cfg)
        ropg_ok = True
    except Exception as e:  # noqa: BLE001 — likely the client cap
        ropg_ok = False
        manifest["skipped"].append({"ropg_setup": str(e)})

    # 4) apps (+ M2M grants) — tolerant of the client entity limit
    for s in spec.APPS:
        try:
            info = _ensure_app(c, existing_clients, s)
        except Exception as e:  # noqa: BLE001 — client cap reached
            manifest["skipped"].append({"app": s["name"], "error": str(e)})
            continue
        if s.get("grant"):
            _ensure_grant(c, info["client_id"], spec.API_BY_KEY[s["grant"]["api"]]["identifier"], s["grant"]["scopes"])
            info["granted"] = {"api": s["grant"]["api"], "scopes": s["grant"]["scopes"]}
        manifest["clients"][s["name"]] = info
    logger.info("provision: %d/%d apps ready", len(manifest["clients"]), len(spec.APPS))

    # 5) users (+profile +role) — only if the day20-db connection exists
    if not ropg_ok:
        manifest["users"]["note"] = "users skipped — ROPG/day20-db not set up (client cap)"
        manifest["summary"] = spec.summary()
        return manifest
    for u in spec.users():
        existing = existing_users.get(u["email"])
        if existing:
            uid = existing["user_id"]
            manifest["users"]["existed"] += 1
        else:
            created = rb.create_user(c, u["email"], u["name"], profile=u["profile"])
            uid = created["user_id"]
            manifest["users"]["created"] += 1
        role_name = f"day20-{u['role']}"
        rid = manifest["roles"].get(role_name)
        if rid:
            try:
                rb.assign_roles(c, uid, [rid])
            except Exception:  # noqa: BLE001 — already assigned
                pass
    logger.info("provision: users created=%d existed=%d",
                manifest["users"]["created"], manifest["users"]["existed"])

    manifest["summary"] = spec.summary()
    return manifest


def scenario_status(args: dict) -> dict:
    c = a0.client()
    apis = [s for s in c.request("GET", "/resource-servers", {"per_page": 100})
            if (s.get("name") or "").startswith("day20-")]
    roles = [r for r in c.request("GET", "/roles", {"per_page": 100})
             if (r.get("name") or "").startswith("day20-")]
    clients = [cl for cl in c.request("GET", "/clients", {"per_page": 100, "fields": "client_id,name,app_type"})
               if (cl.get("name") or "").startswith("day20-")]
    users = rb.list_users(c)
    return {"apis": len(apis), "roles": len(roles), "clients": len(clients), "users": len(users),
            "api_names": [a["name"] for a in apis], "role_names": [r["name"] for r in roles],
            "client_names": [cl["name"] for cl in clients]}


def scenario_cleanup(args: dict) -> dict:
    c = a0.client()
    deleted = {"users": 0, "clients": 0, "apis": 0, "roles": 0, "connection": 0}
    for u in rb.list_users(c):
        c.request("DELETE", f"/users/{u['user_id']}"); deleted["users"] += 1
    for cl in c.request("GET", "/clients", {"per_page": 100, "fields": "client_id,name"}):
        if (cl.get("name") or "").startswith("day20-"):
            c.request("DELETE", f"/clients/{cl['client_id']}"); deleted["clients"] += 1
    for s in c.request("GET", "/resource-servers", {"per_page": 100}):
        if (s.get("name") or "").startswith("day20-"):
            c.request("DELETE", f"/resource-servers/{s['id']}"); deleted["apis"] += 1
    for r in c.request("GET", "/roles", {"per_page": 100}):
        if (r.get("name") or "").startswith("day20-"):
            c.request("DELETE", f"/roles/{r['id']}"); deleted["roles"] += 1
    for conn in c.request("GET", "/connections", {"name": rb.DB_CONN}):
        c.request("DELETE", f"/connections/{conn['id']}"); deleted["connection"] += 1
    if rb._STATE_PATH.is_file():
        rb._STATE_PATH.unlink()
    return {"action": "cleanup", "deleted": deleted}


TOOLS = [
    mcpbase.Tool("scenario_provision", "Развернуть весь сценарий FinFlow (API+RBAC, роли+permissions, "
                 "приложения, M2M-гранты, 30 пользователей+профиль+роли). Идемпотентно. Возвращает манифест.",
                 {"type": "object", "properties": {}, "additionalProperties": False},
                 scenario_provision, read_only=False),
    mcpbase.Tool("scenario_status", "Инвентаризация всех day20-* объектов.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, scenario_status),
    mcpbase.Tool("scenario_cleanup", "Удалить ВСЕ day20-* объекты (users/clients/apis/roles/connection).",
                 {"type": "object", "properties": {}, "additionalProperties": False},
                 scenario_cleanup, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-scenario", TOOLS, logger), logger, default_port=8810)
