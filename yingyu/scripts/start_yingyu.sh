#!/usr/bin/env bash
# 本机起英语页：http://127.0.0.1:18771/
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec /usr/bin/env python3 "$ROOT/serve.py" "$@"
