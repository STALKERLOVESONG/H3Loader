package io.github.stalkerlovesong.h3loader;

import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigInteger;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.AlgorithmParameters;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.interfaces.ECPublicKey;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.ECParameterSpec;
import java.security.spec.ECPoint;
import java.security.spec.ECPublicKeySpec;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * The one TLS 1.3 connection (RFC 8446) that pairing needs. adb mixes a value exported from the TLS session into the
 * pairing code, and Android has no public API for that value. So this speaks exactly one cipher suite
 * (TLS_AES_128_GCM_SHA256), one curve (P-256) and one signature (RSA-PSS), and only to this headset's own adbd.
 *
 * It doesn't check who the server's certificate belongs to, and neither does adb: the exported value makes the pairing fail
 * when somebody sits in between. Everything after pairing uses Android's own TLS.
 */
final class PairingTls implements Closeable {
    private final Socket socket;
    private final InputStream in;
    private final OutputStream out;
    private final MessageDigest transcript = sha();
    private Keys read;
    private Keys write;
    private byte[] exporter;
    private byte[] plain = new byte[0];
    private byte[] handshake = new byte[0];

    PairingTls(Socket socket, RsaKey key) throws IOException, GeneralSecurityException {
        this.socket = socket;
        in = socket.getInputStream();
        out = socket.getOutputStream();
        handshake(key);
    }

    private void handshake(RsaKey key) throws IOException, GeneralSecurityException {
        KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec("secp256r1"));
        KeyPair pair = g.generateKeyPair();
        ECPoint w = ((ECPublicKey) pair.getPublic()).getW();
        byte[] point = Bytes.join(new byte[] {4}, Bytes.fixed(w.getAffineX(), 32), Bytes.fixed(w.getAffineY(), 32));
        byte[] random = new byte[64];
        new SecureRandom().nextBytes(random);
        byte[] extensions = Bytes.join(
                extension(43, new byte[] {2, 3, 4}),
                extension(10, new byte[] {0, 2, 0, 0x17}),
                extension(13, new byte[] {0, 8, 8, 4, 8, 5, 8, 6, 4, 3}),
                extension(51, vector(2, Bytes.join(new byte[] {0, 0x17}, vector(2, point)))));
        byte[] hello = message(1, Bytes.join(new byte[] {3, 3}, Bytes.sub(random, 0, 32), vector(1, Bytes.sub(random, 32, 64)),
                new byte[] {0, 2, 0x13, 1, 1, 0}, vector(2, extensions)));
        transcript.update(hello);
        record(22, hello);

        byte[] reply = next(2);
        byte[] shared = agree(pair, serverPoint(reply));
        byte[] zero = new byte[32];
        byte[] secret = hmac(expand(hmac(zero, zero), "derived", sha().digest(), 32), shared);
        byte[] soFar = soFar();
        byte[] client = expand(secret, "c hs traffic", soFar, 32);
        byte[] server = expand(secret, "s hs traffic", soFar, 32);
        byte[] master = hmac(expand(secret, "derived", sha().digest(), 32), zero);
        read = new Keys(server);

        next(8);
        byte[] context = null;
        byte[] m = next(0);
        if (m[0] == 13) {
            context = Bytes.sub(m, 5, 5 + (m[4] & 0xff));
            m = next(0);
        }
        if (m[0] != 11) throw new IOException("unexpected TLS message " + m[0]);
        next(15);
        byte[] before = soFar();
        byte[] finished = next(20);
        byte[] want = hmac(expand(server, "finished", new byte[0], 32), before);
        if (!MessageDigest.isEqual(want, Bytes.sub(finished, 4, finished.length))) throw new IOException("bad TLS finish");

