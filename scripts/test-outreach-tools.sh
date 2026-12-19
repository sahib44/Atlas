#!/bin/sh
# Run from the feature worktree. Only pass fictional questions.
set -eu
cd "$(dirname "$0")/.."
project="atlas-tools-$(uuidgen | tr '[:upper:]' '[:lower:]')"
export POSTGRES_PASSWORD=disposableAtlasOnly SEED_PASSWORD=fictionalTestOnly42
compose() { docker compose --env-file /dev/null -p "$project" --profile test "$@"; }
trap 'compose down -v' EXIT
if [ "${1:-}" = "--live-gemini" ]; then
    [ "$#" -eq 2 ] && [ "$2" = "--confirm-billing-disabled" ] || { echo "Requires --confirm-billing-disabled"; exit 2; }
    compose run --build --rm -e ATLAS_FICTIONAL_LIVE=1 test sh -c \
        'alembic upgrade head && pytest -q -s tests/test_gemini_dialogue.py::test_one_live_dialogue'
elif [ "$#" -gt 0 ]; then
    export ATLAS_FAKE_QUESTION="$1"
    compose run --build --rm -e ATLAS_FAKE_QUESTION test sh -c \
        'alembic upgrade head && pytest -q -s tests/test_outreach_mock.py::test_mock_protocols'
else
    compose run --build --rm test sh -c \
        'alembic upgrade head && pytest -q tests/test_outreach_tools.py tests/test_outreach_mock.py tests/test_gemini_dialogue.py tests/test_atlas_intent.py tests/test_first_wave.py tests/test_wave_capacity.py'
fi
