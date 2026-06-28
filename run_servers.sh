#!/usr/bin/env bash
# Запуск 12 MCP-серверов дня 20 (HTTP). Логи — в /tmp/day20_<name>.log
cd "$(dirname "$0")"
SERVERS=(api_server:8801 client_server:8802 access_server:8803 test_server:8804 docs_server:8805 \
         user_server:8806 role_server:8807 user_access_test_server:8808 auditor_server:8809 \
         scenario_server:8810 organizations_server:8811 audit_log_server:8812)
for sp in "${SERVERS[@]}"; do fuser -k "${sp##*:}/tcp" 2>/dev/null; done
sleep 1
for sp in "${SERVERS[@]}"; do
  name="${sp%%:*}"; port="${sp##*:}"
  PYTHONDONTWRITEBYTECODE=1 python3 "$name.py" --http --port "$port" >/tmp/day20_$name.log 2>&1 &
done
echo "Ждём готовности..."; sleep 4
for sp in "${SERVERS[@]}"; do
  port="${sp##*:}"
  curl -s -o /dev/null "http://127.0.0.1:$port/mcp" && echo "  :$port ${sp%%:*} ok" || echo "  :$port ${sp%%:*} NOT ready"
done
