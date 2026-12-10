#!/usr/bin/env bash
# One-command offline verification for Rowlens task 964:
#   1. generate routine/east/west with examples/prepare.py
#   2. run the full investigation + release workflow driver
#   3. run the offline Python 3.11 regression suite
#
# Usage: bash examples/run_verification.sh [WORKDIR]
#   WORKDIR defaults to a fresh /tmp/rowlens-verify.XXXXXX directory.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PY="${PYTHON:-python3.11}"
WORK="${1:-$(mktemp -d /tmp/rowlens-verify.XXXXXX)}"
mkdir -p "$WORK"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1

echo "== Rowlens verification =="
echo "repo : $ROOT"
echo "python: $($PY --version 2>&1)"
echo "work : $WORK"

echo
echo "[1/3] Generating routine/east/west fixtures with examples/prepare.py"
"$PY" examples/prepare.py "$WORK/input"
ls -1 "$WORK/input" | sed 's/^/  input\//'

echo
echo "[2/3] End-to-end workflow (freeze, diagnosis, publish, query, reload, handoff)"
"$PY" examples/verify_workflow.py "$WORK"

echo
echo "[3/3] Offline Python 3.11 regression tests"
PYTHONPATH="$ROOT/src:$ROOT" "$PY" -m unittest discover -q

echo
echo "ALL VERIFICATION STEPS PASSED"
echo "Artifacts and the machine-readable transcript: $WORK/verification-report.json"
