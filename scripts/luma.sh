#!/usr/bin/env bash
set -euo pipefail

VENV="$HOME/.local/share/ia-suprema/venv"
if [[ ! -x "$VENV/bin/luma" ]]; then
  echo "Luma não está instalada. Execute scripts/install_arch.sh." >&2
  exit 1
fi
if ! command -v systemd-run >/dev/null 2>&1; then
  echo "Luma exige systemd-run para impor o limite de 4 GiB de memória." >&2
  exit 1
fi

exec systemd-run --user --scope --collect \
  -p MemoryAccounting=yes \
  -p MemoryHigh=3584M \
  -p MemoryMax=4G \
  -p MemorySwapMax=0 \
  "$VENV/bin/luma" "$@"
