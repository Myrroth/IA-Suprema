#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
  echo "Execute sem sudo; o script pedirá elevação somente para instalar pacotes." >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo pacman -S --needed python python-pip python-pyaudio portaudio espeak-ng whisper-cpp bubblewrap llama-cpp git github-cli wl-clipboard xclip xdg-desktop-portal xdg-desktop-portal-kde pipewire gstreamer gst-plugins-base gst-plugins-good gst-plugin-pipewire

mkdir -p "$HOME/.local/bin"
VENV="$HOME/.local/share/ia-suprema/venv"
python -m venv --system-site-packages "$VENV"
"$VENV/bin/python" -m pip install -e "${ROOT}[voice,desktop]"
install -Dm755 "$ROOT/scripts/luma.sh" "$HOME/.local/bin/luma"

# Retire o antigo iniciador gráfico do caminho de uso, sem apagar os arquivos do projeto.
systemctl --user disable --now luma.service >/dev/null 2>&1 || true
rm -f "$HOME/.config/systemd/user/luma.service"
rm -f "$HOME/.local/share/applications/ia-suprema.desktop"
systemctl --user daemon-reload >/dev/null 2>&1 || true

echo
echo "Dependências de voz e desktop instaladas (PyAudio do Arch + Vosk/NumPy/ONNX Runtime/dbus-next no venv)."
echo "Instalação concluída. Baixe o modelo de linguagem com:"
echo "  python '$ROOT/scripts/download_model.py'"
echo "Inicie a interface exclusiva de terminal com: luma"
echo "A interface gráfica antiga não é iniciada nem instalada por este script."
