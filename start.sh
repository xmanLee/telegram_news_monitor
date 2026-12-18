#!/bin/bash
# 先停掉本项目已有进程，再启动收件箱。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PORT=8787
if [[ -f .env ]]; then
  parsed="$(grep -E '^WEB_PORT=' .env | tail -1 | cut -d= -f2- | tr -d ' \"'\''')"
  if [[ -n "$parsed" ]]; then
    PORT="$parsed"
  fi
fi

is_this_app() {
  local cmd="$1"
  [[ "$cmd" == *cursor-agent* || "$cmd" == *start.sh* ]] && return 1
  [[ "$cmd" == *bin/telegram-news-monitor* || "$cmd" == *telegram-news-monitor-desktop* || "$cmd" == *telegram_news_monitor.main* || "$cmd" == *telegram_news_monitor.desktop* || "$cmd" == *-m\ telegram_news_monitor* ]]
}

stop_pid() {
  local pid="$1"
  kill "$pid" 2>/dev/null || true
}

echo "停止已有进程（端口 ${PORT}）…"
pids=""
if command -v lsof >/dev/null 2>&1; then
  pids="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
fi
while IFS= read -r line; do
  pid="${line%% *}"
  cmd="${line#* }"
  [[ -z "$pid" ]] && continue
  if is_this_app "$cmd"; then
    pids="${pids}"$'\n'"${pid}"
  fi
done < <(ps -ax -o pid=,command=)

seen=" "
for pid in $pids; do
  [[ "$seen" == *" $pid "* ]] && continue
  seen="$seen$pid "
  cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  [[ -z "$cmd" ]] && continue
  echo "  结束 $pid"
  stop_pid "$pid"
done

for _ in 1 2 3 4 5; do
  still=""
  if command -v lsof >/dev/null 2>&1; then
    still="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
  fi
  [[ -z "$still" ]] && break
  sleep 0.4
done
if command -v lsof >/dev/null 2>&1; then
  for pid in $(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true); do
    echo "  强制结束 $pid"
    kill -9 "$pid" 2>/dev/null || true
  done
fi

if [[ ! -x .venv/bin/telegram-news-monitor ]]; then
  echo "没有找到 .venv/bin/telegram-news-monitor。先在项目目录执行："
  echo "  python3.12 -m venv .venv && .venv/bin/pip install -e ."
  exit 1
fi

echo "启动 http://127.0.0.1:${PORT}"
exec .venv/bin/telegram-news-monitor
