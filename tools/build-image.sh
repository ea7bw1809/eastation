#!/bin/bash
# Genera EAStation.img con pi-gen (en un PC Debian/Ubuntu x86 con Docker)
# Uso: ./tools/build-image.sh
#  - con files/bluestation-bs (binario arm64 ya compilado) es rápido
#  - si no, compila Bost FlowStation dentro de la imagen (lento: 1-3 h por la emulación)
#  - el driver del SXceiver se compila solo (EASTATION_SDR=lime o none para cambiarlo)
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
[ -d "$HERE/build/pi-gen" ] || git clone --depth 1 -b arm64 https://github.com/RPi-Distro/pi-gen.git "$HERE/build/pi-gen"
cd "$HERE/build/pi-gen"
rm -rf stage-eastation && cp -r "$HERE/pi-gen/stage-eastation" .
mkdir -p stage-eastation/src
cp -r "$HERE/daemon" "$HERE/web" "$HERE/config" "$HERE/systemd" "$HERE/tools" stage-eastation/src/
[ -d "$HERE/files" ] && cp -r "$HERE/files" stage-eastation/src/
cp "$HERE/pi-gen/config" config
[ -n "$BLUESTATION_REPO" ] && echo "export BLUESTATION_REPO=\"${BLUESTATION_REPO}\"" >> config
echo "export EASTATION_SDR=\"${EASTATION_SDR:-sx}\"" >> config
touch stage2/SKIP_IMAGES
./build-docker.sh
ls -lh deploy/
