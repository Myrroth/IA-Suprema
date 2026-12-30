#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
  echo "Execute sem sudo; o script pedirá elevação somente para instalar pacotes." >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo pacman -S --needed python bubblewrap llama-cpp git github-cli

mkdir -p "$HOME/.local/bin"
python -m pip install --user --break-system-packages -e "$ROOT"

echo
echo "Instalando os modelos de voz offline..."
if ! bash "$ROOT/scripts/setup_voice.sh"; then
  echo "AVISO: a instalação de voz ficou incompleta. Execute depois:"
  echo "  cd \"$ROOT\" && bash scripts/setup_voice.sh"
fi

echo
echo "Instalação concluída. Baixe o modelo de linguagem com:"
echo "  python '$ROOT/scripts/download_model.py'"
echo "Inicie a interface exclusiva de terminal com: luma"
