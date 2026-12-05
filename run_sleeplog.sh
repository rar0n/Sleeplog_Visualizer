#!/usr/bin/env bash
# Starts Sleeplog Visualizer, using ./venv if it exists.
cd "$(dirname "$0")" || exit 1
if [ -f venv/bin/activate ]; then
    # shellcheck disable=SC1091
    source venv/bin/activate
fi
exec python3 main.py "$@"
