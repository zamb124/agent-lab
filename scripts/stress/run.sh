#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SERVICE="${SERVICE:-flows}"
PROFILE="${PROFILE:-${STRESS_PROFILE:-local}}"
URL="${URL:-${STRESS_URL:-}}"
TOKEN="${TOKEN:-${STRESS_TOKEN:-}}"
RESULTS_DIR="${RESULTS_DIR:-${STRESS_RESULTS_DIR:-$ROOT_DIR/scripts/stress/results}}"
RPS="${RPS:-${STRESS_RPS:-}}"
USER_PRE_ALLOCATED_VUS="${PRE_ALLOCATED_VUS:-}"
USER_MAX_VUS="${MAX_VUS:-}"

if [[ -t 0 && -z "${CI:-}" && -z "${STRESS_NON_INTERACTIVE:-}" ]]; then
  if [[ -z "$URL" ]]; then
    read -r -p "Stress URL [http://localhost:8001]: " URL
    URL="${URL:-http://localhost:8001}"
  fi
  if [[ -z "$TOKEN" ]]; then
    read -r -s -p "API token (Enter for no token): " TOKEN
    echo ""
  fi
else
  URL="${URL:-http://localhost:8001}"
fi

case "$PROFILE" in
  smoke)
    RATE="${RATE:-1}"
    DURATION="${DURATION:-20s}"
    MAX_VUS="${MAX_VUS:-20}"
    # Allocate before the clock starts. Cold VU creation drops arrivals
    # while the first graph tasks are still running in Kata.
    PRE_ALLOCATED_VUS="${PRE_ALLOCATED_VUS:-$MAX_VUS}"
    ;;
  local)
    RATE="${RATE:-5}"
    DURATION="${DURATION:-2m}"
    PRE_ALLOCATED_VUS="${PRE_ALLOCATED_VUS:-20}"
    MAX_VUS="${MAX_VUS:-100}"
    ;;
  hard)
    RATE="${RATE:-25}"
    DURATION="${DURATION:-5m}"
    PRE_ALLOCATED_VUS="${PRE_ALLOCATED_VUS:-100}"
    MAX_VUS="${MAX_VUS:-500}"
    ;;
  prod)
    RATE="${RATE:-10}"
    DURATION="${DURATION:-5m}"
    PRE_ALLOCATED_VUS="${PRE_ALLOCATED_VUS:-50}"
    MAX_VUS="${MAX_VUS:-250}"
    ;;
  *)
    echo "Unknown PROFILE=$PROFILE. Use smoke, local, hard, or prod." >&2
    exit 2
    ;;
esac

if [[ -n "$RPS" ]]; then
  if [[ ! "$RPS" =~ ^[0-9]+$ ]] || [[ "$RPS" -lt 1 ]]; then
    echo "RPS must be a positive integer, got: $RPS" >&2
    exit 2
  fi
  RATE="$RPS"
  if [[ -z "$USER_PRE_ALLOCATED_VUS" ]]; then
    PRE_ALLOCATED_VUS=$(( RPS < 20 ? 20 : RPS * 2 ))
  fi
  if [[ -z "$USER_MAX_VUS" ]]; then
    MAX_VUS=$(( RPS < 20 ? 100 : RPS * 5 ))
  fi
fi

SCRIPT="${STRESS_BUNDLE:-$ROOT_DIR/scripts/stress/.dist/services/$SERVICE.js}"
if [[ ${1:-} == --build || -z ${STRESS_BUNDLE:-} ]]; then
  mkdir -p "$(dirname "$SCRIPT")"
  "$ROOT_DIR/node_modules/.bin/esbuild" "$ROOT_DIR/scripts/stress/services/$SERVICE.ts" \
    --bundle --format=esm --platform=neutral --external:k6 --external:k6/* --log-level=warning --outfile="$SCRIPT"
  if [[ ${1:-} == --build ]]; then exit 0; fi
fi

if ! command -v k6 >/dev/null 2>&1; then
  echo "k6 is required. Install Grafana k6 and rerun make stress." >&2
  exit 127
fi

mkdir -p "$RESULTS_DIR"

export STRESS_SERVICE="$SERVICE"
export STRESS_PROFILE="$PROFILE"
export STRESS_URL="$URL"
export STRESS_TOKEN="$TOKEN"
export STRESS_RESULTS_DIR="$RESULTS_DIR"
export STRESS_RATE="$RATE"
export STRESS_RPS="$RPS"
export STRESS_DURATION="$DURATION"
export STRESS_PRE_ALLOCATED_VUS="$PRE_ALLOCATED_VUS"
export STRESS_MAX_VUS="$MAX_VUS"

echo "Stress run"
echo "  service: $SERVICE"
echo "  profile: $PROFILE"
echo "  url:     $URL"
if [[ -n "$TOKEN" ]]; then
  echo "  token:   provided"
else
  echo "  token:   empty"
fi
echo "  rate:    $RATE rps"
echo "  time:    $DURATION"
echo "  vus:     $PRE_ALLOCATED_VUS-$MAX_VUS"
echo "  results: $RESULTS_DIR"

if [[ "${DRY_RUN:-${STRESS_DRY_RUN:-}}" == "1" || "${DRY_RUN:-${STRESS_DRY_RUN:-}}" == "true" ]]; then
  exit 0
fi

k6 run "$SCRIPT"

# Managed runs validate the same receipt in Run.stress, even if k6 exits nonzero.
if [[ "$SERVICE" == flows && -z ${STRESS_BUNDLE:-} ]]; then
  PYTHONPATH="$ROOT_DIR" uv run --project "$ROOT_DIR" --no-sync python - "$RESULTS_DIR/summary.json" <<'PYTHON'
import sys
from pathlib import Path

from scripts.testing.inventory import verify_stress

try:
    verify_stress(Path(sys.argv[1]))
except (OSError, ValueError) as exc:
    sys.exit(f"Incomplete stress run: {exc}")
PYTHON
fi

echo ""
echo "Reports:"
echo "  $RESULTS_DIR/report.md"
echo "  $RESULTS_DIR/report.html"
echo "  $RESULTS_DIR/summary.json"