        soFar = soFar();
        byte[] clientApp = expand(master, "c ap traffic", soFar, 32);
        byte[] serverApp = expand(master, "s ap traffic", soFar, 32);
        exporter = expand(master, "exp master", soFar, 32);
        write = new Keys(client);
        if (context != null) {
            send(message(11, Bytes.join(vector(1, context), vector(3, Bytes.join(vector(3, key.cert), new byte[2])))));
            byte[] pad = new byte[64];
            Arrays.fill(pad, (byte) ' ');
            byte[] signed = Bytes.join(pad, ascii("TLS 1.3, client CertificateVerify"), new byte[1], soFar());
            send(message(15, Bytes.join(new byte[] {8, 4}, vector(2, key.signPss(signed)))));
        }
        send(message(20, hmac(expand(client, "finished", new byte[0], 32), soFar())));
        read = new Keys(serverApp);
        write = new Keys(clientApp);
    }

    /** Keying material for this session (RFC 8446, 7.5) with an empty context. */
    byte[] export(byte[] label, int size) throws GeneralSecurityException {
        byte[] none = sha().digest();
        return expand(expand(exporter, label, none, 32), ascii("exporter"), none, size);
    }

    void write(byte[] data) throws IOException {
        for (int at = 0; at < data.length; at += 16000) seal(23, Bytes.sub(data, at, Math.min(data.length, at + 16000)));
    }

    byte[] read(int size) throws IOException {
        while (plain.length < size) {
            byte[][] r = open();
            if (r[0][0] == 23) plain = Bytes.join(plain, r[1]);
            else if (r[0][0] != 22) throw new IOException("unexpected TLS record");  // 22: a session ticket, not needed
        }
        byte[] got = Bytes.sub(plain, 0, size);
        plain = Bytes.sub(plain, size, plain.length);
        return got;
    }

    @Override
    public void close() throws IOException {
        socket.close();
    }

    // ------------------------------------------------------------------ handshake messages

    private static byte[] vector(int lengthSize, byte[] data) {
        return Bytes.join(Bytes.be(data.length, lengthSize), data);
    }

    private static byte[] extension(int type, byte[] data) {
        return Bytes.join(Bytes.be(type, 2), vector(2, data));
    }

    private static byte[] message(int type, byte[] body) {
        return Bytes.join(new byte[] {(byte) type}, vector(3, body));
    }

    private void send(byte[] message) throws IOException {
        transcript.update(message);
        seal(22, message);
    }

    /** The next handshake message, header included; type 0 takes any. */
    private byte[] next(int type) throws IOException {
        while (handshake.length < 4 || handshake.length < 4 + Bytes.be(handshake, 1, 3)) {
            byte[][] r = open();
            if (r[0][0] != 22) throw new IOException("unexpected TLS record " + r[0][0]);
            handshake = Bytes.join(handshake, r[1]);
        }
        int end = 4 + Bytes.be(handshake, 1, 3);
        byte[] m = Bytes.sub(handshake, 0, end);
        handshake = Bytes.sub(handshake, end, handshake.length);
        if (type != 0 && m[0] != type) throw new IOException("unexpected TLS message " + m[0]);
        transcript.update(m);
        return m;
    }

    private byte[] soFar() throws GeneralSecurityException {
        try {
            return ((MessageDigest) transcript.clone()).digest();
        } catch (CloneNotSupportedException e) {
            throw new GeneralSecurityException(e);
        }
    }

    private static ECPoint serverPoint(byte[] hello) throws IOException {
        int p = 4 + 2 + 32;
        p += 1 + (hello[p] & 0xff);
        if (Bytes.be(hello, p, 2) != 0x1301) throw new IOException("unexpected TLS cipher");
        p += 2 + 1 + 2;
        while (p < hello.length) {
            int type = Bytes.be(hello, p, 2);
            int size = Bytes.be(hello, p + 2, 2);
            if (type == 51 && size == 4 + 65 && Bytes.be(hello, p + 4, 2) == 0x17 && hello[p + 8] == 4) {
                return new ECPoint(new BigInteger(1, Bytes.sub(hello, p + 9, p + 41)),
                        new BigInteger(1, Bytes.sub(hello, p + 41, p + 73)));
            }
            p += 4 + size;
        }
        throw new IOException("the headset sent no TLS 1.3 key");
    }

    private static byte[] agree(KeyPair mine, ECPoint theirs) throws GeneralSecurityException {
        AlgorithmParameters a = AlgorithmParameters.getInstance("EC");
        a.init(new ECGenParameterSpec("secp256r1"));
        KeyAgreement k = KeyAgreement.getInstance("ECDH");
        k.init(mine.getPrivate());
        k.doPhase(KeyFactory.getInstance("EC").generatePublic(
                new ECPublicKeySpec(theirs, a.getParameterSpec(ECParameterSpec.class))), true);
        return k.generateSecret();
    }

    // ------------------------------------------------------------------ records

    private static final class Keys {
        final SecretKeySpec key;
        final byte[] iv;
        long count;

        Keys(byte[] secret) throws GeneralSecurityException {
            key = new SecretKeySpec(expand(secret, "key", new byte[0], 16), "AES");
            iv = expand(secret, "iv", new byte[0], 12);
        }

        byte[] run(int mode, byte[] header, byte[] data) throws GeneralSecurityException {
            byte[] nonce = iv.clone();
            for (int i = 0; i < 8; i++) nonce[11 - i] ^= (byte) (count >>> 8 * i);
            count++;
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(mode, key, new GCMParameterSpec(128, nonce));
            c.updateAAD(header);
            return c.doFinal(data);
        }
    }

    private void record(int type, byte[] data) throws IOException {
        out.write(Bytes.join(new byte[] {(byte) type, 3, (byte) (write == null ? 1 : 3)}, vector(2, data)));
        out.flush();
    }

    private void seal(int type, byte[] data) throws IOException {
        try {
            byte[] header = Bytes.join(new byte[] {23, 3, 3}, Bytes.be(data.length + 17, 2));
            record(23, write.run(Cipher.ENCRYPT_MODE, header, Bytes.join(data, new byte[] {(byte) type})));
        } catch (GeneralSecurityException e) {
            throw new IOException(e);
        }
    }

    /** {type}, data of the next record that matters. */
    private byte[][] open() throws IOException {
        while (true) {
            byte[] header = Bytes.read(in, 5);
            int size = Bytes.be(header, 3, 2);
            if (size > 16384 + 256) throw new IOException("bad TLS record");
            byte[] data = Bytes.read(in, size);
            int type = header[0];
            if (type == 20) continue;  // only there for old network boxes
            if (type == 23 && read != null) {
                try {
                    data = read.run(Cipher.DECRYPT_MODE, header, data);
                } catch (GeneralSecurityException e) {
                    throw new IOException("damaged TLS record", e);
                }
                int end = data.length - 1;
                while (end >= 0 && data[end] == 0) end--;
                if (end < 0) throw new IOException("bad TLS record");
                type = data[end];
                data = Bytes.sub(data, 0, end);
            }
            if (type == 21) throw new IOException("the headset ended the connection (TLS alert " + (data.length > 1 ? data[1] : 0) + ")");
            return new byte[][] {{(byte) type}, data};
        }
    }

    // ------------------------------------------------------------------ hashes

    private static MessageDigest sha() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    static byte[] ascii(String s) {
        return s.getBytes(StandardCharsets.US_ASCII);
    }

    static byte[] hmac(byte[] key, byte[] data) throws GeneralSecurityException {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key, "HmacSHA256"));
        return m.doFinal(data);
    }

    private static byte[] expand(byte[] secret, String label, byte[] context, int size) throws GeneralSecurityException {
        return expand(secret, ascii(label), context, size);
    }

    /** HKDF-Expand-Label. */
    private static byte[] expand(byte[] secret, byte[] label, byte[] context, int size) throws GeneralSecurityException {
        return hkdf(secret, Bytes.join(Bytes.be(size, 2), vector(1, Bytes.join(ascii("tls13 "), label)), vector(1, context)), size);
    }

    /** HKDF-Expand with SHA-256. */
    static byte[] hkdf(byte[] secret, byte[] info, int size) throws GeneralSecurityException {
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        byte[] last = new byte[0];
        for (int i = 1; all.size() < size; i++) {
            last = hmac(secret, Bytes.join(last, info, new byte[] {(byte) i}));
            all.write(last, 0, last.length);
        }
        return Bytes.sub(all.toByteArray(), 0, size);
    }
}
