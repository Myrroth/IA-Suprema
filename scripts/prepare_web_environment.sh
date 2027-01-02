#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

command -v uv >/dev/null 2>&1 || { echo "Instale uv primeiro: sudo pacman -S --needed uv" >&2; exit 1; }

VENV="$ROOT_DIR/.venv"
if [[ -e "$VENV" && ! -f "$VENV/pyvenv.cfg" ]]; then
  echo "ERRO: $VENV existe, mas não parece ser um ambiente virtual Python; preserve-o e resolva manualmente." >&2
  exit 1
fi

if [[ -f "$VENV/pyvenv.cfg" ]] && ! grep -Eqi '^include-system-site-packages[[:space:]]*=[[:space:]]*true$' "$VENV/pyvenv.cfg"; then
  echo "Recriando o .venv isolado para permitir acesso ao python-atspi instalado pelo pacman."
  rm -rf -- "$VENV"
fi

if [[ ! -f "$VENV/pyvenv.cfg" ]]; then
  uv venv --system-site-packages "$VENV"
fi

# The dashboard preflight runs inside this same environment. Install the
# dependencies used by the web server, D-Bus portal integration and voice.
uv sync --extra web --extra desktop --extra voice

PYTHON="$VENV/bin/python"
for module in dbus_next vosk pyatspi; do
  if ! "$PYTHON" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$module') else 1)"; then
    case "$module" in
      pyatspi)
        echo "AVISO: pyatspi não está visível. Instale com: sudo pacman -S --needed at-spi2-core python-atspi" >&2
        ;;
      *)
        echo "ERRO: módulo Python obrigatório do runtime não foi instalado: $module" >&2
        exit 1
        ;;
    esac
  fi
done

echo "Ambiente web preparado com extras web, desktop e voice; acesso aos pacotes Python do sistema habilitado."
