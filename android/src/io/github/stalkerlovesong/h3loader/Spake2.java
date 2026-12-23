package io.github.stalkerlovesong.h3loader;

import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;

/**
 * SPAKE2 over edwards25519 the way BoringSSL's spake25519.c does it, which is what adb's pairing uses. Both sides prove that
 * they know the 6-digit code without sending it. This is the client ("alice") side.
 */
final class Spake2 {
    private static final BigInteger P = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19));
    private static final BigInteger L = BigInteger.ONE.shiftLeft(252)
            .add(new BigInteger("27742317777372353535851937790883648493"));
    private static final BigInteger D = BigInteger.valueOf(-121665).multiply(BigInteger.valueOf(121666).modInverse(P)).mod(P);
    private static final BigInteger ROOT = BigInteger.valueOf(2).modPow(P.subtract(BigInteger.ONE).shiftRight(2), P);
    private static final BigInteger[] BASE =
            decode(RsaKey.hex("5866666666666666666666666666666666666666666666666666666666666666"));
    static final BigInteger[] M = decode(RsaKey.hex("5ada7e4bf6ddd9adb6626d32131c6b5c51a1e347a3478f53cfcf441b88eed12e"));
    static final BigInteger[] N = decode(RsaKey.hex("10e3df0ae37d8e7a99b5fe74b44672103dbddcbd06af680d71329a11693bc778"));

    private final byte[] me;
    private final byte[] other;
    private final BigInteger secret;
    private final byte[] passwordHash;
    private final BigInteger password;
    final byte[] message;

    Spake2(byte[] me, byte[] other, byte[] password) throws GeneralSecurityException {
        this.me = me;
        this.other = other;
        byte[] r = new byte[64];
        new SecureRandom().nextBytes(r);
        secret = new BigInteger(1, r).mod(L).shiftLeft(3);
        passwordHash = MessageDigest.getInstance("SHA-512").digest(password);
        BigInteger w = new BigInteger(1, Bytes.reverse(passwordHash)).mod(L);
        for (int bit = 0; bit < 3; bit++) {  // BoringSSL makes it a multiple of 8 this way
            if (w.testBit(bit)) w = w.add(L.shiftLeft(bit));
        }
        this.password = w;
        message = encode(add(multiply(BASE, secret), multiply(M, w)));
    }

    /** The 64-byte shared key. It only matches the other side's when both used the same password. */
    byte[] finish(byte[] theirs) throws GeneralSecurityException {
        BigInteger[] q = decode(theirs);
        if (q == null) throw new GeneralSecurityException("not a point on the curve");
        BigInteger[] mask = multiply(N, password);
        BigInteger[] minus = {P.subtract(mask[0]).mod(P), mask[1], mask[2], P.subtract(mask[3]).mod(P)};
        byte[] shared = encode(multiply(add(q, minus), secret));
        MessageDigest sha = MessageDigest.getInstance("SHA-512");
        for (byte[] part : new byte[][] {me, other, message, theirs, shared, passwordHash}) {
            sha.update(ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN).putLong(part.length).array());
            sha.update(part);
        }
        return sha.digest();
    }

    // Points are (X, Y, Z, T) with x = X/Z, y = Y/Z, xy = T/Z.
    private static BigInteger[] add(BigInteger[] a, BigInteger[] b) {
        BigInteger e = a[1].subtract(a[0]).multiply(b[1].subtract(b[0])).mod(P);
        BigInteger f = a[1].add(a[0]).multiply(b[1].add(b[0])).mod(P);
        BigInteger c = a[3].multiply(b[3]).mod(P).multiply(D).shiftLeft(1).mod(P);
        BigInteger d = a[2].multiply(b[2]).shiftLeft(1).mod(P);
        BigInteger x = f.subtract(e);
        BigInteger y = f.add(e);
        BigInteger z = d.subtract(c);
        BigInteger t = d.add(c);
        return new BigInteger[] {x.multiply(z).mod(P), y.multiply(t).mod(P), z.multiply(t).mod(P), x.multiply(y).mod(P)};
    }

    private static BigInteger[] multiply(BigInteger[] p, BigInteger n) {
        BigInteger[] out = {BigInteger.ZERO, BigInteger.ONE, BigInteger.ONE, BigInteger.ZERO};
        for (int i = n.bitLength() - 1; i >= 0; i--) {
            out = add(out, out);
            if (n.testBit(i)) out = add(out, p);
        }
        return out;
    }

    private static byte[] encode(BigInteger[] p) {
        BigInteger z = p[2].modInverse(P);
        BigInteger x = p[0].multiply(z).mod(P);
        BigInteger y = p[1].multiply(z).mod(P);
        return Bytes.reverse(Bytes.fixed(x.testBit(0) ? y.setBit(255) : y, 32));
    }

    static BigInteger[] decode(byte[] data) {
        if (data.length != 32) return null;
        BigInteger y = new BigInteger(1, Bytes.reverse(data));
        boolean odd = y.testBit(255);
        y = y.clearBit(255);
        if (y.compareTo(P) >= 0) return null;
        BigInteger yy = y.multiply(y).mod(P);
        BigInteger xx = yy.subtract(BigInteger.ONE).multiply(D.multiply(yy).add(BigInteger.ONE).modInverse(P)).mod(P);
        BigInteger x = xx.modPow(P.add(BigInteger.valueOf(3)).shiftRight(3), P);
        if (!x.multiply(x).mod(P).equals(xx)) x = x.multiply(ROOT).mod(P);
        if (!x.multiply(x).mod(P).equals(xx) || x.signum() == 0 && odd) return null;
        if (x.testBit(0) != odd) x = P.subtract(x);
        return new BigInteger[] {x, y, BigInteger.ONE, x.multiply(y).mod(P)};
    }
}
