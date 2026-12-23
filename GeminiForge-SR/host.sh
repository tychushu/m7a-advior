#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")"
exec /Volumes/MX5002T/data/venvs/sr-venv/bin/python -I -B -c 'import sys; sys.path.insert(0, "."); import bridge; bridge.main()' "$@"
