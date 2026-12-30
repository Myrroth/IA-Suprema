#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
  echo "Execute sem sudo; o script pedirá elevação somente para instalar pacotes." >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo pacman -S --needed python tk libx11 libxext bubblewrap llama-cpp python-vosk python-pyaudio portaudio espeak-ng python-numpy python-onnxruntime-cpu whisper-cpp

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
install -Dm644 "$ROOT/assets/ia-suprema.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/ia-suprema.svg"
printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$ROOT/scripts/launch.sh" > "$HOME/.local/bin/ia-suprema"
chmod +x "$HOME/.local/bin/ia-suprema"
cat > "$HOME/.local/share/applications/ia-suprema.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Luma
GenericName=Assistente local
Comment=Assistente de IA local em segundo plano
Exec=$HOME/.local/bin/ia-suprema
Icon=ia-suprema
Terminal=false
Categories=Utility;Development;
StartupNotify=false
DESKTOP

# The user service remains stopped until the app is launched from KDE.
# The desktop entry starts it on demand; it is not enabled for login.
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/luma.service" <<UNIT
[Unit]
Description=Luma local voice assistant
After=graphical-session.target

[Service]
Type=notify
NotifyAccess=main
TimeoutStartSec=30
WorkingDirectory=$ROOT
Environment=PYTHONPATH=$ROOT
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python -m ia_suprema
MemoryAccounting=yes
MemoryHigh=3584M
MemoryMax=4G
MemorySwapMax=0
Restart=no
KillMode=mixed
TimeoutStopSec=10

UNIT

# Remove an old default.target enablement from previous installations.
# Luma must start through the KDE launcher, which imports the current display environment.
systemctl --user disable luma.service >/dev/null 2>&1 || true
systemctl --user daemon-reload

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
echo "Abra Luma pelo menu de aplicativos. O serviço inicia sob demanda e não é ativado no login."
