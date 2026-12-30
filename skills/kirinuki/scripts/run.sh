#!/bin/sh
# Run a kirinuki script with Pillow available. `run.sh <script.py> --help` prints what the script reads and writes.
# usage: run.sh <script.py> [args...]
dir=$(cd "$(dirname "$0")" && pwd)
script=$1
shift
DO_NOT_TRACK=1 exec uv run -q --no-project --python '>=3.12' --with pillow python3 "$dir/$script" "$@"
