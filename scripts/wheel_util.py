from __future__ import annotations

import base64
import hashlib
import re
import zipfile
from pathlib import Path


def _record_line(path: str, data: bytes) -> str:
    digest = (
        base64.urlsafe_b64encode(hashlib.sha256(data).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{path},sha256={digest},{len(data)}"


def build_wheel(
    dist_name: str,
    version: str,
    files: dict[str, tuple[bytes, int]],
    out_dir: Path,
    *,
    pure: bool = False,
    requires_python: str | None = ">=3.12",
) -> Path:
    norm_dist = re.sub(r"[-_.]+", "_", dist_name)
    dist_info = f"{norm_dist}-{version}.dist-info"
    metadata = ["Metadata-Version: 2.1", f"Name: {dist_name}", f"Version: {version}"]
    if requires_python:
        metadata.append(f"Requires-Python: {requires_python}")
    metadata_text = "\n".join(metadata) + "\n"
    wheel_text = (
        "\n".join(
            [
                "Wheel-Version: 1.0",
                "Generator: vibe-android",
                f"Root-Is-Purelib: {'true' if pure else 'false'}",
                "Tag: py3-none-any",
            ]
        )
        + "\n"
    )
    all_files = dict(files)
    all_files[f"{dist_info}/METADATA"] = (metadata_text.encode(), 0o644)
    all_files[f"{dist_info}/WHEEL"] = (wheel_text.encode(), 0o644)
    filename = f"{norm_dist}-{version}-py3-none-any.whl"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / filename
    records: list[str] = []
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(all_files):
            data, mode = all_files[path]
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
    return out_path
