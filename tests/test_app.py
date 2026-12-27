"""Tests of the headset app without a headset: python -m unittest discover -s tests

The app's code (all but its screen) runs on the PC's Java against a pretend adbd (fake_adbd.py) and a pretend headset
(fake_headset.py), whose shell scripts really run. Needs a JDK (11 or newer) and org.json's jar in H3_JSON_JAR; the tests
are skipped without them. H3_REAL_ADB=<adb> also checks the pretend adbd with Google's adb (with its USB turned off).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
sys.dont_write_bytecode = True

import fake_game  # noqa: E402
from fake_headset import FakeHeadset  # noqa: E402
from h3loader import __version__, apk, mods, signing  # noqa: E402
from test_h3loader import DEV_KEY, OTHER_KEY, SAVES, Base, release  # noqa: E402

JAR = os.environ.get("H3_JSON_JAR", "")
READY = bool(shutil.which("javac") and JAR and Path(JAR).is_file())
WHY = "needs a JDK and H3_JSON_JAR (org.json's jar)"
HOME = "/sdcard/H3Loader"
if READY:
    from fake_adbd import Adbd  # noqa: E402
    _built = tempfile.TemporaryDirectory(prefix="h3app")
    _src = Path(__file__).resolve().parent.parent / "android"
    # the screen and everything else that needs Android has its own folder
    subprocess.run(["javac", "--release", "8", "-Xlint:-options", "-encoding", "utf-8", "-cp", JAR, "-d", _built.name,
                    *map(str, (_src / "src").rglob("h3loader/*.java")), str(_src / "test" / "Check.java")], check=True)


class AppHeadset(FakeHeadset):
    """FakeHeadset behind an adbd: takes the app's scripts, stdin included."""

    limit = 60

    def execute(self, script: str, stdin: bytes) -> tuple[int, bytes]:
        self.log.append(script)
        m = re.fullmatch(r"cat (\S+) \| pm install -r -S \$\(stat -c %s \1\)", script)
        if m:
            path = self._local(m[1])
            if not path.is_file():
                return 1, b"Failure"
            try:
                self.install(path)
            except Exception as exc:  # noqa: BLE001 - what Android prints
                return 1, str(exc).encode()
            return 0, b"Success"
        if script.startswith("pm uninstall "):
            if not self.base.exists():
                return 1, b"Failure [not installed]"
            self.run("uninstall", script.split()[-1])
            return 0, b"Success\n"
        files = self.files.as_posix()
        prelude = f"""
pm() {{ case "$1" in path) [ -f base.apk ] && echo package:/data/app/base.apk;; *) true;; esac; }}
am() {{ [ "$1" = start ] && mkdir -p '{files}'; true; }}
dumpsys() {{ echo '    versionName=test'; }}
stat() {{ if [ "$2" = %U ]; then [ -d "$3" ] && echo u0_a1; else command stat "$@"; fi; }}
"""
        roots = (("/sdcard/", self.sd), ("/data/local/tmp/", self.tmp), ("/data/app/", self.app))
        for a, b in roots:
            script = script.replace(a, b.as_posix() + "/")
        script = script.replace("tar -", "tar --force-local -")
        r = subprocess.run([self.sh, "-c", prelude + script], cwd=self.app, input=stdin, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=self.limit)
        out = r.stdout
        for a, b in roots:
            out = out.replace(b.as_posix().encode() + b"/", a.encode())
        return r.returncode, out


