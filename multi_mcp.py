#!/usr/bin/env python3
"""Multi-server MCP bridge for the Day 19 agent.

Connects to the 5 standalone MCP servers (api/clients/access/test/docs) over HTTP,
merges their tools into one function-calling list, and routes each tool call to
the server that owns it. Tolerant: if a server is down, it's skipped (its tools
are unavailable, the rest still work)."""

from __future__ import annotations

from mcp_client import SyncMCP


class MultiMCP:
    def __init__(self, servers: dict[str, str]) -> None:
        # servers: {label: url}
        self.bridges: dict[str, SyncMCP] = {}
        self.errors: dict[str, str] = {}
        self.tools: list[dict] = []          # DeepSeek function-calling format (merged)
        self.tool_specs: list[dict] = []     # {name, description, server} for the UI
        self._route: dict[str, SyncMCP] = {}
        for label, url in servers.items():
            try:
                b = SyncMCP(url=url)
            except Exception as e:  # noqa: BLE001 — keep going without this server
                self.errors[label] = str(e)
                continue
            self.bridges[label] = b
            for t in b.tools:
                name = t["function"]["name"]
                self.tools.append(t)
                self._route[name] = b
            for s in b.tool_specs:
                self.tool_specs.append({**s, "server": label})

    def call(self, name: str, arguments: dict | None = None) -> str:
        b = self._route.get(name)
        if b is None:
            raise RuntimeError(f"tool '{name}' not available (server down?)")
        return b.call(name, arguments)

    def status(self) -> dict:
        return {"connected": sorted(self.bridges), "errors": self.errors,
                "tool_count": len(self.tools)}

    def close(self) -> None:
        for b in self.bridges.values():
            try:
                b.close()
            except Exception:  # noqa: BLE001
                pass
