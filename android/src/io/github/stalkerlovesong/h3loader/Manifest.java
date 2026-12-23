package io.github.stalkerlovesong.h3loader;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Reads the compiled AndroidManifest.xml and adds a permission to it. The same steps as h3loader/manifest.py. */
final class Manifest {
    private static final int START = 0x0102;
    private static final int END = 0x0103;
    private static final int NONE = 0xffffffff;

    private final ByteBuffer data;
    private final byte[] raw;
    private final int poolSize;
    private final int headerSize;
    private final int flags;
    private final int stylesStart;
    private final int[] offsets;
    private final int[] styleOffsets;
    private final byte[] text;
    private final List<String> strings = new ArrayList<>();

    Manifest(byte[] raw) throws H3Error {
        this.raw = raw;
        data = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN);
        if (raw.length < 36 || data.getShort(0) != 3 || data.getShort(8) != 1) throw new H3Error("The game's manifest can't be read.");
        headerSize = data.getShort(10);
        poolSize = data.getInt(12);
        offsets = new int[data.getInt(16)];
        styleOffsets = new int[data.getInt(20)];
        flags = data.getInt(24);
        int start = data.getInt(28);
        stylesStart = data.getInt(32);
        int p = 8 + headerSize;
        for (int i = 0; i < offsets.length; i++, p += 4) offsets[i] = data.getInt(p);
        for (int i = 0; i < styleOffsets.length; i++, p += 4) styleOffsets[i] = data.getInt(p);
        text = Bytes.sub(raw, 8 + start, 8 + (styleOffsets.length > 0 ? stylesStart : poolSize));
        for (int o : offsets) strings.add(string(o));
    }

    private boolean utf8() {
        return (flags & 0x100) != 0;
    }

    private String string(int o) {
        if (utf8()) {
            o += (text[o] & 0x80) != 0 ? 2 : 1;
            int n = text[o] & 0xff;
            if ((n & 0x80) != 0) n = (n & 0x7f) << 8 | text[++o] & 0xff;
            return new String(text, o + 1, n, StandardCharsets.UTF_8);
        }
        ByteBuffer b = ByteBuffer.wrap(text).order(ByteOrder.LITTLE_ENDIAN);
        int n = b.getShort(o) & 0xffff;
        o += 2;
        if ((n & 0x8000) != 0) {
            n = (n & 0x7fff) << 16 | b.getShort(o) & 0xffff;
            o += 2;
        }
        return new String(text, o, 2 * n, StandardCharsets.UTF_16LE);
    }

    private int u16(int at) {
        return data.getShort(at) & 0xffff;
    }

    /** The first element with this name from offset `from` on; -1 when there is none. */
    private int find(String element, int from) {
        for (int p = from; p + 8 <= raw.length; p += data.getInt(p + 4)) {
            if (data.getInt(p + 4) < 8) return -1;
            if (u16(p) == START && element.equals(strings.get(data.getInt(p + u16(p + 2) + 4)))) return p;
        }
        return -1;
    }

    /** Offset of the attribute on the element at p; -1 when it isn't there. */
    private int attribute(int p, String name) {
        int ext = p + u16(p + 2);
        for (int i = 0; i < u16(ext + 12); i++) {
            int a = ext + u16(ext + 8) + i * u16(ext + 10);
            if (strings.get(data.getInt(a + 4)).equals(name)) return a;
        }
        return -1;
    }

    /** Attributes of the first such element: a String, or an Integer for everything else. */
    Map<String, Object> attributes(String element) {
        Map<String, Object> out = new HashMap<>();
        int p = find(element, 8 + poolSize);
        if (p < 0) return out;
        int ext = p + u16(p + 2);
        for (int i = 0; i < u16(ext + 12); i++) {
            int a = ext + u16(ext + 8) + i * u16(ext + 10);
            int value = data.getInt(a + 16);
            out.put(strings.get(data.getInt(a + 4)), raw[a + 15] == 3 ? strings.get(value) : (Object) value);
        }
        return out;
    }

    List<String> permissions() {
        List<String> out = new ArrayList<>();
        for (int p = find("uses-permission", 8 + poolSize); p >= 0; p = find("uses-permission", p + data.getInt(p + 4))) {
            int a = attribute(p, "name");
            if (a >= 0 && data.getInt(a + 8) != NONE) out.add(strings.get(data.getInt(a + 8)));
        }
        return out;
    }

    /** The manifest with one more permission: a copy of the first one with another name, right after it. */
    byte[] withPermission(String permission) throws H3Error {
        List<String> before = permissions();
        if (before.contains(permission)) return raw;
        int p = find("uses-permission", 8 + poolSize);
        int a = p < 0 ? -1 : attribute(p, "name");
        if (a < 0) throw new H3Error("The game's manifest has no permission to copy.");
        int q = p + data.getInt(p + 4);
        if (u16(q) != END) throw new H3Error("The game's manifest isn't what the patcher expects.");
        int insertAt = q + data.getInt(q + 4);
        byte[] element = Bytes.sub(raw, p, insertAt);
        ByteBuffer e = ByteBuffer.wrap(element).order(ByteOrder.LITTLE_ENDIAN);
        int rel = a - p;
        e.putInt(rel + 8, offsets.length).putShort(rel + 12, (short) 8).put(rel + 14, (byte) 0).put(rel + 15, (byte) 3)
                .putInt(rel + 16, offsets.length);

        byte[] pool = poolWith(permission);
        byte[] out = Bytes.join(Bytes.sub(raw, 0, 8), pool, Bytes.sub(raw, 8 + poolSize, insertAt), element,
                Bytes.sub(raw, insertAt, raw.length));
        ByteBuffer.wrap(out).order(ByteOrder.LITTLE_ENDIAN).putInt(4, out.length);
        List<String> after = new Manifest(out).permissions();
        if (!after.remove(permission) || !after.equals(before)) throw new H3Error("Changing the game's manifest failed.");
        return out;
    }

    private byte[] poolWith(String s) {
        byte[] chars = s.getBytes(utf8() ? StandardCharsets.UTF_8 : StandardCharsets.UTF_16LE);  // plain ASCII, under 128 long
        byte[] added = utf8() ? Bytes.join(new byte[] {(byte) s.length(), (byte) chars.length}, chars, new byte[1])
                : Bytes.join(new byte[] {(byte) s.length(), 0}, chars, new byte[2]);
        byte[] strings = Bytes.join(text, added);
        strings = Arrays.copyOf(strings, (strings.length + 3) / 4 * 4);
        byte[] styles = styleOffsets.length > 0 ? Bytes.sub(raw, 8 + stylesStart, 8 + poolSize) : new byte[0];
        int start = headerSize + 4 * (offsets.length + 1 + styleOffsets.length);
        ByteBuffer b = ByteBuffer.allocate(start + strings.length + styles.length).order(ByteOrder.LITTLE_ENDIAN);
        b.put(raw, 8, headerSize);
        b.putInt(4, b.capacity()).putInt(8, offsets.length + 1).putInt(20, start)
                .putInt(24, styleOffsets.length > 0 ? start + strings.length : 0);
        for (int o : offsets) b.putInt(o);
        b.putInt(text.length);
        for (int o : styleOffsets) b.putInt(o);
        b.put(strings).put(styles);
        return b.array();
    }
}
