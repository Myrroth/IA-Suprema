#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f /sys/fs/cgroup/cgroup.controllers ]]; then
  echo "IA Suprema exige cgroup v2 para garantir o limite de 4 GiB." >&2
  exit 1
fi
if ! command -v systemd-run >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "Não foi possível acessar o systemd do usuário. A IA não será iniciada sem limite de RAM." >&2
  exit 1
fi

exec systemd-run --user --scope \
  --property=MemoryAccounting=yes \
  --property=MemoryHigh=3584M \
  --property=MemoryMax=4G \
  --property=MemorySwapMax=0 \
  --setenv=PYTHONPATH="$ROOT" \
  --setenv=IA_SUPREMA_MEMORY_LIMIT=4G \
  python -m ia_suprema
