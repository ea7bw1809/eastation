#!/bin/bash
# EA Station - instalador (Raspberry Pi OS Lite 64-bit, Bookworm/Trixie)
# Uso en una Pi ya montada:  sudo ./tools/install.sh
# pi-gen lo llama dentro del chroot con:  install.sh --image
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE=0; [ "$1" = "--image" ] && IMAGE=1
# Motor radio: por defecto Bost FlowStation (Apache 2.0), rama "main", crate bluestation-bs
BLUESTATION_REPO="${BLUESTATION_REPO:-https://github.com/Aitorrio/bost-flowstation.git}"
BLUESTATION_BRANCH="${BLUESTATION_BRANCH:-main}"


echo "== EA Station: dependencias"
apt-get update
apt-get install -y python3 git libssl-dev clang build-essential cmake pkg-config curl ca-certificates \
  libsoapysdr-dev soapysdr-tools libusb-1.0-0-dev chrony avahi-daemon

echo "== EA Station: ficheros"
install -d /opt/eastation/daemon /opt/eastation/web /opt/eastation/engine/bin /etc/eastation
install -m 755 "$SRC/daemon/eastation.py" /opt/eastation/daemon/
cp -r "$SRC/web/." /opt/eastation/web/
for f in patterns.json users.csv; do
  [ -f /etc/eastation/$f ] || install -m 644 "$SRC/config/$f" /etc/eastation/
done
install -m 644 "$SRC/systemd/"*.service /etc/systemd/system/

echo "== EA Station: motor radio"
if [ -x "$SRC/files/bluestation-bs" ]; then
  install -m 755 "$SRC/files/bluestation-bs" /opt/eastation/engine/bin/bluestation-bs
  echo "   usando binario precompilado files/bluestation-bs"
elif [ -n "$EASTATION_REPO" ] && curl -fsSL -o /tmp/bluestation-bs \
     "https://github.com/$EASTATION_REPO/releases/download/motor-latest/bluestation-bs-arm64"; then
  install -m 755 /tmp/bluestation-bs /opt/eastation/engine/bin/bluestation-bs
  curl -fsSL -o /opt/eastation/engine/bin/bluestation-bs.commit \
    "https://github.com/$EASTATION_REPO/releases/download/motor-latest/bluestation-bs-arm64.commit" || true
  echo "   motor descargado de github.com/$EASTATION_REPO (Releases)"
elif [ -n "$BLUESTATION_REPO" ]; then
  echo "   compilando el motor en la Pi (puede tardar más de 1 hora)"
  MEM=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
  if [ "$IMAGE" = 0 ] && [ "$MEM" -lt 3000 ] && [ ! -f /swap-eastation ]; then
    fallocate -l 3G /swap-eastation && chmod 600 /swap-eastation && mkswap /swap-eastation && swapon /swap-eastation
  fi
  command -v cargo >/dev/null || { curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal; . "$HOME/.cargo/env"; }
  rm -rf /tmp/bs && git clone --depth 1 -b "$BLUESTATION_BRANCH" "$BLUESTATION_REPO" /tmp/bs
  sh "$SRC/tools/engine-name.sh" /tmp/bs || true
  (cd /tmp/bs && cargo build --release -p bluestation-bs)
  install -m 755 /tmp/bs/target/release/bluestation-bs /opt/eastation/engine/bin/bluestation-bs
  rm -rf /tmp/bs "$HOME/.cargo/registry"
  [ -f /swap-eastation ] && { swapoff /swap-eastation; rm -f /swap-eastation; }
else
  echo "   AVISO: sin motor. Pon el binario en files/bluestation-bs o define BLUESTATION_REPO"
