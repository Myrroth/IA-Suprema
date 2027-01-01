#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

command -v uv >/dev/null 2>&1 || { echo "Instale uv primeiro."; exit 1; }
bash "$ROOT_DIR/scripts/prepare_web_environment.sh"
PYTHON="$ROOT_DIR/.venv/bin/python"
SERVICE_DIR="$HOME/.config/systemd/user"
# Keep the installed terminal launcher in sync with the shared resource slice.
mkdir -p "$HOME/.local/bin"
install -Dm755 "$ROOT_DIR/scripts/luma.sh" "$HOME/.local/bin/luma"
UNIT="$SERVICE_DIR/ia-suprema-web.service"
mkdir -p "$SERVICE_DIR"

# The slice caps the combined memory use of the web Brain, inference process,
# terminal Luma (when launched through scripts/luma.sh), and child agent CLIs.
cat > "$SERVICE_DIR/ia-suprema.slice" <<'EOF'
[Unit]
Description=Shared 4 GiB memory budget for IA-Suprema, Luma and local agents

[Slice]
MemoryAccounting=yes
MemoryHigh=3584M
MemoryMax=4G
MemorySwapMax=0
EOF

cat > "$UNIT" <<EOF
[Unit]
Description=IA-Suprema local HTTPS control panel
After=network.target

[Service]
Type=simple
WorkingDirectory=$ROOT_DIR
ExecStart=$PYTHON -m ia_suprema.web.server --workspace $ROOT_DIR
Restart=on-failure
RestartSec=3
Slice=ia-suprema.slice
# The parent slice enforces a shared 4 GiB cap across inference and child agents.
MemoryHigh=3584M
MemoryMax=4G
MemorySwapMax=0
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now ia-suprema-web.service
echo "Serviço instalado e iniciado."
echo "Status: systemctl --user status ia-suprema-web"
