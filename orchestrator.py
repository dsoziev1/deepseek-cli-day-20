#!/usr/bin/env python3
"""Day 20 — Orchestrator agent + specialist agents.

An LLM ROUTER picks, step by step, which specialist agent should handle the next
part of the request and what its subtask is. Each specialist is a ChatAgent with
its OWN system prompt and its OWN subset of the 12 MCP servers' tools (whitelist
by tool-name prefix). Long flows span several agents/servers; results of earlier
steps are fed forward so ids/secrets pass between agents. No state machine —
routing is purely semantic, like day-15's Orchestrator.judge.
"""

from __future__ import annotations

import json

from chat_agent import ChatAgent
from llm_client import LLMClient

# agent_id -> (capability description, allowed tool prefixes)
AGENTS: dict[str, tuple[str, list[str]]] = {
    "backend":     ("Backend API (resource servers) и их скопы; включение RBAC.", ["api_"]),
    "frontend":    ("Веб (spa) и мобильные (native) приложения.", ["client_"]),
    "m2m":         ("M2M-приложения, гранты доступа к API, тест доступа M2M токеном, документация.",
                    ["client_", "access_", "test_", "doc_"]),
    "users":       ("Пользователи: создание (verified email), профиль, назначение/снятие ролей, блокировка.",
                    ["user_"]),
    "access":      ("Роли и их permissions, гранты, тест доступа пользователя (config + реальный ROPG).",
                    ["role_", "access_", "user_access_", "ropg_", "user_assign_roles", "user_remove_roles"]),
    "auditor":     ("Аудит: дрейф ролей, отзыв доступа у заблокированных, снятие лишних ролей, журнал.",
                    ["audit_", "logs_", "user_", "role_"]),
    "scenario":    ("Массовый провижн/инвентаризация/очистка всего сценария FinFlow.", ["scenario_"]),
    # --- extra agents (composed flows) ---
    "onboarding":  ("Онбординг сотрудника: создать пользователя+профиль+роль и проверить доступ.",
                    ["user_", "role_", "user_access_", "ropg_", "scenario_"]),
    "offboarding": ("Оффбординг: заблокировать пользователя и отозвать ВЕСЬ доступ, проверить.",
                    ["user_", "audit_", "user_access_"]),
    "compliance":  ("Комплаенс / least-privilege ревью: сверка permissions ролей с эталоном, дрейф.",
                    ["audit_", "role_", "user_", "logs_"]),
    "reporting":   ("Отчётность по доступу и событиям (журнал логинов/permission).",
                    ["logs_", "audit_", "user_", "role_", "scenario_"]),
    "orgs":        ("B2B организации-партнёры.", ["org_"]),
}

_SPECIALIST_SYSTEM = (
    "Ты — специализированный агент: {caps}\n"
    "Выполни поставленную подзадачу МАКСИМАЛЬНО ПОЛНО и автономно своими "
    "инструментами, без лишних вопросов. Если данных не хватает — выбери разумные "
    "значения сам. ВАЖНО: перечитывай актуальное состояние из Auth0 (read-инструменты), "
    "не опирайся на устаревшее. В ответе кратко изложи результат и ОБЯЗАТЕЛЬНО укажи "
    "ключевые id/identifier/секреты, которые понадобятся следующим шагам."
)

_ROUTER_SYSTEM = (
    "Ты — ОРКЕСТРАТОР доступом Auth0 (финприложение FinFlow). Тебе доступны агенты:\n{catalog}\n\n"
    "Дан запрос пользователя и сводка уже выполненных шагов. Реши СЛЕДУЮЩИЙ шаг: какому "
    "агенту дать какую КОНКРЕТНУЮ подзадачу, или что задача полностью выполнена. Веди по "
    "ОДНОМУ шагу, учитывая результаты предыдущих шагов (в т.ч. созданные id/секреты). "
    "Верни СТРОГО JSON без пояснений: "
    '{{"agent": "<id агента или null>", "task": "<инструкция агенту на русском>", '
    '"done": <true|false>, "reason": "<очень кратко почему>"}}. '
    "done=true только когда весь запрос выполнен."
)

MAX_STEPS = 8


def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if "```" in t[3:] else t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        t = t[i:j + 1]
    return json.loads(t)


