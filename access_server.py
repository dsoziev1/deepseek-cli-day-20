#!/usr/bin/env python3
"""Day 19 MCP server #3 — Access (Auth0 client grants).

Gives a client access to an API with the requested scopes; can add/remove scopes
and revoke. Keyed by (client_id, api) for convenience — the grant is resolved
internally. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("access")


def _audience(api: str) -> str:
    """Resolve an API id/identifier to its audience identifier string."""
    if api.startswith("http"):
        return api
    return a0.find_api(api)["identifier"]


def _find_grant(client_id: str, audience: str) -> dict | None:
    grants = a0.client().request("GET", "/client-grants", {"client_id": client_id, "per_page": 100})
    for g in grants:
        if g.get("audience") == audience:
            return g
    return None


def access_grant(args: dict) -> dict:
    """Upsert: grant the client access to the API with the given scopes."""
    client_id = args["client_id"]
    audience = _audience(args["api"])
    scopes = list(args.get("scopes") or [])
    g = _find_grant(client_id, audience)
    if g:
        a0.client().request("PATCH", f"/client-grants/{g['id']}", body={"scope": scopes})
        action = "updated"
        gid = g["id"]
    else:
        ng = a0.client().request("POST", "/client-grants", body={
            "client_id": client_id, "audience": audience, "scope": scopes})
        action = "created"
        gid = ng["id"]
    return {"action": action, "grant_id": gid, "client_id": client_id,
            "audience": audience, "scopes": scopes}


def access_list(args: dict) -> dict:
    params = {"per_page": 100}
    if args.get("client_id"):
        params["client_id"] = args["client_id"]
    grants = a0.client().request("GET", "/client-grants", params)
    return {"count": len(grants), "grants": [
        {"grant_id": g["id"], "client_id": g["client_id"],
         "audience": g["audience"], "scopes": g.get("scope", [])} for g in grants]}


def _current(client_id: str, audience: str) -> tuple[str, set]:
    g = _find_grant(client_id, audience)
    if not g:
        raise ValueError(f"no grant for client {client_id} on {audience}")
    return g["id"], set(g.get("scope", []))


def access_add_scopes(args: dict) -> dict:
    audience = _audience(args["api"])
    gid, cur = _current(args["client_id"], audience)
    cur |= set(args["scopes"])
    a0.client().request("PATCH", f"/client-grants/{gid}", body={"scope": sorted(cur)})
    return {"grant_id": gid, "audience": audience, "scopes": sorted(cur)}


def access_remove_scopes(args: dict) -> dict:
    audience = _audience(args["api"])
    gid, cur = _current(args["client_id"], audience)
    cur -= set(args["scopes"])
    a0.client().request("PATCH", f"/client-grants/{gid}", body={"scope": sorted(cur)})
    return {"grant_id": gid, "audience": audience, "scopes": sorted(cur)}


def access_revoke(args: dict) -> dict:
    audience = _audience(args["api"])
    gid, _ = _current(args["client_id"], audience)
    a0.client().request("DELETE", f"/client-grants/{gid}")
    return {"revoked": gid, "client_id": args["client_id"], "audience": audience}


_CID = {"type": "string", "description": "client_id."}
_API = {"type": "string", "description": "API id или audience identifier."}
_SC = {"type": "array", "items": {"type": "string"}, "description": "Список скопов."}

TOOLS = [
    mcpbase.Tool("access_grant", "Выдать клиенту доступ к API с указанными скопами (создаёт или обновляет грант).",
                 {"type": "object", "properties": {"client_id": _CID, "api": _API, "scopes": _SC},
                  "required": ["client_id", "api", "scopes"], "additionalProperties": False},
                 access_grant, read_only=False),
    mcpbase.Tool("access_list", "Список грантов (опц. по client_id).",
                 {"type": "object", "properties": {"client_id": _CID}, "additionalProperties": False},
                 access_list),
    mcpbase.Tool("access_add_scopes", "Добавить скопы в грант клиента на API.",
                 {"type": "object", "properties": {"client_id": _CID, "api": _API, "scopes": _SC},
                  "required": ["client_id", "api", "scopes"], "additionalProperties": False},
                 access_add_scopes, read_only=False),
    mcpbase.Tool("access_remove_scopes", "Удалить скопы из гранта клиента на API.",
                 {"type": "object", "properties": {"client_id": _CID, "api": _API, "scopes": _SC},
                  "required": ["client_id", "api", "scopes"], "additionalProperties": False},
                 access_remove_scopes, read_only=False),
    mcpbase.Tool("access_revoke", "Снять доступ клиента к API (удалить грант).",
                 {"type": "object", "properties": {"client_id": _CID, "api": _API},
                  "required": ["client_id", "api"], "additionalProperties": False},
                 access_revoke, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-access", TOOLS, logger), logger, default_port=8803)
