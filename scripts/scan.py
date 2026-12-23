"""Looks for things that must never be published: game files, keys, tokens, addresses, personal paths.

  python scripts/scan.py                 the files here (except ignored ones) and the whole git history
  python scripts/scan.py some.zip ...    release files, before uploading them

Any binary that isn't listed in known-binaries.txt is refused, so game code or assets can't slip in under another name.
Put your own private words (your name, e-mail address, headset serial) in scan-private.txt, one per line. Git ignores it.
"""
from __future__ import annotations

import hashlib
import io
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWN = {line.split()[0] for line in (ROOT / "scripts" / "known-binaries.txt").read_text("utf-8").splitlines()
         if line and not line.startswith("#")}
# Built from native/ by build-loader.ps1, so their checksum changes; only allowed in a release zip.
BUILT = re.compile(r"(^|/)loader/lib/lib(main|fusion)\.so$")
# The headset app that build-app.py makes: its own package, and only its own kinds of files. Any other APK is refused.
APP = "io.github.stalkerlovesong.h3loader".encode("utf-16-le")
APP_COMPILED = re.compile(r"AndroidManifest\.xml|resources\.arsc|classes\.dex|res/(drawable|mipmap)[\w-]*/icon\w*\.xml|"
                          r"META-INF/[\w-]+\.(SF|RSA)|META-INF/MANIFEST\.MF")
APP_FILES = re.compile(r"assets/(games\.json|licenses/[\w.-]+|loader/(BepInEx|dotnet)-arm64\.zip|loader/lib/lib[\w.]+\.so)")

BAD_NAMES = re.compile(r"""(?ix)
    \.(apk|aab|apks|xapk|obb|hdog|bundle|assets|ress|pem|p12|pfx|jks|keystore|der|dll|pdb|aar|jar|log|tar|ab)$
    | (^|/)(global-metadata\.dat|libil2cpp[^/]*\.so|libunity\.so|libEOSSDK\.so|scan-private\.txt|\.env[^/]*|id_(rsa|ed25519)[^/]*)$
    | (^|/)(refs|third_party|interop|interop-device|dummy|decompiled[^/]*|readable-cs|out|bin|obj)/""")
