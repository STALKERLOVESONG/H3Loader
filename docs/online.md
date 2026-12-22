# Room codes in Multiplayer

STALKER's Multiplayer mod makes room codes with Epic Online Services. Two of Epic's files have to be inside the game for
that: `libEOSSDK.so` and its Java classes. **They aren't in H3Loader**, because Epic's
[licence](https://onlineservices.epicgames.com/services/terms/agreements) only lets a developer hand them out as part of their
own game, and doesn't let them be mixed with software under a licence like the GPL.

**Without them everything else works**, and so does playing over the same Wi-Fi or a VPN such as Tailscale: close the
game, set `ShowIpOptions = true` under `[Network]` in
`Android/data/com.rustltd.h3vr2/files/BepInEx/config/h3vr2mp.cfg`, and use **LAN / IP (advanced)** in the Multiplayer menu.

## Adding them yourself

You can add them from your own copy of Epic's SDK. Read Epic's agreement first: whether it lets you do this is between you
and Epic, and H3Loader can't answer that for you.

1. Make a free developer account on the [Epic Developer Portal](https://dev.epicgames.com/portal), accept its agreement, and
   download the **EOS SDK for Android** (a zip).
2. Install Java 11 or newer, for example from [Adoptium](https://adoptium.net).
3. In the H3Loader folder, open a terminal and run
   ```
   python -m h3loader online "C:\path\to\EOS-SDK-Android.zip"
   python -m h3loader install
   ```

The first command takes the two parts out of the zip and gets Google's D8 converter to prepare the classes. The second puts
them in your patched game. Everything stays on your PC and headset. Don't share the result.
