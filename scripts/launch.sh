#!/usr/bin/env bash
set -euo pipefail

if [[ ! -f /sys/fs/cgroup/cgroup.controllers ]]; then
  echo "Luma exige cgroup v2 para garantir o limite de 4 GiB." >&2
  exit 1
fi
if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "Não foi possível acessar o systemd do usuário nesta sessão KDE." >&2
  exit 1
fi
if ! systemctl --user cat luma.service >/dev/null 2>&1; then
  echo "Serviço da Luma não encontrado. Execute novamente: bash scripts/install_arch.sh" >&2
  exit 1
fi

# The user manager may not yet know the display variables from this KDE session.
systemctl --user import-environment \
  DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE \
  DBUS_SESSION_BUS_ADDRESS 2>/dev/null || true

unit_state="$(systemctl --user show --property=ActiveState --value luma.service 2>/dev/null || true)"
case "$unit_state" in
  active)
    # Opening the launcher again reveals the full chat without starting a second copy.
    systemctl --user kill --kill-whom=main --signal=SIGUSR1 luma.service
    ;;
  activating)
    # Type=notify keeps the unit in this state until its UI and signal handler are ready.
    ;;
  *)
    # Start the resident wake-word listener and hidden Tk event loop on demand.
    systemctl --user start --no-block luma.service
    ;;
esac
