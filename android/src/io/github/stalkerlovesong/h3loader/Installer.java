package io.github.stalkerlovesong.h3loader;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipInputStream;

/**
 * Everything that changes the game on the headset. The order is the same as in h3loader/install.py: check, back up, ask, and
 * only then uninstall. Backups, the original APK and the note about unfinished work are in /sdcard/H3Loader, so they stay
 * when the game or this app is removed.
 */
public final class Installer {
    static final String HOME = "/sdcard/H3Loader";
    private static final String TMP = "/data/local/tmp/h3loader-app";
    private static final String PARK = "/sdcard/H3Loader-obb-keep";
    private static final String PENDING = HOME + "/pending.json";
    private static final String UNPACKING = HOME + "/unpacking";
    private static final String LIB_MOD = "H3VR2Lib.dll";
    private static final int KEEP = 3;
    /** What the loader writes again by itself; everything else in files/ goes into a backup. */
    private static final String[] REGENERATED = {"BepInEx/core", "BepInEx/interop", "BepInEx/unity-libs", "BepInEx/cache",
        "BepInEx/dummy", "BepInEx/LogOutput.log", "dotnet", "gamedata", "il2cpp", "Logs", "H3Loader/libmain.log", "tombstone_*"};

    public interface Ui {
        void say(String text);

        /** Shows a question with a yes button; blocks until it is answered. */
        boolean ask(String question, String yes);

        /** Free bytes on the headset. */
        long free();

        /** Shell command that brings this app back in front of the game; "" for none. */
        String front();
    }

    public static final class Status {
        public boolean installed;
        public boolean patched;
        public boolean loader;
        public boolean off;
        public boolean unfinished;
        public String version = "";
        public int saves;
    }

    private static final class Pending {
        String state = "";
        boolean onlySaves;
        String old = "";
    }

    private final Adb adb;
    private final File local;
    private final Files files;
    private final Patcher patcher;
    private final Mods.Fetch fetch;
    private final Ui ui;
    private final String version;
    private final String pkg;
    private final String data;
    private final String obb;
    long poll = 4000;
    long settle = 15000;
    long wait = 600000;

    Installer(Adb adb, File local, Files files, String version, Mods.Fetch fetch, Ui ui) throws IOException {
        this.adb = adb;
        this.local = local;
        this.files = files;
        this.version = version;
        this.fetch = fetch;
        this.ui = ui;
        patcher = new Patcher(files, version);
        pkg = patcher.pkg;
        data = "/sdcard/Android/data/" + pkg + "/files";
        obb = "/sdcard/Android/obb/" + pkg;
        if (!local.isDirectory() && !local.mkdirs()) throw new H3Error("Can't make " + local + ".");
    }

    public Installer(Adb adb, File local, Files files, String version, Ui ui) throws IOException {
        this(adb, local, files, version, Mods::download, ui);
    }

    // ------------------------------------------------------------ the headset's shell

    private String sh(String script) throws IOException {
        return adb.shell(script).out;
    }

    private boolean ok(String script) throws IOException {
        return adb.shell(script).exit == 0;
    }

    private void must(String script, String what) throws IOException {
        Adb.Result r = adb.shell(script);
        if (r.exit != 0) throw new H3Error(what + " failed: " + (r.out.isEmpty() ? "error " + r.exit : last(r.out)));
    }

    private static String last(String s) {
        return s.substring(Math.max(0, s.length() - 500));
    }

    private static String quote(String s) {
        return "'" + s.replace("'", "'\\''") + "'";
    }

    private void push(File from, String to) throws IOException {
        try (InputStream in = new FileInputStream(from)) {
            Adb.Result r = adb.shell("cat > " + to, in, null);
            if (r.exit != 0 || !sh("stat -c %s " + to).equals(String.valueOf(from.length()))) {
                sh("rm -f " + to);
                throw new H3Error("Copying to the headset's storage failed: " + last(r.out));
            }
        }
    }

    private File pull(String from, String name) throws IOException {
        File to = new File(local, name);
        String size = sh("stat -c %s " + from);
        try (OutputStream out = new FileOutputStream(to)) {
            adb.shell("cat " + from, new ByteArrayInputStream(new byte[0]), out);
        }
        if (!size.equals(String.valueOf(to.length()))) throw new H3Error("Reading " + from + " failed.");
        return to;
    }

