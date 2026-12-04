#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Mondays: refresh the board universe and re-qualify boards (discovered.csv)
if [ "$(date +%u)" = "1" ]; then
  python3 discover.py all
fi
exec python3 radar.py "$@"
