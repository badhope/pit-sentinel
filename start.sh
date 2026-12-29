#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
if ! python3 -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  echo "缺少依赖，请先执行：python3 -m pip install -r requirements.txt"
  exit 1
fi
echo "基坑哨兵完整程序启动中：http://${HOST}:${PORT}"
echo "按 Ctrl+C 停止服务"
exec python3 -m uvicorn app:app --host "$HOST" --port "$PORT"