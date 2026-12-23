package io.github.stalkerlovesong.h3loader;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/**
 * Checks a store APK and makes the patched one from it, the same way as h3loader/apk.py. Every entry of the store APK is
 * copied byte for byte. Only these change: libmain.so (the game's own is kept as libmain.orig.so), the loader's own libraries
 * are added, and the manifest gets the microphone permission. The purchase check and the game's code stay as they are.
 */
final class Patcher {
    static final String LIB = "lib/arm64-v8a/";
    static final String METADATA = "assets/bin/Data/Managed/Metadata/global-metadata.dat";
    private static final String MANIFEST = "AndroidManifest.xml";
    private static final String PERMISSION = "android.permission.RECORD_AUDIO";

    static final class Game {
        File file;
        int code;
        String name;
        String unity;
    }

    final String pkg;
    final String activity;
    private final List<String> signers = new ArrayList<>();
    private final JSONArray versions;
    private final Files files;
    private final String loaderVersion;
    private final List<String> libs = new ArrayList<>();

    Patcher(Files files, String loaderVersion) throws IOException {
        this.files = files;
        this.loaderVersion = loaderVersion;
        try {
            JSONObject games = new JSONObject(new String(readAll(files.open("games.json")), StandardCharsets.UTF_8));
            pkg = games.getString("package");
            activity = games.getString("activity");
            versions = games.getJSONArray("versions");
            for (int i = 0; i < games.getJSONArray("signer_sha256").length(); i++) {
                signers.add(games.getJSONArray("signer_sha256").getString(i));
            }
        } catch (JSONException e) {
            throw new H3Error("games.json can't be read.", e);
        }
        for (String n : files.list("loader/lib")) if (n.endsWith(".so")) libs.add(n);
        if (!libs.containsAll(Arrays.asList("libmain.so", "libfusion.so", "libcoreclr.so", "libdobby.so"))) {
            throw new H3Error("This app was built without the loader's files.");
        }
    }

    String knownVersions() {
        StringBuilder s = new StringBuilder();
        for (int i = 0; i < versions.length(); i++) {
            JSONObject v = versions.optJSONObject(i);
            s.append(i > 0 ? ", " : "").append(v.optString("name")).append(" (").append(v.optInt("code")).append(")");
        }
        return s.toString();
    }

    /** Package, version code and name; unity stays empty. */
    static Game read(File apk) throws IOException {
        Game g = new Game();
        g.file = apk;
        try (ZipFile z = new ZipFile(apk)) {
            Map<String, Object> a = manifest(z).attributes("manifest");
            g.code = a.get("versionCode") instanceof Integer ? (Integer) a.get("versionCode") : 0;
            g.name = String.valueOf(a.get("versionName"));
            g.unity = "";
        }
        return g;
    }

    static boolean isPatched(File apk) throws IOException {
        try (ZipFile z = new ZipFile(apk)) {
            return z.getEntry(LIB + "libfusion.so") != null;
        }
    }

    private static Manifest manifest(ZipFile z) throws IOException {
        ZipEntry e = z.getEntry(MANIFEST);
        if (e == null) throw new H3Error("The APK has no manifest.");
        return new Manifest(readAll(z.getInputStream(e)));
    }

    /** Stops unless the file is an unchanged store APK of a game version H3Loader knows. */
    Game checkStore(File apk) throws IOException {
        Game g = read(apk);
        try (ZipFile z = new ZipFile(apk)) {
            Object name = manifest(z).attributes("manifest").get("package");
            if (!pkg.equals(name)) throw new H3Error("This is " + name + ", not H3VR2.");
            if (z.getEntry(LIB + "libfusion.so") != null) {
                throw new H3Error("This copy already has H3Loader in it. The patcher needs the original store copy.");
            }
            if (!signers.contains(ApkSign.verify(apk))) {
                throw new H3Error("This copy isn't signed by the game's developer. H3Loader only works with an unchanged copy "
                        + "from the Meta store.");
            }
            for (int i = 0; i < versions.length(); i++) {
                JSONObject v = versions.optJSONObject(i);
                if (v.optInt("code") == g.code && v.optString("name").equals(g.name)) g.unity = v.optString("unity");
            }
            if (g.unity.isEmpty()) {
                throw new H3Error("This H3Loader doesn't know game version " + g.name + " (" + g.code + "). It knows: "
                        + knownVersions() + ".\nNothing was changed. Look for a newer H3Loader that lists this version.");
            }
            for (String need : new String[] {LIB + "libmain.so", LIB + "libunity.so", LIB + "libil2cpp.so", METADATA}) {
                if (z.getEntry(need) == null) throw new H3Error("The game's APK is missing " + need + ".");
            }
            Object extract = manifest(z).attributes("application").get("extractNativeLibs");
            if (!(extract instanceof Integer) || (Integer) extract == 0) {
                throw new H3Error("This game version doesn't unpack its libraries, which H3Loader needs.");
            }
        }
        return g;
    }

