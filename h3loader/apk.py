"""Checks a store APK and builds the patched one from it.

Every entry of the store APK is copied byte for byte (still compressed). Only these change:
  lib/arm64-v8a/libmain.so    H3Loader's own (Unity's is kept next to it as libmain.orig.so)
  lib/arm64-v8a/*.so          + libfusion.so and the .NET runtime
  AndroidManifest.xml         + the microphone permission (voice chat)
  classesN.dex, libEOSSDK.so  only with the optional online add-on (see docs/online.md)
The purchase check, the platform libraries and the rest of the game's code are left as they are.
"""
from __future__ import annotations

import json
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import H3Error, __version__, manifest, signing

GAMES = json.loads(Path(__file__).with_name("games.json").read_text("utf-8"))
PACKAGE = GAMES["package"]
LIB = "lib/arm64-v8a/"
METADATA = "assets/bin/Data/Managed/Metadata/global-metadata.dat"
PERMISSIONS = ["android.permission.RECORD_AUDIO"]
MARKER = "assets/h3loader.json"
NEEDED = [LIB + n for n in ("libmain.so", "libunity.so", "libil2cpp.so")] + [METADATA, "AndroidManifest.xml"]


@dataclass
class Game:
    path: Path
    code: int
    name: str
    unity: str = ""


@dataclass
class Loader:
    """The built loader: <root>/lib/*.so and the two payload zips."""
    root: Path
    libs: list[Path] = field(default_factory=list)

    @classmethod
    def open(cls, root: Path) -> "Loader":
        libs = sorted((root / "lib").glob("*.so"))
        names = {p.name for p in libs}
        for need in ("libmain.so", "libfusion.so", "libcoreclr.so", "libdobby.so"):
            if need not in names:
                raise H3Error(f"The loader files are missing ({root / 'lib' / need}). Download the release zip, or run "
                              "scripts\\build-loader.ps1 if you cloned the source.")
        for need in ("BepInEx-arm64.zip", "dotnet-arm64.zip"):
            if not (root / need).is_file():
                raise H3Error(f"The loader files are missing ({root / need}).")
        return cls(root, libs)


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise H3Error(f"Can't open {path} as an APK ({exc}).") from exc


def version_of(path: Path) -> tuple[str, int, str]:
    """(package, version code, version name)"""
    with _open(path) as z:
        try:
            a = manifest.attributes(z.read("AndroidManifest.xml"), "manifest")
        except (KeyError, ValueError, IndexError, struct.error) as exc:
            raise H3Error(f"{path.name} has no readable AndroidManifest.xml.") from exc
    return str(a.get("package", "")), int(a.get("versionCode", 0)), str(a.get("versionName", ""))


def is_patched(path: Path) -> bool:
    with _open(path) as z:
        return LIB + "libfusion.so" in z.namelist()


def known_versions() -> str:
    return ", ".join(f"{v['name']} ({v['code']})" for v in GAMES["versions"])


def check_store_apk(path: Path) -> Game:
    """Stops unless path is an unchanged store APK of a game version H3Loader knows."""
    if not path.is_file():
        raise H3Error(f"{path} doesn't exist.")
    package, code, name = version_of(path)
    if package != PACKAGE:
        raise H3Error(f"{path.name} is {package or 'not the game'}, not H3VR2 ({PACKAGE}).")
    if is_patched(path):
        raise H3Error(f"{path.name} already has H3Loader in it. The patcher needs the original store APK.")
    if signing.verify_apk(path) not in GAMES["signer_sha256"]:
        raise H3Error(f"{path.name} isn't signed by the game's developer. H3Loader only works with an unchanged copy "
                      "from the Meta store.")
    for v in GAMES["versions"]:
        if v["code"] == code and v["name"] == name:
            break
    else:
        raise H3Error(f"H3Loader doesn't know game version {name} ({code}). It knows: {known_versions()}.\n"
                      "Nothing was changed. Look for a newer H3Loader release that lists this version.")
    with _open(path) as z:
        names = set(z.namelist())
        missing = [n for n in NEEDED if n not in names]
        if missing:
            raise H3Error(f"{path.name} is missing {', '.join(missing)}.")
        app = manifest.attributes(z.read("AndroidManifest.xml"), "application")
    if not app.get("extractNativeLibs"):
        raise H3Error("This game version doesn't unpack its libraries (extractNativeLibs), which H3Loader needs.")
    return Game(path, code, name, v["unity"])


def read_metadata(path: Path) -> bytes:
    with _open(path) as z:
        return z.read(METADATA)


