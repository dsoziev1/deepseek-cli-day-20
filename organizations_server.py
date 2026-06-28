#!/usr/bin/env python3
"""Day 20 MCP server (expansion) — Organizations (B2B partner tenants)."""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("orgs")


def _find_org(id_or_name: str) -> dict:
    if id_or_name.startswith("org_"):
        return a0.client().request("GET", f"/organizations/{id_or_name}")
    orgs = a0.client().request("GET", "/organizations", {"per_page": 100})
    for o in orgs:
        if o.get("name") == id_or_name:
            return o
    raise ValueError(f"organization not found: {id_or_name}")


def org_create(args: dict) -> dict:
    o = a0.client().request("POST", "/organizations", body={
        "name": args["name"], "display_name": args.get("display_name") or args["name"]})
    return {"id": o["id"], "name": o["name"], "display_name": o.get("display_name")}


def org_list(args: dict) -> dict:
    orgs = a0.client().request("GET", "/organizations", {"per_page": 100})
    return {"count": len(orgs), "organizations": [
        {"id": o["id"], "name": o["name"], "display_name": o.get("display_name")} for o in orgs]}


def org_add_member(args: dict) -> dict:
    o = _find_org(args["org"])
    u = a0.find_user(args["user"])
    a0.client().request("POST", f"/organizations/{o['id']}/members", body={"members": [u["user_id"]]})
    return {"org": o["name"], "added": u.get("email")}


def org_enable_connection(args: dict) -> dict:
    o = _find_org(args["org"])
    conns = a0.client().request("GET", "/connections", {"name": args["connection"]})
    if not conns:
        raise ValueError(f"connection not found: {args['connection']}")
    a0.client().request("POST", f"/organizations/{o['id']}/enabled_connections",
                        body={"connection_id": conns[0]["id"], "assign_membership_on_login": True})
    return {"org": o["name"], "enabled_connection": args["connection"]}


def org_delete(args: dict) -> dict:
    o = _find_org(args["org"])
    a0.client().request("DELETE", f"/organizations/{o['id']}")
    return {"deleted": o["id"], "name": o["name"]}


_ORG = {"type": "string", "description": "имя организации или id (org_...)."}

TOOLS = [
    mcpbase.Tool("org_create", "Создать организацию (B2B-партнёр).",
                 {"type": "object", "properties": {"name": {"type": "string"}, "display_name": {"type": "string"}},
                  "required": ["name"], "additionalProperties": False}, org_create, read_only=False),
    mcpbase.Tool("org_list", "Список организаций.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, org_list),
    mcpbase.Tool("org_add_member", "Добавить пользователя в организацию.",
                 {"type": "object", "properties": {"org": _ORG, "user": {"type": "string"}},
                  "required": ["org", "user"], "additionalProperties": False}, org_add_member, read_only=False),
    mcpbase.Tool("org_enable_connection", "Включить connection для организации.",
                 {"type": "object", "properties": {"org": _ORG, "connection": {"type": "string"}},
                  "required": ["org", "connection"], "additionalProperties": False}, org_enable_connection, read_only=False),
    mcpbase.Tool("org_delete", "Удалить организацию.",
                 {"type": "object", "properties": {"org": _ORG}, "required": ["org"],
                  "additionalProperties": False}, org_delete, read_only=False),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-orgs", TOOLS, logger), logger, default_port=8811)
