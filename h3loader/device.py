"""Talks to the headset through adb."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Optional, Sequence

from . import H3Error

ADB_PAGE = "https://developer.android.com/tools/releases/platform-tools"
ADB_ZIP = {"win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
           "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
           "linux": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"}


def find_adb(data: Path) -> Optional[Path]:
    exe = "adb.exe" if os.name == "nt" else "adb"
    places = [data / "platform-tools" / exe]
    if shutil.which("adb"):
        places.append(Path(shutil.which("adb")))
    if os.environ.get("APPDATA"):
        places.append(Path(os.environ["APPDATA"]) / "SideQuest" / "platform-tools" / exe)
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(var):
            places.append(Path(os.environ[var]) / "platform-tools" / exe)
    if os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk" / "platform-tools" / exe)
    return next((p for p in places if p.is_file()), None)


def download_adb(data: Path, fetch) -> Path:
    """Google's platform-tools, from Google. The caller has asked the user first."""
    url = ADB_ZIP.get(sys.platform)
    if not url:
        raise H3Error(f"Install adb yourself from {ADB_PAGE}.")
    zip_path = data / "platform-tools.zip"
    zip_path.write_bytes(fetch(url, 64 << 20))
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(data)
    zip_path.unlink()
    adb = find_adb(data)
    if not adb:
        raise H3Error("The adb download had no adb in it.")
    if os.name != "nt":
        adb.chmod(0o755)
    return adb


class Device:
    def __init__(self, adb: Sequence[str], serial: str = ""):
        self.adb = list(adb)
        self.args = ["-s", serial] if serial else []

    def run(self, *args: str, check: bool = True, timeout: int = 1800) -> str:
        try:
            r = subprocess.run([*self.adb, *self.args, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise H3Error(f"adb {args[0]} took too long. Check the cable and that the headset is awake.") from exc
        except OSError as exc:
            raise H3Error(f"Can't start adb: {exc}") from exc
        out = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if check and r.returncode != 0:
            raise H3Error(f"adb {args[0]} failed: {out[-600:]}")
        return out

    def shell(self, script: str, check: bool = False, timeout: int = 1800) -> str:
        return self.run("shell", script, check=check, timeout=timeout)

    def ok(self, script: str, timeout: int = 1800) -> bool:
        """True when every command in the script worked (some adb versions don't pass exit codes on)."""
        return self.shell(f"{script} && echo __OK__", timeout=timeout).endswith("__OK__")

    def must(self, script: str, what: str) -> None:
        out = self.shell(f"{script} && echo __OK__")
        if not out.endswith("__OK__"):
            raise H3Error(f"{what} failed: {out[-400:] or 'no answer from the headset'}")

    def connect(self) -> str:
        """Checks that exactly one usable headset is there; returns its model."""
        lines = [l.split() for l in self.run("devices").splitlines()[1:] if l.strip()]
        if self.args:
            lines = [l for l in lines if l[0] == self.args[1]]
        if not lines:
            raise H3Error("No headset found. Connect it with a USB cable, put it on and turn on developer mode.")
        if any(l[1] == "unauthorized" for l in lines):
            raise H3Error("The headset hasn't allowed this PC yet. Put it on and accept 'Allow USB debugging'.")
        ready = [l for l in lines if l[1] == "device"]
        if not ready:
            raise H3Error("The headset is offline. Unplug it, plug it back in and try again.")
        if len(ready) > 1:
            raise H3Error("More than one device is connected. Unplug the others, or pick one with --serial.")
        return self.shell("getprop ro.product.model")

    def installed(self, package: str) -> list[str]:
        """Paths of the installed APK(s), base first; empty when it isn't installed."""
        out = self.shell(f"pm path {package}")
        paths = re.findall(r"^package:(\S+\.apk)$", out, re.M)
        return sorted(paths, key=lambda p: not p.endswith("/base.apk"))

    def pull(self, remote: str, local: Path) -> None:
        local.parent.mkdir(parents=True, exist_ok=True)
        self.run("pull", remote, str(local))
        if not local.is_file():
            raise H3Error(f"Copying {remote} from the headset failed.")

    def push(self, local: Path, remote: str) -> None:
        self.run("push", str(local), remote)

    def install(self, apk: Path) -> None:
        out = self.run("install", "-r", str(apk), check=False)
        if "Success" not in out:
            raise InstallError(out[-600:])


class InstallError(H3Error):
    @property
    def other_key(self) -> bool:
        return "UPDATE_INCOMPATIBLE" in str(self) or "signatures do not match" in str(self)