    /** null when it worked, else what Android said. */
    private String installApk(String path) throws IOException {
        String out = sh("cat " + path + " | pm install -r -S $(stat -c %s " + path + ")");
        return out.contains("Success") ? null : last(out);
    }

    // ------------------------------------------------------------ what is on the headset

    private String installedPath() throws IOException {
        List<String> paths = new ArrayList<>();
        Matcher m = Pattern.compile("(?m)^package:(\\S+\\.apk)$").matcher(sh("pm path " + pkg).replace("\r", ""));
        while (m.find()) paths.add(m.group(1));
        if (paths.size() > 1) throw new H3Error("The game is installed as several APKs, which H3Loader can't patch.");
        return paths.isEmpty() ? "" : paths.get(0);
    }

    private String needGame() throws IOException {
        String path = installedPath();
        String old = readPending() == null ? "" : readPending().old;
        if (path.isEmpty() && !old.isEmpty() && ok("[ -f " + old + " ]")) {
            ui.say("An earlier run stopped halfway. Putting the game it took off back on first.");
            String error = installApk(old);
            if (error != null) throw new H3Error("Putting the game back failed: " + error);
            unpark();
            path = installedPath();
        }
        if (path.isEmpty()) {
            throw new H3Error("H3VR2 isn't installed. Install your copy from the Meta store, start it once, then try again.");
        }
        return path;
    }

    private int count(String folder) throws IOException {
        String n = sh("[ -d " + folder + " ] && find " + folder + " -type f | wc -l");
        return n.matches("\\d+") ? Integer.parseInt(n) : 0;
    }

    public Status status() throws IOException {
        Status s = new Status();
        String path = installedPath();
        s.installed = !path.isEmpty();
        if (s.installed) {
            s.patched = ok("[ -f " + path.substring(0, path.lastIndexOf('/')) + "/lib/arm64/libfusion.so ]");
            Matcher m = Pattern.compile("versionName=(\\S+)").matcher(sh("dumpsys package " + pkg + " | grep versionName="));
            s.version = m.find() ? m.group(1) : "";
        }
        s.loader = ok("[ -f " + core() + " ]");
        s.off = ok("[ -e " + data + "/H3Loader/disabled ]");
        s.saves = count(data + "/SaveData");
        s.unfinished = readPending() != null || ok("[ -d " + PARK + " ] || [ -e " + UNPACKING + " ]");
        return s;
    }

    private String core() {
        return data + "/BepInEx/core/BepInEx.Unity.IL2CPP.dll";
    }

    // ------------------------------------------------------------ backup and restore