fi
echo "== EA Station: driver del SDR"
# SXceiver / SX1255: SoapySX del repo oficial (tejeez/sxxcvr), igual que el asistente de Bost FlowStation
SDR="${EASTATION_SDR:-sx}"                                  # sx (SXceiver + µCell) | mucell | lime | none
SOAPYSX_REPO="${SOAPYSX_REPO:-https://github.com/tejeez/sxxcvr.git}"
MUCELL_REPO="${MUCELL_REPO:-https://github.com/Jankyneering/mu-cell-bb-drivers.git}"
# µCell BB (Jankyneering): también lleva un SX1255, pero con su propio driver (SoapyMuCell, driver=mucell)
# y su overlay, que la Raspberry carga sola desde la EEPROM de la placa. Se instala junto al del
# SXceiver para que la misma imagen sirva con las dos placas (EASTATION_MUCELL=0 para no instalarlo).
install_mucell() {
  if SoapySDRUtil --info 2>/dev/null | grep -q 'libMuCellSupport'; then
    echo "   driver µCell ya instalado"; return 0
  fi
  apt-get install -y --no-install-recommends git make g++ cmake cpp device-tree-compiler \
    libsoapysdr-dev libasound2-dev libssl-dev soapysdr-tools || return 1
  rm -rf /opt/mu-cell-bb-drivers && git clone --depth 1 "$MUCELL_REPO" /opt/mu-cell-bb-drivers || return 1
  local dts=/opt/mu-cell-bb-drivers/raspberry-pi-drivers/mu-cell-bb-dts
  local ovl=/boot/firmware/overlays; [ -d $ovl ] || ovl=/boot/overlays
  if make -C "$dts" overlay && [ -d $ovl ]; then
    install -m 644 "$dts/build/mu-cell-bb_raspberrypi.dtbo" $ovl/ && echo "   overlay µCell en $ovl"
  else
    echo "   AVISO: no se pudo compilar el overlay de la µCell"
  fi
  local src=/opt/mu-cell-bb-drivers/SoapyMuCell
  cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release \
    && cmake --build "$src/build" -j"$(nproc)" && cmake --install "$src/build" && ldconfig || return 1
  SoapySDRUtil --info 2>/dev/null | grep -q 'libMuCellSupport' && echo "   driver µCell instalado (driver=mucell)" \
    || echo "   AVISO: SoapyMuCell compilado pero SoapySDR no lo ve"
}
if [ -d "$SRC/files/soapy" ]; then
  cp -r "$SRC/files/soapy/." /usr/local/lib/ && ldconfig
  echo "   usando el módulo SoapySDR de files/soapy"
elif [ "$SDR" = sx ]; then
  if SoapySDRUtil --info 2>/dev/null | grep -q 'libSXSupport'; then
    echo "   driver SXceiver ya instalado"
  else
    apt-get install -y --no-install-recommends git make g++ cmake libsoapysdr-dev libasound2-dev soapysdr-tools
    apt-get install -y libgpiod-dev 2>/dev/null || true
    rm -rf /opt/sxxcvr && git clone --depth 1 "$SOAPYSX_REPO" /opt/sxxcvr
    SXSRC=/opt/sxxcvr/SoapySX; [ -f "$SXSRC/CMakeLists.txt" ] || SXSRC=/opt/sxxcvr
    cmake -S "$SXSRC" -B "$SXSRC/build" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$SXSRC/build" -j"$(nproc)" && cmake --install "$SXSRC/build" && ldconfig
    SoapySDRUtil --info 2>/dev/null | grep -q 'libSXSupport' && echo "   driver SXceiver instalado (driver=sx)" \
      || echo "   AVISO: SoapySX compilado pero SoapySDR no lo ve"
  fi
  [ "${EASTATION_MUCELL:-1}" = 0 ] || install_mucell || echo "   AVISO: no se pudo instalar el driver de la µCell"
elif [ "$SDR" = mucell ]; then
  install_mucell || echo "   AVISO: no se pudo instalar el driver de la µCell"
elif [ "$SDR" = lime ]; then
  for p in soapysdr-module-lms7 soapysdr0.8-module-lms7 limesuite; do
    apt-cache show "$p" >/dev/null 2>&1 && apt-get install -y "$p" || true
  done
fi

echo "== EA Station: Raspberry (SPI/I2S del SX1255, serie libre para Nextion)"
CFGTXT=/boot/firmware/config.txt; [ -f $CFGTXT ] || CFGTXT=/boot/config.txt
if [ -f $CFGTXT ]; then
  grep -q '^dtparam=spi=on' $CFGTXT || echo 'dtparam=spi=on' >> $CFGTXT
  grep -q '^enable_uart=1' $CFGTXT || echo 'enable_uart=1' >> $CFGTXT
  CMD=$(dirname $CFGTXT)/cmdline.txt
  [ -f $CMD ] && sed -i 's/console=serial0,[0-9]* //' $CMD
fi
echo "eastation" > /etc/hostname
sed -i 's/127.0.1.1.*/127.0.1.1\teastation/' /etc/hosts || true

echo "== EA Station: cuidar la tarjeta SD (logs limitados, log2ram) y watchdog"
python3 /opt/eastation/daemon/eastation.py --setup-sistema || echo "   AVISO: no se pudo completar (se puede hacer desde Sistema en el panel)"

systemctl enable eastation.service eastation-bs.service
if [ $IMAGE = 0 ]; then
  systemctl daemon-reload
  python3 -c "import sys;sys.path.insert(0,'/opt/eastation/daemon');import eastation as e;c=e.Config('/etc/eastation');c.save();print(e.render_engine_config(c))"
  systemctl restart eastation.service
  echo "Listo: abre http://eastation.local  (usuario admin / clave eastation — cámbiala)"
fi
