"""Optional: prepares Epic's online files from an EOS Android SDK zip that the user downloaded themselves.

H3Loader ships none of Epic's files (docs/online.md says why). This takes libEOSSDK.so and the Java classes out of the
user's own SDK download, and turns the classes into a .dex with Google's D8 (needs Java 11 or newer).
"""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Optional

from . import H3Error

R8_URL = "https://dl.google.com/dl/android/maven2/com/android/tools/r8/8.7.18/r8-8.7.18.jar"
R8_SHA256 = "58366f77067207c39a17d469de7b05701d2877212a9c55201bcb0af43e59e903"
GLUE = Path(__file__).with_name("h3vr2mp-online.dex")


def ready(folder: Path) -> Optional[Path]:
    names = ("libEOSSDK.so", "eos-1-classes.dex", "eos-2-h3vr2mp.dex")
    return folder if all((folder / n).is_file() for n in names) else None


def _aar(sdk: Path) -> bytes:
    if sdk.suffix.lower() == ".aar":
        return sdk.read_bytes()
    with zipfile.ZipFile(sdk) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".aar") and "static" in n.lower()]
        if not names:
            raise H3Error(f"{sdk.name} has no static-stdc++ .aar in it. Download the EOS SDK for Android.")
        return z.read(names[0])


def prepare(sdk: Path, folder: Path, fetch) -> Path:
    if not GLUE.is_file():
        raise H3Error(f"{GLUE.name} is missing from this copy of H3Loader.")
    java = shutil.which("java")
    if not java:
        raise H3Error("This step needs Java 11 or newer (for example from https://adoptium.net).")
    if not sdk.is_file():
        raise H3Error(f"{sdk} doesn't exist.")
    work = folder / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        try:
            with zipfile.ZipFile(io.BytesIO(_aar(sdk))) as z:
                so, classes = z.read("jni/arm64-v8a/libEOSSDK.so"), z.read("classes.jar")
        except (KeyError, zipfile.BadZipFile) as exc:
            raise H3Error(f"{sdk.name} isn't the EOS SDK for Android ({exc}).") from exc
        r8 = folder / "r8.jar"
        if not r8.is_file():
            data = fetch(R8_URL, 64 << 20)
            if hashlib.sha256(data).hexdigest() != R8_SHA256:
                raise H3Error("The D8 download doesn't match its known SHA-256.")
            r8.write_bytes(data)
        (work / "classes.jar").write_bytes(classes)
        r = subprocess.run([java, "-cp", str(r8), "com.android.tools.r8.D8", "--release", "--min-api", "29",
                            "--output", str(work), str(work / "classes.jar")], capture_output=True, text=True)
        if r.returncode or not (work / "classes.dex").is_file():
            raise H3Error(f"D8 failed: {(r.stderr or r.stdout)[-600:]}")
        (work / "classes.dex").replace(folder / "eos-1-classes.dex")
        (folder / "eos-2-h3vr2mp.dex").write_bytes(GLUE.read_bytes())
        (folder / "libEOSSDK.so").write_bytes(so)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return folder
