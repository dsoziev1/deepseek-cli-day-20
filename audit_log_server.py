#!/usr/bin/env python3
"""Day 20 MCP server (expansion) — Audit log (real Auth0 tenant log events).

Reads GET /logs so the auditor/reporting agents can reason over real login,
failed-login and token events. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("auditlog")


def _summarize(events: list[dict]) -> list[dict]:
    return [{"date": e.get("date"), "type": e.get("type"),
             "description": e.get("description"),
             "user": e.get("user_name") or e.get("user_id"),
             "client": e.get("client_name"), "ip": e.get("ip")} for e in events]


def logs_query(args: dict) -> dict:
    params = {"per_page": int(args.get("take", 50)), "sort": "date:-1"}
    if args.get("q"):
        params["q"] = args["q"]
    events = a0.client().request("GET", "/logs", params)
    events = events if isinstance(events, list) else []
    return {"count": len(events), "events": _summarize(events)}


def logs_login_failures(args: dict) -> dict:
    return logs_query({"q": "type:fp OR type:f", "take": args.get("take", 50)})


def logs_for_user(args: dict) -> dict:
    u = a0.find_user(args["user"])
    return logs_query({"q": f'user_id:"{u["user_id"]}"', "take": args.get("take", 50)})


TOOLS = [
    mcpbase.Tool("logs_query", "Запрос к журналу тенанта (Lucene q, напр. 'type:s', 'type:fp').",
                 {"type": "object", "properties": {"q": {"type": "string"}, "take": {"type": "integer"}},
                  "additionalProperties": False}, logs_query),
    mcpbase.Tool("logs_login_failures", "Недавние неудачные входы (fp/f).",
                 {"type": "object", "properties": {"take": {"type": "integer"}},
                  "additionalProperties": False}, logs_login_failures),
    mcpbase.Tool("logs_for_user", "Недавние события журнала по пользователю.",
                 {"type": "object", "properties": {"user": {"type": "string"}, "take": {"type": "integer"}},
                  "required": ["user"], "additionalProperties": False}, logs_for_user),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-audit-log", TOOLS, logger), logger, default_port=8812)
