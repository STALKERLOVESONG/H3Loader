"""The scan must find planted secrets, in files, in deleted files and inside zips. Everything here is made up."""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOREPLY = "someone@users.noreply.github.com"


def zipped(name: str, data: bytes) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, data)
    return b.getvalue()


# Put together here, so that this file doesn't trip the scan itself.
PLANTED = {
    "a.txt": (b"-----BEGIN RSA " + b"PRIVATE KEY-----\n" + b"MIIEowIBAAKCAQEA" * 3, "private key"),
    "b.txt": (b"token = ghp" + b"_" + b"a1B2" * 9, "GitHub token"),
    "c.txt": (b"id xyza" + b"7891" + b"abcdefghijkl" * 2, "Epic client ID"),
    "d.txt": (b"mail someone" + b"@" + b"example.org", "e-mail address"),
    "e.txt": (b"C:" + b"\\Users\\" + b"Somebody\\x", "Windows user folder"),
    "f.txt": (b"serial 2G0" + b"YC1ZF9B0XYZ", "headset serial"),
    "g.txt": (b"my name is Secret Person", "private word"),
    "h.cs": (b"// RVA" + b": 0x1234 Offset", "dumped game code"),
    "i.txt": (b"\xaf\x1b\xb1\xfa" + b"\0" * 20, "game metadata"),
    "j.txt": (b"\x7fELF\0\0\0", "known-binaries"),
    "k.txt": (zipped("AndroidManifest.xml", b"x"), "Android app"),
    "l.txt": (zipped("deep/readme.txt", b"Secret Person"), "private word"),
    "refs/m.txt": (b"x", "must not be published"),
    "game.apk": (b"x", "must not be published"),
}


class ScanTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else \
            tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = Path(t.name)
        (self.repo / "scripts").mkdir()
        for n in ("scan.py", "known-binaries.txt"):
            shutil.copy(ROOT / "scripts" / n, self.repo / "scripts" / n)
        (self.repo / "scan-private.txt").write_text("secret person\n")
        (self.repo / ".gitignore").write_text("scan-private.txt\n")
        (self.repo / "fine.txt").write_text("Nothing to see. C:\\Users\\<you>\\x\n")
        self.git("init", "-q")
        self.commit("start")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=X", "-c", f"user.email={self.mail}",
                        "-c", "core.autocrlf=false", *args], check=True, capture_output=True)

    mail = NOREPLY

    def commit(self, text):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", text)

    def scan(self, *args):
        r = subprocess.run([sys.executable, str(self.repo / "scripts" / "scan.py"), *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout + r.stderr

    def test_clean_repo_passes(self):
        code, out = self.scan()
        self.assertEqual(code, 0, out)

    def test_finds_planted_things_now_and_after_deleting(self):
        for name, (data, _) in PLANTED.items():
            p = self.repo / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(data)
        for step in ("in the files", "in the history"):
            code, out = self.scan()
            self.assertEqual(code, 1)
            for name, (_, what) in PLANTED.items():
                with self.subTest(step, name=name):
                    self.assertTrue(any(name in l and what in l for l in out.splitlines()), f"{name}: {what}\n{out}")
            if step == "in the files":
                self.commit("oops")
                for name in PLANTED:
                    (self.repo / name).unlink()
                self.commit("removed")

    def test_finds_a_private_address_on_a_commit(self):
        self.mail = "real.person" + "@" + "example.org"
        self.commit("x")
        code, out = self.scan()
        self.assertEqual(code, 1)
        self.assertIn("commit", out)

    def test_release_zip(self):
        z = self.repo.parent / f"{self.repo.name}.zip"
        self.addCleanup(lambda: z.unlink(missing_ok=True))
        z.write_bytes(zipped("H3Loader/loader/lib/libmain.so", b"\x7fELF\0"))
        self.assertEqual(self.scan(z)[0], 0)
        z.write_bytes(zipped("H3Loader/loader/lib/libunity.so", b"\x7fELF\0"))
        self.assertEqual(self.scan(z)[0], 1)

    def test_only_our_own_app_passes(self):
        p = self.repo.parent / f"{self.repo.name}.apk"
        self.addCleanup(lambda: p.unlink(missing_ok=True))
        ours, game = ("\0" + n for n in ("io.github.stalkerlovesong.h3loader", "com.rustltd.h3vr2"))
        for package, extra, want in ((ours, "classes.dex", 0), (game, "classes.dex", 1), (ours, "lib/arm64-v8a/libil2cpp.so", 1),
                                     (ours, "assets/loader/lib/libother.so", 1), (ours, "classes2.dex", 1)):
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("AndroidManifest.xml", package.encode("utf-16-le"))
                z.writestr(extra, b"dex\0")
            with self.subTest(package=package, extra=extra):
                code, out = self.scan(p)
                self.assertEqual(code, want, out)


if __name__ == "__main__":
    unittest.main()
