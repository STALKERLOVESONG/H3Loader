# H3Loader

A mod loader for **your own copy of H3VR2** (Footlong) on **Quest 3 and Quest 3S**, by **STALKER**. It installs
[STALKER's mods](https://github.com/STALKERLOVESONG/FootlongMods-releases) (menu, multiplayer, custom guns, items and
maps) and any other BepInEx 6 mod for the game.

**This is unofficial.** The game's developer, RUST LTD., didn't make it and doesn't support it. Please don't report
problems to them while mods are installed.

> **Test version.** 1.1.0 passes its tests on a PC, but it hasn't been tried on a real headset yet. The first install
> removes the game and puts a patched copy in its place. It backs up your saves first, and **6** puts the original back.
> If you don't want to be one of the first to try it, wait for a version without this note.

## Good to know first

- You need a copy of the game that you bought. There are no game files in here, the purchase check stays as it is, and
  only the original APK from the Meta store is accepted.
- A patched game **can't update through the Meta store**. See [Game updates](#game-updates).
- **Leaderboards stay off with mods**: scores from a save that has mods on are never sent. (H3VR2Lib, one of the mods, does
  this, so leave it installed.)
- The game is **uninstalled once** during the first install, because Android wants it. H3Loader backs up your saves first
  and asks you before it does.
- Never share the patched APK. It's made from the game.

## What you need

- Quest 3 or Quest 3S with H3VR2 installed from the Meta store and **started at least once**
- [Developer mode](https://developers.meta.com/horizon/documentation/native/android/mobile-device-setup/) on, and a USB cable
- A Windows PC with [Python 3.9 or newer](https://www.python.org/downloads/) and about 2 GB free. Tick *Add Python to PATH*
  while installing it.

## Install

1. Download `H3Loader-<version>.zip` from this project's **Releases** page and unzip it.
2. Connect the headset, put it on and accept **Allow USB debugging**.
3. Double-click **H3Loader.bat** and choose **1**.
4. It checks your game, downloads the mods and checks them, makes the patched game on your PC, and backs up your saves. Then
   it asks before it uninstalls anything. Type `yes`.
5. Start the game. **The first start takes a few minutes** and looks frozen while the loader prepares itself. Leave it alone.
6. In the game, open the pause menu: there's a new **H3VR2 MENU** button.

If something stops halfway (a loose cable, for example), choose **1** again. It carries on where it stopped.

Your backups, your original APK and your signing key are in `%LOCALAPPDATA%\H3Loader`. **Keep that folder**: with the
same key, later versions install without uninstalling anything.

## Without a PC

There is also an app, `H3Loader-<version>.apk`, that does all of this on the headset itself. See
[docs/on-headset.md](docs/on-headset.md).

## Update the mods

Choose **2**. The mods can also update themselves in the game.

## Get the packs a friend plays with

**[H3 Mod Loader](https://github.com/overseeringeyes/H3-Mod-Loader)** by overseeringeyes is a Windows program that switches
packs on and off, puts them on the headset, and shares them with friends. It works on top of H3Loader: install H3Loader
first, then use it as much as you like. Both keep packs in the same folders, and backups here have the switched-off ones too.

You don't need it to *get* a friend's packs: choose **9** and paste the link your friend copied (`h3mods://...`). Choose
it again later to get their changes. Their program has to be open with sharing on, and you need the same Wi-Fi or VPN,
unless they allow the internet. Only packs are fetched, never programs, and every file is checked.

Your own files go on the headset with `H3Loader.bat add <file>` (`.dll` and `.mustard`).

## Game updates

The store can't update a patched game. When there is a new version:

1. Check that H3Loader knows it: the versions are listed in the [release notes](CHANGELOG.md). If it doesn't, wait. H3Loader
   refuses versions it doesn't know instead of breaking your game.
2. Choose **5**. It backs up your saves and mods, asks, and removes the patched game.
3. Install the game from the Meta store and start it once.
4. Choose **1**. Your saves, mods and settings come back.

## Undo

Choose **6**. It backs up, asks, and puts your original game back with your saves and without mods. Or uninstall the game
in the headset and get it from the store again, then choose **7** to put your saves back.

Only want to play without mods for a while? Choose **3** (off) and **4** (on).

## Common problems

| Problem | What to do |
|---|---|
| *No headset found* | Try another cable or port (some cables only charge). Put the headset on and accept *Allow USB debugging*. |
| *doesn't know game version …* | The game is newer than this H3Loader. Get the newest H3Loader, or wait for it. |
| *isn't signed by the game's developer* | This isn't the store's APK. Install your own copy from the Meta store. |
| Black or frozen at the first start | Normal for a few minutes. If it's still there after 10, restart the game once. |
| No H3VR2 MENU button | Choose **8** and look at *Loader files*. If it says no or turned off, choose **1** or **4**. |
| Multiplayer can't make a room code | Room codes need Epic's files, which can't be included here. See [docs/online.md](docs/online.md). |
| It crashes with mods | Choose **3**. If it works then, a mod is the cause: update the mods and remove your own ones. |
| Something else | Open an issue with your H3Loader and game version and `Android/data/com.rustltd.h3vr2/files/BepInEx/LogOutput.log`. |

Mods are programs. H3Loader only installs STALKER's own release and checks every file. Only add mods from people you trust.

## Make your own

- [Write a mod](docs/making-mods.md): references from your own game, an example that builds, and H3VR2Lib's menu
- [Make guns, items, clothes and maps](docs/making-packs.md) with Anvil, without programming
- [Build H3Loader yourself](docs/building.md)

## Credits

- **[FusionCore](https://github.com/All-Of-Us-Mods/FusionCore)** by All Of Us Mods. H3Loader's native part is a changed copy of
  it ([what changed](CHANGELOG.md#what-is-different-from-fusioncore)).
- **[BepInEx](https://github.com/BepInEx/BepInEx)** and [BepInExFusion](https://github.com/All-Of-Us-Mods/BepInExFusion),
  Il2CppInterop, HarmonyX, MonoMod, Cpp2IL, Dobby, .NET and the others in [THIRD-PARTY.md](THIRD-PARTY.md)
- **STALKER**: H3Loader, the installer and the mods

H3Loader is free software under the [GPL-3.0](LICENSE). The mods it downloads are separate programs; their source isn't
public. H3VR2 and Footlong belong to RUST LTD., Quest and Meta to Meta Platforms.
