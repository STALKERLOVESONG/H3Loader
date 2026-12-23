package io.github.stalkerlovesong.h3loader;

import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.zip.CRC32;
import java.util.zip.Deflater;

/** Just enough zip to copy an APK's entries unchanged (still compressed) into a new one. */
final class Zip {
    static final class Entry {
        String name;
        int method;
        int time;
        int date;
        int crc;
        int packed;
        int size;
        int attributes;
        long offset;
    }

    private Zip() {
    }

    static Map<String, Entry> list(RandomAccessFile f) throws IOException {
        ByteBuffer end = ApkSign.at(f, ApkSign.end(f), 22);
        int size = end.getInt(12);
        ByteBuffer d = ApkSign.at(f, end.getInt(16) & 0xffffffffL, size);
        Map<String, Entry> out = new LinkedHashMap<>();
        for (int p = 0, i = 0; i < (end.getShort(10) & 0xffff); i++) {
            if (p + 46 > size || d.getInt(p) != 0x02014b50) throw new H3Error("The APK is damaged.");
            Entry e = new Entry();
            e.method = d.getShort(p + 10);
            e.time = d.getShort(p + 12);
            e.date = d.getShort(p + 14);
            e.crc = d.getInt(p + 16);
            e.packed = d.getInt(p + 20);
            e.size = d.getInt(p + 24);
            int n = d.getShort(p + 28) & 0xffff;
            e.attributes = d.getInt(p + 38);
            e.offset = d.getInt(p + 42) & 0xffffffffL;
            e.name = new String(d.array(), p + 46, n, StandardCharsets.UTF_8);
            if (e.packed < 0 || e.size < 0 || out.put(e.name, e) != null) throw new H3Error("The APK has an odd entry: " + e.name);
            p += 46 + n + (d.getShort(p + 30) & 0xffff) + (d.getShort(p + 32) & 0xffff);
        }
        return out;
    }

    static final class Writer implements Closeable {
        private final OutputStream out;
        private final ByteArrayOutputStream directory = new ByteArrayOutputStream();
        private long at;
        private int count;

        Writer(File file) throws IOException {
            out = new BufferedOutputStream(new FileOutputStream(file), 1 << 16);
        }

        private void header(Entry e, String name) throws IOException {
            byte[] raw = name.getBytes(StandardCharsets.UTF_8);
            int flags = raw.length == name.length() ? 0 : 0x800;
            byte[] extra = new byte[0];
            if (e.method == 0) {
                int align = name.endsWith(".so") ? 16384 : 4;
                int pad = (int) Math.floorMod(-(at + 30 + raw.length + 6), (long) align);
                extra = ByteBuffer.allocate(6 + pad).order(ByteOrder.LITTLE_ENDIAN).putShort((short) 0xd935)
                        .putShort((short) (2 + pad)).putShort((short) align).array();
            }
            if (at + e.packed > 0xf0000000L) throw new H3Error("The patched APK would be too big.");
            directory.write(ByteBuffer.allocate(46).order(ByteOrder.LITTLE_ENDIAN).putInt(0x02014b50).putShort((short) 20)
                    .putShort((short) 20).putShort((short) flags).putShort((short) e.method).putShort((short) e.time)
                    .putShort((short) e.date).putInt(e.crc).putInt(e.packed).putInt(e.size).putShort((short) raw.length)
                    .putShort((short) 0).putShort((short) 0).putShort((short) 0).putShort((short) 0).putInt(e.attributes)
                    .putInt((int) at).array());
            directory.write(raw);
            count++;
            write(ByteBuffer.allocate(30).order(ByteOrder.LITTLE_ENDIAN).putInt(0x04034b50).putShort((short) 20)
                    .putShort((short) flags).putShort((short) e.method).putShort((short) e.time).putShort((short) e.date)
                    .putInt(e.crc).putInt(e.packed).putInt(e.size).putShort((short) raw.length)
                    .putShort((short) extra.length).array());
            write(raw);
            write(extra);
        }

        private void write(byte[] b) throws IOException {
            out.write(b);
            at += b.length;
        }

        void copy(RandomAccessFile from, Entry e, String name) throws IOException {
            ByteBuffer h = ApkSign.at(from, e.offset, 30);
            if (h.getInt(0) != 0x04034b50) throw new H3Error("The APK is damaged (" + e.name + ").");
            header(e, name);
            from.seek(e.offset + 30 + (h.getShort(26) & 0xffff) + (h.getShort(28) & 0xffff));
            byte[] buffer = new byte[1 << 16];
            for (int left = e.packed; left > 0; ) {
                int n = Math.min(left, buffer.length);
                from.readFully(buffer, 0, n);
                out.write(buffer, 0, n);
                left -= n;
            }
            at += e.packed;
        }

        /** Compresses data as a new entry; returns it (for checking the result later). */
        Entry add(String name, InputStream data) throws IOException {
            Entry e = new Entry();
            e.name = name;
            e.method = 8;
            e.date = 0x21;
            CRC32 crc = new CRC32();
            Deflater z = new Deflater(6, true);
            ByteArrayOutputStream packed = new ByteArrayOutputStream();
            byte[] buffer = new byte[1 << 16];
            byte[] piece = new byte[1 << 16];
            for (int n; (n = data.read(buffer)) >= 0; ) {
                crc.update(buffer, 0, n);
                e.size += n;
                z.setInput(buffer, 0, n);
                while (!z.needsInput()) packed.write(piece, 0, z.deflate(piece));
            }
            z.finish();
            while (!z.finished()) packed.write(piece, 0, z.deflate(piece));
            z.end();
            e.crc = (int) crc.getValue();
            e.packed = packed.size();
            header(e, name);
            packed.writeTo(out);
            at += e.packed;
            return e;
        }

        void finish() throws IOException {
            long start = at;
            directory.writeTo(out);
            out.write(ByteBuffer.allocate(22).order(ByteOrder.LITTLE_ENDIAN).putInt(0x06054b50).putInt(0).putShort((short) count)
                    .putShort((short) count).putInt(directory.size()).putInt((int) start).putShort((short) 0).array());
        }

        @Override
        public void close() throws IOException {
            out.close();
        }
    }
}