class _Writer:
    """A small zip writer that can copy compressed entries unchanged and aligns stored ones."""

    def __init__(self, f):
        self.f = f
        self.central: list[bytes] = []

    def _entry(self, name: str, method: int, crc: int, csize: int, size: int, date: tuple[int, int], attr: int,
               data) -> None:
        raw = name.encode("utf-8")
        flags = 0 if raw.isascii() else 0x800
        offset = self.f.tell()
        extra = b""
        if method == 0:
            align = 16384 if name.endswith(".so") else 4
            pad = -(offset + 30 + len(raw) + 6) % align  # 0xD935: Android's alignment field (id, size, alignment)
            extra = struct.pack("<HHH", 0xD935, 2 + pad, align) + b"\0" * pad
        self.f.write(struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, flags, method, *date, crc, csize, size,
                                 len(raw), len(extra)) + raw + extra)
        self.f.write(data)
        self.central.append(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flags, method, *date, crc, csize,
                                        size, len(raw), 0, 0, 0, 0, attr, offset) + raw)

    def copy(self, src, item: zipfile.ZipInfo, name: str = "") -> None:
        src.seek(item.header_offset)
        head = src.read(30)
        n, x = struct.unpack_from("<HH", head, 26)
        src.seek(item.header_offset + 30 + n + x)
        data = src.read(item.compress_size)
        if head[:4] != b"PK\x03\x04" or len(data) != item.compress_size:
            raise H3Error(f"The APK is damaged ({item.filename}).")
        d = item.date_time
        date = (d[3] << 11 | d[4] << 5 | d[5] // 2, (d[0] - 1980) << 9 | d[1] << 5 | d[2])
        self._entry(name or item.filename, item.compress_type, item.CRC, item.compress_size, item.file_size, date,
                    item.external_attr, data)

    def add(self, name: str, data: bytes) -> None:
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        packed = z.compress(data) + z.flush()
        self._entry(name, 8, zlib.crc32(data), len(packed), len(data), (0, 0x21), 0, packed)

    def finish(self) -> None:
        start = self.f.tell()
        cd = b"".join(self.central)
        self.f.write(cd + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(self.central), len(self.central), len(cd),
                                      start, 0))


def patch(game: Game, loader: Loader, key: signing.Key, out: Path, online: Optional[Path] = None) -> Path:
    """Writes the patched, signed APK to out."""
    ours = {p.name: p for p in loader.libs}
    dex: list[Path] = []
    if online:
        ours["libEOSSDK.so"] = online / "libEOSSDK.so"
        dex = sorted(online.glob("*.dex"))
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    try:
        with _open(game.path) as z, open(game.path, "rb") as src, open(part, "wb") as f:
            names = set(z.namelist())
            w = _Writer(f)
            for item in z.infolist():
                name = item.filename
                if name == LIB + "libmain.so":
                    w.copy(src, item, LIB + "libmain.orig.so")
                elif name == "AndroidManifest.xml":
                    w.add(name, manifest.add_permissions(z.read(item), PERMISSIONS))
                elif name.startswith(LIB) and name[len(LIB):] in ours:
                    raise H3Error(f"The game already has a {name}, which H3Loader would replace. Stopping.")
                elif not _is_v1_signature(name):
                    w.copy(src, item)
            for name, path in sorted(ours.items()):
                w.add(LIB + name, path.read_bytes())
            n = 2
            for path in dex:
                while f"classes{n}.dex" in names:
                    n += 1
                w.add(f"classes{n}.dex", path.read_bytes())
                names.add(f"classes{n}.dex")
            w.add(MARKER, json.dumps({"h3loader": __version__, "game": game.name, "code": game.code,
                                      "online": bool(online)}).encode())
            w.finish()
        signing.sign_apk(part, key)
        check_patched(part, game, loader)
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out


def _is_v1_signature(name: str) -> bool:
    return name.startswith("META-INF/") and name.count("/") == 1 and \
        name.upper().endswith((".SF", ".RSA", ".EC", ".DSA", "/MANIFEST.MF"))


def check_patched(path: Path, game: Game, loader: Loader) -> None:
    """Reads the finished APK back: signature, CRCs, and that only the intended entries differ."""
    signing.verify_apk(path)
    with _open(path) as new, _open(game.path) as old:
        a = {i.filename: (i.CRC, i.file_size) for i in old.infolist() if not _is_v1_signature(i.filename)}
        b = {i.filename: (i.CRC, i.file_size) for i in new.infolist()}
        a[LIB + "libmain.orig.so"] = a[LIB + "libmain.so"]
        wrong = [n for n in a if n not in (LIB + "libmain.so", "AndroidManifest.xml") and b.get(n) != a[n]]
        for p in loader.libs:
            data = p.read_bytes()
            if b.get(LIB + p.name) != (zlib.crc32(data), len(data)):
                wrong.append(LIB + p.name)
        if wrong or new.testzip():
            raise H3Error(f"The patched APK didn't come out right ({', '.join(wrong[:3]) or 'bad data'}).")
        have = manifest.permissions(new.read("AndroidManifest.xml"))
        if any(p not in have for p in PERMISSIONS):
            raise H3Error("The patched APK is missing the microphone permission.")
