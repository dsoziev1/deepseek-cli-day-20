# День 20 — Оркестрация MCP-серверов и агентов (Auth0 «FinFlow»)

Агент-**оркестратор** маршрутизирует запрос к нужному из 12 **специализированных
агентов**, каждый из которых владеет своим подмножеством инструментов **12 MCP-
серверов** вокруг Auth0. Длинный флоу проходит через инструменты с разных серверов
с корректной передачей данных. Прикладной сценарий — финансовое приложение FinFlow.

## 12 MCP-серверов (без LLM, HTTP, порты 8801–8812)

| Сервер | Порт | Назначение |
|--------|------|------------|
| api_server | 8801 | Backend API (resource servers) + скопы + `api_enable_rbac` |
| client_server | 8802 | Приложения: M2M / web (spa) / mobile (native) / regular_web |
| access_server | 8803 | Доступ M2M к API (client grants) |
| test_server | 8804 | Тест M2M токеном (scope claim) |
| docs_server | 8805 | Сохранение конфига в `client_configs/` (gitignore) |
| user_server | 8806 | Пользователи (verified email) + профиль + роли + блокировка |
| role_server | 8807 | Роли + permissions ролей (RBAC) |
| user_access_test_server | 8808 | Тест доступа пользователя: config + реальный **ROPG**-вход (permissions claim) |
| auditor_server | 8809 | Аудит: дрейф ролей, отзыв у заблокированных, снятие лишних ролей |
| scenario_server | 8810 | Массовый провижн / инвентаризация / очистка FinFlow |
| organizations_server | 8811 | B2B-организации (расширение) |
| audit_log_server | 8812 | Журнал тенанта (логи входов/permission) (расширение) |

`mcpbase.py` — общая база серверов; `a0.py` — Auth0-хелперы; `rbaclib.py` — ROPG +
пользователи; `auth0_client.py` — транспорт (429-retry, маскирование).

## Агент-оркестратор + 12 агентов

- `orchestrator.py` — LLM-**роутер**: по шагам решает, какому агенту дать какую
  подзадачу, ведёт длинный флоу, передаёт результаты (id/секреты) дальше.
- Агенты (каждый — `ChatAgent` со своим промптом и whitelist инструментов):
  **backend, frontend, m2m, users, access, auditor, scenario** + расширения
  **onboarding, offboarding, compliance, reporting, orgs**.
- `multi_mcp.py` (`MultiMCP`) — подключение ко всем 12 серверам, 59 инструментов,
  маршрутизация вызова. `chat_agent.py` — tool-loop + whitelist + статистика токенов.
- `web.py` — чат с **живой трансляцией (SSE, `/chat_stream`)**: в реальном времени
  видно выбор агента, каждый вызов инструмента MCP с ответом, **нарастающий счётчик
  токенов** и короткое пояснение шага; итог и итоговая статистика в конце. Тумблер
  **планового аудитора** (`auto_refresh.py`). Эндпоинт `/chat` (без стрима) тоже есть.

## Сценарий FinFlow (`scenario_spec.py`)

6 backend API (RBAC) · ~12 ролей с permissions · web + 2 mobile + M2M
(`delivery-puller`, `payment-status-updater`, …) · 30 пользователей по ролям
(CFO, контролёр, бухгалтеры AP/AR, аудитор, продажники, доставка, казначейство,
комплаенс, аналитик). `scenario_provision` создаёт всё идемпотентно одним кодом;
агенты оркестрируют сверху и тестируют вживую.

## Тест доступа

- **Пользователь** — гибрид: реальный вход **ROPG** (token `permissions` claim) для
  представителя роли + конфиг-проверка остальных. RBAC-permissions в токене требуют
  `api_enable_rbac` (enforce_policies + access_token_authz).
- **M2M** — `test_access`: токен client_credentials → реальные скопы.

## Аудитор

`audit_scan` (дрейф) · `audit_enforce_blocked` (заблокирован → снять все роли) ·
`audit_remove_overprivileged` (снять лишние роли). Работает **по запросу**
оркестратора И **по расписанию** (тумблер в UI).

## Запуск

```bash
pip install -r requirements.txt
cp .env.example .env     # AUTH0_* + DEEPSEEK_API_KEY

./run_servers.sh          # 12 MCP-серверов (8801–8812), логи /tmp/day20_*.log
uvicorn web:app --reload  # оркестратор: http://127.0.0.1:8000
```

Примеры запросов в чате:
- «Разверни сценарий FinFlow» (через scenario-агента).
- «Заведи сотрудника day20-newhire@finflow.example с ролью billing-accountant и проверь доступ реальным входом».
- «Создай M2M-приложение для партнёра, выдай read:orders к sales API, протестируй и задокументируй».
- «Запусти аудитора: отзови доступ у заблокированных и сними лишние роли».

## Ограничения тенанта (важно)

Dev-тенант Auth0 имеет жёсткие лимиты: ~10 resource servers и ~11 clients. Полный
сценарий близко к ним. `scenario_server.scenario_provision` **толерантен** к лимиту
(пропускает и сообщает), `scenario_cleanup` удаляет все `day20-*`. Если упёрлись —
освободите слоты (удалите лишние API/приложения) и повторите провижн (идемпотентно).

## Безопасность

`.env`, `.day20_state.json` (секрет ROPG-приложения), `client_configs/` (конфиги с
секретами) — в `.gitignore`. DELETE в транспорте разрешён (агенты/cleanup удаляют).
