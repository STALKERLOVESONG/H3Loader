package io.github.stalkerlovesong.h3loader.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** The one screen: pairing on the first start, then what is installed, the buttons, the mods and the log. */
public final class MainActivity extends Activity {
    private static final String GAME = "com.rustltd.h3vr2";
    private static final int PICK = 1;
    private static final int TEXT = 0xfff4f1e8;
    private static final int DIM = 0xffa8a49a;
    private static final int PANEL = 0xff23262b;

    private Work work;
    private final List<View> actions = new ArrayList<>();
    private TextView status;
    private TextView log;
    private TextView question;
    private Button yes;
    private View ask;
    private View pairing;
    private View main;
    private LinearLayout mods;
    private Map<String, Boolean> shownMods;
    private EditText code;
    private EditText port;
    private ScrollView pageScroll;
    private ScrollView logScroll;
    private boolean asked;
    private Button wifi;
    private NsdManager.DiscoveryListener search;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        work = Work.get(this);
        setContentView(build());
    }

    @Override
    protected void onStart() {
        super.onStart();
        work.changed = this::show;
        show();
        // opening the app must not switch wireless debugging on
        if (!work.needPairing && work.status == null && work.wirelessDebugging()) work.connect();
    }

    @Override
    protected void onStop() {
        work.changed = () -> { };
        stopSearch();
        super.onStop();
    }

    // ------------------------------------------------------------------ building the screen

    private View build() {
        LinearLayout page = column(24);
        page.addView(text("H3Loader", 26, TEXT));
        page.addView(text("Mods for your own copy of H3VR2. Unofficial: not made or supported by RUST LTD.", 14, DIM));
        status = text("", 16, TEXT);
        page.addView(status);
        page.addView(ask = buildAsk());
        page.addView(pairing = buildPairing());
        page.addView(main = buildMain());
        pageScroll = new ScrollView(this);
        pageScroll.addView(page);

        LinearLayout side = column(24);
        side.addView(text("What happened", 18, TEXT));
        log = text("", 14, DIM);
        log.setTextIsSelectable(true);
        side.addView(log);
        logScroll = new ScrollView(this);
        logScroll.setBackgroundColor(PANEL);
        logScroll.addView(side);

        LinearLayout both = new LinearLayout(this);
        both.addView(pageScroll, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 3));
        both.addView(logScroll, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 2));
        return both;
    }

    private View buildAsk() {
        LinearLayout box = panel();
        question = text("", 16, TEXT);
        box.addView(question);
        LinearLayout row = new LinearLayout(this);
        yes = button("", () -> work.answer(true));
        row.addView(button("No, stop", () -> work.answer(false)));
        row.addView(yes);
        box.addView(row);
        return box;
    }

    private View buildPairing() {
        LinearLayout box = panel();
        box.addView(text("First time: let this app work on your headset", 18, TEXT));
        box.addView(text("Android only lets a paired app back up another game's saves and replace the game. You do this once.\n\n"
                + "1. Turn on developer mode for this headset in the Meta Horizon app on your phone, and connect to Wi-Fi.\n"
                + "2. Press the button below, turn on Wireless debugging, then open it.\n"
                + "3. Press 'Pair device with pairing code'. Keep that window open next to this one.\n"
                + "4. Type its 6-digit code here. The port is the number after the ':' in the same window; it often fills in by "
                + "itself.\n\nPairing gives this app full adb access to the headset. Only do it with a copy from its GitHub page.",
                15, DIM));
        actions.add(add(box, button("Open the developer settings", this::openSettings)));
        code = field("6-digit code");
        port = field("Port");
        box.addView(code);
        box.addView(port);
        LinearLayout row = new LinearLayout(this);
        actions.add(add(row, button("Pair", this::pair)));
        actions.add(add(row, button("I already paired it", () -> work.connect())));
        box.addView(row);
        return box;
    }

    private View buildMain() {
        LinearLayout box = column(0);
        action(box, "Install or update", "Patches your copy, backs up your saves and puts the loader and mods in",
                () -> work.run("Install", i -> i.install(work.gameKey())));
        action(box, "Update only the mods", "Gets the newest mods; the game itself isn't touched", () -> work.run("Update mods", i -> i.updateMods()));
        action(box, "Turn mods off", "The game starts like the store version", () -> work.run("Mods off", i -> i.setAll(false)));
        action(box, "Turn mods on", "", () -> work.run("Mods on", i -> i.setAll(true)));
        action(box, "Add a mod or pack from a file", "A .dll or .mustard file. Mods are programs: only add them from people you trust",
                this::pick);
        action(box, "Get ready for a game update", "The store can't update a patched game: this backs up and uninstalls it first",
                () -> work.run("Game update", i -> i.gameUpdate()));
        action(box, "Put the original game back", "Your saves stay, the mods go", () -> work.run("Undo", i -> i.undo()));
        action(box, "Put saves back", "From the newest backup in the headset's H3Loader folder", () -> work.run("Restore saves", i -> i.restoreSaves()));
        action(box, "Check again", "", () -> work.connect());
        wifi = action(box, "Turn wireless debugging off", "Safer when you're done. This app turns it on again when needed", work::switchOff);
        box.addView(text("Mods", 18, TEXT));
        mods = column(0);
        box.addView(mods);
        return box;
    }

    private Button action(LinearLayout to, String name, String help, Runnable run) {
        Button b = button(name, run);
        to.addView(b);
        if (!help.isEmpty()) to.addView(text(help, 13, DIM));
        actions.add(b);
        return b;
    }

    private static View add(ViewGroup to, View v) {
        to.addView(v);
        return v;
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private LinearLayout column(int pad) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(pad), dp(pad), dp(pad), dp(pad));
        return l;
    }

    private LinearLayout panel() {
        LinearLayout l = column(16);
        l.setBackgroundColor(PANEL);
        return l;
    }

    private TextView text(String s, int size, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setPadding(0, dp(4), 0, dp(8));
        return t;
    }

    private Button button(String s, Runnable run) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(s);
        b.setMinHeight(dp(56));
        b.setOnClickListener(v -> run.run());
        return b;
    }

    private EditText field(String hint) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setInputType(InputType.TYPE_CLASS_NUMBER);
        e.setTextSize(20);
        return e;
    }

    // ------------------------------------------------------------------ showing what Work knows

    private void show() {
        boolean asking = work.question != null;
        ask.setVisibility(asking ? View.VISIBLE : View.GONE);
        if (asking) {
            question.setText(work.question);
            yes.setText(work.yes);
        }
        pairing.setVisibility(work.needPairing ? View.VISIBLE : View.GONE);
        main.setVisibility(work.needPairing ? View.GONE : View.VISIBLE);
        for (View v : actions) v.setEnabled(!work.busy);
        wifi.setVisibility(work.maySwitch() ? View.VISIBLE : View.GONE);
        status.setText(describe());
        showMods();
        if (!log.getText().toString().equals(work.log())) {
            log.setText(work.log());
            logScroll.post(() -> logScroll.fullScroll(View.FOCUS_DOWN));
        }
        if (asking && !asked) pageScroll.post(() -> pageScroll.fullScroll(View.FOCUS_UP));
        asked = asking;
        if (work.needPairing) startSearch();
        else stopSearch();
    }

    private String describe() {
        if (work.status == null) {
            try {
                PackageInfo p = getPackageManager().getPackageInfo(GAME, 0);
                boolean patched = new File(p.applicationInfo.nativeLibraryDir, "libfusion.so").exists();
                return "H3VR2 " + p.versionName + (patched ? ", patched" : ", the store version");
            } catch (PackageManager.NameNotFoundException e) {
                return "H3VR2 isn't installed. Get it from the Meta store and start it once.";
            }
        }
        String s = !work.status.installed ? "H3VR2 isn't installed" : "H3VR2 " + work.status.version
                + (work.status.patched ? ", patched" : ", the store version") + "\n" + work.status.saves + " save files";
        if (work.status.loader) s += work.status.off ? "\nMods are off" : "\nMods are on";
        if (work.status.unfinished) s += "\nSomething isn't finished yet: press Install or Put saves back to carry on";
        return s;
    }

    private void showMods() {
        if (work.mods == null) return;
        if (!work.mods.equals(shownMods)) {
            shownMods = work.mods;
            mods.removeAllViews();
            for (Map.Entry<String, Boolean> m : work.mods.entrySet()) {
                Switch s = new Switch(this);
                s.setText(m.getKey());
                s.setTextSize(16);
                s.setMinHeight(dp(48));
                s.setChecked(m.getValue());
                s.setOnClickListener(v -> {
                    boolean on = s.isChecked();
                    work.run("Switch " + m.getKey(), i -> i.setMod(m.getKey(), on));
                });
                mods.addView(s);
            }
        }
        int n = 0;
        for (Boolean on : shownMods.values()) {
            Switch s = (Switch) mods.getChildAt(n++);
            s.setEnabled(!work.busy);
            if (!work.busy) s.setChecked(on);  // back again when switching didn't work
        }
    }

    // ------------------------------------------------------------------ pairing

    private void pair() {
        String c = code.getText().toString().trim();
        String p = port.getText().toString().trim();
        if (!c.matches("\\d{6}") || !p.matches("\\d{4,5}") || Integer.parseInt(p) > 65535) {
            work.say("Type the 6-digit code and the port from the pairing window first.");
            return;
        }
        code.setText("");
        work.pair(Integer.parseInt(p), c);
    }

    private void openSettings() {
        Intent dev = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
        dev.putExtra(":settings:fragment_args_key", "toggle_adb_wireless");  // scrolls to the right line
        for (Intent i : new Intent[] {new Intent(dev).setPackage("com.android.settings"), dev, new Intent(Settings.ACTION_SETTINGS)}) {
            try {
                startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                return;
            } catch (ActivityNotFoundException | SecurityException e) {
                // try the next one
            }
        }
        work.say("Can't open the settings from here. Open them yourself: Settings, Developer, Wireless debugging.");
    }

    /** Fills in the pairing port: the headset announces it on the local network while the pairing window is open. */
    private void startSearch() {
        if (search != null) return;
        NsdManager nsd = getSystemService(NsdManager.class);
        search = new NsdManager.DiscoveryListener() {
            @Override
            public void onServiceFound(NsdServiceInfo service) {
                nsd.resolveService(service, new NsdManager.ResolveListener() {
                    @Override
                    public void onResolveFailed(NsdServiceInfo s, int error) {
                    }

                    @Override
                    public void onServiceResolved(NsdServiceInfo s) {
                        try {
                            if (s.getHost() == null || NetworkInterface.getByInetAddress(s.getHost()) == null) return;  // another headset
                        } catch (SocketException e) {
                            return;
                        }
                        runOnUiThread(() -> port.setText(String.valueOf(s.getPort())));
                    }
                });
            }

            @Override
            public void onServiceLost(NsdServiceInfo service) {
            }

            @Override
            public void onDiscoveryStarted(String type) {
            }

            @Override
            public void onDiscoveryStopped(String type) {
            }

            @Override
            public void onStartDiscoveryFailed(String type, int error) {
            }

            @Override
            public void onStopDiscoveryFailed(String type, int error) {
            }
        };
        nsd.discoverServices("_adb-tls-pairing._tcp", NsdManager.PROTOCOL_DNS_SD, search);
    }

    private void stopSearch() {
        if (search == null) return;
        try {
            getSystemService(NsdManager.class).stopServiceDiscovery(search);
        } catch (IllegalArgumentException e) {
            // it never started
        }
        search = null;
    }

    // ------------------------------------------------------------------ own files

    private void pick() {
        try {
            startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), PICK);
        } catch (ActivityNotFoundException e) {
            work.say("This headset has no file picker.");
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK || result != RESULT_OK || data == null || data.getData() == null) return;
        Uri uri = data.getData();
        String name = "";
        try (Cursor c = getContentResolver().query(uri, new String[] {OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) name = c.getString(0);
        }
        String file = name;
        work.run("Add " + file, i -> {
            File copy = new File(getCacheDir(), "added");
            try {
                try (InputStream in = getContentResolver().openInputStream(uri); OutputStream out = new FileOutputStream(copy)) {
                    if (in == null) throw new IOException("the file can't be opened");
                    byte[] buffer = new byte[1 << 16];
                    for (int n; (n = in.read(buffer)) >= 0; ) out.write(buffer, 0, n);
                }
                i.addFile(file, copy);
            } finally {
                copy.delete();
            }
        });
    }
}
