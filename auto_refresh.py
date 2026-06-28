#!/usr/bin/env python3
"""Agent-side auto-refresh loop (Day 18 follow-up).

The "loop like Claude's /loop", but for a standalone app: a background timer
thread that, while enabled, periodically calls the monitor's `collect_now` tool
so the data stays fresh without the user asking. It's a setting (enabled +
interval). Claude Code's /loop re-invokes the assistant via the harness; here we
run our own thread because the agent is a plain Python process.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import sys
import threading

logger = logging.getLogger("day18.auto")
if not logger.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(asctime)s [auto] %(message)s", "%H:%M:%S"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class AutoRefresher:
    """Background loop calling `collect_now` every `interval` seconds when enabled."""

    def __init__(self, mcp, interval: int = 300, enabled: bool = True) -> None:
        self._mcp = mcp
        self.interval = max(30, int(interval))
        self.enabled = bool(enabled)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.last: dict | None = None          # summary of the latest refresh
        self.last_error: str = ""
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _refresh_once(self) -> None:
        import datetime as _dt
        try:
            out = self._mcp.call("audit_scan")
            rep = json.loads(out)
            self.last = {
                "at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "users": rep.get("users"),
                "with_issues": rep.get("with_issues"),
                "blocked_with_roles": rep.get("blocked_with_roles"),
                "over_privileged": rep.get("over_privileged"),
            }
            self.last_error = ""
            logger.info("audit scan: %s users, %s with issues",
                        self.last["users"], self.last["with_issues"])
        except Exception as e:  # noqa: BLE001 — keep the loop alive
            self.last_error = str(e)
            logger.info("audit scan failed: %s", e)

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.enabled:
                self._refresh_once()
            self._wake.wait(self.interval)
            self._wake.clear()

    def set(self, enabled: bool | None = None, interval: int | None = None) -> dict:
        if enabled is not None:
            self.enabled = bool(enabled)
        if interval is not None:
            self.interval = max(30, int(interval))
        self._wake.set()  # apply immediately (refresh now + reschedule)
        logger.info("auto-refresh setting: enabled=%s interval=%ds", self.enabled, self.interval)
        return self.status()

    def status(self) -> dict:
        return {"enabled": self.enabled, "interval": self.interval,
                "last": self.last, "last_error": self.last_error}

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
