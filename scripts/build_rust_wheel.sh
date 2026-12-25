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
rm -rf src raw-wheels
mkdir -p src raw-wheels
tar xzf work/sdist.tar.gz -C src --strip-components=1

ndk_bin="$NDK_DIR/toolchains/llvm/prebuilt/linux-x86_64/bin"
export CC_aarch64_linux_android="$ndk_bin/aarch64-linux-android${ANDROID_API_LEVEL:-24}-clang"
export CXX_aarch64_linux_android="$ndk_bin/aarch64-linux-android${ANDROID_API_LEVEL:-24}-clang++"
export AR_aarch64_linux_android="$ndk_bin/llvm-ar"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$ndk_bin/aarch64-linux-android${ANDROID_API_LEVEL:-24}-clang"
export PYO3_CROSS=1
export PYO3_CROSS_PYTHON_VERSION=3.14
export ANDROID_API_LEVEL="${ANDROID_API_LEVEL:-24}"
export ANDROID_NDK_HOME="$NDK_DIR"

(
  cd src
  maturin build --release --target aarch64-linux-android \
    --interpreter "$(command -v python)" --out ../raw-wheels
)
python scripts/normalize_wheel.py raw-wheels/*.whl "$out"
