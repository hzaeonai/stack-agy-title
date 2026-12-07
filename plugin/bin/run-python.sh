#!/usr/bin/env bash
set -euo pipefail

check_python() {
  local bin="$1"
  if [ ! -x "$bin" ]; then
    return 1
  fi
  "$bin" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

find_python() {
  local candidates=(
    "/opt/homebrew/bin/python3"
    "/usr/local/bin/python3"
  )
  local c
  for c in "${candidates[@]}"; do
    if check_python "$c"; then
      printf '%s\n' "$c"
      return 0
    fi
  done

  if command -v python3 >/dev/null 2>&1; then
    local found
    found="$(command -v python3)"
    if check_python "$found"; then
      printf '%s\n' "$found"
      return 0
    fi
  fi

  if check_python "/usr/bin/python3"; then
    printf '%s\n' "/usr/bin/python3"
    return 0
  fi

  return 1
}

PYTHON_BIN="$(find_python || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "stack-agy-title: python3 (>= 3.9) executable not found" >&2
  exit 127
fi

exec "$PYTHON_BIN" "$@"