CODE = {
    "private key": rb"-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/=]{20}",
    "GitHub token": rb"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})",
    "API key": rb"\b(AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{30,}|xox[abprs]-[A-Za-z0-9-]{20,})",
    "Epic client ID": rb"\bxyza7891[A-Za-z0-9]{24}\b",
    "secret in code": rb"(?i)(client_?secret|deployment_?id|sandbox_?id|password|passwd|api_?key)\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']",
    "headset serial": rb"\b(1WM|2G0|230|340|350)[A-Z][A-Z0-9]{10}\b",
    "dumped game code": rb"//\s*RVA:\s*0x|\[Address\(RVA|\[Token\(Token\s*=",
    "home folder": rb"/(home|Users)/(?!<)[A-Za-z][A-Za-z0-9_.-]+/",
}
ALWAYS = {
    "Windows user folder": rb"(?i)[a-z]:[\\/]+users[\\/]+(?!<|you[\\/]|public[\\/]|%|\[)[a-z0-9_.~ -]{2,}[\\/]",
}
EMAIL = re.compile(rb"\b[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
OK_EMAIL = re.compile(rb"(?i)@users\.noreply\.github\.com$|^noreply@anthropic\.com$")
METADATA_MAGIC = b"\xaf\x1b\xb1\xfa"


def private_words() -> list[bytes]:
    p = ROOT / "scan-private.txt"
    if not p.is_file():
        print("Note: no scan-private.txt, so your own name and address aren't searched for.")
        return []
    return [w.strip().lower().encode() for w in p.read_text("utf-8").splitlines() if len(w.strip()) > 2]


class Scan:
    def __init__(self) -> None:
        self.words, self.found, self.files, self.seen = private_words(), [], 0, set()

    def hit(self, where: str, what: str, data: bytes = b"") -> None:
        shown = data[:12].decode("utf-8", "replace") + ("…" if len(data) > 12 else "")
        self.found.append(f"{where}: {what}{' (' + ascii(shown) + ')' if data else ''}")

    def names(self, name: str, where: str) -> None:
        if BAD_NAMES.search(name):
            self.hit(where, "a file that must not be published")
        for w in self.words:
            if w in name.lower().encode():
                self.hit(where, "a private word in the file name")

    def content(self, name: str, data: bytes, where: str, known: bool = False, release: bool = False,
                compiled: bool = False) -> None:
        """known: inside a listed upstream file, whose own strings (their paths and addresses) are fine."""
        self.files += 1
        if release and data.startswith(b"PK\x03\x04") and name.endswith(".apk"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if APP in z.read("AndroidManifest.xml") and \
                        all(APP_COMPILED.fullmatch(n) or APP_FILES.fullmatch(n) for n in z.namelist()):
                    for n in z.namelist():
                        self.content(n, z.read(n), f"{where} > {n}", release=True, compiled=bool(APP_COMPILED.fullmatch(n)))
                    return
        digest = hashlib.sha256(data).hexdigest()
        known = known or digest in KNOWN
        binary = b"\0" in data
        if binary and not known and not compiled and not (release and BUILT.search(name)):
            if not (release and name.endswith(".zip")):
                self.hit(where, "a binary that isn't in known-binaries.txt")
        if data.startswith(METADATA_MAGIC):
            self.hit(where, "IL2CPP game metadata")
        low = data.lower()
        for w in self.words:
            if w in low or (binary and w.decode().encode("utf-16-le") in low):
                self.hit(where, "a private word")
        flat = data.replace(b"\0", b"") if binary else data  # finds UTF-16 text too
        for what, rx in ({} if known else ALWAYS if binary else {**ALWAYS, **CODE}).items():
            for part in ((data, flat) if binary else (data,)):
                m = re.search(rx, part)
                if m:
                    self.hit(where, what, m.group())
                    break
        if not known and not binary and not name.startswith("licenses/") and "/licenses/" not in name:
            for m in EMAIL.finditer(data):
                if not OK_EMAIL.search(m.group()):
                    self.hit(where, "an e-mail address", m.group())
        if data.startswith(b"PK\x03\x04"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                inside = z.namelist()
                if "AndroidManifest.xml" in inside:
                    self.hit(where, "an Android app")
                for n in inside:
                    if n.endswith("/"):
                        continue
                    if not known:
                        self.names(n, f"{where} > {n}")
                    self.content(n, z.read(n), f"{where} > {n}", known, release)

    def files_here(self) -> None:
        names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0")
        for name in sorted({n.decode() for n in names if n}):
            p = ROOT / name
            if p.is_file():
                self.names(name, name)
                self.content(name, p.read_bytes(), name)

    def history(self) -> int:
        commits = git("rev-list", "--all").decode().split()
        for c in commits:
            who = git("show", "-s", "--format=%an%n%ae%n%cn%n%ce%n%B", c)
            for m in EMAIL.finditer(who):
                if not OK_EMAIL.search(m.group()):
                    self.hit(f"commit {c[:9]}", "an e-mail address", m.group())
            for w in self.words:
                if w in who.lower():
                    self.hit(f"commit {c[:9]}", "a private word in the author or message")
        # Every path there ever was: the list of objects below names each content only once.
        paths = git("log", "--all", "-m", "--root", "--format=", "--name-only", "-z").split(b"\0")
        for name in sorted({p.decode("utf-8", "replace").strip() for p in paths if p.strip()}):
            self.names(name, f"history {name}")
        for line in git("rev-list", "--all", "--objects").decode().splitlines():
            oid, _, name = line.partition(" ")
            if not name or oid in self.seen or git("cat-file", "-t", oid).strip() != b"blob":
                continue
            self.seen.add(oid)
            self.content(name, git("cat-file", "blob", oid), f"history {oid[:9]} {name}")
        return len(commits)


def git(*args: str) -> bytes:
    r = subprocess.run(["git", "-C", str(ROOT), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        sys.exit(f"git {args[0]} failed: {r.stderr.decode('utf-8', 'replace')}")
    return r.stdout


def main() -> int:
    s = Scan()
    if sys.argv[1:]:
        for arg in sys.argv[1:]:
            p = Path(arg)
            s.content(p.name, p.read_bytes(), p.name, release=True)
        what = f"{len(sys.argv) - 1} release file(s)"
    else:
        s.files_here()
        what = f"the files here and {s.history()} commit(s)"
    for f in s.found:
        print("FOUND  " + f)
    print(f"Scanned {what}: {s.files} files, {len(s.found)} problem(s).")
    return 1 if s.found else 0


if __name__ == "__main__":
    sys.exit(main())
