# Make guns, items, clothes and maps (no programming)

STALKER's H3VR2Lib loads `.mustard` packs. You make them with **[Anvil](https://github.com/STALKERLOVESONG/Anvil/releases/latest)**,
a free editor for Windows. A pack has only your own models, textures and sounds in it, plus the *names* of the game things it
builds on. Nothing from the game is put into a pack.

These steps are for Anvil 1.2.5.

## Set up (once)

1. Unzip Anvil and run `anvil.exe`.
2. Open **Settings** and tick **Footlong (H3VR2) tools**. They are off by default, and the menus below don't show without it.
3. To see the game's real guns, hands and bodies while you work, Anvil reads them from your own copy of the game. Get the
   file with the headset connected (it's big):
   ```
   adb pull /sdcard/Android/obb/com.rustltd.h3vr2/footlong.base.hdog
   ```
   `adb` is in `%LOCALAPPDATA%\H3Loader\platform-tools` if H3Loader downloaded it. Then install Python and run
   `pip install UnityPy Pillow`, and pick the file under **Game reference > Game files** in one of the makers. It stays on
   your PC.

## A gun, item or something to wear

1. **File > Gun Maker**, **Item Maker** or **Wearable Maker**, and pick the game thing to start from. Yours behaves like it.
2. Import your own model (`.glb`, `.obj` or `.fbx`, in meters) and line it up with the see-through one. A **reskin** keeps the
   game's model and only takes your textures.
3. Go through the **Steps** list: grips, muzzle, magazine, moving parts. Click a step to select its point.
4. Fix what's red under **Checks**, then choose **Export … (.mustard)**.

## A map

1. Build it with brushes, buildings and models. Place **spawn pads** where players start. Pads and targets with *enemy* in their
   name are enemy spawns.
2. **File > Export… > Footlong level (.mustard)**. You can bake the lighting there first.

## Put it in the game

Copy the file to the headset and start the game again:

```
adb push "my gun.mustard" /sdcard/Android/data/com.rustltd.h3vr2/files/H3Loader/mustard/
```

Guns, items and clothes are in the item spawner, maps in **H3VR2 MENU**. If something doesn't show up,
`files/BepInEx/LogOutput.log` says why.

## Sharing

Only share what you made, or what its licence lets you share, and say who made it. Never put the game's models, textures
or sounds in a pack. In multiplayer everybody needs the same packs.
