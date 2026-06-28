#!/usr/bin/env python3
"""Day 20 MCP server #2 — Applications (web / mobile / M2M).

Creates Auth0 clients of any app type and returns ids (+ secret for confidential
clients); reads, updates, rotates secret and deletes. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("clients")

# grant types + auth method per app type
_APP = {
    "non_interactive": (["client_credentials"], None),                         # M2M
    "regular_web":     (["authorization_code", "refresh_token", "client_credentials"], None),
    "spa":             (["authorization_code", "refresh_token"], "none"),       # web SPA (public, PKCE)
    "native":          (["authorization_code", "refresh_token"], "none"),       # mobile (public, PKCE)
}


def client_create(args: dict) -> dict:
    app_type = args.get("app_type", "non_interactive")
    if app_type not in _APP:
        return {"error": f"app_type must be one of {sorted(_APP)}"}
    grants, auth_method = _APP[app_type]
    body = {"name": args["name"], "app_type": app_type, "grant_types": grants,
            "description": args.get("description", f"Day20 {app_type} app")}
    if args.get("callbacks"):
        body["callbacks"] = args["callbacks"]
    if auth_method:
        body["token_endpoint_auth_method"] = auth_method
    c = a0.client().request("POST", "/clients", body=body)
    out = {"client_id": c["client_id"], "name": c["name"], "app_type": c["app_type"]}
    if c.get("client_secret"):   # only confidential apps return a usable secret
        out["client_secret"] = c["client_secret"]
    else:
        out["public_client"] = True
    return out


def client_list(args: dict) -> dict:
    params = {"per_page": 100, "fields": "client_id,name,app_type"}
    if args.get("app_type"):
        params["app_type"] = args["app_type"]
    clients = a0.client().request("GET", "/clients", params)
    # drop the global/system "All Applications" client
    clients = [c for c in clients if c.get("app_type")]
    return {"count": len(clients), "clients": clients}


def client_get(args: dict) -> dict:
    c = a0.client().request("GET", f"/clients/{args['client_id']}",
                            {"fields": "client_id,name,app_type,client_secret,description"})
    return c


def client_update(args: dict) -> dict:
    a0.client().request("PATCH", f"/clients/{args['client_id']}", body=args.get("fields") or {})
    return client_get({"client_id": args["client_id"]})


def client_rotate_secret(args: dict) -> dict:
    c = a0.client().request("POST", f"/clients/{args['client_id']}/rotate-secret")
    return {"client_id": c["client_id"], "client_secret": c["client_secret"],
            "rotated": True}


def client_delete(args: dict) -> dict:
    a0.client().request("DELETE", f"/clients/{args['client_id']}")
    return {"deleted": args["client_id"]}


_CID = {"type": "string", "description": "client_id приложения."}

TOOLS = [
    mcpbase.Tool("client_create",
                 "Создать приложение (app_type: non_interactive=M2M, spa=web, native=mobile, "
                 "regular_web). Возвращает client_id и (для confidential) client_secret.",
                 {"type": "object", "properties": {"name": {"type": "string"},
                  "app_type": {"type": "string", "enum": ["non_interactive", "spa", "native", "regular_web"]},
                  "callbacks": {"type": "array", "items": {"type": "string"}},
                  "description": {"type": "string"}}, "required": ["name"],
                  "additionalProperties": False}, client_create, read_only=False),
    mcpbase.Tool("client_list", "Список приложений (опц. фильтр по app_type).",
                 {"type": "object", "properties": {"app_type": {"type": "string"}},
                  "additionalProperties": False}, client_list),
    mcpbase.Tool("client_get", "Получить клиента по client_id (включая client_secret).",
                 {"type": "object", "properties": {"client_id": _CID}, "required": ["client_id"],
                  "additionalProperties": False}, client_get),
    mcpbase.Tool("client_update", "Обновить поля клиента (name, description, ...).",
                 {"type": "object", "properties": {"client_id": _CID, "fields": {"type": "object"}},
                  "required": ["client_id", "fields"], "additionalProperties": False},
                 client_update, read_only=False),
    mcpbase.Tool("client_rotate_secret", "Сменить (rotate) client_secret; возвращает новый секрет.",
                 {"type": "object", "properties": {"client_id": _CID}, "required": ["client_id"],
                  "additionalProperties": False}, client_rotate_secret, read_only=False),
    mcpbase.Tool("client_delete", "Удалить клиента.",
                 {"type": "object", "properties": {"client_id": _CID}, "required": ["client_id"],
                  "additionalProperties": False}, client_delete, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-clients", TOOLS, logger), logger, default_port=8802)
