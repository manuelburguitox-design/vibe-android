from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wheel_util import build_wheel  # noqa: E402

COMMON = ["-shared", "-fPIC", "-O2", "-Wl,-z,max-page-size=16384"]


def fetch_sdist(pkg: str, ver: str, dest: Path) -> Path:
    req = urllib.request.Request(
        f"https://pypi.org/pypi/{pkg}/{ver}/json",
        headers={"User-Agent": "vibe-android-build"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        meta = json.load(resp)
    sdists = [u for u in meta["urls"] if u["packagetype"] == "sdist"]
    if not sdists:
        raise RuntimeError(f"no sdist for {pkg}=={ver}")
    url = sdists[0]["url"]
    arc = dest / sdists[0]["filename"]
    print(f"downloading {url}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as resp, arc.open("wb") as out:
        shutil.copyfileobj(resp, out)
    return arc


def extract_sdist(arc: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc) as tf:
        tf.extractall(dest)
    dirs = [p for p in dest.iterdir() if p.is_dir()]
    if len(dirs) != 1:
        raise RuntimeError(f"unexpected sdist layout: {[p.name for p in dirs]}")
    return dirs[0]


def run(cmd: list[str], cwd: Path) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def cc() -> str:
    return os.environ["ANDROID_CC"]


def pyinc() -> str:
    return os.environ["PYTHON_INCLUDE"]


def build_tree_sitter(root: Path, pkg_dir: Path, out: Path, version: str) -> Path:
    so = pkg_dir / "_binding.so"
    srcs = [
        "tree_sitter/core/lib/src/lib.c",
        "tree_sitter/binding/language.c",
        "tree_sitter/binding/lookahead_iterator.c",
        "tree_sitter/binding/node.c",
        "tree_sitter/binding/parser.c",
        "tree_sitter/binding/point.c",
        "tree_sitter/binding/query.c",
        "tree_sitter/binding/query_cursor.c",
        "tree_sitter/binding/query_predicates.c",
        "tree_sitter/binding/range.c",
        "tree_sitter/binding/tree.c",
        "tree_sitter/binding/tree_cursor.c",
        "tree_sitter/binding/module.c",
    ]
    cmd = [
        cc(),
        *COMMON,
        "-std=c11",
        "-fvisibility=hidden",
        "-Wno-cast-function-type",
        "-Werror=implicit-function-declaration",
        "-D_POSIX_C_SOURCE=200112L",
        "-D_DEFAULT_SOURCE",
        "-DPY_SSIZE_T_CLEAN",
        "-DTREE_SITTER_HIDE_SYMBOLS",
        f'-DPY_TS_VERSION="{version}"',
        "-I",
        pyinc(),
        "-I",
        "tree_sitter/binding",
        "-I",
        "tree_sitter/core/lib/include",
        "-I",
        "tree_sitter/core/lib/src",
        *srcs,
        "-o",
        str(so),
    ]
    run(cmd, root)
    files: dict[str, tuple[bytes, int]] = {}
    for name in ("__init__.py", "__init__.pyi", "py.typed"):
        path = root / "tree_sitter" / name
        if path.exists():
            files[f"tree_sitter/{name}"] = (path.read_bytes(), 0o644)
    files["tree_sitter/_binding.so"] = (so.read_bytes(), 0o755)
    return build_wheel("tree-sitter", version, files, out, pure=False)


def build_tree_sitter_bash(
    root: Path, pkg_dir: Path, out: Path, version: str
) -> Path:
    so = pkg_dir / "_binding.abi3.so"
    srcs = ["bindings/python/tree_sitter_bash/binding.c", "src/parser.c"]
    if (root / "src" / "scanner.c").exists():
        srcs.append("src/scanner.c")
    cmd = [
        cc(),
        *COMMON,
        "-std=c11",
        "-fvisibility=hidden",
        "-DPY_SSIZE_T_CLEAN",
        "-DTREE_SITTER_HIDE_SYMBOLS",
        "-DPy_LIMITED_API=0x030A0000",
        "-I",
        pyinc(),
        "-I",
        "src",
        *srcs,
        "-o",
        str(so),
    ]
    run(cmd, root)
    files: dict[str, tuple[bytes, int]] = {}
    src_pkg = root / "bindings" / "python" / "tree_sitter_bash"
    for path in src_pkg.iterdir():
        if path.is_file() and (
            path.suffix in {".py", ".pyi"} or path.name == "py.typed"
        ):
            files[f"tree_sitter_bash/{path.name}"] = (path.read_bytes(), 0o644)
    queries = root / "queries"
    for path in queries.rglob("*"):
        if path.is_file():
            rel = path.relative_to(queries).as_posix()
            files[f"tree_sitter_bash/queries/{rel}"] = (path.read_bytes(), 0o644)
    files["tree_sitter_bash/_binding.abi3.so"] = (so.read_bytes(), 0o755)
    return build_wheel("tree-sitter-bash", version, files, out, pure=False)


def build_setproctitle(root: Path, pkg_dir: Path, out: Path, version: str) -> Path:
    so = pkg_dir / "_setproctitle.so"
    srcs = [
        "src/setproctitle.c",
        "src/spt_debug.c",
        "src/spt_setup.c",
        "src/spt_status.c",
        "src/spt_strlcpy.c",
    ]
    cmd = [
        cc(),
        *COMMON,
        f'-DSPT_VERSION="{version}"',
        "-DHAVE_SYS_PRCTL_H=1",
        "-I",
        pyinc(),
        "-I",
        "src",
        *srcs,
        "-o",
        str(so),
    ]
    run(cmd, root)
    files: dict[str, tuple[bytes, int]] = {}
    pkg_src = root / "pkg" / "setproctitle"
    for path in pkg_src.iterdir():
        if path.is_file():
            files[f"setproctitle/{path.name}"] = (path.read_bytes(), 0o644)
    files["setproctitle/_setproctitle.so"] = (so.read_bytes(), 0o755)
    return build_wheel("setproctitle", version, files, out, pure=False)


def build_pyyaml(root: Path, pkg_dir: Path, out: Path, version: str) -> Path:
    del pkg_dir
    files: dict[str, tuple[bytes, int]] = {}
    for path in (root / "lib" / "yaml").rglob("*.py"):
        rel = path.relative_to(root / "lib").as_posix()
        files[rel] = (path.read_bytes(), 0o644)
    return build_wheel("PyYAML", version, files, out, pure=True)


BUILDERS = {
    "tree-sitter": build_tree_sitter,
    "tree-sitter-bash": build_tree_sitter_bash,
    "setproctitle": build_setproctitle,
    "pyyaml": build_pyyaml,
}


def main() -> None:
    pkg, ver = sys.argv[1], sys.argv[2]
    out = Path(sys.argv[3] if len(sys.argv) > 3 else "wheelhouse")
    if pkg not in BUILDERS:
        raise SystemExit(f"unknown package {pkg}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        arc = fetch_sdist(pkg, ver, work)
        root = extract_sdist(arc, work / "src")
        pkg_dir = work / "build"
        pkg_dir.mkdir()
        wheel = BUILDERS[pkg](root, pkg_dir, out, ver)
        print(f"built {wheel}", flush=True)


if __name__ == "__main__":
    main()
