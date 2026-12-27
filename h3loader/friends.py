"""Packs a friend shares from H3 Mod Loader (https://github.com/overseeringeyes/H3-Mod-Loader): reads its link, asks the
friend's PC for the list, and puts the mods on the headset.

The link (h3mods://...) holds the addresses of that PC, a key, and the SHA-256 of its certificate, so nobody else can
answer. Both programs keep mods in the same two folders on the headset: "mustard" (on) and "mustard-off" (off).
"""
from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import json
import re
import socket
import ssl
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import H3Error as PackError

BASE = "/sdcard/Android/data/com.rustltd.h3vr2/files/H3Loader"
ON, OFF = f"{BASE}/mustard", f"{BASE}/mustard-off"
TMP = "/data/local/tmp/h3friend.part"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.mustard")
PROGRAM = re.compile(r"\.(dll|exe|so|apk|jar|dex|bat|cmd|ps1|vbs|js|sh|py|scr|msi|lnk)$", re.I)
WRONG_LIST = "Your friend's PC sent a list that isn't right. Nothing was changed."


@dataclass
class Link:
    text: str
    key: str
    cert: str
    pack: str
    name: str
    addresses: list = field(default_factory=list)


@dataclass
class File:
    name: str
    sha: str
    size: int
    title: str


@dataclass
class Listing:
    name: str
    files: list
    kept: int = 0          # mods of the pack that its owner's loader never sends

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


def _clean(s) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+", " ", str(s or "")).strip()[:60]


def _address(a) -> Optional[tuple]:
    m = re.fullmatch(r"([A-Za-z0-9.-]{1,120}|\[[0-9a-fA-F:.%]{2,60}\]):(\d{1,5})", str(a or ""))
    return (m.group(1).strip("[]"), int(m.group(2))) if m and 0 < int(m.group(2)) < 65536 else None


def read_link(text: str) -> Link:
    m = re.search(r"h3mods://([A-Za-z0-9_-]{60,2000})", text or "")
    try:
        raw = base64.urlsafe_b64decode(m.group(1) + "=" * (-len(m.group(1)) % 4))
        at = 0

        def take(n: int) -> bytes:
            nonlocal at
            at += n
            if at > len(raw):
                raise ValueError("short")
            return raw[at - n:at]

        if take(1) != b"\1":
            raise PackError("This link was made by a newer H3 Mod Loader than this program knows.")
        key, cert, pack = take(16).hex(), take(32).hex(), take(6).hex()
        addresses = [take(take(1)[0]).decode("utf-8") for _ in range(take(1)[0])]
        addresses = [a for a in addresses if _address(a)]
        name = _clean(take(take(1)[0]).decode("utf-8"))
        if not addresses:
            raise ValueError("no address")
    except (AttributeError, ValueError, UnicodeDecodeError) as exc:
        raise PackError("That isn't a whole H3 Mod Loader link. It starts with h3mods:// and is one long line.") from exc
    return Link(m.group(0), key, cert, pack, name, addresses)


