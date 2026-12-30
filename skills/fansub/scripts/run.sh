#!/bin/sh
# Run a fansub script with the pinned pure-Python deps (see requirements.txt at the repository root).
# `run.sh <script.py> --help` prints what any script here reads, writes and needs, model steps included.
# usage: run.sh <script.py> <episode_dir> [args...]
dir=$(cd "$(dirname "$0")" && pwd)
script=$1
shift
case "$1" in -h|--help) exec uv run -q --no-project --python '>=3.12' python3 "$dir/show_help.py" "$dir/$script" ;; esac
DO_NOT_TRACK=1 exec uv run -q --no-project --python '>=3.12' --with fugashi==1.5.2 --with unidic-lite==1.0.8 --with numpy==2.4.6 --with fonttools --with pillow --with scipy python3 "$dir/$script" "$@"
