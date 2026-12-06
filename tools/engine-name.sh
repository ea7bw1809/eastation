#!/bin/sh
# Pone el nombre de EA Station al motor antes de compilarlo, para que los
# dashboards del core Brew muestren "EA Station/v<versión> (FlowStation v…)".
# La versión de EA Station la lee el motor al arrancar de la variable
# EASTATION_VERSION (la pone el daemon), así no hay que recompilar al actualizar.
# Uso: engine-name.sh <carpeta del código de bost-flowstation>
set -e
D="${1:-.}"
NAME="${EASTATION_ENGINE_NAME:-EA Station}"
F="$D/crates/tetra-core/src/lib.rs"
sed -i "s|^pub const PRODUCT_NAME: &str = \".*\";|pub const PRODUCT_NAME: \&str = \"$NAME\";|" "$F"
grep -q "^pub const PRODUCT_NAME: &str = \"$NAME\";" "$F" || { echo "engine-name: no se pudo cambiar el nombre en $F" >&2; exit 1; }
B="$D/crates/tetra-entities/src/net_brew/mod.rs"
OLD='user_agent: format!("{}/{}", tetra_core::PRODUCT_NAME, tetra_core::STACK_VERSION),'
NEW='user_agent: match std::env::var("EASTATION_VERSION") { Ok(v) if !v.trim().is_empty() => format!("{}/v{} (FlowStation {})", tetra_core::PRODUCT_NAME, v.trim(), tetra_core::STACK_VERSION), _ => format!("{}/{}", tetra_core::PRODUCT_NAME, tetra_core::STACK_VERSION) },'
if grep -qF "$OLD" "$B"; then
  python3 - "$B" "$OLD" "$NEW" <<'PY' 2>/dev/null || perl -0pi -e 's/\Quser_agent: format!("{}\/{}", tetra_core::PRODUCT_NAME, tetra_core::STACK_VERSION),\E/'"$(printf '%s' "$NEW" | sed 's/[\/&]/\\&/g')"'/' "$B"
import sys; p,o,n=sys.argv[1:]; s=open(p).read(); open(p,'w').write(s.replace(o,n,1))
PY
  grep -qF 'EASTATION_VERSION' "$B" || { echo "engine-name: no se pudo poner la versión en $B" >&2; exit 1; }
else
  echo "engine-name: aviso, no encontré el user_agent del Brew (solo cambia el nombre)" >&2
fi
# que el hash no salga como "-modified"
if [ -d "$D/.git" ]; then git -C "$D" update-index --assume-unchanged crates/tetra-core/src/lib.rs crates/tetra-entities/src/net_brew/mod.rs 2>/dev/null || true; fi
echo "engine-name: motor como \"$NAME/v<EASTATION_VERSION> (FlowStation …)\""
