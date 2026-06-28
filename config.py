#!/usr/bin/env python3
"""Конфигурация доступа к Auth0 Management API v2 (День 16).

Где берём учётные данные (по приоритету):
  1. Переменные окружения (.env рядом с проектом):
       AUTH0_DOMAIN, AUTH0_CLIENT_ID, AUTH0_CLIENT_SECRET
  2. Файл `auth0.settings` (тот, что дал пользователь) — парсим его формат:
       clientid: ...
       secret: ...
       auth0 domain: ...
     Путь к файлу: переменная AUTH0_SETTINGS, либо ./auth0.settings,
     либо ~/auth0.settings.

Аудитория Management API по умолчанию выводится из домена:
  https://<domain>/api/v2/

Секреты НЕ попадают в репозиторий: .env и auth0.settings в .gitignore,
публикуется только .env.example с плейсхолдерами.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv не обязателен, но желателен
    def load_dotenv(*_a, **_k):  # type: ignore
        return False


# .env ищем рядом с этим файлом, чтобы сервер работал при любом cwd
# (Claude Code запускает сервер из своего рабочего каталога).
_HERE = Path(__file__).resolve().parent
load_dotenv(_HERE / ".env")


class ConfigError(Exception):
    """Не удалось собрать учётные данные Auth0 (нет ни .env, ни settings)."""


@dataclass
class Auth0Config:
    domain: str
    client_id: str
    client_secret: str

    @property
    def audience(self) -> str:
        return f"https://{self.domain}/api/v2/"

    @property
    def token_url(self) -> str:
        return f"https://{self.domain}/oauth/token"

    @property
    def api_base(self) -> str:
        return f"https://{self.domain}/api/v2"


def _parse_settings_file(path: Path) -> dict[str, str]:
    """Разбирает файл auth0.settings в словарь {client_id, secret, domain}."""
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("http") or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip().lower()
        val = val.strip()
        if not val:
            continue
        if key == "clientid":
            out["client_id"] = val
        elif key == "secret":
            out["client_secret"] = val
        elif key in ("auth0 domain", "domain"):
            out["domain"] = val
    return out


def _settings_candidates() -> list[Path]:
    cands: list[Path] = []
    env_path = os.environ.get("AUTH0_SETTINGS")
    if env_path:
        cands.append(Path(env_path).expanduser())
    cands.append(_HERE / "auth0.settings")
    cands.append(Path.home() / "auth0.settings")
    return cands


def load_config() -> Auth0Config:
    """Собирает Auth0Config из env или файла auth0.settings. Бросает ConfigError."""
    domain = os.environ.get("AUTH0_DOMAIN", "").strip()
    client_id = os.environ.get("AUTH0_CLIENT_ID", "").strip()
    client_secret = os.environ.get("AUTH0_CLIENT_SECRET", "").strip()

    if not (domain and client_id and client_secret):
        for path in _settings_candidates():
            if path.is_file():
                data = _parse_settings_file(path)
                domain = domain or data.get("domain", "")
                client_id = client_id or data.get("client_id", "")
                client_secret = client_secret or data.get("client_secret", "")
                if domain and client_id and client_secret:
                    break

    if not (domain and client_id and client_secret):
        raise ConfigError(
            "Нет учётных данных Auth0. Задайте AUTH0_DOMAIN / AUTH0_CLIENT_ID / "
            "AUTH0_CLIENT_SECRET в .env (см. .env.example) или положите файл "
            "auth0.settings рядом с проектом."
        )

    return Auth0Config(domain=domain, client_id=client_id, client_secret=client_secret)
