"""Command line and menu. Run 'python -m h3loader --help'."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import H3Error, __version__, apk, friends, install, mods, online
from .device import ADB_PAGE, Device, download_adb, find_adb

ROOT = Path(__file__).resolve().parent.parent
MENU = [("install", "Install H3Loader and the mods (or update them)"),
        ("mods", "Update only the mods"),
        ("off", "Turn mods off"),
        ("on", "Turn mods on"),
        ("update", "The game has an update: get ready for it"),
        ("undo", "Remove everything and put the original game back"),
        ("restore", "Put saves from a backup on the headset"),
        ("status", "Show what is on the headset"),
        ("friend", "Get the packs a friend shares (H3 Mod Loader link)")]


def default_data() -> Path:
    if os.environ.get("H3LOADER_DATA"):
        return Path(os.environ["H3LOADER_DATA"])
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "H3Loader"
    return Path.home() / ".local" / "share" / "H3Loader"


def find_loader() -> Path:
    for p in (ROOT / "loader", ROOT / "out" / "loader"):
        if (p / "lib").is_dir():
            return p
    return ROOT / "loader"


def ask(question: str) -> bool:
    try:
        return input(f"{question} Type yes to go on: ").strip().lower() in ("yes", "y")
    except EOFError:
        return False


def connect(args) -> Device:
    adb = Path(args.adb) if args.adb else find_adb(args.data)
    if not adb:
        if not ask(f"adb, Google's tool for talking to the headset, isn't on this PC. Download it from Google?\n"
                   f"Its terms are on {ADB_PAGE}."):
            raise H3Error(f"adb is needed. You can install it yourself from {ADB_PAGE}.")
        args.data.mkdir(parents=True, exist_ok=True)
        adb = download_adb(args.data, mods.fetch)
    dev = Device([str(adb)], args.serial)
    model = dev.connect()
    if "Quest 3" not in model:
        if not ask(f"This device calls itself '{model}'. H3Loader was made for Quest 3 and 3S. Go on anyway?"):
            raise H3Error("Stopped.")
    return dev


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="h3loader", description=f"H3Loader {__version__}: mods for your own copy of H3VR2 "
                                "on Quest 3 and 3S. Unofficial. Without a command it shows a menu.")
    p.add_argument("--data", type=Path, default=default_data(), help="folder for the key, backups and APKs "
                   "(default: %(default)s)")
    p.add_argument("--loader", type=Path, default=find_loader(), help=argparse.SUPPRESS)
    p.add_argument("--adb", default="", help="path to adb")
    p.add_argument("--serial", default="", help="which device, when several are connected")
    sub = p.add_subparsers(dest="command")
    for name, text in MENU:
        c = sub.add_parser(name, help=text)
        if name == "install":
            c.add_argument("--apk", type=Path, help="your store APK (default: read it from the headset)")
            c.add_argument("--no-mods", action="store_true", help="install only the loader")
        if name == "restore":
            c.add_argument("backup", type=Path, nargs="?", help="a state.tar (default: the newest)")
        if name == "friend":
            c.add_argument("link", nargs="?", default="", help="h3mods://... (default: ask, or the one from last time)")
    c = sub.add_parser("add", help="Copy your own plugins (.dll) and packs (.mustard) to the headset")
    c.add_argument("file", type=Path, nargs="+")
    c = sub.add_parser("patch", help="Only make the patched APK on this PC; no headset needed")
    c.add_argument("apk", type=Path)
    c.add_argument("-o", "--out", type=Path)
    c = sub.add_parser("online", help="Add Epic's files from your own EOS SDK download (docs/online.md)")
    c.add_argument("sdk", type=Path)
    return p


def run(args) -> None:
    args.data = args.data.resolve()
    if args.command == "online":
        online.prepare(args.sdk, args.data / "online", mods.fetch)
        print("The online add-on is ready. Run 'install' to put it into the game.")
        return
    if args.command == "patch":
        game = apk.check_store_apk(args.apk)
        it = install.Installer(Device([]), args.data, args.loader)
        it._space(1 << 29)
        out = apk.patch(game, apk.Loader.open(args.loader), it._key(), args.out or args.data / "patched.apk",
                        online.ready(args.data / "online"))
        print(f"Patched {game.name} ({game.code}): {out}\nIt is made from your copy of the game: don't share it.")
        return
    it = install.Installer(connect(args), args.data, args.loader, ask=ask)
    if args.command == "install":
        it.install(args.apk, not args.no_mods)
    elif args.command == "mods":
        it.install_mods()
    elif args.command in ("on", "off"):
        it.set_mods(args.command == "on")
    elif args.command == "undo":
        it.undo()
    elif args.command == "update":
        it.update()
    elif args.command == "restore":
        it.restore_saves(args.backup)
    elif args.command == "add":
        dlls = [p for p in args.file if p.suffix.lower() == ".dll"]
        packs = [p for p in args.file if p.suffix.lower() == ".mustard"]
        for p in args.file:
            if p not in dlls + packs or not p.is_file():
                raise H3Error(f"{p} isn't a .dll or .mustard file.")
        it.add_packs(packs)
        if dlls:
            it.add_plugins({p.name: p.read_bytes() for p in dlls})
    elif args.command == "friend":
        old = friends.remembered(it.data / "friends")
        text = args.link
        if not text:
            print("Your friend copies the link in H3 Mod Loader. Only use links from people you know."
                  + (f"\nPress Enter without a link to update '{old[0]['name']}'." if old else ""))
            try:
                text = input("Link: ").strip()
            except EOFError:
                pass
            text = text or (old[0]["link"] if old else "")
        it.friend(text)
    elif args.command == "status":
        s = it.status()
        print(f"Game:          {'version ' + s['version'] if s['installed'] else 'not installed'}"
              f"{' (patched)' if s['patched'] else ''}\n"
              f"Loader files:  {'yes' if s['loader'] else 'no'}{', mods turned off' if s['off'] else ''}\n"
              f"Save files:    {s['saves']}\n"
              f"Game data:     {'yes' if s['obb'] else 'missing'}"
              f"{' (moved aside by an earlier run; run install)' if s['parked'] else ''}\n"
              f"Packs:         {s['packs']} on, {s['packs_off']} off\n"
              f"Backups:       {len(it.backups())} in {it.data / 'backups'}")


def menu(p: argparse.ArgumentParser, args) -> None:
    print(f"H3Loader {__version__} - unofficial mod loader for your own copy of H3VR2 (Quest 3 / 3S)\n")
    for i, (_, text) in enumerate(MENU, 1):
        print(f"  {i}. {text}")
    print("  0. Quit\n")
    try:
        pick = input("Number: ").strip()
    except EOFError:
        pick = "0"
    if not pick.isdigit() or not 0 < int(pick) <= len(MENU):
        return
    again = p.parse_args([MENU[int(pick) - 1][0]])
    for name in ("data", "loader", "adb", "serial"):
        setattr(again, name, getattr(args, name))
    run(again)


def main() -> int:
    if sys.version_info < (3, 9):
        print("H3Loader needs Python 3.9 or newer: https://www.python.org/downloads/")
        return 1
    p = parser()
    args = p.parse_args()
    try:
        run(args) if args.command else menu(p, args)
        return 0
    except H3Error as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. If this was in the middle of an install, run 'install' again: it carries on.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