class Orchestrator:
    def __init__(self, client: LLMClient, mcp, model: str = "deepseek-chat") -> None:
        self._client = client
        self._mcp = mcp
        self.model = model
        self.specialists = {
            aid: ChatAgent(client, mcp, model=model, allowed_prefixes=prefixes,
                           system=_SPECIALIST_SYSTEM.format(caps=caps), max_tool_loops=14)
            for aid, (caps, prefixes) in AGENTS.items()}
        self._catalog = "\n".join(f"  • {aid}: {caps}" for aid, (caps, _) in AGENTS.items())
        self._cum = {"prompt": 0, "completion": 0, "requests": 0}

    def _route(self, user_text: str, steps: list[dict]) -> tuple[dict, dict]:
        done_summary = "\n".join(
            f"  шаг {i+1}: агент {s['agent']} → {s['reply'][:200]}" for i, s in enumerate(steps)) or "  (пока ничего)"
        msgs = [
            {"role": "system", "content": _ROUTER_SYSTEM.format(catalog=self._catalog)},
            {"role": "user", "content": f"ЗАПРОС ПОЛЬЗОВАТЕЛЯ:\n{user_text}\n\nВЫПОЛНЕННЫЕ ШАГИ:\n{done_summary}\n\nСледующий шаг (JSON):"},
        ]
        r = self._client.chat(msgs, model=self.model, temperature=0.1)
        u = r.usage or {}
        usage = {"prompt": int(u.get("prompt_tokens", 0)), "completion": int(u.get("completion_tokens", 0))}
        try:
            decision = _parse_json(r.content)
        except Exception:  # noqa: BLE001
            decision = {"agent": None, "done": True, "reason": "router parse error", "task": ""}
        return decision, usage

    def handle(self, user_text: str, on_event=None) -> dict:
        """Run the orchestration. If `on_event(ev)` is given, events are emitted
        LIVE for real-time UI: router picks, per-agent tool calls, token usage."""
        def emit(ev):
            if on_event:
                try:
                    on_event(ev)
                except Exception:  # noqa: BLE001
                    pass

        steps: list[dict] = []
        turn = {"prompt": 0, "completion": 0, "requests": 0}

        def add_usage(p, c, n):
            turn["prompt"] += p; turn["completion"] += c; turn["requests"] += n

        last_results = ""   # context fed forward (ids/secrets from prior steps)
        for _ in range(MAX_STEPS):
            emit({"type": "router", "note": "Оркестратор выбирает следующего агента…"})
            decision, ru = self._route(user_text, steps)
            add_usage(ru["prompt"], ru["completion"], 1)
            emit({"type": "llm", "who": "router", "prompt": ru["prompt"], "completion": ru["completion"]})
            aid = decision.get("agent")
            if decision.get("done") or not aid or aid not in self.specialists:
                emit({"type": "router_done", "note": decision.get("reason", "Задача выполнена.")})
                break
            task = decision.get("task") or user_text
            emit({"type": "route", "agent": aid, "reason": decision.get("reason", ""), "task": task,
                  "note": f"Передаю агенту «{aid}»: {task[:120]}"})
            ctx = f"{task}\n\nКОНТЕКСТ ПРЕДЫДУЩИХ ШАГОВ (используй id/секреты отсюда):\n{last_results}" if last_results else task
            res = self.specialists[aid].ask(ctx, on_event=lambda ev, a=aid: emit({**ev, "agent": a}))
            tu = res.get("usage", {}).get("turn", {})
            add_usage(tu.get("prompt", 0), tu.get("completion", 0), tu.get("requests", 0))
            step = {"agent": aid, "task": task, "reason": decision.get("reason", ""),
                    "reply": res["reply"], "tool_calls": res["tool_calls"]}
            steps.append(step)
            emit({"type": "step", "agent": aid, "reply": res["reply"],
                  "note": f"Агент «{aid}» завершил шаг."})
            last_results = (last_results + "\n\n" + f"[{aid}] {res['reply']}")[-4000:]

        emit({"type": "summary_start", "note": "Оркестратор формирует итог…"})
        # final summary (one LLM call)
        summary_msgs = [
            {"role": "system", "content": "Ты — оркестратор. Кратко по-русски подведи итог: что выполнено по запросу пользователя, по шагам, с ключевыми результатами (созданные API/приложения/роли/пользователи, итоги тестов доступа). Без воды."},
            {"role": "user", "content": f"Запрос: {user_text}\n\nШаги:\n" + "\n".join(
                f"{i+1}. {s['agent']}: {s['reply'][:400]}" for i, s in enumerate(steps))},
        ]
        fr = self._client.chat(summary_msgs, model=self.model, temperature=0.2)
        fu = fr.usage or {}
        add_usage(int(fu.get("prompt_tokens", 0)), int(fu.get("completion_tokens", 0)), 1)
        emit({"type": "llm", "who": "summary",
              "prompt": int(fu.get("prompt_tokens", 0)), "completion": int(fu.get("completion_tokens", 0))})

        for k in turn:
            self._cum[k] += turn[k]
        result = {
            "final": fr.content,
            "steps": [{"agent": s["agent"], "task": s["task"], "reason": s["reason"],
                       "reply": s["reply"], "tool_calls": s["tool_calls"]} for s in steps],
            "usage": {"turn": {**turn, "total": turn["prompt"] + turn["completion"]},
                      "session": {**self._cum, "total": self._cum["prompt"] + self._cum["completion"]}},
        }
        emit({"type": "final", "final": result["final"], "usage": result["usage"]})
        return result