    /** A folder with state.tar (mods, settings, saves) and saves.tar; "" when the game has no data yet. */
    private String backup(String label) throws IOException {
        sh("am force-stop " + pkg);
        if (!ok("[ -d " + data + " ]")) {
            ui.say("The game has no data yet, so there is nothing to back up.");
            return "";
        }
        int saves = count(data + "/SaveData");
        String size = sh("du -sk " + data).split("\\s")[0];
        if (size.matches("\\d+") && ui.free() < Long.parseLong(size) * 1024 + (500L << 20)) {
            throw new H3Error("There isn't enough free space for a backup of " + Long.parseLong(size) / 1024
                    + " MB. Make some room and try again. Nothing was changed.");
        }
        String folder = HOME + "/backups/" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date()) + "-" + label;
        StringBuilder skip = new StringBuilder();
        for (String e : REGENERATED) skip.append(" --exclude='").append(e).append("'");
        ui.say("Backing up your saves, mods and settings");
        must("mkdir -p " + folder, "Making the backup folder");
        Adb.Result r = adb.shell("cd " + data + " && tar -cf " + folder + "/state.tar" + skip + " .");
        if (!ok("tar -tf " + folder + "/state.tar > /dev/null")) {
            throw new H3Error("The backup can't be read back, so nothing was changed.\n" + last(r.out));
        }
        int got = 0;
        if (saves > 0) {
            Adb.Result s = adb.shell("cd " + data + " && tar -cf " + folder + "/saves.tar SaveData");
            File copy = pull(folder + "/saves.tar", "saves-check.tar");
            try {
                got = Tar.count(copy);
            } finally {
                copy.delete();
            }
            if (got != saves || s.exit != 0 || r.out.contains("SaveData")) {
                throw new H3Error("Only " + got + " of " + saves + " save files could be backed up, so nothing was changed.\n"
                        + last(s.out));
            }
        }
        if (!r.out.isEmpty()) ui.say("Note: some files couldn't be read and aren't in the backup:\n" + last(r.out));
        ui.say("Backed up " + got + " save files, your mods and settings to " + folder);
        return folder;
    }

    /** Backup folders that have saves in them, oldest first. */
    public List<String> backups() throws IOException {
        return listed("ls -1d " + HOME + "/backups/*/saves.tar 2>/dev/null");
    }

    private List<String> listed(String command) throws IOException {
        List<String> out = new ArrayList<>();
        for (String l : sh(command).split("\\s+")) if (l.endsWith(".tar")) out.add(l.substring(0, l.lastIndexOf('/')));
        Collections.sort(out);
        return out;
    }

    /** Full backups can be big. The newest few stay, and every copy of the saves stays. */
    private void tidy() throws IOException {
        List<String> all = listed("ls -1d " + HOME + "/backups/*/state.tar 2>/dev/null");
        Pending p = readPending();
        for (int i = 0; i < all.size() - KEEP; i++) {
            if (p == null || !p.state.equals(all.get(i))) sh("rm -f " + all.get(i) + "/state.tar");
        }
        sh("rm -f " + TMP + ".* " + HOME + "/old.apk");
        for (String n : new String[] {"installed.apk", "store.apk", "patched.apk"}) new File(local, n).delete();
    }

    private void restore(String folder, boolean onlySaves) throws IOException {
        String tar = folder + (onlySaves ? "/saves.tar" : "/state.tar");
        if (!ok("[ -f " + tar + " ]")) {
            if (onlySaves) return;  // there were no saves
            throw new H3Error("An earlier run still has to put " + tar + " back, but the file is gone.");
        }
        needDataFolder();
        sh("am force-stop " + pkg);
        must("cd " + data + " && tar -xmf " + tar + " && { chmod -R a+rwX . 2>/dev/null; true; }", "Putting the backup back");
        ui.say(onlySaves ? "Put your saves back" : "Put your mods, settings and saves back");
    }

    /** Only the game itself may create its data folder, so start it once and wait for the folder. */
    private void needDataFolder() throws IOException {
        String ready = "stat -c %U " + data + " 2>/dev/null | grep -q '^u0_'";
        if (ok(ready)) return;
        ui.say("Starting the game for a moment so that it creates its data folder. This app comes back by itself.");
        sh("am start -n " + pkg + "/" + patcher.activity);
        long end = System.currentTimeMillis() + wait;
        while (!ok(ready)) {
            if (System.currentTimeMillis() > end) {
                throw new H3Error("The game didn't create its data folder. Start it once yourself, then press the same button "
                        + "again: it carries on from here.");
            }
            sleep(poll);
        }
        sleep(settle);
        sh("am force-stop " + pkg);
        if (!ui.front().isEmpty()) sh(ui.front());
    }

    private static void sleep(long ms) throws IOException {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new H3Error("Stopped.");
        }
    }

    // ------------------------------------------------------------ swapping the game

    private Pending readPending() throws IOException {
        String text = sh("cat " + PENDING + " 2>/dev/null");
        if (text.isEmpty()) return null;
        try {
            JSONObject o = new JSONObject(text);
            Pending p = new Pending();
            p.state = o.getString("state");
            p.onlySaves = o.getBoolean("only_saves");
            p.old = o.getString("old");
            for (String path : new String[] {p.state, p.old}) {
                if (!path.matches("(/sdcard/H3Loader(/[A-Za-z0-9._-]+)+)?") || path.contains("..")) throw new JSONException(path);
            }
            return p;
        } catch (JSONException e) {
            throw new H3Error("The note about an earlier run, " + PENDING + ", can't be read. Your backups are in " + HOME
                    + "/backups.", e);
        }
    }

    /** Notes what still has to be put back, in case this run is cut off. */
    private void setPending(String state, boolean onlySaves, String old) throws IOException {
        try {
            String text = new JSONObject().put("state", state).put("only_saves", onlySaves).put("old", old).toString();
            must("mkdir -p " + HOME + " && printf %s " + quote(text) + " > " + PENDING + ".part && mv " + PENDING + ".part "
                    + PENDING, "Saving a note");
        } catch (JSONException e) {
            throw new H3Error("Saving a note failed.", e);
        }
    }

    private void clearPending() throws IOException {
        sh("rm -f " + PENDING);
    }

    private void finishPending() throws IOException {
        Pending p = readPending();
        if (p == null) return;
        if (!p.state.isEmpty()) restore(p.state, p.onlySaves);
        clearPending();
    }

    private boolean hasObb() throws IOException {
        return ok("[ -n \"$(ls -A " + obb + " 2>/dev/null)\" ]");
    }

    /** Moves the big game file back if an earlier run stopped while it was out of the way. */
    private void unpark() throws IOException {
        if (!ok("[ -d " + PARK + " ]")) return;
        if (hasObb()) sh("rm -rf " + PARK);  // the game has its own again
        else must("rm -rf " + obb + " && mv " + PARK + " " + obb, "Moving the game's data file back");
    }

    /** Replaces the installed game with one that has another signature. The caller has a backup and a yes. */
    private void swap(String next, String old, String state, boolean onlySaves) throws IOException {
        unpark();
        boolean parked = hasObb();
        if (parked) must("mv " + obb + " " + PARK, "Moving the game's data file out of the way");
        Pending before = readPending();
        setPending(state, onlySaves, old);
        ui.say("Replacing the game. Leave the headset on.");
        String out = sh("pm uninstall " + pkg);
        if (!out.contains("Success")) {
            if (parked) unpark();
            if (before == null) clearPending();
            else setPending(before.state, before.onlySaves, before.old);
            throw new H3Error("Android didn't uninstall the game: " + last(out) + "\nNothing was changed.");
        }
        String error = installApk(next);
        if (error != null) {
            ui.say("Installing failed: " + error + "\nPutting the previous game back");
            String again = installApk(old);
            if (again != null) {
                throw new H3Error("The previous game couldn't be put back either: " + again + "\nPress the same button again: it "
                        + "carries on from here. Your backup is " + state + ".");
            }
            unpark();
            setPending(state, false, "");
            finishPending();
            throw new H3Error("Installing failed (" + error + "). The previous game and your saves are back.");
        }
        unpark();
    }

    // ------------------------------------------------------------ the buttons

    private String storeCopy(int code) {
        return HOME + "/store/" + pkg + "-" + code + ".apk";
    }

    private Patcher.Game storeGame(String path, File installed, Patcher.Game now, boolean patched) throws IOException {
        String keep = storeCopy(now.code);
        if (!patched) {
            Patcher.Game g = patcher.checkStore(installed);
            must("mkdir -p " + HOME + "/store && { cmp -s " + path + " " + keep + " || { cp " + path + " " + keep + ".part && mv "
                    + keep + ".part " + keep + "; }; }", "Keeping a copy of the original game");
            return g;
        }
        if (!ok("[ -f " + keep + " ]")) {
            throw new H3Error("The game is already patched, and there is no copy of the original on this headset (it was probably "
                    + "patched from a PC). To move over to this app, press 'Get ready for a game update', install H3VR2 from the "
                    + "Meta store, start it once, and press Install here. Updating the mods works without that.");
        }
        Patcher.Game g = patcher.checkStore(pull(keep, "store.apk"));
        if (g.code != now.code) throw new H3Error("The copy of the original game is another version.");
        return g;
    }

    public void install(RsaKey key) throws IOException {
        if (ui.free() < 1500L << 20) {
            throw new H3Error("The headset has only " + (ui.free() >> 20) + " MB free; this needs 1500 MB.");
        }
        unpark();
        ui.say("Reading the game");
        String path = needGame();
        File installed = pull(path, "installed.apk");
        boolean patched = Patcher.isPatched(installed);
        Patcher.Game now = Patcher.read(installed);
        Patcher.Game game = storeGame(path, installed, now, patched);
        ui.say("Game version " + game.name + " (" + game.code + ")");
        Mods mods = getMods();
        ui.say("Patching your copy");
        File out = new File(local, "patched.apk");
        patcher.patch(game, key, out);
        push(out, TMP + ".apk");
        String state = backup("install");
        Pending p = readPending();
        if (p != null) state = p.state;  // what an earlier run took off the headset
        boolean inPlace = false;
        if (patched) {
            String error = installApk(TMP + ".apk");
            inPlace = error == null;
            if (inPlace) {
                ui.say("Updated the patched game in place");
            } else if (error.contains("UPDATE_INCOMPATIBLE") || error.contains("signatures do not match")) {
                ui.say("The game was patched with another key (on a PC, for example), so it has to be replaced.");
            } else {
                throw new H3Error("Android didn't install the patched game: " + error + "\nNothing was changed.");
            }
        }
        if (!inPlace) {
            if (!ui.ask("The patched game has another signature, so Android can't install it over the current one. The current one "
                    + "has to be UNINSTALLED first.\n\nBackup of your saves, mods and settings: "
                    + (state.isEmpty() ? "none, the game has no data yet" : state)
                    + "\nThe game's big data file stays on the headset.\nOptions that the game keeps in its private storage are "
                    + "reset.", "Uninstall it and put the patched one in")) {
                throw new H3Error("Stopped. The game wasn't changed.");
            }
            String old = storeCopy(now.code);
            if (patched) {
                old = HOME + "/old.apk";
                must("cp " + path + " " + old, "Keeping a copy of the current game");
            }
            swap(TMP + ".apk", old, state, false);
        }
        must("touch " + UNPACKING, "Saving a note");  // until the loader is in completely
        finishPending();
        deploy(game, mods);
        sh("rm -f " + UNPACKING);
        sh("pm grant " + pkg + " android.permission.RECORD_AUDIO");
        tidy();
        ui.say("Done. The first start with mods takes a few minutes on a black or frozen screen. Leave it alone.\nIf the headset "
                + "ever offers to 'restore' the app, say no: that puts the unmodded game back.");
    }

    private Mods getMods() throws IOException {
        ui.say("Downloading STALKER's mods and checking them");
        Mods m = Mods.latest(fetch);
        ui.say("Mods " + m.version + ": " + String.join(", ", m.files.keySet()));
        return m;
    }

    /** Unpacks BepInEx, .NET, the game's own metadata and the mods into the game's data folder. */
    private void deploy(Patcher.Game game, Mods mods) throws IOException {
        needDataFolder();
        boolean keepConfig = ok("[ -f " + data + "/BepInEx/config/BepInEx.cfg ]");
        File tar = new File(local, "deploy.tar");
        try {
            try (Tar t = new Tar(tar); ZipFile apk = new ZipFile(game.file)) {
                for (String f : new String[] {"BepInEx", "BepInEx/plugins", "BepInEx/config", "BepInEx/patchers", "dotnet", "H3Loader",
                    "H3Loader/mustard", "gamedata", "gamedata/il2cpp", "gamedata/il2cpp/Metadata", "gamedata/Managed",
                    "gamedata/Managed/Metadata"}) {
                    t.folder(f);
                }
                unzip(t, "loader/BepInEx-arm64.zip", "BepInEx/", keepConfig);
                unzip(t, "loader/dotnet-arm64.zip", "dotnet/", false);
                t.file("H3Loader/unity_version.txt", PairingTls.ascii(game.unity + "\n"));
                t.file("H3Loader/loader.json", PairingTls.ascii("{\"version\": \"" + version + "\", \"game\": \"" + game.name + "\"}"));
                // The loader reads the first copy, BepInEx's code reader the second.
                ZipEntry meta = apk.getEntry(Patcher.METADATA);
                t.file("gamedata/il2cpp/Metadata/global-metadata.dat", meta.getSize(), apk.getInputStream(meta));
                t.file("gamedata/Managed/Metadata/global-metadata.dat", meta.getSize(), apk.getInputStream(meta));
            }
            ui.say("Putting the loader in");
            sh("am force-stop " + pkg);
            push(tar, TMP + ".tar");
            must("cd " + data + " && rm -rf BepInEx/core dotnet && tar -xmf " + TMP + ".tar && rm -f " + TMP + ".tar && "
                    + "{ chmod -R a+rwX BepInEx dotnet gamedata H3Loader 2>/dev/null; true; }", "Unpacking the loader");
        } finally {
            tar.delete();
        }
        for (String f : new String[] {core(), data + "/dotnet/System.Private.CoreLib.dll",
            data + "/gamedata/il2cpp/Metadata/global-metadata.dat"}) {
            if (!ok("[ -s " + f + " ]")) throw new H3Error("The loader didn't arrive (" + f + "). Press Install again.");
        }
        putMods(mods);
    }

    private void unzip(Tar t, String asset, String folder, boolean keepConfig) throws IOException {
        try (ZipInputStream z = new ZipInputStream(files.open(asset))) {
            for (ZipEntry e; (e = z.getNextEntry()) != null; ) {
                String name = folder + e.getName();
                if (e.isDirectory() || keepConfig && name.equals("BepInEx/config/BepInEx.cfg")) continue;
                java.io.ByteArrayOutputStream b = new java.io.ByteArrayOutputStream();
                Patcher.copy(z, b);
                t.file(name, b.toByteArray());
            }
        }
    }

    /** Puts the mods in. One that was turned off stays off, except H3VR2Lib, which the others need. */
    private void putMods(Mods mods) throws IOException {
        File tar = new File(local, "plugins.tar");
        try {
            try (Tar t = new Tar(tar)) {
                for (Map.Entry<String, byte[]> m : mods.files.entrySet()) t.file(m.getKey(), m.getValue());
            }
            push(tar, TMP + ".tar");
            StringBuilder names = new StringBuilder();
            for (String n : mods.files.keySet()) if (!n.equals(LIB_MOD)) names.append(' ').append(n);
            must("mkdir -p " + plugins() + " && cd " + plugins() + " && tar -xmf " + TMP + ".tar && rm -f " + TMP + ".tar "
                    + LIB_MOD + ".disabled && for f in" + names + "; do if [ -f $f.disabled ]; then mv -f $f $f.disabled; fi; done; "
                    + "chmod a+rw * 2>/dev/null; true", "Copying the mods");
        } finally {
            tar.delete();
        }
        ui.say("Installed mods " + mods.version);
    }

    private String plugins() {
        return data + "/BepInEx/plugins";
    }

    private void needLoader() throws IOException {
        if (!ok("[ -f " + core() + " ]")) throw new H3Error("H3Loader isn't in the game yet. Press Install first.");
    }

    public void updateMods() throws IOException {
        needLoader();
        Mods m = getMods();
        sh("am force-stop " + pkg);
        putMods(m);
    }

    /** Mod files and whether each is on. */
    public Map<String, Boolean> mods() throws IOException {
        Map<String, Boolean> out = new TreeMap<>();
        for (String l : sh("ls -1 " + plugins() + " 2>/dev/null").split("\n")) {
            if (l.endsWith(".dll")) out.put(l, true);
            else if (l.endsWith(".dll.disabled") && !out.containsKey(l.replace(".disabled", ""))) {
                out.put(l.substring(0, l.length() - 9), false);
            }
        }
        return out;
    }

    public void setMod(String name, boolean on) throws IOException {
        if (name.equals(LIB_MOD) && !on) {
            throw new H3Error("H3VR2Lib stays on: the other mods need it, and it keeps modded scores off the leaderboards. To play "
                    + "without mods, turn all mods off.");
        }
        sh("am force-stop " + pkg);
        String f = quote(plugins() + "/" + name);
        String off = quote(plugins() + "/" + name + ".disabled");
        must(on ? "mv -f " + off + " " + f : "mv -f " + f + " " + off, "Switching " + name);
        ui.say(name + (on ? " is on" : " is off"));
    }

    /** Adds one of the user's own files: a mod (.dll) or a content pack (.mustard). */
    public void addFile(String name, File file) throws IOException {
        needLoader();
        String folder = name.toLowerCase(Locale.ROOT).endsWith(".dll") ? plugins()
                : name.toLowerCase(Locale.ROOT).endsWith(".mustard") ? data + "/H3Loader/mustard" : null;
        if (folder == null || name.contains("/") || name.startsWith(".")) {
            throw new H3Error("Only mods (.dll) and content packs (.mustard) can be added.");
        }
        sh("am force-stop " + pkg);
        push(file, TMP + ".add");
        String to = quote(folder + "/" + name);
        must("mkdir -p " + folder + " && cp " + TMP + ".add " + to + " && rm -f " + TMP + ".add "
                + quote(folder + "/" + name + ".disabled") + " && { chmod a+rw " + to + " 2>/dev/null; true; }", "Adding " + name);
        ui.say("Added " + name);
    }

    public void setAll(boolean on) throws IOException {
        if (!ok("[ -d " + data + "/H3Loader ]")) throw new H3Error("H3Loader isn't in the game yet.");
        sh("am force-stop " + pkg);
        must((on ? "rm -f " : "touch ") + data + "/H3Loader/disabled", "Switching mods");
        ui.say(on ? "Mods are on" : "Mods are off: the game starts like the store version");
    }

    /** Puts the original store APK back and keeps the saves. */
    public void undo() throws IOException {
        unpark();
        String path = needGame();
        File installed = pull(path, "installed.apk");
        if (!Patcher.isPatched(installed)) throw new H3Error("The game isn't patched. There is nothing to undo.");
        String store = storeCopy(Patcher.read(installed).code);
        if (!ok("[ -f " + store + " ]")) {
            throw new H3Error("There is no copy of the original game on this headset. Press 'Get ready for a game update' instead, "
                    + "install H3VR2 from the Meta store, then press 'Put saves back'.");
        }
        patcher.checkStore(pull(store, "store.apk"));
        String state = backup("undo");
        if (!ui.ask("This UNINSTALLS the patched game and installs your original copy again. Your saves are put back. Mods stay only "
                + "in the backup:\n" + (state.isEmpty() ? "none" : state), "Put the original game back")) {
            throw new H3Error("Stopped. The game wasn't changed.");
        }
        must("cp " + path + " " + HOME + "/old.apk", "Keeping a copy of the current game");
        swap(store, HOME + "/old.apk", state, true);
        finishPending();
        sh("rm -f " + UNPACKING);
        tidy();
        ui.say("Done. The original game is back. If the Meta store doesn't offer updates for it, uninstall it, install it from the "
                + "store, start it once, and press 'Put saves back'.");
    }

    /** First half of a game update: back up and uninstall, so that the store can install the new version. */
    public void gameUpdate() throws IOException {
        unpark();
        if (!Patcher.isPatched(pull(needGame(), "installed.apk"))) {
            throw new H3Error("The game isn't patched, so the Meta store can update it. Press Install afterwards.");
        }
        String state = backup("update");
        if (!ui.ask("This H3Loader works with game version " + patcher.knownVersions() + ". If the store has a newer one, get an "
                + "H3Loader that lists it first.\n\nThis UNINSTALLS the patched game. You then install H3VR2 from the Meta store and "
                + "press Install here.\nBackup: " + (state.isEmpty() ? "none" : state), "Uninstall it")) {
            throw new H3Error("Stopped. The game wasn't changed.");
        }
        Pending before = readPending();
        if (before != null && !before.state.isEmpty()) state = before.state;
        setPending(state, false, "");
        String out = sh("pm uninstall " + pkg);
        if (!out.contains("Success")) {
            if (before == null) clearPending();
            else setPending(before.state, before.onlySaves, before.old);
            throw new H3Error("Android didn't uninstall the game: " + last(out));
        }
        tidy();
        ui.say("Uninstalled. Now install H3VR2 from the Meta store, start it once, come back here and press Install. Your mods and "
                + "saves are put back then. To play without mods, press 'Put saves back' instead.");
    }

    /** Puts the saves of the unfinished run, or else of the newest backup, back into the game. */
    public void restoreSaves() throws IOException {
        if (installedPath().isEmpty()) throw new H3Error("H3VR2 isn't installed.");
        Pending p = readPending();
        List<String> all = backups();
        String from = p != null && !p.state.isEmpty() ? p.state : all.isEmpty() ? "" : all.get(all.size() - 1);
        if (from.isEmpty() || !ok("[ -f " + from + "/saves.tar ]")) throw new H3Error("There is no backup with saves in " + HOME + "/backups.");
        if (!ui.ask("Put the saves from " + from.substring(from.lastIndexOf('/') + 1) + " into the game? Saves with the same name are "
                + "replaced; the current ones are backed up first.", "Put them back")) {
            throw new H3Error("Stopped. Nothing was changed.");
        }
        backup("before-restore");
        restore(from, true);
        clearPending();
        if (!ok("[ -f " + core() + " ]")) sh("rm -f " + UNPACKING);  // playing on without mods
    }
}
