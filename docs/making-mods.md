# Write a mod

Mods are [BepInEx 6](https://docs.bepinex.dev/) IL2CPP plugins: a C# DLL that changes the game with
[Harmony](https://harmony.pardeike.net/articles/intro.html) while it runs. You need Windows, the
[.NET SDK](https://dotnet.microsoft.com/download) 8 or newer, and an installed H3Loader. Run the commands in PowerShell, in
the H3Loader folder.

## 1. Make the references

Your mod compiles against DLLs that describe the game's classes. They are made from **your own** copy:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\generate-refs.ps1
```

It uses the store APK that H3Loader kept when it installed. For another one, add `-Apk C:\path\base.apk`. It downloads its
tools the first time (about 70 MB). Without `-Readable` it takes two to five minutes. You get:

| Folder | What it's for |
|---|---|
| `refs\interop` | what your mod compiles against |
| `refs\mods` | `H3VR2Lib.dll`, checked against the mods' release |
| `refs\dummy` | open `Footlong.dll` in [ILSpy](https://github.com/icsharpcode/ILSpy/releases) to browse classes and methods |
| `refs\readable-cs` | the same as searchable text; only with `-Readable` |

**Never share or commit `refs`.** It's made from the game. Git ignores it here; do the same in your own project.

There is no code inside the methods: IL2CPP turned it into machine code. You see names, fields and parameters.

## 2. Build the example

```powershell
dotnet build examples\HelloFootlong -c Release
```

[`Plugin.cs`](../examples/HelloFootlong/Plugin.cs) is a whole mod in one file: a page in the game's menu, a saved setting, a
message, and a patch that turns off fall damage. Copy the folder, together with `Directory.Build.props` and `NuGet.Config` next
to it, to start your own. Change the ID in `[BepInPlugin]`.

## 3. Try it

```powershell
python -m h3loader add examples\HelloFootlong\bin\Release\HelloFootlong.dll
```

Start the game, open the pause menu and choose **H3VR2 MENU > Hello Footlong**. The log is on the headset:

```powershell
adb shell cat /sdcard/Android/data/com.rustltd.h3vr2/files/BepInEx/LogOutput.log
```

To remove a mod, delete its DLL from `files/BepInEx/plugins`.

## H3VR2Lib

H3VR2Lib is the mod that adds the menu, and other mods can use it. Add `[BepInDependency(H3Lib.Guid)]` so yours loads after it.
All of these can be called from `Load()`:

```csharp
// A page in H3VR2 MENU
var page = H3Menu.CreatePage("My mod");
page.AddLabel("Text")
    .AddButton("Do it", () => { })
    .AddToggle("On or off", false, on => { })
    .AddInt("Whole number", 3, 0, 20, 1, n => { })          // start, lowest, highest, step
    .AddFloat("Number", 1f, 0.1f, 2f, 0.1f, x => { })
    .AddEnum("Choice", NotifyKind.Info, k => { });
page.CreatePage("A page inside it").AddLabel("More");

// A tab on the MODS panel of the board in the hub (same functions as a page)
H3Board.AddTab("My mod").AddButton("Do it", () => { });

// A message in front of the player: title, text, seconds, colour
H3Notify.Show("My mod", "Done", 5f, NotifyKind.Success);

// Players can mark a save MODS OFF. Do nothing while this is false.
if (H3Lib.ModsEnabled) { }
H3Lib.ModsEnabledChanged += on => { };
```

They are in the namespaces `H3VR2Lib`, `H3VR2Lib.Menu`, `H3VR2Lib.Board` and `H3VR2Lib.UI`. ILSpy shows the rest of the DLL's
public classes. Anything not listed here can change in an update.

## Things that go wrong

- **Cast game objects with `x.TryCast<FirearmBase>()`**, not `x as FirearmBase` or `(FirearmBase)x`.
- Game lists are `Il2CppSystem.Collections.Generic.List<T>`, not the normal ones.
- **Don't patch methods that take a `Nullable<T>` or another struct by value where you can avoid it.** Some of them crash the
  whole game without an error. Read the value every frame instead.
- Very short methods are often built into their caller, so a patch on them never runs. Patch the caller.
- Code that should run every frame goes in a `MonoBehaviour` of your own that you add with `AddComponent<MyBehaviour>()` in `Load()`.
  It needs the constructor `public MyBehaviour(IntPtr p) : base(p) { }`.
- Every call into Unity (`Mathf`, `Vector3`, `Color32`, ...) goes through native code. In a loop over thousands of pixels or
  points that freezes the game: use `System.Math` and `System.Numerics` there.
- An error in a patch can break the game's own method. Put `try`/`catch` in it and log the error.
- After a game update, make the references again and rebuild.

## Fair play

Don't help people who didn't buy the game, don't put game files in your mod, and leave the leaderboards alone.
