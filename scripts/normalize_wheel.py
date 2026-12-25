from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wheel_util import build_wheel  # noqa: E402


def normalize_wheel(src: Path, out_dir: Path) -> Path:
    with zipfile.ZipFile(src) as zf:
        names = zf.namelist()
        dist_info = next(
            n.split("/")[0] for n in names if n.split("/")[0].endswith(".dist-info")
        )
        metadata = zf.read(f"{dist_info}/METADATA").decode("utf-8", "replace")
        name_match = re.search(r"^Name:\s*(.+)$", metadata, re.M)
        version_match = re.search(r"^Version:\s*(.+)$", metadata, re.M)
        if not name_match or not version_match:
            raise RuntimeError(f"cannot read Name/Version from {src}")
        name = name_match.group(1).strip()
        version = version_match.group(1).strip()
        files: dict[str, tuple[bytes, int]] = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            path = info.filename
            if path.startswith(f"{dist_info}/"):
                continue
            mode = ((info.external_attr >> 16) & 0o777) or 0o644
            if path.endswith(".so"):
                base_dir, _, base = path.rpartition("/")
                if base.endswith(".abi3.so"):
                    new_base = base
                else:
                    module = base.split(".")[0]
                    new_base = f"{module}.so"
                path = f"{base_dir}/{new_base}" if base_dir else new_base
                mode = 0o755
            files[path] = (zf.read(info), mode)
    return build_wheel(name, version, files, out_dir, pure=False, requires_python=None)


def main() -> None:
    src = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    wheel = normalize_wheel(src, out_dir)
    print(wheel)


if __name__ == "__main__":
    main()
