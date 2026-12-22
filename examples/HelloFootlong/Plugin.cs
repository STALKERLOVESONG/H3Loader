using BepInEx;
using BepInEx.Configuration;
using BepInEx.Unity.IL2CPP;
using Footlong;
using H3VR2Lib;
using H3VR2Lib.Menu;
using H3VR2Lib.UI;
using HarmonyLib;
using UnityEngine;

namespace HelloFootlong;

// Change the first text to a name of your own ("yourname.modname") and never change it again after releasing.
[BepInPlugin("example.hellofootlong", "Hello Footlong", MyPluginInfo.PLUGIN_VERSION)]
[BepInDependency(H3Lib.Guid)] // load after H3VR2Lib, because we use its menu
public class Plugin : BasePlugin
{
    internal static ConfigEntry<bool> NoFallDamage = null!;

    public override void Load()
    {
        // Saved in BepInEx/config/example.hellofootlong.cfg on the headset.
        NoFallDamage = Config.Bind("Cheats", "NoFallDamage", false, "Falling doesn't hurt.");

        // Your own page in H3VR2 MENU (pause menu).
        H3Menu.CreatePage("Hello Footlong")
            .AddLabel("My first mod")
            .AddToggle("No fall damage", NoFallDamage.Value, on => NoFallDamage.Value = on)
            .AddButton("Say hi", () => H3Notify.Show("Hello Footlong", "Hi!", 4f, NotifyKind.Success));

        // Turns on every [HarmonyPatch] class in this DLL.
        new Harmony("example.hellofootlong").PatchAll(typeof(Plugin).Assembly);
        Log.LogInfo("Hello Footlong is ready");
    }
}

/// <summary>Runs before the game's own fall damage. Returning false skips the game's method.</summary>
[HarmonyPatch]
internal static class FallDamagePatch
{
    // ModsEnabled is false in a save that the player marked MODS OFF: then do nothing.
    private static bool LetGameRun() => !(H3Lib.ModsEnabled && Plugin.NoFallDamage.Value);

    // The game has two versions of this method, so the parameter type says which one is meant.
    [HarmonyPrefix, HarmonyPatch(typeof(Player), "ApplyFallDamage", typeof(float))]
    private static bool FromHeight() => LetGameRun();

    [HarmonyPrefix, HarmonyPatch(typeof(Player), "ApplyFallDamage", typeof(Vector3))]
    private static bool FromSpeed() => LetGameRun();
}
