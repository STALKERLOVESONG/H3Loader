package io.github.stalkerlovesong.h3loader;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import javax.net.ssl.KeyManager;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLEngine;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509ExtendedKeyManager;
import javax.net.ssl.X509ExtendedTrustManager;

/** A connection to adbd over "Wireless debugging" that runs one shell command at a time. */
public final class Adb implements Closeable {
    private static final int CNXN = 0x4e584e43;
    private static final int STLS = 0x534c5453;
    private static final int OPEN = 0x4e45504f;
    private static final int OKAY = 0x59414b4f;
    private static final int WRTE = 0x45545257;
    private static final int CLSE = 0x45534c43;
    private static final int VERSION = 0x01000001;
    private static final int MAX = 1 << 20;

    private Socket socket;
    private int max = 4096;
    private int nextId = 1;

    /** The headset's adbd doesn't know this app's key. */
    public static final class NotPaired extends H3Error {
        NotPaired(Throwable cause) {
            super("This app isn't paired with the headset's wireless debugging yet (or the pairing was removed).", cause);
        }
    }

    public static final class Result {
        public final int exit;
        public final String out;

        Result(int exit, String out) {
            this.exit = exit;
            this.out = out;
        }
    }

    private Adb() {
    }

    public static Adb connect(String host, int port, RsaKey key) throws IOException {
        Adb a = new Adb();
        a.socket = new Socket();
        try {
            a.socket.connect(new InetSocketAddress(host, port), 5000);
            a.socket.setTcpNoDelay(true);
            a.socket.setSoTimeout(20000);
            a.send(CNXN, VERSION, MAX, "host::features=shell_v2,cmd".getBytes(StandardCharsets.US_ASCII));
            Message m = a.receive();
            if (m.command != STLS) throw new H3Error("Port " + port + " isn't wireless debugging.");
            a.send(STLS, 0x01000000, 0, new byte[0]);
            try {
                a.socket = tls(a.socket, host, port, key);
                m = a.receive();
            } catch (SSLException | java.io.EOFException | java.net.SocketException e) {
                throw new NotPaired(e);
            }
            if (m.command != CNXN) throw new H3Error("adbd gave an unexpected answer.");
            a.max = Math.min(MAX, m.arg1);
            a.socket.setSoTimeout((int) TimeUnit.MINUTES.toMillis(30));
            return a;
        } catch (IOException e) {
            a.close();
            throw e instanceof H3Error ? e : new H3Error("Can't connect to wireless debugging: " + e.getMessage(), e);
        }
    }

    /** Looks for the port by asking every port of this headset. Refused ones answer at once. 0 when there is none. */
    public static int findPort(int from, int to) throws IOException {
        List<Integer> found = Collections.synchronizedList(new ArrayList<>());
        ExecutorService pool = Executors.newFixedThreadPool(24);
        for (int start = from; start < to; start += 500) {
            int first = start;
            pool.execute(() -> {
                for (int p = first; p < Math.min(first + 500, to) && found.isEmpty(); p++) {
                    if (isAdb(p)) found.add(p);
                }
            });
        }
        pool.shutdown();
        try {
            pool.awaitTermination(60, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } finally {
            pool.shutdownNow();
        }
        return found.isEmpty() ? 0 : found.get(0);
    }

    private static boolean isAdb(int port) {
        try (Socket s = new Socket()) {
            s.connect(new InetSocketAddress(InetAddress.getByAddress(new byte[] {127, 0, 0, 1}), port), 300);
            s.setSoTimeout(700);
            Adb a = new Adb();
            a.socket = s;
            a.send(CNXN, VERSION, MAX, "host::".getBytes(StandardCharsets.US_ASCII));
            return a.receive().command == STLS;
        } catch (IOException e) {
            return false;
        }
    }

    /** Runs a script in the headset's shell. Output and errors go to out when given, else into the result. */
    public Result shell(String script, InputStream stdin, OutputStream out) throws IOException {
        try {
            return run(script, stdin, out);
        } catch (H3Error e) {
            throw e;
        } catch (IOException e) {
            close();
            throw new H3Error("The connection to wireless debugging broke (" + e.getMessage() + "). Check that Wi-Fi is on, then "
                    + "press the same button again: it carries on where it stopped.", e);
        }
    }

    private Result run(String script, InputStream stdin, OutputStream out) throws IOException {
        int id = nextId++;
        ByteArrayOutputStream text = new ByteArrayOutputStream();
        ByteBuffer pending = ByteBuffer.allocate(0);  // a shell packet that isn't complete yet
        send(OPEN, id, 0, ("shell,v2,raw:" + script + "\0").getBytes(StandardCharsets.UTF_8));
        int remote = 0;
        int exit = -1;
        boolean mayWrite = false;
        boolean sentAll = false;
        byte[] chunk = new byte[Math.min(max, 256 << 10) - 5];
        while (true) {
            if (mayWrite && !sentAll) {
                int n = stdin == null ? -1 : stdin.read(chunk);
                sentAll = n < 0;
                byte[] head = ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN).put((byte) (sentAll ? 4 : 0))
                        .putInt(Math.max(n, 0)).array();
                if (n != 0) {
                    send(WRTE, id, remote, sentAll ? head : Bytes.join(head, Bytes.sub(chunk, 0, n)));
                    mayWrite = false;
                }
            }
            Message m = receive();
            if (m.arg1 != id) {  // the end of an earlier command
                continue;
            }
            if (m.command == OKAY) {
                remote = m.arg0;
                mayWrite = true;
            } else if (m.command == WRTE) {
                send(OKAY, id, remote, new byte[0]);
                pending = ByteBuffer.wrap(Bytes.join(rest(pending), m.data)).order(ByteOrder.LITTLE_ENDIAN);
                while (pending.remaining() >= 5 && pending.remaining() >= 5 + pending.getInt(pending.position() + 1)) {
                    int kind = pending.get();
                    byte[] data = new byte[pending.getInt()];
                    pending.get(data);
                    if (kind == 3) {
                        exit = data[0] & 0xff;
                    } else if (kind == 1 && out != null) {
                        out.write(data);
                    } else if (kind == 1 || kind == 2) {
                        text.write(data);
                    }
                }
            } else if (m.command == CLSE) {
                if (remote == 0) throw new H3Error("adbd refused to run a command.");
                send(CLSE, id, remote, new byte[0]);
                if (exit < 0) throw new IOException("a command ended without a result");
                return new Result(exit, new String(text.toByteArray(), StandardCharsets.UTF_8).trim());
            }
        }
    }

