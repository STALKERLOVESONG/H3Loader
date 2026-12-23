package io.github.stalkerlovesong.h3loader;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayInputStream;
import java.io.Closeable;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/** Writes simple tar files for the headset to unpack, and counts what is in one that it made. */
final class Tar implements Closeable {
    private final OutputStream out;
    private final long now = System.currentTimeMillis() / 1000;

    Tar(File file) throws IOException {
        out = new BufferedOutputStream(new FileOutputStream(file), 1 << 16);
    }

    void folder(String name) throws IOException {
        header(name + "/", 0777, 0, '5');
    }

    void file(String name, byte[] data) throws IOException {
        file(name, data.length, new ByteArrayInputStream(data));
    }

    void file(String name, long size, InputStream data) throws IOException {
        header(name, 0666, size, '0');
        try (InputStream in = data) {
            if (Patcher.copy(in, out) != size) throw new H3Error(name + " has the wrong size.");
        }
        out.write(new byte[(int) Math.floorMod(-size, 512L)]);
    }

    private void header(String name, int mode, long size, char type) throws IOException {
        byte[] h = new byte[512];
        byte[] n = name.getBytes(StandardCharsets.UTF_8);
        if (n.length > 99) throw new H3Error("This file name is too long: " + name);
        System.arraycopy(n, 0, h, 0, n.length);
        put(h, 100, String.format(Locale.ROOT, "%07o", mode));
        put(h, 108, "0000000");
        put(h, 116, "0000000");
        put(h, 124, String.format(Locale.ROOT, "%011o", size));
        put(h, 136, String.format(Locale.ROOT, "%011o", now));
        put(h, 148, "        ");
        h[156] = (byte) type;
        put(h, 257, "ustar");
        put(h, 263, "00");
        int sum = 0;
        for (byte b : h) sum += b & 0xff;
        put(h, 148, String.format(Locale.ROOT, "%06o", sum));
        h[154] = 0;
        out.write(h);
    }

    private static void put(byte[] h, int at, String s) {
        byte[] b = s.getBytes(StandardCharsets.US_ASCII);
        System.arraycopy(b, 0, h, at, b.length);
    }

    @Override
    public void close() throws IOException {
        out.write(new byte[1024]);
        out.close();
    }

    /** Number of files in a tar; stops when it is cut short or damaged. */
    static int count(File file) throws IOException {
        int files = 0;
        try (InputStream in = new BufferedInputStream(new FileInputStream(file), 1 << 16)) {
            while (true) {
                byte[] h = Bytes.read(in, 512);
                if (h[0] == 0) return files;
                int sum = 8 * ' ';
                for (int i = 0; i < 512; i++) if (i < 148 || i >= 156) sum += h[i] & 0xff;
                if (sum != number(h, 148, 8)) throw new IOException("damaged");
                if (h[156] == '0' || h[156] == 0) files++;
                long left = (number(h, 124, 12) + 511) / 512 * 512;
                byte[] buffer = new byte[1 << 16];
                while (left > 0) left -= Bytes.read(in, (int) Math.min(left, buffer.length)).length;
            }
        } catch (IOException | NumberFormatException e) {
            throw new H3Error("The backup of the saves can't be read (" + e.getMessage() + "). Nothing was changed.", e);
        }
    }

    private static long number(byte[] h, int at, int size) {
        String s = new String(h, at, size, StandardCharsets.US_ASCII).replace('\0', ' ').trim();
        return s.isEmpty() ? 0 : Long.parseLong(s, 8);
    }
}
