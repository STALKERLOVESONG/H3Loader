"""Builds a tiny stand-in for the game's APK, so that the tests need no game files."""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

from h3loader import apk, signing


def _strings(items: list[str]) -> bytes:
    offsets, data = [], b""
    for s in items:
        offsets.append(len(data))
        raw = s.encode("utf-16-le")
        data += struct.pack("<H", len(s)) + raw + b"\0\0"
    data += b"\0" * (-len(data) % 4)
    start = 28 + 4 * len(items)
    return struct.pack("<HHIIIIII", 1, 28, start + len(data), len(items), 0, 0, start, 0) + \
        struct.pack(f"<{len(items)}I", *offsets) + data


def manifest(package: str, code: int, name: str, extract: bool = True) -> bytes:
    pool: list[str] = []

    def s(text: str) -> int:
        if text not in pool:
            pool.append(text)
        return pool.index(text)

    def start(tag: str, attrs: list[tuple[str, object]]) -> bytes:
        body = b""
        for key, value in attrs:
            if isinstance(value, str):
                body += struct.pack("<IIIHBBI", 0xFFFFFFFF, s(key), s(value), 8, 0, 3, s(value))
            else:
                body += struct.pack("<IIIHBBI", 0xFFFFFFFF, s(key), 0xFFFFFFFF, 8, 0, 0x10, value)
        return struct.pack("<HHIIIIIHHHHHH", 0x102, 16, 36 + len(body), 1, 0xFFFFFFFF, 0xFFFFFFFF, s(tag), 20, 20,
                           len(attrs), 0, 0, 0) + body

    def end(tag: str) -> bytes:
        return struct.pack("<HHIIIII", 0x103, 16, 24, 1, 0xFFFFFFFF, 0xFFFFFFFF, s(tag))

    body = start("manifest", [("versionCode", code), ("versionName", name), ("package", package)])
    body += start("uses-permission", [("name", "android.permission.INTERNET")]) + end("uses-permission")
    body += start("application", [("extractNativeLibs", 0xFFFFFFFF if extract else 0)]) + end("application")
    body += end("manifest")
    strings = _strings(pool)
    return struct.pack("<HHI", 3, 8, 8 + len(strings) + len(body)) + strings + body


def build(path: Path, key: signing.Key, code: int = 1, name: str = "test", package: str = apk.PACKAGE,
          extract: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("AndroidManifest.xml", manifest(package, code, name, extract))
        z.writestr(zipfile.ZipInfo("classes.dex"), b"dex" * 5000)
        z.writestr(zipfile.ZipInfo("resources.arsc"), b"res" * 333)
        z.writestr(apk.METADATA, f"metadata {code}".encode() * 1000)
        for lib in ("libmain.so", "libunity.so", "libil2cpp.so", "libovrplatformloader.so"):
            z.writestr(apk.LIB + lib, lib.encode() * 40000)
    signing.sign_apk(path, key)
    return path


def loader(root: Path) -> Path:
    (root / "lib").mkdir(parents=True)
    for n in ("libmain.so", "libfusion.so", "libcoreclr.so", "libdobby.so"):
        (root / "lib" / n).write_bytes(b"ours " + n.encode())
    with zipfile.ZipFile(root / "BepInEx-arm64.zip", "w") as z:
        z.writestr("core/BepInEx.Unity.IL2CPP.dll", b"core")
        z.writestr("config/BepInEx.cfg", b"default")
    with zipfile.ZipFile(root / "dotnet-arm64.zip", "w") as z:
        z.writestr("System.Private.CoreLib.dll", b"corelib")
    return root
