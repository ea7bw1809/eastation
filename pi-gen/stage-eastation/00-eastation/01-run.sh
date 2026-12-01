#!/bin/bash -e
# Copia el proyecto EA Station dentro de la imagen y lo instala en chroot
# build-image.sh deja una copia del proyecto en stage-eastation/src
SRC="$(cd "$(dirname "$0")/../src" && pwd)"
install -d "${ROOTFS_DIR}/opt/eastation-src"
cp -r "$SRC/daemon" "$SRC/web" "$SRC/config" "$SRC/systemd" "$SRC/tools" "${ROOTFS_DIR}/opt/eastation-src/"
[ -d "$SRC/files" ] && cp -r "$SRC/files" "${ROOTFS_DIR}/opt/eastation-src/"
on_chroot <<CHEOF
BLUESTATION_REPO="${BLUESTATION_REPO}" EASTATION_SDR="${EASTATION_SDR}" bash /opt/eastation-src/tools/install.sh --image
CHEOF
