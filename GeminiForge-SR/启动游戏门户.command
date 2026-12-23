#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 SR_OPERATOR="gf-portal-$$-$(date +%s)"
PY=/Volumes/MX5002T/data/venvs/sr-venv/bin/python
df -h /Users/tycushu/ramdisk
trap '"$PY" cloud_drive.py release' EXIT
"$PY" cloud_drive.py start
