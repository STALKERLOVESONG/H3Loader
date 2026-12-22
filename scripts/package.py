"""Makes the release zip: python scripts/package.py [--loader out/loader] [--out out/release]

Takes only files that git knows, plus the loader that build-loader.ps1 made, and scans the result.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from h3loader import __version__  # noqa: E402

TAKE = ("h3loader/", "docs/", "examples/", "licenses/", "scripts/generate-refs.ps1", "H3Loader.bat", "README.md",
        "CHANGELOG.md", "THIRD-PARTY.md", "LICENSE")


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--loader", type=Path, default=ROOT / "out" / "loader")
    a.add_argument("--out", type=Path, default=ROOT / "out" / "release")
    args = a.parse_args()
    if not (args.loader / "lib" / "libfusion.so").is_file():
        sys.exit(f"No loader in {args.loader}. Run scripts\\build-loader.ps1 first.")
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, stdout=subprocess.PIPE).stdout
    files = {n: ROOT / n for n in names.decode().split("\0") if n.startswith(TAKE)}
    files.update({f"loader/{p.relative_to(args.loader).as_posix()}": p for p in args.loader.rglob("*") if p.is_file()})
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"H3Loader-{__version__}.zip"
    with zipfile.ZipFile(out, "w") as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(f"H3Loader/{name}", (2026, 1, 1, 0, 0, 0))  # fixed date: same input, same zip
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".zip") else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[name].read_bytes())
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (args.out / f"{out.name}.sha256").write_text(f"{digest}  {out.name}\n", "utf-8", newline="\n")
    print(f"{out} ({out.stat().st_size:,} bytes, {len(files)} files)\nSHA-256 {digest}")
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "scan.py"), str(out)]).returncode


if __name__ == "__main__":
    sys.exit(main())
