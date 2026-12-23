package io.github.stalkerlovesong.h3loader;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigInteger;
import java.util.Arrays;

/** Small byte array helpers. */
final class Bytes {
    private Bytes() {
    }

    static byte[] join(byte[]... parts) {
        int n = 0;
        for (byte[] p : parts) n += p.length;
        byte[] out = new byte[n];
        n = 0;
        for (byte[] p : parts) {
            System.arraycopy(p, 0, out, n, p.length);
            n += p.length;
        }
        return out;
    }

    static byte[] reverse(byte[] b) {
        byte[] out = new byte[b.length];
        for (int i = 0; i < b.length; i++) out[i] = b[b.length - 1 - i];
        return out;
    }

    /** n as exactly size bytes, big-endian. */
    static byte[] fixed(BigInteger n, int size) {
        byte[] b = n.toByteArray();
        byte[] out = new byte[size];
        int skip = Math.max(0, b.length - size);
        System.arraycopy(b, skip, out, size - (b.length - skip), b.length - skip);
        return out;
    }

    /** n as size bytes, big-endian. */
    static byte[] be(int n, int size) {
        byte[] out = new byte[size];
        for (int i = size - 1; i >= 0; i--, n >>>= 8) out[i] = (byte) n;
        return out;
    }

    static int be(byte[] b, int off, int size) {
        int n = 0;
        for (int i = 0; i < size; i++) n = n << 8 | b[off + i] & 0xff;
        return n;
    }

    static byte[] read(InputStream in, int size) throws IOException {
        byte[] out = new byte[size];
        int n = 0;
        while (n < size) {
            int r = in.read(out, n, size - n);
            if (r < 0) throw new EOFException("the connection was closed");
            n += r;
        }
        return out;
    }

    static byte[] sub(byte[] b, int from, int to) {
        return Arrays.copyOfRange(b, from, to);
    }
}
