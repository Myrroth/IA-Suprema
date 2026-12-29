#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TLS_DIR="$HOME/.config/ia-suprema/tls"
HOST="$(hostname -s)"

if ! command -v mkcert >/dev/null 2>&1; then
  echo "mkcert não encontrado. Instale com: sudo pacman -S --needed mkcert nss"
  exit 1
fi

mkdir -p "$TLS_DIR"
chmod 700 "$TLS_DIR"
mkcert -install
mkcert \
  -cert-file "$TLS_DIR/server.crt" \
  -key-file "$TLS_DIR/server.key" \
  "$HOST" "$HOST.local" localhost 127.0.0.1 ::1
chmod 600 "$TLS_DIR/server.key"
chmod 644 "$TLS_DIR/server.crt"

echo
echo "Certificado local criado."
echo "Endereço esperado: https://$HOST.local:8443"
echo "Workspace: $ROOT_DIR"
echo "Se o nome .local não resolver, habilite avahi-daemon e nss-mdns."
