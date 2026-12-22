"""A pretend headset for the tests: a folder plus the adb calls the installer makes.

Shell scripts really run (in sh), with /sdcard and /data/local/tmp pointed into the folder, so quoting, tar, mv and
the rest are exercised. Android's own commands (pm, am, stat -c %U, dumpsys) are stand-ins.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from h3loader import H3Error, apk, signing
from h3loader.device import Device, InstallError

PKG = apk.PACKAGE


def _sh() -> str:
    if os.name != "nt":
        return "sh"
    git = shutil.which("git")
    for base in [Path(git).parents[i] for i in (1, 2)] if git else []:
        if (base / "bin" / "sh.exe").is_file():
            return str(base / "bin" / "sh.exe")
    raise RuntimeError("The install tests need Git for Windows (its sh).")


class FakeHeadset(Device):
    def __init__(self, root: Path):
        super().__init__(["fake"])
        self.root, self.sh = root, _sh()
        self.app, self.tmp, self.sd = root / "app", root / "tmp", root / "sdcard"
        for d in (self.app, self.tmp, self.sd / "Android" / "data", self.sd / "Android" / "obb"):
            d.mkdir(parents=True)
        self.files = self.sd / "Android" / "data" / PKG / "files"
        self.obb = self.sd / "Android" / "obb" / PKG
        self.log: list[str] = []
        self.fail_installs = 0
        self.unplug_after_uninstall = False
        self.unplugged = False

    @property
    def base(self) -> Path:
        return self.app / "base.apk"

    def store_install(self, path: Path, saves: dict[str, bytes]) -> None:
        """What installing from the Meta store and playing once leaves behind."""
        self._put(path)
        self.obb.mkdir(parents=True, exist_ok=True)
        (self.obb / "footlong.base.hdog").write_bytes(b"big game file")
        for name, data in saves.items():
            p = self.files / "SaveData" / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

    def _put(self, path: Path) -> None:
        shutil.copyfile(path, self.base)
        lib = self.app / "lib" / "arm64"
        shutil.rmtree(lib, ignore_errors=True)
        lib.mkdir(parents=True)
        if apk.is_patched(path):
            (lib / "libfusion.so").write_bytes(b"x")

    def run(self, *args: str, check: bool = True, timeout: int = 1800) -> str:
        if self.unplugged:
            raise H3Error("adb: no devices/emulators found")
        self.log.append(" ".join(args))
        if args[0] == "shell":
            return self._shell(args[1], timeout)
        if args[0] == "pull":
            shutil.copyfile(self._local(args[1]), args[2])
        elif args[0] == "push":
            shutil.copyfile(args[1], self._local(args[2]))
        elif args[0] == "uninstall":
            shutil.rmtree(self.app)
            self.app.mkdir()
            shutil.rmtree(self.sd / "Android" / "data" / PKG, ignore_errors=True)
            shutil.rmtree(self.obb, ignore_errors=True)
            self.unplugged = self.unplug_after_uninstall
        else:
            raise AssertionError(f"unexpected adb {args}")
        return ""

    def install(self, path: Path) -> None:
        self.run("shell", ":")
        self.log.append(f"install {path.name}")
        cert = signing.verify_apk(path)
        if self.base.exists() and signing.verify_apk(self.base) != cert:
            raise InstallError("Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]")
        if self.fail_installs:
            self.fail_installs -= 1
            raise InstallError("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]")
        self._put(path)

    def _local(self, remote: str) -> Path:
        for a, b in (("/sdcard/", self.sd), ("/data/local/tmp/", self.tmp), ("/data/app/", self.app)):
            if remote.startswith(a):
                return b / remote[len(a):]
        raise AssertionError(remote)

    def _shell(self, script: str, timeout: int = 1800) -> str:
        files, obb = self.files.as_posix(), self.obb.as_posix()
        prelude = f"""
pm() {{ case "$1" in path) [ -f base.apk ] && echo package:/data/app/base.apk; true;; *) true;; esac; }}
am() {{ [ "$1" = start ] && mkdir -p '{files}'; true; }}
dumpsys() {{ echo '    versionName=test'; }}
stat() {{ [ -d "$3" ] && echo u0_a1; }}
"""
        for a, b in (("/sdcard/", self.sd), ("/data/local/tmp/", self.tmp), ("/data/app/", self.app)):
            script = script.replace(a, b.as_posix() + "/")
        # GNU tar takes C:/... for a remote host unless told otherwise
        script = script.replace("tar -", "tar --force-local -")
        r = subprocess.run([self.sh, "-c", prelude + script], cwd=self.app, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout)
        return r.stdout.decode("utf-8", "replace").replace(self.app.as_posix() + "/", "/data/app/").strip()
