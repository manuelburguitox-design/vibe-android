from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wheel_util import _record_line  # noqa: E402

VERSION = "3.2.9"
OFFICIAL_WHL = f"mistral_vibe-{VERSION}-cp312-abi3-manylinux_2_28_aarch64.whl"


def check_aarch64_elf(label: str, data: bytes) -> None:
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise RuntimeError(f"{label} is not an ELF binary")
    if data[4] != 2:
        raise RuntimeError(f"{label} is not 64-bit")
    endian = "little" if data[5] == 1 else "big"
    machine = int.from_bytes(data[18:20], endian)
    if machine != 183:
        raise RuntimeError(f"{label} is not AArch64 (e_machine={machine})")


def repack_vibe_wheel(
    official: Path, vibe_rs: Path, native_so: Path, out_dir: Path
) -> Path:
    with zipfile.ZipFile(official) as zf:
        names = zf.namelist()
        dist_info = None
        for name in names:
            top = name.split("/")[0]
            if top.endswith(".dist-info") and f"{top}/METADATA" in names:
                meta = zf.read(f"{top}/METADATA").decode("utf-8", "replace")
                if re.search(r"^Name:\s*mistral-vibe\s*$", meta, re.M | re.I):
                    dist_info = top
                    break
        if dist_info is None:
            raise RuntimeError("mistral-vibe dist-info not found in official wheel")
        rs_bytes = vibe_rs.read_bytes()
        so_bytes = native_so.read_bytes()
        check_aarch64_elf("vibe-rs", rs_bytes)
        check_aarch64_elf("_native.abi3.so", so_bytes)
        seen_rs = seen_so = False
        files: dict[str, tuple[bytes, int]] = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            path = info.filename
            mode = ((info.external_attr >> 16) & 0o777) or 0o644
            if path == f"{dist_info}/WHEEL" or path == f"{dist_info}/RECORD":
                continue
            if path == "vibe/_bin/vibe-rs":
                files[path] = (rs_bytes, 0o755)
                seen_rs = True
            elif path == "mistralai_vibe_local_harness/_native.abi3.so":
                files[path] = (so_bytes, 0o755)
                seen_so = True
            else:
                files[path] = (zf.read(info), mode)
        if not seen_rs:
            files["vibe/_bin/vibe-rs"] = (rs_bytes, 0o755)
        if not seen_so:
            files["mistralai_vibe_local_harness/_native.abi3.so"] = (so_bytes, 0o755)
    wheel_text = (
        "\n".join(
            [
                "Wheel-Version: 1.0",
                "Generator: vibe-android",
                "Root-Is-Purelib: false",
                "Tag: py3-none-any",
            ]
        )
        + "\n"
    )
    files[f"{dist_info}/WHEEL"] = (wheel_text.encode(), 0o644)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"mistral_vibe-{VERSION}-py3-none-any.whl"
    records: list[str] = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(files):
            data, mode = files[path]
            info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = (0o100000 | (mode & 0o777)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
            records.append(_record_line(path, data))
        rec_path = f"{dist_info}/RECORD"
        records.append(f"{rec_path},,")
        info = zipfile.ZipInfo(rec_path, date_time=(1980, 1, 1, 0, 0, 0))
        info.external_attr = (0o100000 | 0o644) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, ("\n".join(records) + "\n").encode())
    print(f"Repacked {out}", flush=True)
    return out


def download_pure_wheel(name: str, ver: str, dest: Path) -> Path:
    url = f"https://pypi.org/pypi/{name}/{ver}/json"
    req = urllib.request.Request(url, headers={"User-Agent": "vibe-android-build"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        meta = json.load(resp)
    wheels = [
        u
        for u in meta["urls"]
        if u["filename"].endswith("-py3-none-any.whl")
        or u["filename"].endswith("-py2.py3-none-any.whl")
    ]
    if not wheels:
        raise RuntimeError(f"{name}=={ver} has no py3-none-any wheel")
    wheel = wheels[0]
    out = dest / wheel["filename"]
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(wheel["url"], timeout=120) as resp:
                out.write_bytes(resp.read())
            if out.stat().st_size != wheel["size"]:
                raise RuntimeError(f"size mismatch for {wheel['filename']}")
            return out
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"failed to download {wheel['filename']}: {last_err}")


def main() -> None:
    artifacts = Path(sys.argv[1])
    official_dir = Path(sys.argv[2])
    dist = Path(sys.argv[3])
    repo = Path(__file__).resolve().parents[1]
    bundle = dist / "bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    wheelhouse = bundle / "wheelhouse"
    wheelhouse.mkdir(parents=True)

    vibe_rs = artifacts / "vibe-rs"
    native_so = artifacts / "_native.abi3.so"
    if not vibe_rs.is_file():
        raise RuntimeError(f"missing {vibe_rs}")
    if not native_so.is_file():
        raise RuntimeError(f"missing {native_so}")
    official = official_dir / OFFICIAL_WHL
    if not official.is_file():
        raise RuntimeError(f"missing {official}")

    repack_vibe_wheel(official, vibe_rs, native_so, wheelhouse)

    produced = sorted(artifacts.glob("*.whl"))
    if not produced:
        raise RuntimeError("no produced wheels in artifacts")
    for wheel in produced:
        shutil.copy2(wheel, wheelhouse / wheel.name)
        print(f"included built wheel {wheel.name}", flush=True)

    req_lines = (
        (repo / "scripts" / "requirements-pure.txt")
        .read_text()
        .splitlines()
    )
    for line in req_lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, ver = line.split("==", 1)
        wheel = download_pure_wheel(name, ver, wheelhouse)
        print(f"included pure wheel {wheel.name}", flush=True)

    shutil.copy2(repo / "scripts" / "install.sh", bundle / "install.sh")
    (bundle / "install.sh").chmod(0o755)

    tar_path = dist / f"vibe-{VERSION}-android-arm64-bundle.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(bundle, arcname="vibe-android-bundle")
    digest = hashlib.sha256(tar_path.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  {tar_path.name}\n")
    print(f"Bundle: {tar_path} ({tar_path.stat().st_size} bytes)")
    print(f"SHA256: {digest}")


if __name__ == "__main__":
    main()