class Friend:
    """A connection to the PC that shares the pack."""

    def __init__(self, link: Link, me: str = "H3Loader"):
        self.link, self.me = link, me
        self.sock: Optional[ssl.SSLSocket] = None
        self.file = None

    def close(self) -> None:
        for x in (self.file, self.sock):
            try:
                x and x.close()
            except OSError:
                pass
        self.file = self.sock = None

    def __enter__(self) -> "Friend":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _dial(self, address: str) -> ssl.SSLSocket:
        raw = socket.create_connection(_address(address), timeout=6)
        try:
            raw.settimeout(10)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE   # the link says which certificate it has to be
            s = ctx.wrap_socket(raw)
        except BaseException:
            raw.close()
            raise
        if hashlib.sha256(s.getpeercert(binary_form=True) or b"").hexdigest() != self.link.cert:
            s.close()
            raise PackError("Another PC answered at this address. Ask your friend for a new link.")
        s.settimeout(60)
        return s

    def _open(self) -> None:
        self.close()
        why = ("Your friend's PC can't be reached. Their H3 Mod Loader has to be open with sharing on, and you both need "
               "the same Wi-Fi or VPN (or they allow the internet).")
        pool = concurrent.futures.ThreadPoolExecutor(10)
        tries = [pool.submit(self._dial, a) for a in self.link.addresses[:10]]
        pool.shutdown(wait=False)
        for t in concurrent.futures.as_completed(tries):
            try:
                self.sock = t.result()
            except PackError as exc:
                why = str(exc)
                continue
            except (OSError, ValueError):
                continue
            for other in tries:
                if other is not t:
                    other.add_done_callback(lambda o: None if o.exception() else o.result().close())
            self.file = self.sock.makefile("rb")
            return
        raise PackError(why)

    def _ask(self, want: str, sha: str = "", start: int = 0) -> int:
        """Length of what comes next."""
        line = json.dumps({"v": 1, "key": self.link.key, "want": want, "sha": sha, "name": self.me, "from": start}) + "\n"
        reply = b""
        for fresh in (self.sock is None, True):     # the friend's PC hangs up after 45 quiet seconds: call again once
            try:
                if fresh:
                    self._open()
                self.sock.sendall(line.encode())
                reply = self.file.readline(4097)
            except OSError:
                reply = b""
            if reply or fresh and self.sock is None:
                break
        try:
            a = json.loads(reply)
            ok, error, length = bool(a["ok"]), a.get("error"), int(a.get("length") or 0)
        except (ValueError, KeyError, TypeError) as exc:
            raise PackError("Your friend's PC closed the connection. Try again.") from exc
        if not ok:
            raise PackError({"link": "This link doesn't work any more. Ask your friend for a new one.",
                             "changed": "Your friend changed the pack just now. Try again."}
                            .get(error, "Your friend's PC said no."))
        return length

    def listing(self) -> Listing:
        length = self._ask("list")
        if not 2 <= length <= 4 << 20:
            raise PackError(WRONG_LIST)
        try:
            d = json.loads(self.file.read(length).decode("utf-8"))
            files = [File(f["name"], f["sha"], int(f["size"]), _clean(f.get("title")) or f["name"]) for f in d["files"]]
            good = all(NAME.fullmatch(f.name) and ".." not in f.name and re.fullmatch("[0-9a-f]{64}", f.sha)
                       and 0 < f.size <= 2 << 30 for f in files)
            kept, name = int(d.get("kept") or 0), _clean(d.get("name")) or self.link.name or "Friend's pack"
        except OSError as exc:
            raise PackError("The connection to your friend's PC broke off. Try again.") from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise PackError(WRONG_LIST) from exc
        out = Listing(name, files, kept)
        if not good or len(files) > 400 or out.size > 20 << 30 or len({f.name.lower() for f in files}) != len(files):
            raise PackError(WRONG_LIST)
        return out

    def get(self, f: File, to: Path, got: Callable[[int], None]) -> None:
        """Fetches one file and checks it. A download that broke off carries on where it stopped."""
        have = to.stat().st_size if to.is_file() else 0
        if have > f.size:
            to.unlink()
            have = 0
        if have < f.size:
            left = self._ask("file", f.sha, have)
            if left != f.size - have:
                self.close()
                raise PackError("Your friend changed the pack just now. Try again.")
            try:
                with open(to, "ab") as w:
                    while left:
                        got(f.size - left)
                        b = self.file.read(min(1 << 18, left))
                        if not b:
                            raise OSError("closed")
                        w.write(b)
                        left -= len(b)
            except OSError as exc:
                self.close()
                raise PackError(f"The connection broke off at {f.title} ({exc}). Try again: it carries on from there.") from exc
            except BaseException:
                self.close()          # stopped by the user: the rest of this file is still on its way
                raise
        h = hashlib.sha256()
        with open(to, "rb") as r:
            for b in iter(lambda: r.read(1 << 20), b""):
                h.update(b)
        bad = "it arrived damaged" if h.hexdigest() != f.sha else check(to)
        if bad:
            to.unlink()
            raise PackError(f"{f.title} was turned down: {bad}.")


def check(path: Path) -> Optional[str]:
    """What is wrong with a .mustard file, or None. A pack is data: no programs, no paths out of the zip, no zip bombs."""
    try:
        with zipfile.ZipFile(path) as z:
            entries = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return "it is damaged"
    if len(entries) > 60000:
        return "it has too many files inside"
    if not any(e.filename == "manifest.json" for e in entries):
        return "it is not a mod"
    for e in entries:
        n = e.filename.replace("\\", "/")
        if n.startswith("/") or ":" in n or ".." in n.split("/"):
            return "it has a file with an unsafe name"
        if PROGRAM.search(n):
            return f"it has a program inside ({n.rsplit('/', 1)[-1]})"
        if e.file_size > 20 << 20 and e.file_size / max(1, e.compress_size) > 200:
            return "it is packed in a way the game turns down"
    return "it is too big when unpacked" if sum(e.file_size for e in entries) > 6 << 30 else None


