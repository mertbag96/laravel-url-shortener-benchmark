#!/usr/bin/env bash
# Benchmarks one app: ./run.sh <php|rust|go> [label]
# Each scenario starts from the same database template: 1,000 links and 100,000 clicks.
set -euo pipefail

APP="$1"
LABEL="${2:-$1}"
BENCH="$(cd "$(dirname "$0")" && pwd)"
HERD="$(dirname "$BENCH")"
RESULTS="$BENCH/results"
DURATION="${DURATION:-20s}"
WARMUP="${WARMUP:-5s}"
CONNECTIONS="${CONNECTIONS:-50}"
PROD_ENV=(APP_ENV=production APP_DEBUG=false LOG_LEVEL=error)
DB="$BENCH/db/$1.sqlite"
OHA_HOST=()

case "$APP" in
    php)
        DIR="$HERD/laravel-php-url-shortener"
        # oha resolves DNS itself and can't see Herd's .test domains, so it targets nginx by Host header...
        BASE="http://laravel-php-url-shortener.test"; REGEX_BASE='http://127.0.0.1'
        OHA_HOST=(-H "Host: laravel-php-url-shortener.test") ;;
    rust)
        # Own port and database so a running `laravel dev` on 8001 is left alone...
        DIR="$HERD/laravel-rust-url-shortener"
        BASE="http://localhost:9001"; REGEX_BASE='http://127.0.0.1:9001'
        OHA_HOST=(-H "Host: localhost:9001")
        PROD_ENV+=(SERVER_PORT=9001 APP_URL=http://localhost:9001 "DATABASE_URL=sqlite://$DB?mode=rwc")
        BIN="$DIR/target/release/laravel-rust-url-shortener" ;;
    go)
        DIR="$HERD/laravel-go-url-shortener"
        BASE="http://localhost:9002"; REGEX_BASE='http://127.0.0.1:9002'
        OHA_HOST=(-H "Host: localhost:9002")
        PROD_ENV+=(SERVER_PORT=9002 APP_URL=http://localhost:9002 "DATABASE_URL=sqlite://$DB")
        BIN="$DIR/app" ;;
    *) echo "unknown app: $APP" >&2; exit 1 ;;
esac

SERVER_PID=""
SAMPLER_PID=""

restore_db() {
    rm -f "$DB" "$DB-wal" "$DB-shm"
    cp "$BENCH/templates/$APP.sqlite" "$DB"
}

wait_up() {
    for _ in $(seq 1 600); do
        curl -s -o /dev/null -f "$BASE/up" && return 0
        sleep 0.05
    done
    echo "server did not come up" >&2; exit 1
}

start_server() {
    [ "$APP" = php ] && return 0
    local start end
    start=$(python3 -c 'import time; print(time.time())')
    (cd "$DIR" && env "${PROD_ENV[@]}" "$BIN" >"$RESULTS/$LABEL-server.log" 2>&1) &
    SERVER_PID=$!
    wait_up
    end=$(python3 -c 'import time; print(time.time())')
    python3 -c "print(round(($end - $start) * 1000))" >"$RESULTS/$LABEL-cold-start-ms.txt"
}

stop_server() {
    [ -n "$SERVER_PID" ] || return 0
    pkill -P "$SERVER_PID" 2>/dev/null || true
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
    SERVER_PID=""
}

server_pids() {
    if [ "$APP" = php ]; then
        pgrep -f "php-fpm: (pool herd|master process .*/8\.5-fpm\.conf)" | tr '\n' ',' | sed 's/,$//'
    else
        pgrep -f "^$BIN" | tr '\n' ',' | sed 's/,$//'
    fi
}

# Peak resident memory (MB) of the server processes, sampled every 200 ms while oha runs...
sample_memory() {
    local out="$1" peak=0 rss
    while [ -f "$out.running" ]; do
        rss=$(ps -o rss= -p "$(server_pids)" 2>/dev/null | awk '{s+=$1} END {print s+0}')
        [ "$rss" -gt "$peak" ] && peak=$rss
        sleep 0.2
    done
    echo $((peak / 1024)) >"$out"
}

load() {
    local name="$1" url="$2"
    shift 2
    local args=(-c "$CONNECTIONS" -w --no-tui ${OHA_HOST[@]+"${OHA_HOST[@]}"} "$@" "$url")
    oha -z "$WARMUP" --output-format quiet "${args[@]}" >/dev/null

    touch "$RESULTS/$LABEL-$name-memory-mb.txt.running"
    sample_memory "$RESULTS/$LABEL-$name-memory-mb.txt" >/dev/null 2>&1 &
    SAMPLER_PID=$!
    oha -z "$DURATION" --output-format json "${args[@]}" >"$RESULTS/$LABEL-$name.json"
    rm -f "$RESULTS/$LABEL-$name-memory-mb.txt.running"
    wait "$SAMPLER_PID"
    SAMPLER_PID=""
}

cleanup() {
    rm -f "$RESULTS"/*.running
    [ -z "$SAMPLER_PID" ] || kill "$SAMPLER_PID" 2>/dev/null || true
    stop_server
}

trap cleanup EXIT

echo "== $LABEL: redirect"
restore_db; start_server
load redirect "$REGEX_BASE/bench-[0-9]{3}" --rand-regex-url
stop_server

echo "== $LABEL: dashboard"
restore_db; start_server
load dashboard "$REGEX_BASE/"
stop_server

restore_db
echo "== $LABEL: done"
