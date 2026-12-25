from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wheel_util import build_wheel  # noqa: E402

API = os.environ.get("ANDROID_API_LEVEL", "24")
TERMUX_PY_DEB_URL = (
    "https://packages.termux.dev/apt/termux-main/pool/main/p/python/"
    "python_3.14.11_aarch64.deb"
)

PACKAGES = {
    "pydantic-core": {
        "lib": "_pydantic_core",
        "so_path": "pydantic_core/_pydantic_core.so",
    },
    "rpds-py": {
        "lib": "rpds",
        "so_path": "rpds/rpds.so",
    },
}


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "vibe-android-build"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def download(url: str, dest: Path) -> None:
    last: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "vibe-android-build"})
            with urllib.request.urlopen(req, timeout=240) as resp, dest.open("wb") as out:
                shutil.copyfileobj(resp, out)
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"failed to download {url}: {last}")


def prepare_termux_python_libs(work: Path) -> Path:
    """Descarga el paquete real de Python de Termux y expone sus libs .so."""
    py_libs = work / "py-libs"
    py_libs.mkdir()
    deb = work / "python.deb"
    download(TERMUX_PY_DEB_URL, deb)
    # .deb es un ar con data.tar.xz
    import subprocess as _sp
    _sp.run(["ar", "p", str(deb), "data.tar.xz"], check=True,
            stdout=(work / "data.tar.xz").open("wb"))
    with tarfile.open(work / "data.tar.xz") as tf:
        for member in tf.getmembers():
            name = member.name
            if name.endswith("lib/libpython3.14.so") or name.endswith("lib/libpython3.so"):
                tf.extract(member, py_libs, filter="data")
    # Aplana: py-libs/lib/*.so
    lib_dir = py_libs / "lib"
    if not any(lib_dir.glob("libpython*.so")):
        # data/data/com.termux/files/usr/lib/...
        for f in py_libs.rglob("libpython*.so"):
            shutil.copy2(f, py_libs / f.name)
    return py_libs


def main() -> None:
    pkg, ver = sys.argv[1], sys.argv[2]
    out_dir = Path(sys.argv[3])
    info = PACKAGES[pkg]
    ndk = Path(os.environ.get("NDK_DIR") or os.environ["ANDROID_NDK_HOME"])
    bin_dir = ndk / "toolchains" / "llvm" / "prebuilt" / "linux-x86_64" / "bin"
    cc = str(bin_dir / f"aarch64-linux-android{API}-clang")
    cxx = cc + "++"
    ar = str(bin_dir / "llvm-ar")

    meta = fetch_json(f"https://pypi.org/pypi/{pkg}/{ver}/json")
    sdist = [u for u in meta["urls"] if u["packagetype"] == "sdist"][0]
    wheel_meta = [
        u
        for u in meta["urls"]
        if u["filename"].endswith(".whl")
        and "cp314-cp314-" in u["filename"]
        and "aarch64" in u["filename"]
    ][0]

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        py_libs = prepare_termux_python_libs(work)

        # El linker busca libpython3.14.so aquí; en el teléfono lo encontrará
        # en /data/data/com.termux/files/usr/lib (rpath puesto más abajo).
        cfg = work / "pyo3-config.txt"
        cfg.write_text(
            "implementation=CPython\n"
            "version=3.14\n"
            "shared=true\n"
            f"target_abi=CPython-gil_enabled-3.14\n"
            f"lib_name=python3.14\n"
            f"lib_dir={py_libs}\n"
            "pointer_width=64\n"
            "build_flags=\n"
            "suppress_build_script_link_lines=false\n"
        )

        env = os.environ.copy()
        env.pop("PYO3_PYTHON", None)
        env.update(
            {
                "NDK_DIR": str(ndk),
                "ANDROID_NDK_HOME": str(ndk),
                "ANDROID_API_LEVEL": API,
                "CC_aarch64_linux_android": cc,
                "CXX_aarch64_linux_android": cxx,
                "AR_aarch64_linux_android": ar,
                "CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER": cc,
                "PYO3_CONFIG_FILE": str(cfg),
                "PYO3_CROSS": "1",
                "PYO3_CROSS_PYTHON_VERSION": "3.14",
                "RUSTFLAGS": (
                    f"-L native={py_libs} "
                    "-C link-arg=-Wl,-rpath,/data/data/com.termux/files/usr/lib"
                ),
            }
        )
        download(sdist["url"], work / "sdist.tar.gz")
        src = work / "src"
        src.mkdir()
        with tarfile.open(work / "sdist.tar.gz") as tf:
            tf.extractall(src)
        root = next(p for p in src.iterdir() if p.is_dir())

        subprocess.run(
            ["cargo", "build", "--release", "--locked", "--target",
             "aarch64-linux-android", "--lib"],
            cwd=root,
            env=env,
            check=True,
        )
        so = root / "target" / "aarch64-linux-android" / "release" / f"lib{info['lib']}.so"
        if not so.is_file():
            raise RuntimeError(f"compiled library not found: {so}")

        download(wheel_meta["url"], work / "official.whl")
        files: dict[str, tuple[bytes, int]] = {}
        with zipfile.ZipFile(work / "official.whl") as zf:
            names = zf.namelist()
            dist_info = next(
                n.split("/")[0] for n in names if n.split("/")[0].endswith(".dist-info")
            )
            for item in zf.infolist():
                if item.is_dir():
                    continue
                path = item.filename
                if path.startswith(dist_info + "/") or path.endswith(".so"):
                    continue
                mode = ((item.external_attr >> 16) & 0o777) or 0o644
                files[path] = (zf.read(item), mode)
        files[info["so_path"]] = (so.read_bytes(), 0o755)

        wheel = build_wheel(pkg, ver, files, out_dir, pure=False, requires_python=None)
        print(f"built {wheel}", flush=True)


if __name__ == "__main__":
    main()
