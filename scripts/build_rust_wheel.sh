#!/usr/bin/env bash
set -euo pipefail

pkg="$1"
ver="$2"
out="${3:-wheelhouse}"

mkdir -p work "$out"
url="$(curl -fsSL "https://pypi.org/pypi/${pkg}/${ver}/json" | jq -r '.urls[] | select(.packagetype=="sdist") | .url' | head -n1)"
if [[ -z "$url" || "$url" == "null" ]]; then
  echo "no sdist found for ${pkg}==${ver}" >&2
  exit 1
fi
echo "Downloading $url"
curl -fsSL --retry 3 --max-time 180 -o work/sdist.tar.gz "$url"
rm -rf src raw-wheels stubs
mkdir -p src raw-wheels stubs
tar xzf work/sdist.tar.gz -C src --strip-components=1

ndk_bin="$NDK_DIR/toolchains/llvm/prebuilt/linux-x86_64/bin"
api="${ANDROID_API_LEVEL:-24}"
export CC_aarch64_linux_android="$ndk_bin/aarch64-linux-android${api}-clang"
export CXX_aarch64_linux_android="$ndk_bin/aarch64-linux-android${api}-clang++"
export AR_aarch64_linux_android="$ndk_bin/llvm-ar"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$ndk_bin/aarch64-linux-android${api}-clang"
export PYO3_CROSS=1
export PYO3_CROSS_PYTHON_VERSION=3.14
export ANDROID_API_LEVEL="$api"
export ANDROID_NDK_HOME="$NDK_DIR"

# PyO3 on Android links against libpython; use a stub with the same SONAME as
# Termux's real libpython3.14.so (already loaded in the Python process).
echo 'int vibe_python_link_stub;' > stubs/stub.c
"$CC_aarch64_linux_android" -shared -fPIC -Wl,-soname,libpython3.14.so \
  -o stubs/libpython3.14.so stubs/stub.c
cp stubs/libpython3.14.so stubs/libpython3.so

export RUSTFLAGS="-L native=$PWD/stubs -C link-arg=-Wl,-rpath,/data/data/com.termux/files/usr/lib"

pybin="$(command -v python)"
pydir="$(dirname "$pybin")"
pyminor="$(python -c 'import sys; print(f"python{sys.version_info[0]}.{sys.version_info[1]}")')"
interp="$pydir/$pyminor"
[[ -x "$interp" ]] || interp="$pybin"
echo "Using host interpreter $interp for maturin metadata"

(
  cd src
  maturin build --release --target aarch64-linux-android \
    --interpreter "$interp" --out ../raw-wheels
)
python scripts/normalize_wheel.py raw-wheels/*.whl "$out"
