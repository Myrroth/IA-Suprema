#!/usr/bin/env bash
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
DOWNLOADERS=(
  download_voice_model.py
  download_asr_model.py
  download_tts_model.py
)
FAILED=()

echo "=== Configuração dos modelos de voz offline ==="
for script in "${DOWNLOADERS[@]}"; do
  echo
  echo ">>> Instalando $script"
  if ! "$PYTHON" "$ROOT/scripts/$script"; then
    FAILED+=("$script")
  fi
done

echo
if (("${#FAILED[@]}" > 0)); then
  echo "AVISO: alguns modelos não foram instalados:"
  printf '  - %s\n' "${FAILED[@]}"
  echo "Corrija a conexão ou dependência indicada e execute novamente:"
  echo "  bash scripts/setup_voice.sh"
  exit 1
fi

echo "Todos os modelos de voz foram instalados e verificados."
echo "Execute 'python scripts/diagnose.py' para conferir a instalação."
