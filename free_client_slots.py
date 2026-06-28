#!/usr/bin/env python3
"""Free Auth0 client slots for the Day 20 scenario (the dev tenant caps clients).

Deletes leftover NON-day20 clients EXCEPT the system ones and the management
M2M client (MCP-app / cfg.client_id). Run this yourself to authorize the deletion:

    cd /home/denis/deepseek-cli-day20 && python3 free_client_slots.py
"""
import os
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
import a0

KEEP_NAMES = {"Default App", "All Applications"}  # system clients
c = a0.client()
cfg = a0.cfg()
clients = c.request("GET", "/clients", {"per_page": 100, "fields": "client_id,name"})
print(f"clients now: {len(clients)}")
deleted = 0
for x in clients:
    name = x.get("name") or ""
    if x["client_id"] == cfg.client_id:      # MCP-app — наш управляющий M2M, НЕ удалять
        print("  keep (management):", name); continue
    if name in KEEP_NAMES or name.startswith("day20-"):
        print("  keep:", name); continue
    c.request("DELETE", f"/clients/{x['client_id']}")
    print("  DELETED:", name); deleted += 1
print(f"freed {deleted} client slots; remaining: {len(clients) - deleted}")
