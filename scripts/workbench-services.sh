#!/usr/bin/env bash
# Isolated, user-owned development services; no global database configuration changes.
set -euo pipefail
wb_services="$HOME/.local/share/amp-workbench"
wb_pg_bin="$(find /usr/lib/postgresql -maxdepth 3 -name pg_ctl -type f | sort -V | tail -n 1)"
if [[ -z "$wb_pg_bin" ]] || ! command -v redis-server >/dev/null; then
    echo 'Install PostgreSQL and Redis in WSL first (see docs/workbench.md).' >&2
    exit 1
fi
wb_pg_bin="$(dirname -- "$wb_pg_bin")"
mkdir -p "$wb_services/socket" "$wb_services/redis"
case "${1:-start}" in
  start)
    if [[ ! -f "$wb_services/postgres/PG_VERSION" ]]; then
      "$wb_pg_bin/initdb" -D "$wb_services/postgres" -U workbench --auth-local=trust --auth-host=trust >/dev/null
    fi
    if ! "$wb_pg_bin/pg_ctl" -D "$wb_services/postgres" status >/dev/null 2>&1; then
      "$wb_pg_bin/pg_ctl" -D "$wb_services/postgres" -l "$wb_services/postgres.log" \
        -o "-h 127.0.0.1 -p 54329 -k $wb_services/socket" -w start
    fi
    if [[ "$("$wb_pg_bin/psql" -h 127.0.0.1 -p 54329 -U workbench -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='amp_workbench'")" != '1' ]]; then
      "$wb_pg_bin/createdb" -h 127.0.0.1 -p 54329 -U workbench amp_workbench
    fi
    if [[ ! -f "$wb_services/redis/redis.pid" ]] || ! kill -0 "$(cat "$wb_services/redis/redis.pid")" 2>/dev/null; then
      redis-server --bind 127.0.0.1 --port 56379 --daemonize yes --appendonly yes \
        --dir "$wb_services/redis" --pidfile "$wb_services/redis/redis.pid" --logfile "$wb_services/redis/redis.log"
    fi
    redis-cli -p 56379 ping
    ;;
  stop)
    if [[ -f "$wb_services/redis/redis.pid" ]] && kill -0 "$(cat "$wb_services/redis/redis.pid")" 2>/dev/null; then
      redis-cli -p 56379 shutdown
    fi
    if "$wb_pg_bin/pg_ctl" -D "$wb_services/postgres" status >/dev/null 2>&1; then
      "$wb_pg_bin/pg_ctl" -D "$wb_services/postgres" -m fast -w stop
    fi
    ;;
  *) echo 'usage: workbench-services.sh start|stop' >&2; exit 2 ;;
esac
