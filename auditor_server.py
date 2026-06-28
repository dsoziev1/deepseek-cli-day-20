#!/usr/bin/env python3
"""Day 20 MCP server — Auditor.

Checks that users hold access matching their role (app_metadata.role → expected
role `day20-<role>`); flags drift; enforces: blocked users lose all roles;
over-privileged users lose extra roles. Pure code, no LLM. Used on request by the
orchestrator AND on a schedule (AutoRefresher → audit_scan).
"""

from __future__ import annotations

import a0
import mcpbase
import rbaclib as rb

logger = mcpbase.make_logger("auditor")


def _expected_role(profile: dict) -> str | None:
    role = (profile or {}).get("role")
    return f"day20-{role}" if role else None


def _scan() -> list[dict]:
    c = a0.client()
    rows = []
    for u in rb.list_users(c):
        roles = rb.user_roles(c, u["user_id"])
        names = [r["name"] for r in roles]
        expected = _expected_role(u.get("app_metadata") or {})
        blocked = u.get("blocked", False)
        extra = [n for n in names if expected and n != expected]
        missing = ([expected] if expected and expected not in names else [])
        issues = []
        if blocked and names:
            issues.append("blocked-but-has-roles")
        if extra:
            issues.append("over-privileged")
        if missing:
            issues.append("missing-expected-role")
        rows.append({"user_id": u["user_id"], "email": u.get("email"), "blocked": blocked,
                     "profile_role": (u.get("app_metadata") or {}).get("role"),
                     "expected_role": expected, "actual_roles": names,
                     "extra_roles": extra, "missing_roles": missing, "issues": issues,
                     "_role_ids": {r["name"]: r["id"] for r in roles}})
    return rows


def audit_scan(args: dict) -> dict:
    rows = _scan()
    for r in rows:
        r.pop("_role_ids", None)
    issues = [r for r in rows if r["issues"]]
    return {"users": len(rows), "with_issues": len(issues),
            "blocked_with_roles": sum(1 for r in rows if "blocked-but-has-roles" in r["issues"]),
            "over_privileged": sum(1 for r in rows if "over-privileged" in r["issues"]),
            "report": rows}


def audit_enforce_blocked(args: dict) -> dict:
    c = a0.client()
    revoked = []
    for r in _scan():
        if r["blocked"] and r["actual_roles"]:
            ids = list(r["_role_ids"].values())
            rb.remove_roles(c, r["user_id"], ids)
            revoked.append({"email": r["email"], "removed_roles": r["actual_roles"]})
    return {"action": "enforce_blocked", "affected": len(revoked), "revoked": revoked}


def audit_remove_overprivileged(args: dict) -> dict:
    c = a0.client()
    fixed = []
    for r in _scan():
        if r["extra_roles"] and not r["blocked"]:
            ids = [r["_role_ids"][n] for n in r["extra_roles"]]
            rb.remove_roles(c, r["user_id"], ids)
            fixed.append({"email": r["email"], "removed_roles": r["extra_roles"],
                          "kept": r["expected_role"]})
    return {"action": "remove_overprivileged", "affected": len(fixed), "fixed": fixed}


def audit_role_drift(args: dict) -> dict:
    """Compare a role's actual permissions to an expected list (if provided)."""
    r = a0.find_role(args["role"])
    perms = a0.client().request("GET", f"/roles/{r['id']}/permissions", {"per_page": 100})
    actual = sorted(p["permission_name"] for p in perms)
    expected = sorted(args.get("expected") or [])
    out = {"role": r["name"], "actual_permissions": actual}
    if expected:
        out.update({"expected_permissions": expected,
                    "extra": sorted(set(actual) - set(expected)),
                    "missing": sorted(set(expected) - set(actual)),
                    "matches": actual == expected})
    return out


TOOLS = [
    mcpbase.Tool("audit_scan", "Аудит: для каждого пользователя сверить роли с ожидаемой по профилю; "
                 "вернуть отчёт о дрейфе (заблокирован-но-с-ролями / over-privileged / нет нужной роли).",
                 {"type": "object", "properties": {}, "additionalProperties": False}, audit_scan),
    mcpbase.Tool("audit_enforce_blocked", "Отозвать ВСЕ роли у заблокированных пользователей.",
                 {"type": "object", "properties": {}, "additionalProperties": False},
                 audit_enforce_blocked, read_only=False),
    mcpbase.Tool("audit_remove_overprivileged", "Снять у пользователей роли сверх ожидаемой по профилю.",
                 {"type": "object", "properties": {}, "additionalProperties": False},
                 audit_remove_overprivileged, read_only=False),
    mcpbase.Tool("audit_role_drift", "Сверить permissions роли с ожидаемым набором.",
                 {"type": "object", "properties": {"role": {"type": "string"},
                  "expected": {"type": "array", "items": {"type": "string"}}},
                  "required": ["role"], "additionalProperties": False}, audit_role_drift),
]

if __name__ == "__main__":
    mcpbase.run(mcpbase.build_server("auth0-auditor", TOOLS, logger), logger, default_port=8809)
