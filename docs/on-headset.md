# H3Loader on the headset, without a PC

> **Test version.** It passes its tests on a PC, but nobody has tried it on a real headset yet.

The app `H3Loader-<version>.apk` does the same as the PC version: it takes the copy of H3VR2 that you installed from the Meta store,
patches it on the headset, and puts the loader and STALKER's mods in. It has the same rules. It only accepts an unchanged store copy
of a version it knows, and the purchase check stays as it is.

## What you need

- Quest 3 or 3S with H3VR2 from the Meta store, **started at least once**
- Developer mode, which you turn on in the Meta Horizon app on your phone
- Wi-Fi, and about 2 GB free

## Install

1. Get the app from this project's **Releases** page in the headset's browser and open it from your downloads. Android asks whether
   the browser may install apps. (SideQuest or `adb install` work too.)
2. Start **H3Loader**. It's under *Unknown sources*.
3. The first time it asks to be paired. Follow the steps on its screen: turn on **Wireless debugging**, choose
   **Pair device with pairing code**, and type the 6-digit code and the port into the app.
4. Press **Install or update**. It checks the game, downloads the mods, patches, and backs up your saves. Then it asks before it
   uninstalls anything.
5. The game starts for a moment during the install, because only the game can make its own data folder. Leave the headset on.
6. Start the game. The first start takes a few minutes on a black or frozen screen.

If it stops halfway, press the same button again. It carries on where it stopped.

## Why it needs wireless debugging

Android doesn't let an app read another game's saves, and uninstalling a game deletes them. A paired app can back them up first, with
the same tools a PC uses over a cable. That is powerful: a paired app can do anything `adb` can. So:

- only pair a copy that you got from this project
- the app only ever connects to the headset it runs on
- press **Turn wireless debugging off** when you're done. The app turns it on again when you press a button that needs it.
- to take the access away for good, remove *H3Loader* under Wireless debugging → Paired devices, or uninstall the app

## Good to know

- Your backups and the original game are in `H3Loader` in the headset's storage. They stay when the game or the app is removed. The app
  keeps every copy of your saves, and the three newest full backups.
- The app's signing key is inside the app. If you uninstall the app and install it again, the next install has to replace the game once
  more, with a backup and a question first.
- **Already patched from a PC?** *Update only the mods* and the switches work right away. To install from the headset too, press
  **Get ready for a game update** and follow it.
- **Room codes** for multiplayer need Epic's files, which only the PC version can add. See [online.md](online.md).
- H3VR2Lib can't be switched off by itself: other mods need it, and it keeps modded scores off the leaderboards.
