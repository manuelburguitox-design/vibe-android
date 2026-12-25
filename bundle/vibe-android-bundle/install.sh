#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -z "${PREFIX:-}" ] || [ ! -d "$PREFIX" ] || [ ! -x "$PREFIX/bin/bash" ]; then
  echo "Este instalador debe ejecutarse dentro de Termux." >&2
  exit 1
fi

missing=()
dpkg -s python-cryptography >/dev/null 2>&1 || missing+=("python-cryptography")
dpkg -s python-brotli >/dev/null 2>&1 || missing+=("python-brotli")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Instalando paquetes de Termux necesarios: ${missing[*]}"
  pkg install -y "${missing[@]}"
fi

PY="$PREFIX/bin/python"
VENV="${VIBE_VENV:-$HOME/.local/share/vibe/venv}"
echo "Creando entorno virtual en $VENV"
rm -rf "$VENV"
"$PY" -m venv --system-site-packages "$VENV"

echo "Instalando Vibe y dependencias desde el wheelhouse local (sin resolver red, sin compilar)..."
"$VENV/bin/python" -m pip install --no-deps --no-index --disable-pip-version-check \
  --no-warn-script-location "$DIR"/wheelhouse/*.whl

mkdir -p "$PREFIX/bin"
cat > "$PREFIX/bin/vibe" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
if [ -z "${NVIDIA_API_KEY:-}" ] && [ -f "$HOME/.nvidia_api_key" ]; then
  NVIDIA_API_KEY="$(cat "$HOME/.nvidia_api_key")"
  export NVIDIA_API_KEY
fi
if [ -z "${MISTRAL_API_KEY:-}" ] && [ -f "$HOME/.mistral_api_key" ]; then
  MISTRAL_API_KEY="$(cat "$HOME/.mistral_api_key")"
  export MISTRAL_API_KEY
fi
exec "$HOME/.local/share/vibe/venv/bin/vibe" "$@"
EOF
chmod 755 "$PREFIX/bin/vibe"

echo "Listo. Prueba: vibe --version"
"$VENV/bin/vibe" --version || true
