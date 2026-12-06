#!/bin/sh
# Pone el nombre de EA Station al motor antes de compilarlo, para que los
# dashboards del core Brew muestren "EA Station (Bost FlowStation)".
# Uso: engine-name.sh <carpeta del código de bost-flowstation>
set -e
F="${1:-.}/crates/tetra-core/src/lib.rs"
NAME="${EASTATION_ENGINE_NAME:-EA Station (Bost FlowStation)}"
sed -i "s|^pub const PRODUCT_NAME: &str = \".*\";|pub const PRODUCT_NAME: \&str = \"$NAME\";|" "$F"
grep -q "^pub const PRODUCT_NAME: &str = \"$NAME\";" "$F" || { echo "engine-name: no se pudo cambiar el nombre en $F" >&2; exit 1; }
echo "engine-name: motor como \"$NAME\""
