#!/usr/bin/env bash
# Start the SeatLock cluster (3 booking servers + dispatcher). Ctrl+C stops everything.
# Usage: ./run_all.sh [--fresh]
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
exec python run_cluster.py "$@"
