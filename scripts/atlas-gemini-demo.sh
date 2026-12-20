#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
timing=0
actions=0
semantic=0
case "${1:-}" in
    semantic-mock) [ "$#" -eq 1 ]; mode=mock; semantic=1 ;;
    semantic-live) [ "$#" -eq 2 ] && [ "$2" = "--confirm-billing-disabled" ] || exit 2; mode=live; semantic=1 ;;
    actions-mock) [ "$#" -eq 1 ]; mode=mock; actions=1 ;;
    actions-live) [ "$#" -eq 2 ] && [ "$2" = "--confirm-billing-disabled" ] || exit 2; mode=live; actions=1 ;;
    mock)
        mode=mock
        if [ "$#" -eq 2 ] && [ "$2" = "--timing-fixtures" ]; then timing=1
        elif [ "$#" -ne 1 ]; then exit 2
        fi ;;
    live) [ "$#" -eq 2 ] && [ "$2" = "--confirm-billing-disabled" ] || exit 2; mode=live ;;
    *) echo "Usage: $0 mock [--timing-fixtures] | semantic-mock | semantic-live --confirm-billing-disabled | actions-mock | actions-live --confirm-billing-disabled | live --confirm-billing-disabled"; exit 2 ;;
esac
project="atlas-gemini-demo-$(uuidgen | tr '[:upper:]' '[:lower:]')"
export POSTGRES_USER=mist POSTGRES_DB=mist_gemini_demo POSTGRES_PASSWORD=fictionalDemoPostgres
export SEED_PASSWORD=fictionalDemoAtlas42 MIST_ACCOUNT_MODE=sandbox COOKIE_SECURE=false
export COMPETITIONS_CHAIR_PASSWORD=fictionalDemoAtlas42 COMPETITIONS_MEMBER_PASSWORD=fictionalDemoAtlas42
export API_PORT=15189 WEB_PORT=15188
unset MIST_PUBLIC_ORIGIN MIST_ACCOUNT_TOKEN_KEY MIST_RECOVERY_KEY MIST_COMPETITIONS_LEAD_EMAIL MIST_ALLOW_TEST_ACCOUNT_LINKS
if [ "$actions" = 1 ]; then
    # Keep browser automation on a distinct origin from live quota.
    if [ "$mode" = mock ]; then export API_PORT=15195 WEB_PORT=15194
    else export API_PORT=15197 WEB_PORT=15196
    fi
fi
if [ "$semantic" = 1 ]; then
    if [ "$mode" = mock ]; then export API_PORT=15211 WEB_PORT=15210
    else export API_PORT=15213 WEB_PORT=15212
    fi
fi
for port in "$API_PORT" "$WEB_PORT"; do
    if nc -z 127.0.0.1 "$port"; then echo "Demo port $port is in use"; exit 1; fi
done
compose() { docker compose --env-file /dev/null -p "$project" "$@"; }
cleanup() {
    if [ -n "${waiter:-}" ]; then kill "$waiter" 2>/dev/null || true; fi
    compose down -v
}
trap cleanup EXIT
trap 'exit 130' INT TERM
compose build api web
compose up -d db
(
    for _ in $(seq 1 120); do
        if curl -fs http://127.0.0.1:$API_PORT/health >/dev/null; then
            compose up -d --no-deps web
            echo "Atlas demo: http://127.0.0.1:$WEB_PORT • chair@example.com / fictionalDemoAtlas42"
            exit
        fi
        sleep 1
    done
) &
waiter=$!
# A named volume outside the disposable Compose project survives down -v.
docker volume create atlas-gemini-usage >/dev/null
compose run --rm --use-aliases --service-ports \
    -v atlas-gemini-usage:/usage \
    -e MIST_GEMINI_DAILY -e MIST_GEMINI_RPM -e MIST_GEMINI_TPM \
    -e "MIST_GEMINI_SEMANTIC=$semantic" -e "MIST_GEMINI_ACTIONS=$actions" -e "MIST_TIMING_FIXTURES=$timing" -e "MIST_GEMINI_DEMO=$mode" -e MIST_GEMINI_DISPOSABLE=1 api sh -ec '
    unset GEMINI_API_KEY
    if [ "$MIST_GEMINI_DEMO" = live ]; then
        restore() { stty echo </dev/tty; }
        trap restore EXIT
        stty -echo </dev/tty
        printf "Gemini key (hidden; not saved): " >/dev/tty
        IFS= read -r GEMINI_API_KEY </dev/tty
        restore
        trap - EXIT
        printf "\n" >/dev/tty
        test -n "$GEMINI_API_KEY"
    fi
    alembic upgrade head
    python -m mist.seed
    PYTHONPATH=. python tests/seed_gemini_demo.py
    if [ "$MIST_GEMINI_DEMO" = live ]; then export GEMINI_API_KEY; fi
    exec uvicorn mist.main:app --host 0.0.0.0 --port 8000
'
