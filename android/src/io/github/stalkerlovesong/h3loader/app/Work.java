package io.github.stalkerlovesong.h3loader.app;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;

import io.github.stalkerlovesong.h3loader.Adb;
import io.github.stalkerlovesong.h3loader.Files;
import io.github.stalkerlovesong.h3loader.H3Error;
import io.github.stalkerlovesong.h3loader.Installer;
import io.github.stalkerlovesong.h3loader.Pairing;
import io.github.stalkerlovesong.h3loader.RsaKey;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.util.Arrays;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.SynchronousQueue;

/** Runs one job at a time and keeps what the screen shows, so that closing the screen doesn't stop or lose anything. */
final class Work implements Installer.Ui {
    static final String HOST = "127.0.0.1";  // never anything but this headset
    private static final String WIFI_ADB = "adb_wifi_enabled";
    private static Work only;

    interface Job {
        void run(Installer installer) throws IOException;
    }

    private interface Task {
        void run() throws IOException;
    }

    private final Context context;
    private final SharedPreferences memory;
    private final ExecutorService thread = Executors.newSingleThreadExecutor();
    private final Handler screen = new Handler(Looper.getMainLooper());
    private final SynchronousQueue<Boolean> answer = new SynchronousQueue<>();
    private final StringBuilder log = new StringBuilder();
    private Adb adb;

    // What the screen shows. Only touched on the main thread.
    Runnable changed = () -> { };
    boolean busy;
    boolean needPairing;
    String question;
    String yes;
    Installer.Status status;
    Map<String, Boolean> mods;

    static synchronized Work get(Context c) {
        if (only == null) only = new Work(c.getApplicationContext());
        return only;
    }

    private Work(Context context) {
        this.context = context;
        memory = context.getSharedPreferences("app", Context.MODE_PRIVATE);
        needPairing = !memory.getBoolean("paired", false);
    }

    String log() {
        return log.toString();
    }

    private void show(Runnable change) {
        screen.post(() -> {
            change.run();
            changed.run();
        });
    }

    // ------------------------------------------------------------------ jobs (called on the main thread)

    void run(String title, Job job) {
        start(title, () -> {
            Installer i = installer();
            try {
                job.run(i);
            } finally {
                if (adb.isOpen()) refresh(i);
            }
        });
    }

    void connect() {
        start("Connecting", () -> {
            refresh(installer());
            say("Connected");
        });
    }

    void pair(int port, String code) {
        start("Pairing", () -> {
            Pairing.pair(HOST, port, code, adbKey());
            memory.edit().putBoolean("paired", true).apply();
            show(() -> needPairing = false);
            say("Paired. You can close the pairing window.");
            refresh(installer());
        });
    }

    private void start(String title, Task task) {
        if (busy) return;
        busy = true;
        changed.run();
        say("— " + title);
        context.startForegroundService(new Intent(context, WorkService.class));
        thread.execute(() -> {
            try {
                task.run();
            } catch (Adb.NotPaired e) {
                memory.edit().putBoolean("paired", false).apply();
                show(() -> needPairing = true);
                say(e.getMessage());
            } catch (H3Error e) {
                say(e.getMessage());
            } catch (IOException | RuntimeException | OutOfMemoryError e) {
                Log.e("H3Loader", title, e);
                say("Something unexpected went wrong: " + e);
            } finally {
                show(() -> {
                    busy = false;
                    WorkService.done();
                });
            }
        });
    }

    private void refresh(Installer i) throws IOException {
        Installer.Status s = i.status();
        Map<String, Boolean> m = i.mods();
        show(() -> {
            status = s;
            mods = m;
        });
    }

    // ------------------------------------------------------------------ the connection (called on the worker thread)

    private RsaKey adbKey() throws IOException {
        return RsaKey.loadOrCreate(new File(context.getFilesDir(), "adb.key"), "H3Loader adb");
    }

    RsaKey gameKey() throws IOException {
        return RsaKey.loadOrCreate(new File(context.getFilesDir(), "game.key"), "H3Loader on-headset key");
    }

    private Installer installer() throws IOException {
        if (adb == null || !alive()) {
            if (!wirelessDebugging() && maySwitch()) {
                Settings.Global.putInt(context.getContentResolver(), WIFI_ADB, 1);
                pause(3000);
            }
            adb = open();
            memory.edit().putBoolean("paired", true).apply();
            show(() -> needPairing = false);
            if (!maySwitch()) {
                adb.shell("pm grant " + context.getPackageName() + " " + Manifest.permission.WRITE_SECURE_SETTINGS);
            }
        }
        String version;
        try {
            version = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            throw new H3Error("This app can't find itself.", e);
        }
        return new Installer(adb, new File(context.getFilesDir(), "work"), new AppFiles(context.getAssets()), version, this);
    }

    private boolean alive() {
        try {
            return adb.isOpen() && adb.shell("true").exit == 0;
        } catch (IOException e) {
            return false;
        }
    }

    private Adb open() throws IOException {
        int last = memory.getInt("port", 0);
        if (last > 0) {
            try {
                return Adb.connect(HOST, last, adbKey());
            } catch (Adb.NotPaired e) {
                throw e;
            } catch (H3Error e) {
                Log.i("H3Loader", "The port changed: " + e.getMessage());  // it does every time it's switched on
            }
        }
        say("Looking for wireless debugging on this headset");
        int port = Adb.findPort(30000, 65536);
        if (port == 0) port = Adb.findPort(1024, 30000);
        if (port == 0) {
            throw new H3Error("Wireless debugging isn't on. Connect to Wi-Fi, open the developer settings, turn on Wireless debugging "
                    + "and try again.");
        }
        Adb a = Adb.connect(HOST, port, adbKey());
        memory.edit().putInt("port", port).apply();
        return a;
    }

    // ------------------------------------------------------------------ wireless debugging

    /** False also when this Android version doesn't tell. */
    boolean wirelessDebugging() {
        try {
            return Settings.Global.getInt(context.getContentResolver(), WIFI_ADB, 0) == 1;
        } catch (SecurityException e) {
            return false;
        }
    }

    boolean maySwitch() {
        return context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED;
    }

    void switchOff() {
        if (busy) return;
        Settings.Global.putInt(context.getContentResolver(), WIFI_ADB, 0);
        say("Wireless debugging is off. This app turns it on again when it needs it.");
    }

    private static void pause(long ms) throws H3Error {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new H3Error("Stopped.");
        }
    }

    // ------------------------------------------------------------------ Installer.Ui

    @Override
    public void say(String text) {
        Log.i("H3Loader", text);
        show(() -> log.append(text).append('\n'));
    }

    @Override
    public boolean ask(String text, String button) {
        show(() -> {
            question = text;
            yes = button;
        });
        try {
            return answer.take();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    /** Called on the main thread by the two buttons. */
    void answer(boolean value) {
        if (question != null && answer.offer(value)) question = null;
        changed.run();
    }

    @Override
    public long free() {
        return context.getFilesDir().getUsableSpace();
    }

    @Override
    public String front() {
        return "am start -n " + context.getPackageName() + "/" + MainActivity.class.getName();
    }

    private static final class AppFiles implements Files {
        private final AssetManager assets;

        AppFiles(AssetManager assets) {
            this.assets = assets;
        }

        @Override
        public InputStream open(String path) throws IOException {
            return assets.open(path);
        }

        @Override
        public String[] list(String folder) throws IOException {
            String[] names = assets.list(folder);
            Arrays.sort(names);
            return names;
        }
    }
}
