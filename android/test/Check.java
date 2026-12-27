package io.github.stalkerlovesong.h3loader;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;

/** Runs the app's code on a PC for tests/test_app.py. The screen isn't part of it. */
public final class Check {
    private static final class Folder implements Files {
        private final File root;

        Folder(String root) {
            this.root = new File(root);
        }

        @Override
        public InputStream open(String path) throws IOException {
            return new FileInputStream(new File(root, path));
        }

        @Override
        public String[] list(String folder) {
            String[] n = new File(root, folder).list();
            Arrays.sort(n);
            return n;
        }
    }

    public static void main(String[] a) throws Exception {
        try {
            run(a);
        } catch (H3Error e) {
            System.out.println("ERROR " + e.getClass().getSimpleName() + ": " + e.getMessage());
            System.exit(3);
        }
    }

    private static void run(String[] a) throws Exception {
        File home = new File(a[1]);
        home.mkdirs();
        switch (a[0]) {
            case "pair":
                Pairing.pair("127.0.0.1", Integer.parseInt(a[2]), a[3], RsaKey.loadOrCreate(new File(home, "adb.key"), "adb"));
                System.out.println("paired");
                return;
            case "find":
                System.out.println(Adb.findPort(Integer.parseInt(a[2]), Integer.parseInt(a[3])));
                return;
            case "patch": {  // home, files, store APK, out, private key, certificate
                RsaKey key = new RsaKey(Patcher.readAll(new FileInputStream(a[5])), Patcher.readAll(new FileInputStream(a[6])));
                Patcher p = new Patcher(new Folder(a[2]), System.getProperty("h3.version"));
                p.patch(p.checkStore(new File(a[3])), key, new File(a[4]));
                System.out.println("patched");
                return;
            }
            case "mods":  // home, files as JSON {url: base64}
                System.out.println(Mods.latest(web(a[2])).files.keySet());
                return;
            case "live":
                System.out.println(Mods.latest(Mods::download).version);
                return;
            default:
        }
        // command, home, port, files, web, answer, rest
        Installer.Ui ui = new Installer.Ui() {
            @Override
            public void say(String text) {
                System.out.println(text);
            }

            @Override
            public boolean ask(String question, String yes) {
                System.out.println("ASK " + question.replace('\n', ' ') + " [" + yes + "]");
                return a[5].equals("yes");
            }

            @Override
            public long free() {
                return a[5].equals("full") ? 1 << 20 : 100L << 30;
            }

            @Override
            public String front() {
                return "am start -n io.github.stalkerlovesong.h3loader/.MainActivity";
            }
        };
        try (Adb adb = Adb.connect("127.0.0.1", Integer.parseInt(a[2]), RsaKey.loadOrCreate(new File(home, "adb.key"), "adb"))) {
            Installer i = new Installer(adb, new File(home, "work"), new Folder(a[3]), System.getProperty("h3.version"), web(a[4]), ui);
            i.poll = 10;
            i.settle = 10;
            i.wait = 1500;
            switch (a[0]) {
                case "install":
                    i.install(RsaKey.loadOrCreate(new File(home, "game.key"), "H3Loader on-headset key"));
                    break;
                case "undo":
                    i.undo();
                    break;
                case "update":
                    i.gameUpdate();
                    break;
                case "restore":
                    i.restoreSaves();
                    break;
                case "updatemods":
                    i.updateMods();
                    break;
                case "all":
                    i.setAll(a[6].equals("on"));
                    break;
                case "mod":
                    i.setMod(a[6], a[7].equals("on"));
                    break;
                case "add":
                    i.addFile(new File(a[6]).getName(), new File(a[6]));
                    break;
                case "list":
                    System.out.println(new JSONObject(i.mods()));
                    break;
                case "status":
                    Installer.Status s = i.status();
                    System.out.println(new JSONObject().put("installed", s.installed).put("patched", s.patched).put("loader", s.loader)
                            .put("off", s.off).put("unfinished", s.unfinished).put("version", s.version).put("saves", s.saves));
                    break;
                default:
                    throw new IllegalArgumentException(a[0]);
            }
        }
    }

    private static Mods.Fetch web(String file) throws Exception {
        JSONObject o = new JSONObject(new String(Patcher.readAll(new FileInputStream(file)), StandardCharsets.UTF_8));
        return (url, limit) -> {
            if (!o.has(url)) throw new H3Error("Download failed: " + url);
            return Base64.getDecoder().decode(o.getString(url));
        };
    }
}
