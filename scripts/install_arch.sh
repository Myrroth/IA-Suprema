#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
  echo "Execute sem sudo; o script pedirá elevação somente para instalar pacotes." >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo pacman -S --needed python tk llama-cpp python-vosk python-pyaudio portaudio espeak-ng python-numpy python-onnxruntime-cpu whisper-cpp

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
install -Dm644 "$ROOT/assets/ia-suprema.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/ia-suprema.svg"
printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$ROOT/scripts/launch.sh" > "$HOME/.local/bin/ia-suprema"
chmod +x "$HOME/.local/bin/ia-suprema"
cat > "$HOME/.local/share/applications/ia-suprema.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=IA Suprema
GenericName=Assistente local
Comment=Assistente de IA local com limite de 4 GiB de RAM
Exec=$HOME/.local/bin/ia-suprema
Icon=ia-suprema
Terminal=false
Categories=Utility;Development;
StartupNotify=true
DESKTOP
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" || true
fi

echo
echo "Instalando os modelos de voz offline..."
if ! bash "$ROOT/scripts/setup_voice.sh"; then
  echo "AVISO: a instalação de voz ficou incompleta. Execute depois:"
  echo "  cd \"$ROOT\" && bash scripts/setup_voice.sh"
fi

echo
echo "Instalação concluída. Baixe o modelo de linguagem com:"
echo "  python '$ROOT/scripts/download_model.py'"
echo "Depois abra IA Suprema pelo menu de aplicativos."
