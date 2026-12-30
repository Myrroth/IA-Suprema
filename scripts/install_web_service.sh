#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

command -v uv >/dev/null 2>&1 || { echo "Instale uv primeiro."; exit 1; }
uv sync --extra web
PYTHON="$ROOT_DIR/.venv/bin/python"
SERVICE_DIR="$HOME/.config/systemd/user"
UNIT="$SERVICE_DIR/ia-suprema-web.service"
mkdir -p "$SERVICE_DIR"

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
# Keep the web Luma and any model process it starts within the same CPU-first
# memory budget as the desktop assistant.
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
