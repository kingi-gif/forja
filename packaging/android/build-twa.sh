#!/bin/sh
# Construye un APK/AAB Trusted Web Activity de Forja (requiere JDK, Android SDK y bubblewrap).
# Uso: FORJA_TWA_HOST=mi-equipo.tailnet.ts.net FORJA_ANDROID_SHA256=AA:BB:... packaging/android/build-twa.sh [salida]
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
OUT="${1:-$ROOT/dist/android}"
if [ -z "${FORJA_TWA_HOST:-}" ] || [ -z "${FORJA_ANDROID_SHA256:-}" ]; then
  echo "Faltan FORJA_TWA_HOST y/o FORJA_ANDROID_SHA256." >&2
  echo "La PWA ya se puede instalar desde Chrome en Android; esto solo compila el APK/AAB de tienda." >&2
  exit 2
fi
if ! command -v bubblewrap >/dev/null 2>&1 && ! command -v npx >/dev/null 2>&1; then
  echo "bubblewrap/npx no está instalado; instala Node.js y Android SDK para compilar el TWA." >&2
  exit 3
fi
if [ ! -f "$ROOT/forja/static/manifest.json" ]; then
  echo "Falta la PWA de Forja; ejecuta antes: bin/forja package" >&2
  exit 4
fi
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT INT TERM
sed "s|\${FORJA_TWA_HOST}|$FORJA_TWA_HOST|g; s|\${FORJA_ANDROID_SHA256}|$FORJA_ANDROID_SHA256|g" \
  "$ROOT/packaging/android/twa-manifest.template.json" > "$TMP/twa-manifest.json"
mkdir -p "$OUT"
if command -v bubblewrap >/dev/null 2>&1; then
  BUBBLEWRAP="bubblewrap"
else
  BUBBLEWRAP="npx --yes @bubblewrap/cli"
fi
$BUBBLEWRAP init --manifest "$TMP/twa-manifest.json" --directory "$OUT"
(cd "$OUT" && $BUBBLEWRAP build)
echo "TWA generado en $OUT"
echo "Publica packaging/android/assetlinks.template.json (rellenando la huella) en https://$FORJA_TWA_HOST/.well-known/assetlinks.json"