@unittest.skipUnless(READY, WHY)
class AppBase(Base):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="h3app"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.files = self.root / "files"
        shutil.copytree(self.loader, self.files / "loader")
        (self.files / "games.json").write_text(json.dumps(apk.GAMES))
        self.dev = AppHeadset(self.root / "headset")
        self.dev.store_install(self.store, SAVES)
        self.adbd = Adbd(self.dev.execute)
        self.set_mods({"H3VR2Lib.dll": b"lib v1", "H3VR2MP.dll": b"mp v1"})

    def set_mods(self, files=None, **bad):
        get = release(files, **bad)
        content = get.__closure__[0].cell_contents
        (self.root / "web.json").write_text(json.dumps({u: base64.b64encode(d).decode() for u, d in content.items()}))

    def java(self, *args, fail=False) -> str:
        r = subprocess.run(["java", f"-Dh3.version={__version__}", "-XX:TieredStopAtLevel=1", "-Xshare:auto", "-cp", _built.name + os.pathsep + JAR,
                            "io.github.stalkerlovesong.h3loader.Check", *map(str, args)], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=90)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 3 if fail else 0, out)
        return out

    def pair(self, home="phone"):
        self.java("pair", self.root / home, self.adbd.pair_port, self.adbd.code)

    def app(self, command, *rest, answer="yes", home="phone", fail=False) -> str:
        return self.java(command, self.root / home, self.adbd.port, self.files, self.root / "web.json", answer, *rest, fail=fail)

    def saves(self):
        d = self.dev.files / "SaveData"
        return {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*") if p.is_file()}

    def assert_modded(self):
        f = self.dev.files
        self.assertTrue(apk.is_patched(self.dev.base))
        for name in ("BepInEx/core/BepInEx.Unity.IL2CPP.dll", "dotnet/System.Private.CoreLib.dll", "BepInEx/plugins/H3VR2Lib.dll"):
            self.assertTrue((f / name).is_file(), name)
        self.assertEqual((f / "H3Loader/unity_version.txt").read_text(), "6000.3.3f1\n")
        with contextlib.closing(apk._open(self.store)) as z:
            self.assertEqual((f / "gamedata/il2cpp/Metadata/global-metadata.dat").read_bytes(), z.read(apk.METADATA))
        self.assertEqual(self.saves(), SAVES)
        self.assertEqual((self.dev.obb / "footlong.base.hdog").read_bytes(), b"big game file")
        self.assertFalse((self.dev.sd / "H3Loader-obb-keep").exists())
        self.assertFalse((self.dev.sd / "H3Loader/pending.json").exists())
        self.assertEqual(list(self.dev.tmp.iterdir()), [])


class ConnectionTests(AppBase):
    def test_pairing(self):
        self.assertIn("NotPaired", self.app("status", fail=True))
        self.assertIn("didn't accept the code", self.java("pair", self.root / "phone", self.adbd.pair_port, "654321", fail=True))
        self.assertIn("NotPaired", self.app("status", fail=True))
        self.pair()
        self.assertEqual(self.adbd.names, ["H3Loader@headset"])
        self.assertEqual(json.loads(self.app("status")), {"installed": True, "patched": False, "loader": False, "off": False,
                                                          "unfinished": False, "version": "test", "saves": 2})
        self.assertIn("NotPaired", self.app("status", home="another", fail=True))
        self.assertIn("Nothing answers", self.java("pair", self.root / "phone", 1, "123456", fail=True))

    def test_finds_the_port(self):
        p = self.adbd.port
        self.assertEqual(int(self.java("find", self.root / "phone", p, p + 1)), p)  # other tests may have ports nearby
        self.assertEqual(int(self.java("find", self.root / "phone", p, p)), 0)

    @unittest.skipUnless(os.environ.get("H3_REAL_ADB"), "H3_REAL_ADB isn't set")
    def test_the_stand_in_is_like_the_real_thing(self):
        self.adbd.run = lambda script, stdin: (7, f"{script} {len(stdin)}".encode() + b"x" * 300000)
        env = dict(os.environ, ANDROID_USER_HOME=str(self.root), HOME=str(self.root), USERPROFILE=str(self.root), ADB_USB="0",
                   ADB_EMU="0", ADB_MDNS="0")

        def adb(*args, **kw):
            return subprocess.run([os.environ["H3_REAL_ADB"], "-P", "5599", *args], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=30, **kw)
        self.addCleanup(adb, "kill-server")
        self.assertIn(b"Successfully paired", adb("pair", f"127.0.0.1:{self.adbd.pair_port}", self.adbd.code).stdout)
        host = f"127.0.0.1:{self.adbd.port}"
        self.assertIn(b"connected to", adb("connect", host).stdout)
        r = adb("-s", host, "shell", "hello", input=b"z" * 1000)
        self.assertEqual((r.returncode, r.stdout), (7, b"hello 1000" + b"x" * 300000))


class PatchTests(AppBase):
    def patch(self, store, fail=False) -> str:
        k = OTHER_KEY
        k.save(self.root / f"key{len(list(self.root.iterdir()))}.pem")
        pem = signing._unpem(max(self.root.glob("key*.pem"), key=lambda p: p.stat().st_mtime).read_text())
        (self.root / "k").write_bytes(pem["PRIVATE KEY"])
        (self.root / "c").write_bytes(k.cert)
        return self.java("patch", self.root / "phone", self.files, store, self.root / "java.apk", self.root / "k", self.root / "c",
                         fail=fail)

    def test_same_result_as_the_pc_patcher(self):
        self.patch(self.store)
        ours = self.root / "java.apk"
        game = apk.check_store_apk(self.store)
        theirs = apk.patch(game, apk.Loader.open(self.loader), OTHER_KEY, self.root / "python.apk")
        apk.check_patched(ours, game, apk.Loader.open(self.loader))
        with contextlib.closing(apk._open(ours)) as a, contextlib.closing(apk._open(theirs)) as b:
            self.assertEqual([(i.filename, i.CRC, i.file_size, i.date_time, i.external_attr) for i in a.infolist()],
                             [(i.filename, i.CRC, i.file_size, i.date_time, i.external_attr) for i in b.infolist()])
            for i in a.infolist():
                self.assertEqual(a.read(i), b.read(i.filename), i.filename)
        self.assertEqual(signing.verify_apk(ours), hashlib.sha256(OTHER_KEY.cert).hexdigest())

    def test_refuses_wrong_apks(self):
        def make(file, key=DEV_KEY, **kw):
            return fake_game.build(self.root / file, key, **kw)
        self.assertIn("isn't signed by the game's developer", self.patch(make("a.apk", OTHER_KEY), fail=True))
        self.assertIn("doesn't know game version", self.patch(make("b.apk", code=9, name="new"), fail=True))
        self.assertIn("not H3VR2", self.patch(make("c.apk", package="com.example"), fail=True))
        self.assertIn("doesn't unpack", self.patch(make("d.apk", extract=False), fail=True))
        changed = bytearray(self.store.read_bytes())
        changed[len(changed) // 2] ^= 1
        (self.root / "e.apk").write_bytes(changed)
        self.assertIn("damaged or was changed", self.patch(self.root / "e.apk", fail=True))
        self.assertFalse((self.root / "java.apk").exists())

    def test_mod_release(self):
        web = self.root / "web.json"
        self.assertIn("[H3VR2Lib.dll, H3VR2MP.dll]", self.java("mods", self.root, web))
        self.set_mods(sha="0" * 64)
        self.assertIn("doesn't match", self.java("mods", self.root, web, fail=True))
        self.set_mods({"../evil.dll": b"x"})
        self.assertIn("isn't a plain DLL", self.java("mods", self.root, web, fail=True))


class InstallTests(AppBase):
    def setUp(self):
        super().setUp()
        self.pair()

    def test_install_update_and_undo(self):
        out = self.app("install")
        self.assertIn("ASK ", out)
        self.assertIn("Done.", out)
        self.assert_modded()
        self.assertIn("am start -n io.github.stalkerlovesong.h3loader/.MainActivity", self.dev.log)
        self.assertEqual((self.dev.sd / f"H3Loader/store/{apk.PACKAGE}-1.apk").read_bytes(), self.store.read_bytes())
        self.assertEqual(json.loads(self.app("status")), {"installed": True, "patched": True, "loader": True, "off": False,
                                                          "unfinished": False, "version": "test", "saves": 2})
        # again: in place, settings stay, a mod that was turned off stays off
        cfg = self.dev.files / "BepInEx/config/BepInEx.cfg"
        cfg.write_bytes(b"mine")
        self.app("mod", "H3VR2MP.dll", "off")
        self.set_mods({"H3VR2Lib.dll": b"lib v2", "H3VR2MP.dll": b"mp v2"})
        out = self.app("install")
        self.assertNotIn("ASK ", out)
        self.assert_modded()
        self.assertEqual(cfg.read_bytes(), b"mine")
        plugins = self.dev.files / "BepInEx/plugins"
        self.assertEqual({p.name: p.read_bytes() for p in plugins.iterdir()},
                         {"H3VR2Lib.dll": b"lib v2", "H3VR2MP.dll.disabled": b"mp v2"})
        self.app("undo")
        self.assertEqual(self.dev.base.read_bytes(), self.store.read_bytes())
        self.assertEqual(self.saves(), SAVES)
        self.assertFalse((self.dev.files / "BepInEx").exists())
        self.assertFalse((self.dev.sd / "H3Loader/old.apk").exists())
        self.assertIn("nothing to undo", self.app("undo", fail=True))

    def test_saying_no_and_no_room_change_nothing(self):
        self.assertIn("wasn't changed", self.app("install", answer="no", fail=True))
        self.assertIn("MB free", self.app("install", answer="full", fail=True))
        self.assertEqual(self.dev.base.read_bytes(), self.store.read_bytes())
        self.assertEqual(self.saves(), SAVES)
        self.assertFalse(any("uninstall" in l for l in self.dev.log))

    def test_failed_install_puts_the_game_back(self):
        self.dev.fail_installs = 1
        self.assertIn("previous game and your saves are back", self.app("install", fail=True))
        self.assertEqual(self.dev.base.read_bytes(), self.store.read_bytes())
        self.assertEqual(self.saves(), SAVES)
        self.app("install")
        self.assert_modded()

    # The connection breaks at a step after the uninstall; pressing Install again must always finish. In six parts, so
    # that they can run side by side.
    def test_cut_off_1(self):
        self.cut_off(0)

    def test_cut_off_2(self):
        self.cut_off(1)

    def test_cut_off_3(self):
        self.cut_off(2)

    def test_cut_off_4(self):
        self.cut_off(3)

    def test_cut_off_5(self):
        self.cut_off(4)

    def test_cut_off_6(self):
        self.cut_off(5)

    def cut_off(self, part):
        self.app("install")
        self.assert_modded()
        steps = list(self.adbd.commands)
        first = next(i for i, c in enumerate(steps) if c.startswith("pm uninstall"))
        self.assertGreater(len(steps) - first, 20)
        for at in range(first + part, len(steps), 6):
            with self.subTest(step=steps[at]):
                shutil.rmtree(self.dev.root)
                self.dev.__init__(self.dev.root)
                self.dev.store_install(self.store, SAVES)
                count = [0]

                def drop(_script, at=at, count=count):
                    count[0] += 1
                    return count[0] == at + 1
                self.adbd.drop_when = drop
                out = self.app("install", fail=True)
                self.assertIn("carries on where it stopped", out)
                self.adbd.drop_when = lambda _s: False
                if self.dev.base.exists() and not json.loads(self.app("status"))["unfinished"]:
                    self.assertTrue((self.dev.files / "BepInEx/plugins/H3VR2Lib.dll").is_file(), "says it's finished, but isn't")
                self.app("install")
                self.assert_modded()

    def test_unreadable_saves_stop_the_install(self):
        real = self.dev.execute
        self.adbd.run = lambda s, i: (2, b"tar: SaveData/slot1.gz: Permission denied") if s.endswith("saves.tar SaveData") and \
            not real(s.replace("saves.tar SaveData", "saves.tar SaveData/deep"), i)[0] else real(s, i)
        self.assertIn("Only 1 of 2 save files", self.app("install", fail=True))
        self.assertEqual(self.dev.base.read_bytes(), self.store.read_bytes())

    def test_patched_on_a_pc(self):
        """Another key, and no copy of the original on the headset: only mods can be updated until the store copy is back."""
        self.app("install")
        shutil.rmtree(self.dev.sd / "H3Loader")
        shutil.rmtree(self.root / "phone")
        self.pair()
        self.assertIn("no copy of the original", self.app("install", fail=True))
        self.set_mods({"H3VR2Lib.dll": b"lib v3"})
        self.app("updatemods")
        self.assertEqual((self.dev.files / "BepInEx/plugins/H3VR2Lib.dll").read_bytes(), b"lib v3")
        shutil.copytree(self.root / "headset", self.root / "copy")
        (self.dev.sd / "H3Loader/store").mkdir(parents=True)
        shutil.copy(self.store, self.dev.sd / f"H3Loader/store/{apk.PACKAGE}-1.apk")
        self.assertIn("patched with another key", self.app("install"))
        self.assert_modded()

    def test_game_update(self):
        self.app("install")
        self.app("update")
        self.assertFalse(self.dev.base.exists())
        self.assertIn("isn't installed", self.app("install", fail=True))
        newer = fake_game.build(self.dir / "newer.apk", DEV_KEY, code=2, name="newer")
        self.dev.store_install(newer, {})
        self.store = newer
        self.app("install")
        self.assert_modded()

    def test_game_update_without_mods(self):
        self.app("install")
        self.app("update")
        self.dev.store_install(self.store, {"slot1.gz": b"new"})
        self.app("restore")
        self.assertEqual(self.saves(), SAVES)
        self.assertFalse((self.dev.files / "BepInEx").exists())
        self.assertFalse(json.loads(self.app("status"))["unfinished"])

    def test_switches_and_own_files(self):
        self.assertIn("Press Install first", self.app("updatemods", fail=True))
        self.app("install")
        self.assertIn("H3VR2Lib stays on", self.app("mod", "H3VR2Lib.dll", "off", fail=True))
        self.app("mod", "H3VR2MP.dll", "off")
        self.assertEqual(json.loads(self.app("list")), {"H3VR2Lib.dll": True, "H3VR2MP.dll": False})
        self.app("mod", "H3VR2MP.dll", "on")
        self.app("all", "off")
        self.assertTrue(json.loads(self.app("status"))["off"])
        self.app("all", "on")
        self.assertFalse(json.loads(self.app("status"))["off"])
        for name, place in (("My mod's.dll", "BepInEx/plugins"), ("hats.mustard", "H3Loader/mustard")):
            (self.root / name).write_bytes(name.encode())
            self.app("add", self.root / name)
            self.assertEqual((self.dev.files / place / name).read_bytes(), name.encode())
        (self.root / "x.apk").write_bytes(b"x")
        self.assertIn("Only mods", self.app("add", self.root / "x.apk", fail=True))

    def test_old_backups(self):
        for _ in range(5):
            self.app("install")
        states = list((self.dev.sd / "H3Loader/backups").glob("*/state.tar"))
        self.assertEqual(len(states), 3)
        self.assertEqual(len(list((self.dev.sd / "H3Loader/backups").glob("*/saves.tar"))), 5)


if __name__ == "__main__":
    unittest.main()
