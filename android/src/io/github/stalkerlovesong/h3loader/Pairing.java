package io.github.stalkerlovesong.h3loader;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.security.GeneralSecurityException;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Pairs this app with the headset's own adbd ("Pair device with pairing code"), as 'adb pair' does. Needed once. */
public final class Pairing {
    private static final int PEER_INFO = 8192;

    private Pairing() {
    }

    public static void pair(String host, int port, String code, RsaKey key) throws IOException {
        try (Socket s = new Socket()) {
            s.setSoTimeout(20000);
            try {
                s.connect(new InetSocketAddress(host, port), 5000);
            } catch (IOException e) {
                throw new H3Error("Nothing answers on pairing port " + port + ". Check the number after the ':' in the pairing "
                        + "window, and keep that window open.", e);
            }
            s.setTcpNoDelay(true);
            PairingTls tls = new PairingTls(s, key);
            byte[] password = Bytes.join(PairingTls.ascii(code), tls.export(PairingTls.ascii("adb-label\0"), 64));
            Spake2 spake = new Spake2(PairingTls.ascii("adb pair client\0"), PairingTls.ascii("adb pair server\0"), password);
            send(tls, 0, spake.message);
            byte[] secret = PairingTls.hkdf(PairingTls.hmac(new byte[32], spake.finish(receive(tls, 0))),
                    PairingTls.ascii("adb pairing_auth aes-128-gcm key"), 16);
            byte[] info = new byte[PEER_INFO];  // type 0: an RSA public key
            byte[] pub = PairingTls.ascii(key.adbPublicKey("H3Loader@headset"));
            System.arraycopy(pub, 0, info, 1, pub.length);
            send(tls, 1, crypt(Cipher.ENCRYPT_MODE, secret, info));
            byte[] theirs;
            try {
                theirs = receive(tls, 1);
            } catch (IOException e) {
                throw new H3Error("The headset didn't accept the code. Close the pairing window, open it again and type the new "
                        + "code.", e);
            }
            if (crypt(Cipher.DECRYPT_MODE, secret, theirs).length != PEER_INFO) throw new H3Error("Pairing got an odd answer.");
        } catch (H3Error e) {
            throw e;
        } catch (GeneralSecurityException | IOException e) {
            throw new H3Error("Pairing failed: " + e.getMessage() + ". Open the pairing window again and type the new code.", e);
        }
    }

    private static void send(PairingTls tls, int type, byte[] data) throws IOException {
        tls.write(Bytes.join(new byte[] {1, (byte) type}, Bytes.be(data.length, 4), data));
    }

    private static byte[] receive(PairingTls tls, int type) throws IOException {
        byte[] h = tls.read(6);
        int size = Bytes.be(h, 2, 4);
        if (h[0] != 1 || h[1] != type || size <= 0 || size > 2 * PEER_INFO) throw new IOException("unexpected pairing message");
        return tls.read(size);
    }

    private static byte[] crypt(int mode, byte[] key, byte[] data) throws GeneralSecurityException {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(mode, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, new byte[12]));  // the first message each way
        return c.doFinal(data);
    }
}
