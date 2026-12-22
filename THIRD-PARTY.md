# Other people's work in H3Loader

Everything here may be passed on under its licence. The licence texts are in [`licenses/`](licenses) and [`LICENSE`](LICENSE).

## H3Loader's own licence

H3Loader is a changed version of **[FusionCore](https://github.com/All-Of-Us-Mods/FusionCore)** (commit
`bf4c69d9d4724e4eff058664a5be0a1d9cfd4e61`), © its authors, under the **GNU GPL 3.0**. So H3Loader is under the GPL 3.0 too, and
its whole source is in this repository. [What was changed](CHANGELOG.md#what-is-different-from-fusioncore).

`native/main/main.cpp` goes back to [springmusk026/libmain.so](https://github.com/springmusk026/libmain.so), MIT according to its
README.

## In the patched APK (`native/prebuilt/arm64-v8a/`, FusionCore's files unchanged)

| Files | Project | Licence | Text |
|---|---|---|---|
| `libcoreclr.so`, `libclrjit.so`, `libmscordaccore.so`, `libmscordbi.so`, `libSystem.*.so` | [.NET runtime](https://github.com/All-Of-Us-Mods/runtime) 10.0 for Android, All Of Us Mods' build | MIT | `dotnet.txt`, `dotnet-notices.txt` |
| `libssl.so`, `libcrypto.so` | [OpenSSL](https://github.com/openssl/openssl) 3.3.1 | Apache-2.0 | `openssl.txt` |
| `libdobby.so` | [Dobby](https://github.com/jmpews/Dobby) 20230329-b0176de | Apache-2.0 | `apache-2.0.txt` |

## On the headset (`payload/`, FusionCore's files unchanged)

`dotnet-arm64.zip` has the .NET 10 class libraries that go with the runtime above (MIT, `dotnet.txt`, `dotnet-notices.txt`).
`BepInEx-arm64.zip` has:

| Project | Version, commit | Licence | Text |
|---|---|---|---|
| [BepInExFusion](https://github.com/All-Of-Us-Mods/BepInExFusion), a BepInEx 6 fork | 6.0.0-fusion.621, `e8eb1db36ab89fea799e429e49226ae5750ecca6` | LGPL-2.1 | `bepinex.txt` |
| [Il2CppInterop](https://github.com/All-Of-Us-Mods/Il2CppInterop), All Of Us Mods' fork | 1.5.2-ci.star.27, `17a8cc7dfb196227f566214a3f7361b8643c3baa` | LGPL-3.0 | `il2cppinterop.txt` |
| [HarmonyX](https://github.com/BepInEx/HarmonyX) | 2.16.0 | MIT | `harmonyx.txt` |
| [MonoMod](https://github.com/All-Of-Us-Mods/MonoMod), All Of Us Mods' fork | `5577c81a032c06a9610227e6984a9598651b8f61` | MIT | `monomod.txt` |
| [Cpp2IL](https://github.com/SamboyCoding/Cpp2IL), LibCpp2IL, StableNameDotNet, WasmDisassembler | `558ddd98` | MIT | `cpp2il.txt` |
| [Disarm](https://github.com/SamboyCoding/Disarm) | `85740100` | MIT | `disarm.txt` |
| [AsmResolver](https://github.com/Washi1337/AsmResolver) | 6.0.0-beta.5 | MIT | `asmresolver.txt` |
| [AssetRipper.CIL](https://github.com/AssetRipper/AssetRipper.CIL) | 1.2.2 | MIT | `assetripper-cil.txt` |
| [AssetRipper.Primitives](https://github.com/AssetRipper/AssetRipper.Primitives) | 3.2.0 | MIT | `assetripper-primitives.txt` |
| [Iced](https://github.com/icedland/iced) | 1.21.0 | MIT | `iced.txt` |
| [Capstone.NET](https://github.com/9ee1/Capstone.NET) | 2.3.2 | MIT | `capstone-net.txt` |
| [Mono.Cecil](https://github.com/jbevain/cecil) | 0.11.6 | MIT | `cecil.txt` |
| [SemanticVersioning](https://github.com/adamreeve/semver.net) | 2.0.2 | MIT | `semver.txt` |
| Microsoft.Extensions.\*, Microsoft.Bcl.\*, Microsoft.CSharp | 8.0 | MIT | `dotnet.txt` |

**Source of the LGPL parts:** the two links above at those commits. The same source is attached to every H3Loader release as
`BepInExFusion-e8eb1db-source.zip` and `Il2CppInterop-17a8cc7-source.zip`. You can replace either one: the DLLs are ordinary
files in `BepInEx/core` on the headset, and in `payload/BepInEx-arm64.zip` here.

## H3Loader's own binary

`h3loader/h3vr2mp-online.dex` is STALKER's own: the Java side of the Multiplayer mod's online part. It has none of Epic's code
in it. It is only used after `online` ([docs/online.md](docs/online.md)).

## Downloaded while you use it, not included

| What | From | Licence |
|---|---|---|
| STALKER's mods | [FootlongMods-releases](https://github.com/STALKERLOVESONG/FootlongMods-releases) | STALKER's; with [LiteNetLib](https://github.com/RevenantX/LiteNetLib) (MIT, `litenetlib.txt`) |
| adb, after asking | [Google](https://developer.android.com/tools/releases/platform-tools) | Android SDK terms |
| D8 (r8 8.7.18), only for `online` | Google's Maven repository | BSD-3-Clause |
| Cpp2IL, Il2CppInterop CLI, Unity libraries, only for making references | their own releases, unity.bepinex.dev | MIT, LGPL-3.0, Unity's terms |

Nothing from H3VR2, Meta or Epic Games is included.