    /** Writes the patched, signed APK to out and checks it. */
    void patch(Game game, RsaKey key, File out) throws IOException {
        File part = new File(out.getPath() + ".part");
        Map<String, Zip.Entry> want = new TreeMap<>();
        try {
            try (RandomAccessFile src = new RandomAccessFile(game.file, "r"); ZipFile z = new ZipFile(game.file);
                 Zip.Writer w = new Zip.Writer(part)) {
                for (Zip.Entry e : Zip.list(src).values()) {
                    if (e.name.equals(LIB + "libmain.so")) {
                        w.copy(src, e, LIB + "libmain.orig.so");
                        want.put(LIB + "libmain.orig.so", e);
                    } else if (e.name.equals(MANIFEST)) {
                        want.put(MANIFEST, w.add(MANIFEST, new ByteArrayInputStream(manifest(z).withPermission(PERMISSION))));
                    } else if (e.name.startsWith(LIB) && libs.contains(e.name.substring(LIB.length()))) {
                        throw new H3Error("The game already has a " + e.name + ", which H3Loader would replace. Stopping.");
                    } else if (!isOldSignature(e.name)) {
                        w.copy(src, e, e.name);
                        want.put(e.name, e);
                    }
                }
                for (String lib : libs) {
                    try (InputStream in = files.open("loader/lib/" + lib)) {
                        want.put(LIB + lib, w.add(LIB + lib, in));
                    }
                }
                String marker = "{\"h3loader\": \"" + loaderVersion + "\", \"game\": \"" + game.name + "\", \"code\": " + game.code
                        + ", \"online\": false}";
                w.add("assets/h3loader.json", new ByteArrayInputStream(marker.getBytes(StandardCharsets.UTF_8)));
                w.finish();
            }
            ApkSign.sign(part, key);
            check(part, want);
            out.delete();
            if (!part.renameTo(out)) throw new H3Error("Can't save the patched game.");
        } catch (GeneralSecurityException e) {
            throw new H3Error("Signing the patched game failed: " + e.getMessage(), e);
        } finally {
            part.delete();
        }
    }

    /** Reads the finished APK back: signature, every byte of every entry, and that only the intended ones differ. */
    private static void check(File apk, Map<String, Zip.Entry> want) throws IOException {
        ApkSign.verify(apk);
        byte[] buffer = new byte[1 << 16];
        try (ZipFile z = new ZipFile(apk)) {
            if (z.size() != want.size() + 1) throw new H3Error("The patched game didn't come out right.");
            for (Map.Entry<String, Zip.Entry> w : want.entrySet()) {
                ZipEntry e = z.getEntry(w.getKey());
                boolean ok = e != null && (int) e.getCrc() == w.getValue().crc && e.getSize() == w.getValue().size;
                java.util.zip.CRC32 crc = new java.util.zip.CRC32();
                if (ok) {
                    try (InputStream in = z.getInputStream(e)) {
                        for (int n; (n = in.read(buffer)) >= 0; ) crc.update(buffer, 0, n);
                    }
                }
                if (!ok || (int) crc.getValue() != w.getValue().crc) {
                    throw new H3Error("The patched game didn't come out right (" + w.getKey() + ").");
                }
            }
            if (!manifest(z).permissions().contains(PERMISSION)) throw new H3Error("The microphone permission is missing.");
        }
    }

    private static boolean isOldSignature(String name) {
        return name.matches("(?i)META-INF/([^/]*\\.(SF|RSA|EC|DSA)|MANIFEST\\.MF)");
    }

    static byte[] readAll(InputStream in) throws IOException {
        try (InputStream i = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            copy(i, out);
            return out.toByteArray();
        }
    }

    static long copy(InputStream in, java.io.OutputStream out) throws IOException {
        byte[] buffer = new byte[1 << 16];
        long all = 0;
        for (int n; (n = in.read(buffer)) >= 0; all += n) out.write(buffer, 0, n);
        return all;
    }
}
