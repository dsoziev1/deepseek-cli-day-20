#!/usr/bin/env python3
"""Day 19 MCP server #4 — Access testing.

Verifies which scopes a client ACTUALLY gets by requesting an access token and
inspecting the token's `scope` claim (testing, NOT reading Auth0 config). Checks
every scope of the API and reports ON/off, and whether the result matches the
original request. Pure code, no LLM.
"""

from __future__ import annotations

import a0
import mcpbase

logger = mcpbase.make_logger("test")


def test_access(args: dict) -> dict:
    client_id = args["client_id"]
    client_secret = args["client_secret"]
    api = a0.find_api(args["api"])
    audience = api["identifier"]
    all_scopes = [s["value"] for s in api.get("scopes", [])]

    # config side (for comparison only): what the grant says was requested
    grants = a0.client().request("GET", "/client-grants", {"client_id": client_id, "per_page": 100})
    grant = next((g for g in grants if g.get("audience") == audience), None)
    requested = args.get("requested") or (grant.get("scope") if grant else [])

    # TEST: request a real token and read its scope claim
    try:
        tok = a0.get_token(client_id, client_secret, audience)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "audience": audience,
                "hint": "Нет гранта на этот API или неверный секрет — токен не выдан."}
    granted = set(a0.token_scopes(tok["access_token"]))

    per_scope = [{"scope": s, "enabled": s in granted} for s in all_scopes]
    return {
        "ok": True,
        "audience": audience,
        "tested_via": "access_token scope claim (not config)",
        "all_scopes_count": len(all_scopes),
        "enabled_count": sum(1 for p in per_scope if p["enabled"]),
        "token_scopes": sorted(granted),
        "requested_scopes": sorted(requested),
        "matches_request": set(granted) == set(requested),
        "extra_in_token": sorted(granted - set(requested)),
        "missing_from_token": sorted(set(requested) - granted),
        "per_scope": per_scope,
    }


def test_get_token(args: dict) -> dict:
    api = a0.find_api(args["api"])
    tok = a0.get_token(args["client_id"], args["client_secret"], api["identifier"])
    claims = a0.decode_jwt(tok["access_token"])
    at = tok["access_token"]
    return {
        "audience": api["identifier"],
        "token_type": tok.get("token_type"),
        "expires_in": tok.get("expires_in"),
        "scope_claim": claims.get("scope", ""),
        "claims": {k: claims.get(k) for k in ("iss", "aud", "azp", "scope", "iat", "exp", "gty")},
        "access_token_preview": at[:24] + "…" + at[-12:],
        "notes": "На что обратить внимание: aud == identifier API; scope == выданные скопы; "
                 "exp/iat — срок жизни; iss — ваш домен Auth0; gty=client-credentials; "
                 "алгоритм подписи RS256 (заголовок JWT).",
    }


_CID = {"type": "string", "description": "client_id."}
_SEC = {"type": "string", "description": "client_secret."}
_API = {"type": "string", "description": "API id или audience identifier."}

TOOLS = [
    mcpbase.Tool("test_access",
                 "Протестировать доступ: получить токен и проверить по claim scope, какие скопы API "
                 "реально включены (а не по конфигу). Сверяет с изначальным запросом (грантом).",
                 {"type": "object", "properties": {"client_id": _CID, "client_secret": _SEC, "api": _API,
                  "requested": {"type": "array", "items": {"type": "string"}}},
                  "required": ["client_id", "client_secret", "api"], "additionalProperties": False},
                 test_access),
    mcpbase.Tool("test_get_token",
                 "Получить токен для API и показать его claims (пример токена + на что обратить внимание).",
                 {"type": "object", "properties": {"client_id": _CID, "client_secret": _SEC, "api": _API},
                  "required": ["client_id", "client_secret", "api"], "additionalProperties": False},
                 test_get_token),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-test", TOOLS, logger), logger, default_port=8804)
