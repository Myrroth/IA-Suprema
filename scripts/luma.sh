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

# Share one parent cgroup between terminal Luma, the web Brain, llama-server,
# and locally spawned ACP/Codex agents. Per-unit 4 GiB limits alone would add up.
SERVICE_DIR="$HOME/.config/systemd/user"
mkdir -p "$SERVICE_DIR"
cat > "$SERVICE_DIR/ia-suprema.slice" <<'EOF'
[Unit]
Description=Shared 4 GiB memory budget for IA-Suprema, Luma and local agents

[Slice]
MemoryAccounting=yes
MemoryHigh=3584M
MemoryMax=4G
MemorySwapMax=0
EOF
systemctl --user daemon-reload

exec systemd-run --user --scope --slice=ia-suprema.slice \
  -p MemoryAccounting=yes \
  -p MemoryHigh=3584M \
  -p MemoryMax=4G \
  -p MemorySwapMax=0 \
  "$VENV/bin/luma" "$@"
