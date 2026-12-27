"""The friend's side of H3 Mod Loader (a TLS server speaking its lines) and a pretend headset."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import socket
import ssl
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
sys.dont_write_bytecode = True

from fake_headset import FakeHeadset  # noqa: E402
from h3loader import H3Error, __main__ as cli, signing  # noqa: E402


def pack(text: str, extra: str = "") -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(zipfile.ZipInfo("manifest.json"), json.dumps({"id": "x", "name": text}))
        if extra:
            z.writestr(zipfile.ZipInfo(extra), "x")
    return b.getvalue()


class Host:
    def __init__(self, folder: Path, files: dict):
        key, self.files, self.key, self.listing = signing.Key.create(), files, "ab" * 16, None
        self.cert, self.drop = hashlib.sha256(key.cert).hexdigest(), 0
        num = signing._int
        rsa = signing._der(0x30, num(0), num(key.n), num(key.e), num(key.d), num(key.p), num(key.q),
                           num(key.d % (key.p - 1)), num(key.d % (key.q - 1)), num(pow(key.q, -1, key.p)))
        pem = folder / "host.pem"
        pem.write_text("".join(f"-----BEGIN {n}-----\n{base64.encodebytes(d).decode()}-----END {n}-----\n"
                               for n, d in (("RSA PRIVATE KEY", rsa), ("CERTIFICATE", key.cert))))
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(pem)
        self.door = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self.loop, daemon=True).start()

    def link(self, cert="", key="") -> str:
        a = f"127.0.0.1:{self.door.getsockname()[1]}".encode()
        raw = (b"\1" + bytes.fromhex(key or self.key) + bytes.fromhex(cert or self.cert) + b"\1\2\3\4\5\6" + b"\1"
               + bytes([len(a)]) + a + b"\4Pals")
        return "h3mods://" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def loop(self) -> None:
        while True:
            try:
                c, _ = self.door.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c) -> None:
        with contextlib.suppress(OSError), c, self.ctx.wrap_socket(c, server_side=True) as s, s.makefile("rb") as r:
            while line := r.readline():
                q = json.loads(line)
                if q["key"] != self.key:
                    s.sendall(b'{"ok":false,"error":"link","length":0}\n')
                    return
                if q["want"] == "list":
                    d = self.listing or json.dumps({"name": "Pals", "kept": 1, "files": [
                        {"name": n, "sha": hashlib.sha256(b).hexdigest(), "size": len(b), "title": n[:-8]}
                        for n, b in self.files.items()]}).encode()
                else:
                    d = next(b for b in self.files.values() if hashlib.sha256(b).hexdigest() == q["sha"])[q["from"]:]
                s.sendall(json.dumps({"ok": True, "error": "", "length": len(d)}).encode() + b"\n")
                if q["want"] == "file" and self.drop:
                    s.sendall(d[:self.drop])
                    self.drop = 0
                    return
                s.sendall(d)


class FriendTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="h3friend")
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.dev = FakeHeadset(self.dir / "quest")
        self.home = self.dev.files / "H3Loader"
        (self.home / "mustard").mkdir(parents=True)
        (self.home / "mustard" / "mine.mustard").write_bytes(b"mine")
        self.host = Host(self.dir, {"gun.mustard": pack("gun"), "map.mustard": pack("map")})
        self.addCleanup(self.host.door.close)

    def run_cli(self, *args, answer="yes") -> str:
        out = io.StringIO()
        with mock.patch.object(cli, "connect", lambda a: self.dev), contextlib.redirect_stdout(out), \
                mock.patch("builtins.input", lambda q="": answer if "yes" in q else ""):
            cli.run(cli.parser().parse_args(["--data", str(self.dir / "data"), *args]))
        return out.getvalue()

    def there(self, folder="mustard") -> list:
        return sorted(p.name for p in (self.home / folder).glob("*"))

    def test_get_update_and_take_out(self):
        self.assertIn("2 copied", self.run_cli("friend", "join: " + self.host.link()))
        self.assertEqual(self.there(), ["gun.mustard", "map.mustard", "mine.mustard"])
        self.host.files = {"gun.mustard": pack("gun 2")}
        self.assertIn("1 copied, 0 switched on again, 1 switched off", self.run_cli("friend"))  # the link from last time
        self.assertEqual((self.home / "mustard/gun.mustard").read_bytes(), pack("gun 2"))
        self.assertEqual((self.there(), self.there("mustard-off")), (["gun.mustard", "mine.mustard"], ["map.mustard"]))
        self.assertRegex(self.run_cli("status"), r"Packs: +2 on, 1 off")
        self.host.files["map.mustard"] = pack("map")
        self.assertIn("0 copied, 1 switched on again", self.run_cli("friend"))

    def test_saying_no_changes_nothing(self):
        with self.assertRaises(H3Error):
            self.run_cli("friend", self.host.link(), answer="no")
        self.assertEqual(self.there(), ["mine.mustard"])

    def test_broken_off_download_carries_on(self):
        self.host.drop = 50
        with self.assertRaisesRegex(H3Error, "broke off"):
            self.run_cli("friend", self.host.link())
        self.assertIn("2 copied", self.run_cli("friend", self.host.link()))

    def test_turned_down(self):
        for link, why in ((self.host.link(cert="00" * 32), "Another PC"), (self.host.link(key="00" * 16), "doesn't work"),
                          (self.host.link()[:-20], "whole"), ("https://x", "whole")):
            with self.assertRaisesRegex(H3Error, why):
                self.run_cli("friend", link)
        for name, extra, why in (("a.mustard", "x/evil.dll", "program"), ("a.mustard", "../up.png", "unsafe"),
                                 ("../a.mustard", "", "isn't right"), ("a b.mustard", "", "isn't right"),
                                 ("a.dll", "", "isn't right")):
            self.host.files = {name: pack("bad", extra)}
            with self.assertRaisesRegex(H3Error, why):
                self.run_cli("friend", self.host.link())
        for listing in (b"{}", b"[1]", b'{"files":[{"name":1}]}', b"\xff\xff"):
            self.host.listing = listing
            with self.assertRaisesRegex(H3Error, "isn't right"):
                self.run_cli("friend", self.host.link())
        self.assertEqual(self.there(), ["mine.mustard"])

    def test_add_a_pack(self):
        f = self.dir / "My gun (2).mustard"
        f.write_bytes(pack("own"))
        self.run_cli("add", str(f))
        self.assertIn("My-gun-2.mustard", self.there())
        f.write_bytes(b"no zip")
        with self.assertRaisesRegex(H3Error, "damaged"):
            self.run_cli("add", str(f))


if __name__ == "__main__":
    unittest.main()
