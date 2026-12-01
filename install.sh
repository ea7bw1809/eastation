#!/bin/bash
# EA Station - instalación con un solo comando en Raspberry Pi OS Lite 64-bit:
#   curl -sSL https://raw.githubusercontent.com/ea7bw1809/eastation/main/install.sh | sudo bash
set -e
REPO="${EASTATION_REPO:-ea7bw1809/eastation}"
BRANCH="${EASTATION_BRANCH:-main}"
[ "$(id -u)" = 0 ] || { echo "Ejecuta con sudo"; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo "Necesitas Raspberry Pi OS de 64 bits (aarch64)"; exit 1; }
echo "== Descargando EA Station desde github.com/$REPO"
apt-get update -qq && apt-get install -y -qq git curl ca-certificates >/dev/null
rm -rf /opt/eastation-src
git clone --depth 1 -b "$BRANCH" "https://github.com/$REPO.git" /opt/eastation-src
EASTATION_REPO="$REPO" bash /opt/eastation-src/tools/install.sh
