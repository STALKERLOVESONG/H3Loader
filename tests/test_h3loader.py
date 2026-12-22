"""Run: python -m unittest discover -s tests      (from the repository folder)"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
sys.dont_write_bytecode = True

import fake_game  # noqa: E402
from fake_headset import FakeHeadset  # noqa: E402
from h3loader import H3Error, __main__ as cli, apk, install, manifest, mods, signing  # noqa: E402

DEV_KEY = signing.Key.create()     # stands in for the game developer's key
OTHER_KEY = signing.Key.create()
SAVES = {"slot1.gz": b"one", "deep/slot 2.gz": b"two"}


def release(files=None, sha=None, names=None):
    """A stand-in for the mods' GitHub release."""
    files = files or {"H3VR2Lib.dll": b"lib v1", "H3VR2MP.dll": b"mp v1"}
    listing = {"version": "1.0", "files": [{"name": n, "sha256": sha or hashlib.sha256(d).hexdigest()}
                                           for n, d in files.items()]}
    base = "https://github.com/x/y/releases/download/v1/"
    content = {base + n: d for n, d in files.items()}
    content[base + "manifest.json"] = b"\xef\xbb\xbf" + json.dumps(listing).encode()
    api = {"assets": [{"name": u.rsplit("/", 1)[1], "browser_download_url": u} for u in content]}
    content[f"https://api.github.com/repos/{mods.REPO}/releases/latest"] = json.dumps(api).encode()
    return lambda url, limit=0: content[url]


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="h3 test ")
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        games = dict(apk.GAMES, signer_sha256=[hashlib.sha256(DEV_KEY.cert).hexdigest()],
                     versions=[{"code": 1, "name": "test", "unity": "6000.3.3f1"},
                               {"code": 2, "name": "newer", "unity": "6000.3.3f1"}])
        p = mock.patch.object(apk, "GAMES", games)
        p.start()
        self.addCleanup(p.stop)
        self.store = fake_game.build(self.dir / "store.apk", DEV_KEY)
        self.loader = fake_game.loader(self.dir / "loader")


