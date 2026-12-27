# Changelog

## 1.1.0

- Knows game version **20261221A** (build 200609), the Meatmas update, as well as 20261204F. Use STALKER's mods 1.4.35 or newer with it.
- Works together with **[H3 Mod Loader](https://github.com/overseeringeyes/H3-Mod-Loader)**: choice **9** (or `friend <link>`)
  gets the packs a friend shares with it and, the next time, their changes. Packs they took out are switched off, not deleted.
- `add` takes `.mustard` packs too, and **8** shows how many packs are on and off.

## Headset app 1.0.0 (test version)

- **An app for the headset** (`H3Loader-<version>.apk`) that patches, installs, updates and undoes without a PC, with the same
  checks and backups. It also switches single mods on and off and adds your own `.dll` and `.mustard` files. Tested on a PC against
  a pretend headset; not tried on a real one yet. See [docs/on-headset.md](docs/on-headset.md).

## 1.0.0

First public version. A test version: not tried on a real headset yet.

- Knows game version **20261204F** (build 200584).
- Patches your own store APK on your PC, signs it with a key made on your PC, and installs it with backup and undo.
- Installs STALKER's mods from their public release and checks every file's SHA-256.

## What is different from FusionCore

The code in `native/` started as [FusionCore](https://github.com/All-Of-Us-Mods/FusionCore) at commit
`bf4c69d9d4724e4eff058664a5be0a1d9cfd4e61` (GPL-3.0), and was changed in 2026:

- It starts from inside the game's APK instead of from a launcher app: `libmain.so` takes the place of the game's own, passes
  every call on to it (`libmain.orig.so`), and starts `libfusion.so` when the game's code loads.
- The folders and Unity version come from the APK and from files the installer writes, not from a launcher.
- A `disabled` file turns mods off. Mods also stay off when loader files are missing, so the game still starts.
- The name-mapping table for games that hide their IL2CPP functions was removed, and so was the code that turned off such a
  game's check on who calls them. H3VR2 has neither.
- It's built without debug information or the builder's folder names.

The files in `payload/` and `native/prebuilt/` are FusionCore's, unchanged.
