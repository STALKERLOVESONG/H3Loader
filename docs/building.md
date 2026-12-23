# Build H3Loader

You need Windows, [CMake](https://cmake.org/download/) 3.22 or newer, and the
[Android NDK](https://developer.android.com/ndk/downloads) r27 or newer. Start from this repository: the release zip has the loader
built already and no C++ source.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-loader.ps1 -Ndk C:\path\to\android-ndk
python -m unittest discover -s tests
python scripts\scan.py
python scripts\package.py
```

1. **build-loader** compiles `libmain.so` and `libfusion.so` and puts the loader in `out\loader`. H3Loader then uses it.
2. The **tests** use a made-up game and a pretend headset, so they need neither. They do need Git for Windows.
3. **scan** looks for things that must never be published (game files, keys, personal paths), in the files and in the whole git
   history. Run it before every push. Put your own words in `scan-private.txt`, one per line; git ignores that file.
4. **package** makes the release zip in `out\release`. It leaves out anything git doesn't know.

`-Out` on the first and `--out` on the last put the results in another folder.

## The headset app

```powershell
python scripts\build-app.py --sdk C:\path\to\android-sdk
python scripts\scan.py out\app\H3Loader-1.0.0.apk
```

It needs the loader from **build-loader**, a JDK and an Android SDK, and doesn't use Gradle. The first time it makes a signing key in
`.h3loader` in your user folder. Keep a copy: only an app signed with the same key can update an installed one.

`tests/test_app.py` runs everything but the app's screen on the PC, against a pretend headset that speaks adb's protocol. It needs a JDK,
and `H3_JSON_JAR` set to a copy of [org.json](https://github.com/stleary/JSON-java)'s jar (Android has it built in). Set `H3_REAL_ADB` to
an `adb` to check the pretend headset too.

## What is where

| Folder | What it is |
|---|---|
| `native/` | the C++ loader, a changed FusionCore, and FusionCore's prebuilt libraries |
| `payload/` | BepInExFusion and the .NET runtime, from FusionCore |
| `h3loader/` | the patcher and installer, in Python without other packages |
| `android/` | the headset app, in Java without other libraries |
| `scripts/` | build, references, scan, package |
| `examples/` | the example mod |
| `licenses/` | licences of everything included |

## How it starts

The patcher adds libraries to the APK and puts H3Loader's `libmain.so` in the place of Unity's (which is kept as
`libmain.orig.so`). Android loads it first. It checks that the loader's files are there and mods aren't turned off, then loads
`libfusion.so`, which waits for the game's code, starts .NET and hands over to BepInEx. If anything is missing, the game starts
without mods. The patcher also adds the microphone permission, for voice chat; Android still asks the player.

## A new game version

H3Loader refuses versions it hasn't been tested with. To add one:

1. Take the new `base.apk` from the store install of your own copy.
2. Add its version code, name and Unity version to `h3loader/games.json`. A new Unity version also needs new Unity libraries in
   `scripts/generate-refs.ps1`.
3. Run `python -m h3loader patch base.apk`, make new references, and rebuild the mods.
4. **Test it on a headset** before you publish it, then write it in the changelog.
