#!/usr/bin/env python3
"""Transport to Auth0 Management API v2 (Day 16/17).

Responsibilities only:
  1. Obtain an M2M access token (client-credentials grant) and cache it.
  2. Send GET/POST/PATCH/PUT requests to the Management API. DELETE is forbidden.

Every HTTP exchange (request AND response, headers + body) is logged in full,
in English, with all secrets masked (see logutil): Authorization headers,
client_secret and tokens never appear in the logs. Logs go to stderr so the
stdio MCP protocol on stdout is not corrupted.
"""

from __future__ import annotations

import logging
import sys
import time

import httpx

import logutil
from config import Auth0Config

logger = logging.getLogger("auth0.mgmt")
if not logger.handlers:
    _h = logging.StreamHandler(sys.stderr)  # ВАЖНО: stderr, не stdout
    _h.setFormatter(logging.Formatter("%(asctime)s [auth0] %(message)s", "%H:%M:%S"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class Auth0Error(Exception):
    """Понятная ошибка обращения к Auth0 (токен, сеть, не-2xx ответ)."""


class Auth0Client:
    """Клиент Management API v2. Лениво получает и кэширует токен."""

    def __init__(self, cfg: Auth0Config, timeout: float = 30.0) -> None:
        self._cfg = cfg
        self._http = httpx.Client(timeout=timeout)
        self._token: str | None = None
        self._token_exp: float = 0.0  # unix-время истечения (с запасом)

    # --- token ---------------------------------------------------------------
    def _fetch_token(self) -> None:
        """Fetch a fresh M2M token (client-credentials grant). client_secret is
        sent in the body but masked in the logs."""
        body = {
            "grant_type": "client_credentials",
            "client_id": self._cfg.client_id,
            "client_secret": self._cfg.client_secret,
            "audience": self._cfg.audience,
        }
        try:
            resp = self._http.post(self._cfg.token_url, json=body)
            _log_exchange("MCP server -> Auth0 (token)", resp.request, resp)
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            detail = _safe_detail(e.response)
            raise Auth0Error(
                f"Failed to obtain Auth0 token (HTTP {e.response.status_code}): {detail}. "
                "Check that the M2M application is authorized for the Management API v2."
            ) from e
        except httpx.HTTPError as e:
            raise Auth0Error(f"Network error while obtaining token: {e}") from e

        data = resp.json()
        self._token = data["access_token"]
        # 60s safety margin so we never use a token at the edge of expiry
        self._token_exp = time.time() + int(data.get("expires_in", 3600)) - 60

    def _ensure_token(self) -> str:
        if not self._token or time.time() >= self._token_exp:
            self._fetch_token()
        assert self._token is not None
        return self._token

    # --- requests ------------------------------------------------------------
    # Day 18: the simulation scripts legitimately delete users/connections/apps,
    # so the transport allows DELETE. The MCP server itself never deletes — its
    # only mutating action is blocking suspicious users (PATCH blocked:true).
    _ALLOWED = {"GET", "POST", "PATCH", "PUT", "DELETE"}

    def request(self, method: str, path: str,
                params: dict | None = None, body: dict | None = None):
        """Send a request to the Management API. method ∈ {GET, POST, PATCH, PUT, DELETE}.

        Write methods (POST/PATCH/PUT) send `body` as JSON. The complete HTTP
        request and response are logged (headers + body), with secrets masked."""
        method = method.upper()
        if method not in self._ALLOWED:
            raise Auth0Error(f"Method {method} is not supported.")
        token = self._ensure_token()
        url = self._cfg.api_base + path
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        is_write = method != "GET"
        # Auth0 dev tenants have a low GLOBAL rate limit — retry 429 with backoff,
        # honoring Retry-After / X-RateLimit-Reset.
        for attempt in range(6):
            try:
                resp = self._http.request(
                    method, url, params=clean,
                    json=body if is_write else None,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.HTTPError as e:
                logger.info("xxx NETWORK ERROR on %s %s: %s", method, path, e)
                raise Auth0Error(f"Network error on {method} {path}: {e}") from e
            if resp.status_code == 429 and attempt < 5:
                wait = _retry_after(resp)
                logger.info("429 rate-limited on %s %s — waiting %.1fs (attempt %d)",
                            method, path, wait, attempt + 1)
                time.sleep(wait)
                continue
            break
        _log_exchange("MCP server -> Auth0 API", resp.request, resp)
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            detail = _safe_detail(e.response)
            raise Auth0Error(f"Auth0 returned HTTP {e.response.status_code} on {method} {path}: {detail}") from e

        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text}

    def get(self, path: str, params: dict | None = None):
        """GET wrapper over request (backward compatibility)."""
        return self.request("GET", path, params=params)

    def close(self) -> None:
        self._http.close()


def _retry_after(resp: httpx.Response) -> float:
    """Seconds to wait before retrying a 429, from Retry-After or X-RateLimit-Reset."""
    ra = resp.headers.get("retry-after")
    if ra:
        try:
            return min(30.0, max(1.0, float(ra)))
        except ValueError:
            pass
    reset = resp.headers.get("x-ratelimit-reset")
    if reset:
        try:
            return min(30.0, max(1.0, float(reset) - time.time()))
        except ValueError:
            pass
    return 2.0


def _log_exchange(label: str, req: httpx.Request, resp: httpx.Response) -> None:
    """Log the FULL HTTP request and response (headers + body), secrets masked."""
    req_body = req.content  # bytes actually sent (token body / write body)
    logger.info(
        "\n>>>>>>>>>>>>>>>> HTTP REQUEST  [%s] >>>>>>>>>>>>>>>>\n"
        "%s %s\nHeaders:\n%s\nBody:\n%s\n"
        "<<<<<<<<<<<<<<<< HTTP RESPONSE [Auth0 API -> MCP server] <<<<<<<<<<<<<<<<\n"
        "HTTP %s %s\nHeaders:\n%s\nBody:\n%s\n"
        "================================================================",
        label,
        req.method, str(req.url),
        logutil.format_headers(req.headers),
        logutil.format_body(req_body),
        resp.status_code, resp.reason_phrase,
        logutil.format_headers(resp.headers),
        logutil.format_body(resp.text),
    )


def _safe_detail(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return data.get("error_description") or data.get("message") or str(data)
        return str(data)
    except ValueError:
        return (resp.text or "")[:300] or "(empty body)"