class ApkTests(Base):
    def test_signature_round_trip_and_tampering(self):
        self.assertEqual(signing.verify_apk(self.store), hashlib.sha256(DEV_KEY.cert).hexdigest())
        data = bytearray(self.store.read_bytes())
        for at in (100, len(data) // 2, len(data) - 30):
            bad = bytearray(data)
            bad[at] ^= 1
            p = self.dir / "bad.apk"
            p.write_bytes(bad)
            with self.assertRaises(H3Error):
                signing.verify_apk(p)

    def test_key_file(self):
        path = self.dir / "k" / "key.pem"
        a, new = signing.load_or_create_key(path)
        b, again = signing.load_or_create_key(path)
        self.assertEqual((new, again, a.n, a.cert), (True, False, b.n, b.cert))
        path.write_text("junk")
        with self.assertRaises(H3Error):
            signing.load_or_create_key(path)

    def test_refuses_wrong_apks(self):
        cases = {
            "isn't signed by the game's developer": dict(key=OTHER_KEY),
            "doesn't know game version future (99)": dict(key=DEV_KEY, code=99, name="future"),
            "is com.other.game": dict(key=DEV_KEY, package="com.other.game"),
            "doesn't unpack its libraries": dict(key=DEV_KEY, extract=False),
        }
        for text, kw in cases.items():
            with self.subTest(text), self.assertRaises(H3Error) as e:
                apk.check_store_apk(fake_game.build(self.dir / "x.apk", **kw))
            self.assertIn(text, str(e.exception))
        (self.dir / "x.apk").write_bytes(b"not an apk")
        with self.assertRaises(H3Error):
            apk.check_store_apk(self.dir / "x.apk")

    def test_patch_changes_only_what_it_says(self):
        import zipfile
        game = apk.check_store_apk(self.store)
        out = apk.patch(game, apk.Loader.open(self.loader), OTHER_KEY, self.dir / "out.apk")
        with zipfile.ZipFile(self.store) as a, zipfile.ZipFile(out) as b:
            same = set(a.namelist()) - {apk.LIB + "libmain.so", "AndroidManifest.xml"}
            for n in same:
                self.assertEqual(a.read(n), b.read(n), n)
            self.assertEqual(b.read(apk.LIB + "libmain.orig.so"), a.read(apk.LIB + "libmain.so"))
            self.assertEqual(b.read(apk.LIB + "libmain.so"), b"ours libmain.so")
            self.assertEqual(manifest.permissions(b.read("AndroidManifest.xml")),
                             ["android.permission.INTERNET", "android.permission.RECORD_AUDIO"])
            for i in b.infolist():
                if i.compress_type == 0:
                    with open(out, "rb") as f:
                        f.seek(i.header_offset + 26)
                        n, x = f.read(2), f.read(2)
                    start = i.header_offset + 30 + int.from_bytes(n, "little") + int.from_bytes(x, "little")
                    self.assertEqual(start % 4, 0, i.filename)
        with self.assertRaises(H3Error) as e:
            apk.check_store_apk(out)
        self.assertIn("already has H3Loader", str(e.exception))


class ModTests(unittest.TestCase):
    def test_good_release(self):
        version, files = mods.latest(release())
        self.assertEqual((version, sorted(files)), ("1.0", ["H3VR2Lib.dll", "H3VR2MP.dll"]))

    def test_bad_releases(self):
        for kw in (dict(sha="0" * 64), dict(files={"evil.exe": b"x"}), dict(files={"..\\a.dll": b"x"})):
            with self.subTest(kw), self.assertRaises(H3Error):
                mods.latest(release(**kw))


class InstallTests(Base):
    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory(prefix="h3headset")  # no spaces: headset paths have none
        self.addCleanup(t.cleanup)
        self.dev = FakeHeadset(Path(t.name))
        self.dev.store_install(self.store, SAVES)
        self.said: list[str] = []
        self.answers: list[str] = []

    def installer(self, answer=True, fetch=None, data="data") -> install.Installer:
        def ask(q):
            self.answers.append(q)
            return answer
        return install.Installer(self.dev, self.dir / data, self.loader, self.said.append, ask, fetch or release(),
                                 poll=0, settle=0, wait=10)

    def saves(self) -> dict[str, bytes]:
        root = self.dev.files / "SaveData"
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def assert_modded(self):
        self.assertTrue(apk.is_patched(self.dev.base))
        self.assertEqual(self.saves(), SAVES)
        self.assertEqual((self.dev.obb / "footlong.base.hdog").read_bytes(), b"big game file")
        self.assertFalse((self.dev.sd / "H3Loader-obb-keep").exists())
        f = self.dev.files
        self.assertEqual((f / "BepInEx/core/BepInEx.Unity.IL2CPP.dll").read_bytes(), b"core")
        self.assertEqual((f / "BepInEx/plugins/H3VR2Lib.dll").read_bytes(), b"lib v1")
        self.assertEqual((f / "H3Loader/unity_version.txt").read_text().strip(), "6000.3.3f1")
        self.assertTrue((f / "gamedata/Managed/Metadata/global-metadata.dat").read_bytes().startswith(b"metadata"))
        self.assertFalse((self.dir / "data" / "pending.json").exists())

    def test_first_install(self):
        self.installer().install()
        self.assert_modded()
        self.assertEqual(len(self.answers), 1)
        self.assertIn("UNINSTALLED", self.answers[0])
        order = [l for l in self.dev.log if l.startswith(("pull /data/local", "uninstall", "install"))]
        self.assertTrue(order[0].startswith("pull"), "the backup comes before the uninstall")

    def test_saying_no_changes_nothing(self):
        with self.assertRaises(H3Error):
            self.installer(answer=False).install()
        self.assertFalse(any(l.startswith(("uninstall", "install")) for l in self.dev.log))
        self.assertFalse(apk.is_patched(self.dev.base))
        self.assertEqual(self.saves(), SAVES)
        self.assertTrue((self.dev.obb / "footlong.base.hdog").is_file())

    def test_second_install_updates_in_place_and_keeps_settings(self):
        self.installer().install()
        cfg = self.dev.files / "BepInEx/config/BepInEx.cfg"
        cfg.write_bytes(b"mine")
        (self.dev.files / "BepInEx/plugins/Mine.dll").write_bytes(b"mine")
        self.answers.clear()
        self.installer().install()
        self.assert_modded()
        self.assertEqual((self.answers, cfg.read_bytes()), ([], b"mine"))
        self.assertTrue((self.dev.files / "BepInEx/plugins/Mine.dll").is_file())
        self.assertEqual(self.dev.log.count(f"uninstall {apk.PACKAGE}"), 1)

    def test_other_pc_needs_the_store_apk_then_replaces(self):
        self.installer().install()
        with self.assertRaises(H3Error) as e:
            self.installer(data="other").install()
        self.assertIn("--apk", str(e.exception))
        self.installer(data="other").install(self.store)
        self.assertEqual(self.saves(), SAVES)
        self.assertTrue((self.dev.files / "BepInEx/plugins/H3VR2Lib.dll").is_file())

    def test_unknown_version_stops_before_anything(self):
        self.dev._put(fake_game.build(self.dir / "new.apk", DEV_KEY, 99, "future"))
        with self.assertRaises(H3Error) as e:
            self.installer().install()
        self.assertIn("doesn't know game version", str(e.exception))
        self.assertFalse(any(l.startswith(("uninstall", "install", "push")) for l in self.dev.log))

    def test_not_installed(self):
        self.dev.run("uninstall", apk.PACKAGE)
        with self.assertRaises(H3Error) as e:
            self.installer().install(self.store)
        self.assertIn("Meta store first", str(e.exception))

    def test_failed_install_puts_the_game_back(self):
        self.dev.fail_installs = 1
        with self.assertRaises(H3Error) as e:
            self.installer().install()
        self.assertIn("are back", str(e.exception))
        self.assertFalse(apk.is_patched(self.dev.base))
        self.assertEqual(self.saves(), SAVES)
        self.assertTrue((self.dev.obb / "footlong.base.hdog").is_file())

    def test_cable_pulled_in_the_middle_then_carried_on(self):
        self.dev.unplug_after_uninstall = True
        with self.assertRaises(H3Error):
            self.installer().install()
        self.dev.unplugged = self.dev.unplug_after_uninstall = False
        self.assertFalse(self.dev.base.exists())
        self.installer().install()
        self.assert_modded()

    def test_bad_mod_download_stops_before_the_headset_changes(self):
        with self.assertRaises(H3Error):
            self.installer(fetch=release(sha="0" * 64)).install()
        self.assertFalse(any(l.startswith(("uninstall", "install")) for l in self.dev.log))

    def test_undo(self):
        self.installer().install()
        self.installer().undo()
        self.assertEqual(self.dev.base.read_bytes(), self.store.read_bytes())
        self.assertEqual(self.saves(), SAVES)
        self.assertTrue((self.dev.obb / "footlong.base.hdog").is_file())
        self.assertFalse((self.dev.files / "BepInEx").exists())

    def test_game_update(self):
        self.installer().install()
        mustard = self.dev.files / "H3Loader/mustard/my gun.mustard"
        mustard.write_bytes(b"pack")
        self.installer().update()
        self.assertFalse(self.dev.base.exists())
        self.dev.store_install(fake_game.build(self.dir / "v2.apk", DEV_KEY, 2, "newer"), {})
        self.installer().install()
        self.assert_modded()
        self.assertEqual(mustard.read_bytes(), b"pack")

    def test_restore_only_puts_saves_back(self):
        self.installer().install()
        self.installer().update()
        self.dev.store_install(self.store, {"slot1.gz": b"newer"})
        self.installer().restore_saves(None)
        self.assertEqual(self.saves(), SAVES)
        self.assertFalse((self.dev.files / "BepInEx").exists())

    def test_on_off_and_status(self):
        it = self.installer()
        with self.assertRaises(H3Error):
            it.set_mods(False)
        it.install()
        it.set_mods(False)
        s = it.status()
        self.assertTrue(s["off"] and s["patched"] and s["loader"] and s["obb"])
        self.assertEqual(s["saves"], 2)
        it.set_mods(True)
        self.assertFalse(it.status()["off"])

    def test_commands(self):
        def run(*args):
            out = io.StringIO()
            with mock.patch.object(cli, "connect", lambda a: self.dev), contextlib.redirect_stdout(out):
                cli.run(cli.parser().parse_args(["--data", str(self.dir / "data"), "--loader", str(self.loader), *args]))
            return out.getvalue()
        dll = self.dir / "HelloFootlong.dll"
        dll.write_bytes(b"MZ mine")
        self.assertRegex(run("status"), r"Loader files: +no")
        with self.assertRaises(H3Error):
            run("mods")  # no loader yet
        self.installer().install()
        v2 = {"H3VR2Lib.dll": b"lib v2", "H3VR2MP.dll": b"mp v2"}
        with mock.patch.object(install.Installer.__init__, "__defaults__",
                               tuple(release(v2) if d is mods.fetch else d
                                     for d in install.Installer.__init__.__defaults__)):
            run("mods")
        plugins = self.dev.files / "BepInEx/plugins"
        self.assertEqual((plugins / "H3VR2Lib.dll").read_bytes(), b"lib v2")
        run("add", str(dll))
        self.assertEqual((plugins / "HelloFootlong.dll").read_bytes(), b"MZ mine")
        with self.assertRaises(H3Error):
            run("add", str(self.store))
        run("off")
        self.assertIn("mods turned off", run("status"))
        run("on")
        self.assertNotIn("turned off", run("status"))

    def test_unreadable_saves_stop_the_install(self):
        real = self.dev._shell
        self.dev._shell = lambda s, t=60: "9" if "wc -l" in s else real(s, t)
        with self.assertRaises(H3Error) as e:
            self.installer().install()
        self.assertIn("of 9 save files", str(e.exception))
        self.assertFalse(any(l.startswith("uninstall") for l in self.dev.log))


if __name__ == "__main__":
    unittest.main()
