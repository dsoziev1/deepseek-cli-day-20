#!/usr/bin/env python3
"""FinFlow — the full financial-app scenario spec for Day 20 (single source of truth).

Everything is namespaced `day20-*` so cleanup is trivial. 6 backend APIs, ~12
roles with permission sets, 1 web + 2 mobile + 5 M2M apps, 30 users by role.
"""

from __future__ import annotations

# --- 6 backend APIs (resource servers), each with scopes -------------------
APIS = [
    {"key": "sales", "name": "day20-sales-accounting", "identifier": "https://day20-sales.api",
     "scopes": ["read:sales", "write:sales", "read:orders", "write:orders"]},
    {"key": "invoicing", "name": "day20-invoicing", "identifier": "https://day20-invoicing.api",
     "scopes": ["read:invoices", "write:invoices", "void:invoices"]},
    {"key": "payments", "name": "day20-payment-status", "identifier": "https://day20-payments.api",
     "scopes": ["read:payments", "update:payment-status", "reconcile:payments"]},
    {"key": "ledger", "name": "day20-general-ledger", "identifier": "https://day20-ledger.api",
     "scopes": ["read:gl", "post:journal", "close:period"]},
    {"key": "reporting", "name": "day20-reporting", "identifier": "https://day20-reporting.api",
     "scopes": ["read:reports", "export:reports"]},
    {"key": "delivery", "name": "day20-delivery-integration", "identifier": "https://day20-delivery.api",
     "scopes": ["read:deliveries", "update:delivery-status", "read:payments"]},
]
API_BY_KEY = {a["key"]: a for a in APIS}

# --- ~12 roles → permissions per API key -----------------------------------
ROLES = {
    "day20-cfo": {"desc": "Финансовый директор", "perms": {
        "sales": ["read:sales", "read:orders"], "invoicing": ["read:invoices"],
        "payments": ["read:payments"], "ledger": ["read:gl", "close:period"],
        "reporting": ["read:reports", "export:reports"]}},
    "day20-controller": {"desc": "Контролёр", "perms": {
        "ledger": ["read:gl", "post:journal", "close:period"], "reporting": ["read:reports"],
        "payments": ["read:payments"]}},
    "day20-billing-accountant": {"desc": "Бухгалтер по счетам", "perms": {
        "invoicing": ["read:invoices", "write:invoices", "void:invoices"],
        "payments": ["read:payments"]}},
    "day20-ap-clerk": {"desc": "Бухгалтер кредиторки (AP)", "perms": {
        "ledger": ["read:gl", "post:journal"], "payments": ["read:payments"]}},
    "day20-ar-clerk": {"desc": "Бухгалтер дебиторки (AR)", "perms": {
        "invoicing": ["read:invoices"], "payments": ["read:payments", "update:payment-status"]}},
    "day20-auditor": {"desc": "Аудитор (только чтение)", "perms": {
        "sales": ["read:sales"], "invoicing": ["read:invoices"], "payments": ["read:payments"],
        "ledger": ["read:gl"], "reporting": ["read:reports"]}},
    "day20-salesperson": {"desc": "Продажник", "perms": {
        "sales": ["read:sales", "write:sales", "read:orders", "write:orders"]}},
    "day20-sales-manager": {"desc": "Руководитель продаж", "perms": {
        "sales": ["read:sales", "write:sales", "read:orders", "write:orders"],
        "reporting": ["read:reports"]}},
    "day20-delivery-dispatch": {"desc": "Диспетчер доставки", "perms": {
        "delivery": ["read:deliveries", "update:delivery-status"]}},
    "day20-treasury": {"desc": "Казначейство", "perms": {
        "payments": ["read:payments", "reconcile:payments"], "ledger": ["read:gl"]}},
    "day20-compliance-officer": {"desc": "Комплаенс", "perms": {
        "reporting": ["read:reports"], "ledger": ["read:gl"], "invoicing": ["read:invoices"]}},
    "day20-readonly-analyst": {"desc": "Аналитик (read-only)", "perms": {
        "reporting": ["read:reports"]}},
}

# --- applications: 1 web + 2 mobile + 5 M2M --------------------------------
APPS = [
    {"name": "day20-finance-portal", "app_type": "spa", "desc": "Веб-портал финансов"},
    {"name": "day20-salesperson-mobile", "app_type": "native", "desc": "Мобильное приложение продажника"},
    {"name": "day20-delivery-driver-mobile", "app_type": "native", "desc": "Мобильное приложение водителя"},
    {"name": "day20-delivery-puller", "app_type": "non_interactive", "desc": "M2M: автономно тянет данные об оплате",
     "grant": {"api": "delivery", "scopes": ["read:payments", "read:deliveries"]}},
    {"name": "day20-payment-status-updater", "app_type": "non_interactive", "desc": "M2M: обновляет статус платежей",
     "grant": {"api": "payments", "scopes": ["update:payment-status", "read:payments"]}},
    {"name": "day20-partner-integration", "app_type": "non_interactive", "desc": "M2M: интеграция с партнёром",
     "grant": {"api": "sales", "scopes": ["read:orders"]}},
    {"name": "day20-nightly-reporting", "app_type": "non_interactive", "desc": "M2M: ночные отчёты",
     "grant": {"api": "reporting", "scopes": ["read:reports", "export:reports"]}},
]
# (day20-bank-reconciliation M2M отложен — тесный лимит clients на dev-тенанте)

# --- 30 users distributed across roles -------------------------------------
_DISTRIBUTION = {
    "cfo": 1, "controller": 1, "billing-accountant": 4, "ap-clerk": 3, "ar-clerk": 3,
    "auditor": 2, "salesperson": 8, "sales-manager": 2, "delivery-dispatch": 3,
    "treasury": 1, "compliance-officer": 1, "readonly-analyst": 1,
}
_DEPARTMENT = {
    "cfo": "Finance", "controller": "Finance", "billing-accountant": "Accounting",
    "ap-clerk": "Accounting", "ar-clerk": "Accounting", "auditor": "Audit",
    "salesperson": "Sales", "sales-manager": "Sales", "delivery-dispatch": "Logistics",
    "treasury": "Treasury", "compliance-officer": "Compliance", "readonly-analyst": "Analytics",
}


def users() -> list[dict]:
    """Expand the distribution into 30 concrete users (email, name, role, profile)."""
    out = []
    for role, n in _DISTRIBUTION.items():
        for i in range(1, n + 1):
            email = f"day20-{role}-{i}@finflow.example"
            out.append({
                "email": email,
                "name": f"{role.replace('-', ' ').title()} {i}",
                "role": role,                       # short role; full role name = day20-<role>
                "profile": {"role": role, "department": _DEPARTMENT[role],
                            "title": role.replace('-', ' ').title()},
            })
    return out


def summary() -> dict:
    return {"apis": len(APIS), "roles": len(ROLES), "apps": len(APPS),
            "m2m": sum(1 for a in APPS if a["app_type"] == "non_interactive"),
            "users": len(users())}
