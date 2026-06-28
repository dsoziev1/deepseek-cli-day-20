#!/usr/bin/env python3
"""Day 19 MCP server #5 — Documentation / saveToFile.

Builds a configuration document for a client+API (API description, client,
scopes, how to get a token from Auth0, an example token with what to watch for)
and saves it as a file in a LOCAL folder that is gitignored (it holds client
secrets). Pure code, no LLM.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

import a0
import mcpbase

logger = mcpbase.make_logger("docs")

_DIR = Path(__file__).resolve().parent / "client_configs"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:60]


def doc_save_config(args: dict) -> dict:
    client_id = args["client_id"]
    client_secret = args["client_secret"]
    api = a0.find_api(args["api"])
    audience = api["identifier"]
    all_scopes = [s["value"] for s in api.get("scopes", [])]

    c = a0.client()
    client = c.request("GET", f"/clients/{client_id}", {"fields": "client_id,name,app_type"})
    grants = c.request("GET", "/client-grants", {"client_id": client_id, "per_page": 100})
    grant = next((g for g in grants if g.get("audience") == audience), None)
    granted = sorted(grant.get("scope", []) if grant else [])

    # live token example (decoded) so the doc reflects the CURRENT config
    token_block = ""
    try:
        tok = a0.get_token(client_id, client_secret, audience)
        claims = a0.decode_jwt(tok["access_token"])
        at = tok["access_token"]
        token_block = (
            f"- token_type: `{tok.get('token_type')}`, expires_in: `{tok.get('expires_in')}` сек\n"
            f"- пример access_token (обрезан): `{at[:28]}…{at[-12:]}`\n"
            f"- claims: `aud`={claims.get('aud')}, `iss`={claims.get('iss')}, "
            f"`gty`={claims.get('gty')}, `exp`={claims.get('exp')}\n"
            f"- **scope в токене** (фактически выдано): `{claims.get('scope','')}`\n")
    except Exception as e:  # noqa: BLE001
        token_block = f"- ⚠ токен не получен: {e}\n"

    domain = a0.cfg().domain
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    md = f"""# Конфигурация клиента — {client.get('name')} → {api.get('name')}

_Сгенерировано: {now}_

## API (Resource Server)
- **name:** {api.get('name')}
- **identifier (audience):** `{audience}`
- **все скопы API ({len(all_scopes)}):** {', '.join(f'`{s}`' for s in all_scopes) or '—'}

## Клиент (M2M)
- **name:** {client.get('name')}
- **client_id:** `{client_id}`
- **client_secret:** `{client_secret}`
- **app_type:** {client.get('app_type')}

## Выданный доступ (грант)
- **запрошенные/выданные скопы ({len(granted)}):** {', '.join(f'`{s}`' for s in granted) or '—'}

## Как получить токен от Auth0 для этого API
```bash
curl --request POST \\
  --url https://{domain}/oauth/token \\
  --header 'content-type: application/json' \\
  --data '{{
    "grant_type": "client_credentials",
    "client_id": "{client_id}",
    "client_secret": "<СЕКРЕТ>",
    "audience": "{audience}"
  }}'
```

## Пример токена и на что обратить внимание
{token_block}
**Проверяйте:** `aud` должен совпадать с identifier API; `scope` — это реально
выданные скопы (если меньше запрошенного — проверьте грант и скопы API); `exp` —
срок жизни (по умолчанию 24ч у M2M); `iss` — ваш домен Auth0; подпись RS256.
Если `scope` пустой/неполный — клиент не получит доступ к части эндпоинтов.
"""

    _DIR.mkdir(exist_ok=True)
    fname = f"{_safe(client.get('name') or client_id)}__{_safe(api.get('name') or 'api')}.md"
    path = _DIR / fname
    path.write_text(md, encoding="utf-8")
    return {"saved": True, "file": str(path), "bytes": len(md.encode()),
            "folder": str(_DIR), "note": "Папка client_configs/ в .gitignore (содержит секреты)."}


def doc_list(args: dict) -> dict:
    if not _DIR.is_dir():
        return {"folder": str(_DIR), "files": []}
    files = [{"file": p.name, "bytes": p.stat().st_size} for p in sorted(_DIR.glob("*.md"))]
    return {"folder": str(_DIR), "count": len(files), "files": files}


_CID = {"type": "string", "description": "client_id."}
_SEC = {"type": "string", "description": "client_secret."}
_API = {"type": "string", "description": "API id или audience identifier."}

TOOLS = [
    mcpbase.Tool("doc_save_config",
                 "Собрать и СОХРАНИТЬ файл-конфиг (API, клиент, скопы, как получить токен, пример "
                 "токена) в локальную папку client_configs/ (в .gitignore). Данные берутся свежими из Auth0.",
                 {"type": "object", "properties": {"client_id": _CID, "client_secret": _SEC, "api": _API},
                  "required": ["client_id", "client_secret", "api"], "additionalProperties": False},
                 doc_save_config, read_only=False),
    mcpbase.Tool("doc_list", "Список сохранённых файлов-конфигов.",
                 {"type": "object", "properties": {}, "additionalProperties": False}, doc_list),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-docs", TOOLS, logger), logger, default_port=8805)
