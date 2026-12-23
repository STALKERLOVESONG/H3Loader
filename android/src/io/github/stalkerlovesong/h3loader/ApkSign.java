package io.github.stalkerlovesong.h3loader;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.BufferUnderflowException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.cert.CertificateFactory;
import java.security.interfaces.RSAPublicKey;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * APK Signature Scheme v2: signs the patched game and checks the store's signature. The same as h3loader/signing.py.
 * https://source.android.com/docs/security/features/apksigning/v2
 */
final class ApkSign {
    private static final byte[] MAGIC = PairingTls.ascii("APK Sig Block 42");
    private static final int V2 = 0x7109871a;
    private static final int RSA_SHA256 = 0x0103;
    private static final int CHUNK = 1 << 20;

    private ApkSign() {
    }

    /** Where the zip's end record starts. */
    static long end(RandomAccessFile f) throws IOException {
        int n = (int) Math.min(f.length(), 65557);
        byte[] tail = new byte[n];
        f.seek(f.length() - n);
        f.readFully(tail);
        for (int i = n - 22; i >= 0; i--) {
            if (tail[i] == 'P' && tail[i + 1] == 'K' && tail[i + 2] == 5 && tail[i + 3] == 6) return f.length() - n + i;
        }
        throw new H3Error("This file is not a complete APK.");
    }

    static ByteBuffer at(RandomAccessFile f, long pos, int size) throws IOException {
        byte[] b = new byte[size];
        f.seek(pos);
        f.readFully(b);
        return ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
    }

    private static byte[] digest(RandomAccessFile f, long contentsEnd, long directory, long end)
            throws IOException, GeneralSecurityException {
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        byte[] buffer = new byte[CHUNK];
        for (long[] part : new long[][] {{0, contentsEnd}, {directory, end}}) {
            f.seek(part[0]);
            for (long p = part[0]; p < part[1]; p += CHUNK) {
                int n = (int) Math.min(CHUNK, part[1] - p);
                f.readFully(buffer, 0, n);
                all.write(chunk(sha, buffer, n));
            }
        }
        byte[] eocd = at(f, end, (int) (f.length() - end)).putInt(16, (int) contentsEnd).array();
        all.write(chunk(sha, eocd, eocd.length));
        sha.update((byte) 0x5a);
        sha.update(le(all.size() / 32));
        return sha.digest(all.toByteArray());
    }

    private static byte[] chunk(MessageDigest sha, byte[] data, int n) {
        sha.update((byte) 0xa5);
        sha.update(le(n));
        sha.update(data, 0, n);
        return sha.digest();
    }

    private static byte[] le(int n) {
        return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(n).array();
    }

    private static byte[] sized(byte[]... parts) {
        byte[] body = Bytes.join(parts);
        return Bytes.join(le(body.length), body);
    }

    /** Adds the signature to an unsigned APK, in place. */
    static void sign(File apk, RsaKey key) throws IOException, GeneralSecurityException {
        try (RandomAccessFile f = new RandomAccessFile(apk, "rw")) {
            long end = end(f);
            long directory = at(f, end + 16, 4).getInt(0) & 0xffffffffL;
            byte[] digest = digest(f, directory, directory, end);
            byte[] tail = at(f, directory, (int) (f.length() - directory)).array();
            byte[] signed = Bytes.join(sized(sized(le(RSA_SHA256), sized(digest))), sized(sized(key.cert)), sized());
            byte[] signature = sized(le(RSA_SHA256), sized(key.sign(signed)));
            byte[] value = sized(sized(sized(signed), sized(signature), sized(key.publicKey())));
            int size = 12 + value.length + 24;
            ByteBuffer block = ByteBuffer.allocate(size + 8).order(ByteOrder.LITTLE_ENDIAN);
            block.putLong(size).putLong(value.length + 4).putInt(V2).put(value).putLong(size).put(MAGIC);
            ByteBuffer.wrap(tail).order(ByteOrder.LITTLE_ENDIAN)
                    .putInt((int) (end - directory) + 16, (int) directory + block.capacity());
            f.seek(directory);
            f.write(block.array());
            f.write(tail);
        }
    }

    /** Checks the signature over the whole file; returns the SHA-256 of the signer's certificate. */
    static String verify(File apk) throws IOException {
        H3Error bad = new H3Error("The APK's signature is missing or doesn't match. The file is damaged or was changed.");
        try (RandomAccessFile f = new RandomAccessFile(apk, "r")) {
            long end = end(f);
            long directory = at(f, end + 16, 4).getInt(0) & 0xffffffffL;
            ByteBuffer foot = at(f, directory - 24, 24);
            long size = foot.getLong(0);
            if (!Arrays.equals(Bytes.sub(foot.array(), 8, 24), MAGIC) || size < 24 || size > directory - 8 || size > 16 << 20) {
                throw bad;
            }
            long start = directory - size - 8;
            ByteBuffer block = at(f, start, (int) size - 16);
            if (block.getLong() != size) throw bad;
            ByteBuffer value = null;
            while (block.remaining() > 12) {
                long n = block.getLong();
                if (n < 4 || n > block.remaining()) throw bad;
                ByteBuffer item = cut(block, (int) n);
                if (item.getInt() == V2) value = item;
            }
            if (value == null) throw bad;
            List<ByteBuffer> signers = split(split(value).get(0));
            if (signers.size() != 1) throw bad;
            List<ByteBuffer> signer = split(signers.get(0));
            byte[] signed = bytes(signer.get(0));
            List<ByteBuffer> content = split(ByteBuffer.wrap(signed).order(ByteOrder.LITTLE_ENDIAN));
            byte[] cert = bytes(split(content.get(1)).get(0));
            PublicKey key = CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(cert))
                    .getPublicKey();
            if (!(key instanceof RSAPublicKey) || !Arrays.equals(key.getEncoded(), bytes(signer.get(2)))) throw bad;
            Signature s = Signature.getInstance("SHA256withRSA");
            s.initVerify(key);
            s.update(signed);
            if (!s.verify(pick(signer.get(1))) || !Arrays.equals(pick(content.get(0)), digest(f, start, directory, end))) {
                throw bad;
            }
            return hex(MessageDigest.getInstance("SHA-256").digest(cert));
        } catch (GeneralSecurityException | BufferUnderflowException | IllegalArgumentException | IndexOutOfBoundsException e) {
            throw bad;
        }
    }

    /** The value for RSA with SHA-256 in a list of (algorithm, value). */
    private static byte[] pick(ByteBuffer list) {
        for (ByteBuffer b : split(list)) {
            if (b.getInt() == RSA_SHA256) return bytes(split(b).get(0));
        }
        throw new IllegalArgumentException("no RSA with SHA-256");
    }

    private static ByteBuffer cut(ByteBuffer from, int size) {
        if (size < 0 || size > from.remaining()) throw new BufferUnderflowException();
        ByteBuffer out = from.slice().order(ByteOrder.LITTLE_ENDIAN);
        out.limit(size);
        from.position(from.position() + size);
        return out;
    }

    private static List<ByteBuffer> split(ByteBuffer b) {
        List<ByteBuffer> out = new ArrayList<>();
        while (b.hasRemaining()) out.add(cut(b, b.getInt()));
        return out;
    }

    private static byte[] bytes(ByteBuffer b) {
        byte[] out = new byte[b.remaining()];
        b.get(out);
        return out;
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format(Locale.ROOT, "%02x", x & 0xff));
        return s.toString();
    }
}
