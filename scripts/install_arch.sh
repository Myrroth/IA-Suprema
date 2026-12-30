#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
  echo "Execute sem sudo; o script pedirá elevação somente para instalar pacotes." >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo pacman -S --needed python python-pip bubblewrap llama-cpp git github-cli

mkdir -p "$HOME/.local/bin"
VENV="$HOME/.local/share/ia-suprema/venv"
python -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install -e "$ROOT"
ln -sfn "$VENV/bin/luma" "$HOME/.local/bin/luma"

# Retire o antigo iniciador gráfico do caminho de uso, sem apagar os arquivos do projeto.
systemctl --user disable --now luma.service >/dev/null 2>&1 || true
rm -f "$HOME/.config/systemd/user/luma.service"
rm -f "$HOME/.local/share/applications/ia-suprema.desktop"
systemctl --user daemon-reload >/dev/null 2>&1 || true

echo
echo
echo "Instalação concluída. Baixe o modelo de linguagem com:"
echo "  python '$ROOT/scripts/download_model.py'"
echo "Inicie a interface exclusiva de terminal com: luma"\necho "A interface gráfica antiga não é iniciada nem instalada por este script."
