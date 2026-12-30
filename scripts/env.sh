# 共用：切到專案根目錄、挑選 Python (有 .venv 就用它)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1
if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="${PYTHON:-python3}"; fi
mkdir -p "$ROOT/logs"
