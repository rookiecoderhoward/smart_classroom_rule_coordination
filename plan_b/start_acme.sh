#!/bin/sh
# 用法：sh plan_b/start_acme.sh in   (終端機 1)
#       sh plan_b/start_acme.sh mn   (終端機 2，IN 出現 CSE started 之後)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ROLE="$1"
[ "$ROLE" = "in" ] || [ "$ROLE" = "mn" ] || { echo "用法: $0 in|mn"; exit 1; }
[ -x "$ROOT/.venv-acme/bin/acmecse" ] || { python3 -m venv "$ROOT/.venv-acme" && "$ROOT/.venv-acme/bin/pip" install acmecse; } || exit 1
mkdir -p "$ROOT/logs/acme-$ROLE"
cp "$ROOT/plan_b/$ROLE.ini" "$ROOT/logs/acme-$ROLE/acme.ini"
cd "$ROOT/logs/acme-$ROLE" && exec "$ROOT/.venv-acme/bin/acmecse" --headless --config acme.ini -dir .