    public Result shell(String script) throws IOException {
        return shell(script, new ByteArrayInputStream(new byte[0]), null);
    }

    private static byte[] rest(ByteBuffer b) {
        byte[] out = new byte[b.remaining()];
        b.get(out);
        return out;
    }

    @Override
    public void close() throws IOException {
        socket.close();
    }

    public boolean isOpen() {
        return !socket.isClosed();
    }

    // ------------------------------------------------------------------ messages

    private static final class Message {
        int command;
        int arg0;
        int arg1;
        byte[] data;
    }

    private void send(int command, int arg0, int arg1, byte[] data) throws IOException {
        int sum = 0;
        for (byte b : data) sum += b & 0xff;
        byte[] head = ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN).putInt(command).putInt(arg0).putInt(arg1)
                .putInt(data.length).putInt(sum).putInt(~command).array();
        OutputStream o = socket.getOutputStream();
        o.write(head);
        if (data.length > 0) o.write(data);
        o.flush();
    }

    private Message receive() throws IOException {
        ByteBuffer b = ByteBuffer.wrap(Bytes.read(socket.getInputStream(), 24)).order(ByteOrder.LITTLE_ENDIAN);
        Message m = new Message();
        m.command = b.getInt();
        m.arg0 = b.getInt();
        m.arg1 = b.getInt();
        int size = b.getInt();
        b.getInt();
        if (b.getInt() != ~m.command || size < 0 || size > MAX) throw new IOException("not an adb message");
        m.data = Bytes.read(socket.getInputStream(), size);
        return m;
    }

    // ------------------------------------------------------------------ TLS

    private static SSLSocket tls(Socket plain, String host, int port, RsaKey key) throws IOException {
        try {
            SSLContext c = SSLContext.getInstance("TLSv1.3");
            c.init(new KeyManager[] {new OneKey(key)}, new TrustManager[] {new OwnHeadset()}, null);
            SSLSocket s = (SSLSocket) c.getSocketFactory().createSocket(plain, host, port, true);
            s.setEnabledProtocols(new String[] {"TLSv1.3"});
            s.startHandshake();
            return s;
        } catch (GeneralSecurityException e) {
            throw new H3Error("This headset can't make the encrypted connection: " + e.getMessage(), e);
        }
    }

    private static final class OneKey extends X509ExtendedKeyManager {
        private final RsaKey key;
        private final X509Certificate cert;

        OneKey(RsaKey key) throws GeneralSecurityException {
            this.key = key;
            cert = key.x509();
        }

        @Override
        public String[] getClientAliases(String type, Principal[] issuers) {
            return new String[] {"adb"};
        }

        @Override
        public String chooseClientAlias(String[] types, Principal[] issuers, Socket socket) {
            return "adb";
        }

        @Override
        public String chooseEngineClientAlias(String[] types, Principal[] issuers, SSLEngine engine) {
            return "adb";
        }

        @Override
        public String[] getServerAliases(String type, Principal[] issuers) {
            return null;
        }

        @Override
        public String chooseServerAlias(String type, Principal[] issuers, Socket socket) {
            return null;
        }

        @Override
        public X509Certificate[] getCertificateChain(String alias) {
            return new X509Certificate[] {cert};
        }

        @Override
        public PrivateKey getPrivateKey(String alias) {
            return key.key;
        }
    }

    /**
     * adbd's certificate is self-signed and adb accepts any too. This app only ever connects to 127.0.0.1, which never
     * leaves the headset (Work.HOST).
     */
    private static final class OwnHeadset extends X509ExtendedTrustManager {
        @Override
        public void checkClientTrusted(X509Certificate[] chain, String type) {
        }

        @Override
        public void checkClientTrusted(X509Certificate[] chain, String type, Socket socket) {
        }

        @Override
        public void checkClientTrusted(X509Certificate[] chain, String type, SSLEngine engine) {
        }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String type) {
        }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String type, Socket socket) {
        }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String type, SSLEngine engine) {
        }

        @Override
        public X509Certificate[] getAcceptedIssuers() {
            return new X509Certificate[0];
        }
    }
}