class Shelf:
    """The packs on the headset. shell(script) -> output, push(local, remote)."""

    def __init__(self, shell: Callable[[str], str], push: Callable[[Path, str], None]):
        self.shell, self.push = shell, push

    def must(self, script: str, what: str) -> None:
        out = self.shell(f"{script} && echo __OK__").strip()
        if not out.endswith("__OK__"):
            raise PackError(f"{what} failed: {out[-300:]}")

    def sums(self, names) -> dict:
        """{"mustard/x.mustard" or "mustard-off/x.mustard": SHA-256} of those that are there."""
        out: dict = {}
        names = list(names)
        for i in range(0, len(names), 40):
            both = " ".join(f"{d}/{n}" for n in names[i:i + 40] for d in ("mustard", "mustard-off"))
            for m in re.finditer(r"^\\?([0-9a-f]{64}) [ *](mustard(?:-off)?/\S+)", self.shell(
                    f"cd {BASE} && sha256sum {both} 2>/dev/null; true"), re.M):
                out[m.group(2)] = m.group(1)
        return out

    def room(self, need: int) -> None:
        df = self.shell("df -k /sdcard | tail -n 1").split()
        if len(df) > 3 and df[3].isdigit() and int(df[3]) << 10 < need:
            raise PackError(f"Not enough space on the headset: {need >> 20} MB needed, {int(df[3]) >> 10} MB free.")

    def copy(self, local: Path, name: str, sha: str) -> None:
        """The file only gets its real name when it has arrived whole."""
        part = f"{ON}/{name}.part"
        self.push(local, TMP)
        try:
            self.must(f"mkdir -p {ON} && rm -f {part} && cp {TMP} {part}", f"Copying {name}")
            if sha not in self.shell(f"sha256sum {part}"):
                self.shell(f"rm -f {part}")
                raise PackError(f"{name} arrived damaged on the headset. Try another cable or USB port.")
            self.must(f"{{ chmod a+rw {part} 2>/dev/null; mv -f {part} {ON}/{name} && rm -f {OFF}/{name}; }}", f"Copying {name}")
        finally:
            self.shell(f"rm -f {TMP}")

    def switch(self, name: str, on: bool) -> None:
        self.must(f"mkdir -p {ON} {OFF} && mv -f {OFF if on else ON}/{name} {ON if on else OFF}/{name}", f"Switching {name}")


def pack_name(file: str) -> str:
    """A file name the game takes, made the same way as in H3 Mod Loader."""
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", re.sub(r"\.mustard$", "", file, flags=re.I))
    return (re.sub(r"\.{2,}", ".", s).strip("-._")[:110] or "mod") + ".mustard"


def remembered(folder: Path) -> list:
    """The links used before, newest first: [{"link", "name", "files"}]."""
    out = []
    for p in sorted(folder.glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(p.read_text("utf-8"))
            read_link(d["link"])
            out.append(d)
        except (OSError, ValueError, KeyError, TypeError, PackError):
            continue
    return out


def install(friend: Friend, pack: Listing, shelf: Shelf, folder: Path, say: Callable[[str, float], None]) -> dict:
    """Makes the headset's copy of the pack the same as the friend's. Files of it that the friend took out are switched
    off, not deleted; mods from elsewhere stay as they are. Returns {"copied", "back", "off", "same"}."""
    folder.mkdir(parents=True, exist_ok=True)
    note = folder / f"{friend.link.pack}.json"
    try:
        before = [n for n in json.loads(note.read_text("utf-8"))["files"] if NAME.fullmatch(n)]
    except (OSError, ValueError, KeyError, TypeError):
        before = []
    say("Looking at what is on the headset", 0)
    gone = [n for n in before if n.lower() not in {f.name.lower() for f in pack.files}]
    there = shelf.sums([f.name for f in pack.files] + gone)
    count = {"copied": 0, "back": 0, "off": 0, "same": 0}
    need = []
    for f in pack.files:
        if there.get(f"mustard/{f.name}") == f.sha:
            count["same"] += 1
        elif there.get(f"mustard-off/{f.name}") == f.sha:
            shelf.switch(f.name, True)
            count["back"] += 1
        else:
            need.append(f)
    total = sum(f.size for f in need) or 1
    if need:
        shelf.room(total + max(f.size for f in need) + (300 << 20))
    ours = set(before) | {f.name for f in pack.files if f not in need}

    def remember() -> None:
        note.write_text(json.dumps({"link": friend.link.text, "name": pack.name, "files": sorted(ours)}), "utf-8")

    done = 0
    for f in need:
        part = folder / f"{f.sha}.part"
        friend.get(f, part, lambda n: say(f"Getting {f.title}", (done + n * 0.6) / total))
        say(f"Copying {f.title} to the headset", (done + f.size * 0.6) / total)
        shelf.copy(part, f.name, f.sha)
        part.unlink()
        ours.add(f.name)
        remember()
        done += f.size
        count["copied"] += 1
    for n in gone:
        if f"mustard/{n}" in there:
            shelf.switch(n, False)
            count["off"] += 1
    ours -= set(gone)
    remember()
    say("Done", 1)
    return count
