package io.github.stalkerlovesong.h3loader;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.Signature;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.interfaces.RSAPrivateCrtKey;
import java.security.spec.PKCS8EncodedKeySpec;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Base64;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** A 2048-bit RSA key made on this headset, with a self-signed certificate. One signs the patched game, one is for adb. */
public final class RsaKey {
    public final RSAPrivateCrtKey key;
    public final byte[] cert;

    public RsaKey(byte[] pkcs8, byte[] cert) throws GeneralSecurityException {
        this.key = (RSAPrivateCrtKey) KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(pkcs8));
        this.cert = cert;
    }

    public static RsaKey loadOrCreate(File file, String name) throws IOException {
        try {
            if (file.isFile()) {
                try (DataInputStream in = new DataInputStream(new FileInputStream(file))) {
                    byte[] a = new byte[in.readInt()];
                    in.readFully(a);
                    byte[] b = new byte[in.readInt()];
                    in.readFully(b);
                    return new RsaKey(a, b);
                }
            }
            RsaKey k = create(name);
            File part = new File(file.getPath() + ".part");
            try (DataOutputStream out = new DataOutputStream(new FileOutputStream(part))) {
                byte[] a = k.key.getEncoded();
                out.writeInt(a.length);
                out.write(a);
                out.writeInt(k.cert.length);
                out.write(k.cert);
            }
            if (!part.renameTo(file)) throw new H3Error("Can't save the new key " + file.getName() + ".");
            return k;
        } catch (GeneralSecurityException | NegativeArraySizeException e) {
            throw new H3Error("The key " + file.getName() + " can't be read (" + e.getMessage() + ").", e);
        }
    }

    public static RsaKey create(String name) throws GeneralSecurityException {
        KeyPairGenerator g = KeyPairGenerator.getInstance("RSA");
        g.initialize(2048);
        KeyPair pair = g.generateKeyPair();
        byte[] rsa = der(0x30, hex("06092a864886f70d01010b"), hex("0500"));
        byte[] who = der(0x30, der(0x31, der(0x30, hex("0603550403"), der(0x0c, name.getBytes(StandardCharsets.UTF_8)))));
        long now = System.currentTimeMillis();
        byte[] serial = new byte[8];
        new SecureRandom().nextBytes(serial);
        serial[0] = (byte) (serial[0] & 0x3f | 0x40);
        byte[] tbs = der(0x30, der(0xa0, der(2, new byte[] {2})), der(2, serial), rsa, who,
                der(0x30, time(now - 86400000L), time(now + 40L * 365 * 86400000L)), who, pair.getPublic().getEncoded());
        RSAPrivateCrtKey key = (RSAPrivateCrtKey) pair.getPrivate();
        byte[] cert = der(0x30, tbs, rsa, der(3, new byte[1], sign(key, tbs)));
        return new RsaKey(key.getEncoded(), cert);
    }

    /** RSASSA-PKCS1-v1_5 with SHA-256. */
    public byte[] sign(byte[] data) throws GeneralSecurityException {
        return sign(key, data);
    }

    private static byte[] sign(RSAPrivateCrtKey key, byte[] data) throws GeneralSecurityException {
        Signature s = Signature.getInstance("SHA256withRSA");
        s.initSign(key);
        s.update(data);
        return s.sign();
    }

    /** RSASSA-PSS with SHA-256 and a 32-byte salt (RFC 8017, 9.1.1), which TLS 1.3 needs. */
    public byte[] signPss(byte[] data) throws GeneralSecurityException {
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        byte[] salt = new byte[32];
        new SecureRandom().nextBytes(salt);
        byte[] hash = sha.digest(data);
        sha.update(new byte[8]);
        sha.update(hash);
        byte[] h = sha.digest(salt);
        int size = (key.getModulus().bitLength() + 7) / 8;
        byte[] em = new byte[size];
        int dbLen = size - 33;
        em[dbLen - 33] = 1;
        System.arraycopy(salt, 0, em, dbLen - 32, 32);
        for (int i = 0, c = 0; i < dbLen; c++) {
            sha.update(h);
            for (byte b : sha.digest(new byte[] {0, 0, (byte) (c >> 8), (byte) c})) {
                if (i < dbLen) em[i++] ^= b;
            }
        }
        em[0] &= 0x7f;
        System.arraycopy(h, 0, em, dbLen, 32);
        em[size - 1] = (byte) 0xbc;
        BigInteger m = new BigInteger(1, em);
        BigInteger a = m.modPow(key.getPrimeExponentP(), key.getPrimeP());
        BigInteger b = m.modPow(key.getPrimeExponentQ(), key.getPrimeQ());
        BigInteger s = b.add(key.getPrimeQ().multiply(a.subtract(b).multiply(key.getCrtCoefficient()).mod(key.getPrimeP())));
        if (!s.modPow(key.getPublicExponent(), key.getModulus()).equals(m)) throw new GeneralSecurityException("bad key");
        return Bytes.fixed(s, size);
    }

    /** The certificate's SubjectPublicKeyInfo. */
    public byte[] publicKey() throws GeneralSecurityException {
        return x509().getPublicKey().getEncoded();
    }

    public X509Certificate x509() throws GeneralSecurityException {
        return (X509Certificate) CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(cert));
    }

    /** The public key the way adbd stores it (libcrypto_utils android_pubkey.c), in base64, plus a name. */
    public String adbPublicKey(String name) {
        BigInteger n = key.getModulus();
        BigInteger word = BigInteger.ONE.shiftLeft(32);
        ByteBuffer b = ByteBuffer.allocate(4 + 4 + 256 + 256 + 4).order(ByteOrder.LITTLE_ENDIAN);
        b.putInt(64).putInt(word.subtract(n.modInverse(word)).intValue());
        b.put(Bytes.reverse(Bytes.fixed(n, 256)));
        b.put(Bytes.reverse(Bytes.fixed(BigInteger.ONE.shiftLeft(4096).mod(n), 256)));
        b.putInt(key.getPublicExponent().intValue());
        return Base64.getEncoder().encodeToString(b.array()) + " " + name;
    }

    private static byte[] time(long ms) {
        SimpleDateFormat f = new SimpleDateFormat("yyyyMMddHHmmss'Z'", Locale.ROOT);
        f.setTimeZone(TimeZone.getTimeZone("UTC"));
        String t = f.format(new Date(ms));
        boolean late = Integer.parseInt(t.substring(0, 4)) >= 2050;
        return der(late ? 0x18 : 0x17, (late ? t : t.substring(2)).getBytes(StandardCharsets.US_ASCII));
    }

    static byte[] hex(String s) {
        byte[] out = new byte[s.length() / 2];
        for (int i = 0; i < out.length; i++) out[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return out;
    }

    static byte[] der(int tag, byte[]... parts) {
        byte[] body = Bytes.join(parts);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(tag);
        if (body.length < 0x80) {
            out.write(body.length);
        } else {
            byte[] n = BigInteger.valueOf(body.length).toByteArray();
            if (n[0] == 0) n = Arrays.copyOfRange(n, 1, n.length);
            out.write(0x80 | n.length);
            out.write(n, 0, n.length);
        }
        out.write(body, 0, body.length);
        return out.toByteArray();
    }
}
