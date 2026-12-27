"""Everything that changes the headset. Order matters: check, back up, ask, and only then uninstall."""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import tarfile
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import H3Error, __version__, apk, friends, mods, online, signing
from .device import Device, InstallError

PKG = apk.PACKAGE
FILES = f"/sdcard/Android/data/{PKG}/files"
OBB = f"/sdcard/Android/obb/{PKG}"
PARK = "/sdcard/H3Loader-obb-keep"
TMP = "/data/local/tmp/h3loader"
CORE = f"{FILES}/BepInEx/core/BepInEx.Unity.IL2CPP.dll"
OFF = f"{FILES}/H3Loader/disabled"
# What the loader writes again by itself; everything else in files/ goes into a backup.
REGENERATED = ["BepInEx/core", "BepInEx/interop", "BepInEx/unity-libs", "BepInEx/cache", "BepInEx/dummy",
               "BepInEx/LogOutput.log", "dotnet", "gamedata", "il2cpp", "Logs", "H3Loader/libmain.log", "tombstone_*"]


class Installer:
    def __init__(self, dev: Device, data: Path, loader_dir: Path, say: Callable[[str], None] = print,
                 ask: Callable[[str], bool] = lambda q: False, fetch=mods.fetch, poll: float = 4, settle: float = 15,
                 wait: float = 600):
        self.dev, self.data, self.loader_dir = dev, data, loader_dir
        self.say, self.ask, self.fetch = say, ask, fetch
        self.poll, self.settle, self.wait = poll, settle, wait

    # ------------------------------------------------------------ what is on the headset

    def _store_copy(self, code: int) -> Path:
        return self.data / "store" / f"{PKG}-{code}.apk"

    def pull_installed(self) -> Path:
        paths = self.dev.installed(PKG)
        old = Path(self._read_pending().get("old") or "-")
        if not paths and old.is_file():
            self.say("An earlier run stopped halfway. Putting the game it took off back on first.")
            self.dev.install(old)
            self._unpark()
            paths = self.dev.installed(PKG)
        if not paths:
            raise H3Error("H3VR2 isn't installed on this headset. Install your copy from the Meta store first, start it "
                          "once, then run this again.")
        if len(paths) > 1:
            raise H3Error("The game is installed as several APKs, which this version of H3Loader can't patch.")
        local = self.data / "installed.apk"
        self.dev.pull(paths[0], local)
        return local

    def status(self) -> dict:
        d = self.dev
        s: dict = {"installed": bool(d.installed(PKG)), "patched": False, "version": "", "loader": d.ok(f"[ -f {CORE} ]"),
                   "off": d.ok(f"[ -e {OFF} ]"), "saves": self._count(f"{FILES}/SaveData"),
                   "obb": d.ok(f"[ -n \"$(ls -A {OBB} 2>/dev/null)\" ]"), "parked": d.ok(f"[ -d {PARK} ]"),
                   "packs": self._count(friends.ON, "*.mustard"), "packs_off": self._count(friends.OFF, "*.mustard")}
        if s["installed"]:
            folder = d.installed(PKG)[0].rsplit("/", 1)[0]
            s["patched"] = d.ok(f"[ -f {folder}/lib/arm64/libfusion.so ]")
            m = re.search(r"versionName=(\S+)", d.shell(f"dumpsys package {PKG}"))
            s["version"] = m.group(1) if m else ""
        return s

    def _count(self, folder: str, name: str = "*") -> int:
        out = self.dev.shell(f"[ -d {folder} ] && find {folder} -type f -name '{name}' | wc -l").strip()
        return int(out) if out.isdigit() else 0

    # ------------------------------------------------------------ backup and restore

    def backup(self, label: str) -> Optional[Path]:
        """Copies mods, settings and saves to this PC and checks the copy. None when there is nothing yet."""
        d = self.dev
        d.shell(f"am force-stop {PKG}")
        if not d.ok(f"[ -d {FILES} ]"):
            self.say("The game has no data on the headset yet, so there is nothing to back up.")
            return None
        saves = self._count(f"{FILES}/SaveData")
        skip = " ".join(f"--exclude='{e}'" for e in REGENERATED)
        d.shell(f"rm -f {TMP}.tar {TMP}.err")
        d.shell(f"cd {FILES} && tar -cf {TMP}.tar {skip} . 2>{TMP}.err")
        errors = d.shell(f"cat {TMP}.err").strip()
        folder = self.data / "backups" / f"{time.strftime('%Y%m%d-%H%M%S')}-{label}"
        n = 1
        while folder.exists():
            n += 1
            folder = folder.with_name(folder.name.split("_")[0] + f"_{n}")
        state = folder / "state.tar"
        try:
            d.pull(f"{TMP}.tar", state)
        finally:
            d.shell(f"rm -f {TMP}.tar {TMP}.err")
        try:
            with tarfile.open(state) as t:
                names = [m.name for m in t if m.isfile()]
        except tarfile.TarError as exc:
            raise H3Error(f"The backup can't be read ({exc}). Nothing was changed.") from exc
        got = sum(1 for x in names if re.match(r"(\./)?SaveData/", x))
        if got != saves or "SaveData" in errors:
            raise H3Error(f"Only {got} of {saves} save files could be backed up, so nothing was changed.\n{errors[:400]}")
        if errors:
            self.say(f"Note: some files couldn't be read and aren't in the backup:\n{errors[:400]}")
        self.say(f"Backed up {len(names)} files ({saves} save files) to {folder}")
        return state

    def backups(self) -> list[Path]:
        return sorted((self.data / "backups").glob("*/state.tar"))

    def restore(self, state: Path, only_saves: bool = False) -> None:
        send = state
        if only_saves:
            send = self.data / "saves.tar"
            with tarfile.open(state) as src, tarfile.open(send, "w", format=tarfile.GNU_FORMAT) as dst:
                for m in src:
                    if re.match(r"(\./)?SaveData(/|$)", m.name) and (m.isfile() or m.isdir()):
                        dst.addfile(m, src.extractfile(m) if m.isfile() else None)
        self._need_files_dir()
        self.dev.shell(f"am force-stop {PKG}")
        self.dev.push(send, f"{TMP}.tar")
        if only_saves:
            send.unlink()
        self.dev.must(f"cd {FILES} && tar -xmf {TMP}.tar && rm -f {TMP}.tar && "
                      "{ chmod -R a+rwX . 2>/dev/null; true; }", "Putting the backup back")
        self.say("Put your saves back." if only_saves else "Put your mods, settings and saves back.")

    def _need_files_dir(self) -> None:
        """Only the game itself may create its data folder, so start it once and wait for the folder."""
        d = self.dev
        ready = f"stat -c %U {FILES} 2>/dev/null | grep -q '^u0_'"
        if d.ok(ready):
            return
        self.say("Starting the game once so that it creates its data folder. Put the headset on if nothing happens...")
        d.shell(f"am start -n {PKG}/{apk.GAMES['activity']}")
        end = time.monotonic() + self.wait
        while not d.ok(ready):
            if time.monotonic() > end:
                raise H3Error("The game didn't create its data folder. Start it once in the headset, then run this "
                              "again: it carries on from here.")
            time.sleep(self.poll)
        time.sleep(self.settle)
        d.shell(f"am force-stop {PKG}")

    # ------------------------------------------------------------ swapping the APK

    def _pending(self) -> Path:
        return self.data / "pending.json"

    def _read_pending(self) -> dict:
        return json.loads(self._pending().read_text("utf-8")) if self._pending().is_file() else {}

    def _set_pending(self, state: Optional[Path], only_saves: bool = False, old: Optional[Path] = None) -> None:
        """Notes on disk what still has to be put back, in case this run is cut off."""
        self._pending().write_text(json.dumps({"state": str(state or ""), "only_saves": only_saves,
                                               "old": str(old or "")}), "utf-8")

    def _finish_pending(self) -> None:
        """Restores what an earlier (possibly interrupted) run still had to put back."""
        p = self._read_pending()
        if not p:
            return
        if p["state"]:
            state = Path(p["state"])
            if not state.is_file():
                raise H3Error(f"An earlier run still has to put {state} back, but the file is gone.")
            self.restore(state, p["only_saves"])
        self._pending().unlink()

    def _unpark(self) -> None:
        """Moves the big game file back if an earlier run stopped while it was out of the way."""
        if self.dev.ok(f"[ -d {PARK} ]"):
            if self.dev.ok(f"[ -n \"$(ls -A {OBB} 2>/dev/null)\" ]"):
                self.dev.shell(f"rm -rf {PARK}")  # the game has its own again
            else:
                self.dev.must(f"rm -rf {OBB} && mv {PARK} {OBB}", "Moving the game's data file back")

    def _swap(self, new: Path, old: Path, state: Optional[Path], only_saves: bool) -> None:
        """Replaces the installed game with one signed by another key. The caller has a backup and a yes."""
        d = self.dev
        self._unpark()
        has_obb = d.ok(f"[ -n \"$(ls -A {OBB} 2>/dev/null)\" ]")
        if has_obb:
            self.say("Moving the game's data file (OBB) out of the way on the headset")
            d.must(f"mv {OBB} {PARK}", "Moving the game's data file")
        before = self._read_pending()
        self._set_pending(state, only_saves, old)
        try:
            d.run("uninstall", PKG)
        except H3Error:
            if has_obb:
                self._unpark()
            if before:
                self._pending().write_text(json.dumps(before), "utf-8")
            else:
                self._pending().unlink()
            raise
        try:
            d.install(new)
        except H3Error as exc:
            self.say(f"Installing failed: {exc}\nPutting the previous game back...")
            try:
                d.install(old)
                self._unpark()
                self._set_pending(state, False)
                self._finish_pending()
            except H3Error as again:
                raise H3Error(f"The previous game couldn't be put back either: {again}\nCheck the cable and run "
                              f"'install' again: it carries on from here. Your backup is {state}.") from exc
            raise H3Error("Installing failed. The previous game and your saves are back.") from exc
        self._unpark()

    # ------------------------------------------------------------ commands

    def _key(self) -> signing.Key:
        path = self.data / "key.pem"
        if not path.is_file():
            self.say("Making a signing key for this PC")
        key, new = signing.load_or_create_key(path)
        if new:
            self.say(f"Your signing key is {path}. Keep it to yourself, and keep a copy: with the same key, later "
                     "versions install over this one without uninstalling.")
        return key

    def _store_apk(self, given: Optional[Path]) -> tuple[apk.Game, bool, Path]:
        """(the store APK to patch, whether the installed game is patched, the installed APK)"""
        installed = self.pull_installed()
        package, code, name = apk.version_of(installed)
        patched = apk.is_patched(installed)
        if given:
            game = apk.check_store_apk(given)
        elif patched:
            saved = self._store_copy(code)
            if not saved.is_file():
                raise H3Error("The game on the headset is already patched, and this PC has no copy of the original. "
                              "Pass your store APK with --apk, or run 'update' to start again from the store.")
            game = apk.check_store_apk(saved)
        else:
            game = apk.check_store_apk(installed)
        if game.code != code:
            raise H3Error(f"The APK is version {game.name}, but the headset has {name}. Use the same version, because "
                          "the game's data file belongs to it.")
        if not patched:
            apk.check_store_apk(installed)
        keep = self._store_copy(code)
        if game.path != keep:
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(game.path, keep)
            game.path = keep
        return game, patched, installed

    def install(self, given: Optional[Path] = None, with_mods: bool = True) -> None:
        loader = apk.Loader.open(self.loader_dir)
        self._space(1 << 30)
        self._unpark()
        self.say("Reading the game from the headset")
        game, patched, installed = self._store_apk(given)
        self.say(f"Game version {game.name} ({game.code})")
        new_mods = self._get_mods() if with_mods else None
        extra = online.ready(self.data / "online")
        self.say("Patching" + (" with the online add-on" if extra else ""))
        out = apk.patch(game, loader, self._key(), self.data / "patched.apk", extra)
        state = self.backup("install")
        if self._pending().is_file():
            state = self._pending_state()  # what an earlier run or 'update' took off the headset
        in_place = False
        if patched:
            try:
                self.dev.install(out)
                in_place = True
                self.say("Updated the patched game in place")
            except InstallError as exc:
                if not exc.other_key:
                    raise
                self.say("The game on the headset was patched with a different key, so it has to be replaced.")
        if not in_place:
            if not self.ask(self._warning(state)):
                raise H3Error("Stopped. The game on the headset wasn't changed.")
            self._swap(out, installed, state, False)
        self._finish_pending()
        self.deploy(loader, game, new_mods)
        self.dev.shell(f"pm grant {PKG} android.permission.RECORD_AUDIO")
        self.say("\nDone. The first start with mods takes 1-2 minutes on a black or frozen screen.\n"
                 "If the headset ever offers to 'restore' the app, say no: that puts the unmodded game back.")

    def _pending_state(self) -> Optional[Path]:
        p = self._read_pending().get("state")
        return Path(p) if p else None

    def _warning(self, state: Optional[Path]) -> str:
        return ("\nThe patched game has a different signature, so Android can't install it over the current one. The "
                "current one has to be UNINSTALLED first.\n"
                f"  Backup of your saves, mods and settings: {state or 'none, the game has no data yet'}\n"
                "  The game's data file (OBB) stays on the headset.\n"
                "  Options that the game keeps in its private storage are reset.\n"
                "Uninstall it and put the new one in?")

    def _space(self, need: int) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.data).free
        if free < need:
            raise H3Error(f"{self.data} has only {free >> 20} MB free; this needs {need >> 20} MB. Use --data to pick a "
                          "folder on another drive.")

    def _get_mods(self) -> tuple[str, dict[str, bytes]]:
        self.say("Downloading STALKER's mods and checking them")
        version, files = mods.latest(self.fetch)
        self.say(f"Mods {version}: {', '.join(files)}")
        return version, files

    def deploy(self, loader: apk.Loader, game: apk.Game, new_mods=None) -> None:
        """Unpacks BepInEx, .NET, the game's own metadata and the mods into the game's data folder."""
        self._need_files_dir()
        d = self.dev
        keep_cfg = d.ok(f"[ -f {FILES}/BepInEx/config/BepInEx.cfg ]")
        tar_path = self.data / "deploy.tar"
        metadata = apk.read_metadata(game.path)
        try:
            with tarfile.open(tar_path, "w", format=tarfile.GNU_FORMAT) as t:
                for folder in ("BepInEx", "BepInEx/plugins", "BepInEx/config", "BepInEx/patchers", "dotnet",
                               "H3Loader", "H3Loader/mustard", "gamedata", "gamedata/il2cpp",
                               "gamedata/il2cpp/Metadata", "gamedata/Managed", "gamedata/Managed/Metadata"):
                    _add(t, folder, None)
                for name, top in (("BepInEx-arm64.zip", "BepInEx/"), ("dotnet-arm64.zip", "dotnet/")):
                    with zipfile.ZipFile(loader.root / name) as z:
                        for item in z.infolist():
                            target = top + item.filename
                            if item.is_dir() or (keep_cfg and target == "BepInEx/config/BepInEx.cfg"):
                                continue
                            _add(t, target, z.read(item))
                _add(t, "H3Loader/unity_version.txt", (game.unity + "\n").encode())
                _add(t, "H3Loader/loader.json", json.dumps({"version": __version__, "game": game.name}).encode())
                # The loader reads the first copy, BepInEx's code reader the second.
                _add(t, "gamedata/il2cpp/Metadata/global-metadata.dat", metadata)
                _add(t, "gamedata/Managed/Metadata/global-metadata.dat", metadata)
                for name, data in (new_mods[1] if new_mods else {}).items():
                    _add(t, f"BepInEx/plugins/{name}", data)
            self.say("Copying the loader to the headset")
            d.shell(f"am force-stop {PKG}")
            d.push(tar_path, f"{TMP}.tar")
            d.must(f"cd {FILES} && rm -rf BepInEx/core dotnet && tar -xmf {TMP}.tar && rm -f {TMP}.tar && "
                   "{ chmod -R a+rwX BepInEx dotnet gamedata H3Loader 2>/dev/null; true; }", "Unpacking the loader")
        finally:
            tar_path.unlink(missing_ok=True)
        for f in (CORE, f"{FILES}/dotnet/System.Private.CoreLib.dll",
                  f"{FILES}/gamedata/il2cpp/Metadata/global-metadata.dat"):
            if not d.ok(f"[ -s {f} ]"):
                raise H3Error(f"The loader didn't arrive on the headset ({f}). Run 'install' again.")

    def install_mods(self) -> None:
        if not self.dev.ok(f"[ -f {CORE} ]"):
            raise H3Error("H3Loader isn't on this headset yet. Run 'install' first.")
        _, files = self._get_mods()
        self.add_plugins(files)

    def add_plugins(self, files: dict[str, bytes]) -> None:
        d = self.dev
        d.shell(f"am force-stop {PKG}")
        tar_path = self.data / "plugins.tar"
        self.data.mkdir(parents=True, exist_ok=True)
        try:
            with tarfile.open(tar_path, "w", format=tarfile.GNU_FORMAT) as t:
                for name, data in files.items():
                    _add(t, name, data)
            d.push(tar_path, f"{TMP}.tar")
            d.must(f"mkdir -p {FILES}/BepInEx/plugins && cd {FILES}/BepInEx/plugins && tar -xmf {TMP}.tar && "
                   f"rm -f {TMP}.tar && {{ chmod a+rw *.dll 2>/dev/null; true; }}", "Copying the mods")
        finally:
            tar_path.unlink(missing_ok=True)
        self.say(f"Installed {', '.join(files)}")

    def _shelf(self) -> friends.Shelf:
        if not self.dev.ok(f"[ -d {FILES}/H3Loader ]"):
            raise H3Error("H3Loader isn't on this headset yet.")
        self.dev.shell(f"am force-stop {PKG}")
        return friends.Shelf(self.dev.shell, self.dev.push)

    def add_packs(self, files: list) -> None:
        for p in files:
            bad = friends.check(p)
            if bad:
                raise H3Error(f"{p.name} wasn't copied: {bad}.")
        shelf = self._shelf() if files else None
        for p in files:
            shelf.copy(p, friends.pack_name(p.name), hashlib.sha256(p.read_bytes()).hexdigest())
            self.say(f"Installed {p.name}")

    def friend(self, text: str) -> None:
        """The packs a friend shares with H3 Mod Loader; run again to get their changes."""
        link = friends.read_link(text)
        shelf = self._shelf()
        with friends.Friend(link) as f:
            pack = f.listing()
            if not self.ask(f"'{pack.name}' has {len(pack.files)} packs, {max(1, pack.size >> 20)} MB. "
                            "Packs of it that you have in another version are replaced."):
                raise H3Error("Stopped. Nothing was changed.")
            last = [""]

            def say(what: str, _part: float) -> None:
                if what != last[0]:
                    last[0] = what
                    self.say(what)

            n = friends.install(f, pack, shelf, self.data / "friends", say)
        self.say(f"{n['copied']} copied, {n['back']} switched on again, {n['off']} switched off because your friend took "
                 f"them out, {n['same']} already there.")
        if pack.kept:
            self.say(f"{pack.kept} more can't be shared: their maker doesn't allow it.")

    def set_mods(self, on: bool) -> None:
        d = self.dev
        if not d.ok(f"[ -d {FILES}/H3Loader ]"):
            raise H3Error("H3Loader isn't on this headset yet.")
        d.shell(f"am force-stop {PKG}")
        d.must(f"rm -f {OFF}" if on else f"touch {OFF}", "Switching mods")
        self.say("Mods are on." if on else "Mods are off: the game starts like the store version. 'on' brings them back.")

    def undo(self) -> None:
        """Puts the original store APK back and keeps the saves."""
        self._unpark()
        installed = self.pull_installed()
        _, code, _ = apk.version_of(installed)
        if not apk.is_patched(installed):
            raise H3Error("The game on this headset isn't patched. There is nothing to undo.")
        store = self._store_copy(code)
        if not store.is_file():
            raise H3Error("This PC has no copy of the original APK. Run 'update' instead: it backs up, uninstalls the "
                          "patched game, and you install the original from the Meta store.")
        apk.check_store_apk(store)
        state = self.backup("undo")
        if not self.ask("\nThis UNINSTALLS the patched game and installs your original store APK again. Your saves are "
                        f"put back; mods stay only in the backup:\n  {state or 'none'}\nGo on?"):
            raise H3Error("Stopped. The game on the headset wasn't changed.")
        self._swap(store, installed, state, True)
        self._finish_pending()
        self.say("\nDone. The original game is back. If the Meta store doesn't offer updates for it, uninstall it in the "
                 "headset, install it from the store, start it once, and run 'restore' here.")

    def update(self) -> None:
        """First half of a game update: back up and uninstall, so that the store can install the new version."""
        self._unpark()
        installed = self.pull_installed()
        if not apk.is_patched(installed):
            raise H3Error("The game on this headset isn't patched, so the Meta store can update it. Then run 'install'.")
        state = self.backup("update")
        if not self.ask(f"\nH3Loader {__version__} works with game version: {apk.known_versions()}.\nIf the store has a "
                        "newer one, get an H3Loader release that lists it first.\nThis UNINSTALLS the patched game. You "
                        f"then install H3VR2 from the Meta store and run 'install' here.\n  Backup: {state or 'none'}\n"
                        "Go on?"):
            raise H3Error("Stopped. The game on the headset wasn't changed.")
        self._set_pending(state)
        try:
            self.dev.run("uninstall", PKG)
        except H3Error:
            self._pending().unlink()
            raise
        self.say("\nUninstalled. Now install H3VR2 from the Meta store in the headset, start it once, and run 'install' "
                 "here. Your mods and saves are put back then. To play without mods, run 'restore' instead.")

    def restore_saves(self, state: Optional[Path]) -> None:
        if not self.dev.installed(PKG):
            raise H3Error("H3VR2 isn't installed on this headset.")
        if state is None:
            if self._pending().is_file():
                state = self._pending_state()
            elif self.backups():
                state = self.backups()[-1]
        if state is None or not state.is_file():
            raise H3Error(f"There is no backup in {self.data / 'backups'}.")
        if not self.ask(f"Put the saves from {state.parent.name} on the headset? Saves with the same name are replaced; the "
                        "current ones are backed up first."):
            raise H3Error("Stopped. Nothing was changed.")
        self.backup("before-restore")
        self.restore(state, only_saves=True)
        self._pending().unlink(missing_ok=True)


def _add(t: tarfile.TarFile, name: str, data: Optional[bytes]) -> None:
    info = tarfile.TarInfo(name)
    info.mtime = int(time.time())
    if data is None:
        info.type, info.mode = tarfile.DIRTYPE, 0o777
        t.addfile(info)
    else:
        info.size, info.mode = len(data), 0o666
        t.addfile(info, io.BytesIO(data))
