#!/bin/sh
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)
cd "$REPO_ROOT"
if [ ! -x "$REPO_ROOT/.venv/bin/python" ]; then
  echo 'Missing project Python environment. Run at the repository root:' >&2
  echo '  uv sync --extra server --extra llm' >&2
  echo '  (cd web && npm ci)' >&2
  exit 1
fi
if ! "$REPO_ROOT/.venv/bin/python" -c 'import fastapi, uvicorn, aiosqlite, openai, anthropic, google.genai, mcp, pkddz' >/dev/null 2>&1; then
  echo 'Missing Python extras. Run: uv sync --extra server --extra llm' >&2
  exit 1
fi
exec "$REPO_ROOT/.venv/bin/python" "$SCRIPT_DIR/local_cli.py" "$@"
