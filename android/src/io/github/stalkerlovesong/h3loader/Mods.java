package io.github.stalkerlovesong.h3loader;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.Map;

/** Downloads STALKER's mods from their public releases and checks them. The same rules as h3loader/mods.py. */
final class Mods {
    static final String REPO = "STALKERLOVESONG/FootlongMods-releases";
    private static final int MAX = 64 << 20;

    interface Fetch {
        byte[] get(String url, int limit) throws IOException;
    }

    final String version;
    final Map<String, byte[]> files = new LinkedHashMap<>();

    private Mods(String version) {
        this.version = version;
    }

    static byte[] download(String url, int limit) throws IOException {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setRequestProperty("User-Agent", "H3Loader");
            c.setConnectTimeout(20000);
            c.setReadTimeout(60000);
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buffer = new byte[1 << 16];
                for (int n; (n = in.read(buffer)) >= 0; ) {
                    out.write(buffer, 0, n);
                    if (out.size() > limit) throw new H3Error(url + " is bigger than expected; not using it.");
                }
                return out.toByteArray();
            } finally {
                c.disconnect();
            }
        } catch (H3Error e) {
            throw e;
        } catch (IOException e) {
            throw new H3Error("Download failed: " + url + " (" + e.getMessage() + "). Check the internet connection.", e);
        }
    }

    /** The newest release. Every file must match its SHA-256 in manifest.json. */
    static Mods latest(Fetch fetch) throws IOException {
        try {
            JSONArray assets = json(fetch.get("https://api.github.com/repos/" + REPO + "/releases/latest", 4 << 20))
                    .getJSONArray("assets");
            Map<String, String> urls = new LinkedHashMap<>();
            for (int i = 0; i < assets.length(); i++) {
                urls.put(assets.getJSONObject(i).getString("name"), assets.getJSONObject(i).getString("browser_download_url"));
            }
            if (!urls.containsKey("manifest.json")) throw new JSONException("no manifest.json");
            JSONObject listing = json(fetch.get(urls.get("manifest.json"), 1 << 20));
            Mods out = new Mods(listing.getString("version"));
            JSONArray files = listing.getJSONArray("files");
            for (int i = 0; i < files.length(); i++) {
                String name = files.getJSONObject(i).getString("name");
                if (!name.matches("[A-Za-z0-9_.\\-]+\\.dll")) {
                    throw new H3Error("The mod release lists a file that isn't a plain DLL (" + name + "); no mods were installed.");
                }
                URL url = new URL(urls.containsKey(name) ? urls.get(name) : "https://missing.invalid/");
                if (!url.getProtocol().equals("https") || !url.getHost().matches("(.+\\.)?(github|githubusercontent)\\.com")) {
                    throw new H3Error("The mod release has no download for " + name + "; no mods were installed.");
                }
                byte[] data = fetch.get(url.toString(), MAX);
                String sha = ApkSign.hex(MessageDigest.getInstance("SHA-256").digest(data));
                if (!sha.equalsIgnoreCase(files.getJSONObject(i).getString("sha256"))) {
                    throw new H3Error(name + " doesn't match its SHA-256 in manifest.json; no mods were installed.");
                }
                out.files.put(name, data);
            }
            if (out.files.isEmpty()) throw new H3Error("The mod release is empty; no mods were installed.");
            return out;
        } catch (JSONException | GeneralSecurityException e) {
            throw new H3Error("The mod release has no usable manifest.json; no mods were installed.", e);
        }
    }

    private static JSONObject json(byte[] data) throws JSONException {
        String s = new String(data, StandardCharsets.UTF_8);
        return new JSONObject(s.startsWith("\ufeff") ? s.substring(1) : s);
    }
}
