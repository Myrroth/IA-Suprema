#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv não encontrado. Instale com: sudo pacman -S --needed uv"
  exit 1
fi

bash "$ROOT_DIR/scripts/prepare_web_environment.sh"
exec uv run --extra web --extra desktop --extra voice ia-suprema-web --workspace "$ROOT_DIR" "$@"
