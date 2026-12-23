#!/bin/sh
# Local check: the offline test suite, then a demo run over the fixture responses and a hash check of
# its evidence. Writes only to a fresh temporary directory. Usage: sh scripts/check.sh [python]
set -eu
PY="${1:-python3}"
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1

echo "== unit and integration tests"
"$PY" -m unittest -v

echo "== demo run over fixture responses"
OUT="$(mktemp -d "${TMPDIR:-/tmp}/tender-feed-check.XXXXXX")"
status=0
PYTHONPATH=src "$PY" -m tender_feed --config examples/tender-feed.toml --output-dir "$OUT" \
    --offline-fixture tests/fixture/live --now 2026-10-09T19:00:00+10:00 || status=$?
if [ "$status" -ne 0 ]; then
    echo "demo run exited $status" >&2
    exit "$status"
fi

echo "== evidence hashes"
"$PY" scripts/verify_run.py "$OUT/261009-feed"
echo "demo output kept in $OUT"
