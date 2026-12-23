"""A pretend adbd with "Wireless debugging", for the tests of the headset app.

It talks TLS through the OpenSSL that Python itself uses, so the app's own pairing code is checked against a real TLS
library. test_app.py also points Google's real adb at it, which shows that this stand-in speaks the real protocol.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.util
import hashlib
import hmac
import os
import secrets
import socket
import struct
import sys
import threading
from pathlib import Path

from openssl_gcm import gcm
from h3loader import signing

_p, _i, _s = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t


def _load(name: str):
    if os.name == "nt":
        found = next(Path(sys.base_prefix, "DLLs").glob(f"lib{name}-*.dll"))
        return ctypes.CDLL(str(found))
    return ctypes.CDLL(ctypes.util.find_library(name))


_crypto, _ssl = _load("crypto"), _load("ssl")


def _fn(lib, name, res, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = res, args
    return f


VERIFY = ctypes.CFUNCTYPE(_i, _i, _p)
_method = _fn(_ssl, "TLS_server_method", _p)
_ctx_new = _fn(_ssl, "SSL_CTX_new", _p, _p)
_ctx_cert = _fn(_ssl, "SSL_CTX_use_certificate_ASN1", _i, _p, _i, ctypes.c_char_p)
_ctx_key = _fn(_ssl, "SSL_CTX_use_PrivateKey_ASN1", _i, _i, _p, ctypes.c_char_p, ctypes.c_long)
_ctx_verify = _fn(_ssl, "SSL_CTX_set_verify", None, _p, _i, VERIFY)
_ctx_ctrl = _fn(_ssl, "SSL_CTX_ctrl", ctypes.c_long, _p, _i, ctypes.c_long, _p)
_new = _fn(_ssl, "SSL_new", _p, _p)
_set_fd = _fn(_ssl, "SSL_set_fd", _i, _p, _i)
_accept = _fn(_ssl, "SSL_accept", _i, _p)
_read = _fn(_ssl, "SSL_read", _i, _p, _p, _i)
_write = _fn(_ssl, "SSL_write", _i, _p, ctypes.c_char_p, _i)
_export = _fn(_ssl, "SSL_export_keying_material", _i, _p, ctypes.c_char_p, _s, ctypes.c_char_p, _s, _p, _s, _i)
_current = _fn(_crypto, "X509_STORE_CTX_get0_cert", _p, _p)
_i2d = _fn(_crypto, "i2d_X509", _i, _p, ctypes.POINTER(ctypes.c_void_p))

KEY = signing.Key.create()


def modulus(cert: bytes) -> int:
    """The RSA modulus in a DER certificate."""
    tbs = signing._items(signing._read(signing._read(cert)[1])[1])
    bits = signing._items(tbs[6])[1]
    return int.from_bytes(signing._items(signing._read(bits[1:])[1])[0], "big")


class Tls:
    def __init__(self, sock: socket.socket, allowed=lambda cert: True):
        self.sock = sock
        k = KEY
        ctx = _ctx_new(_method())
        der = signing._der(0x30, *[signing._int(v) for v in (0, k.n, k.e, k.d, k.p, k.q, k.d % (k.p - 1), k.d % (k.q - 1),
                                                             pow(k.q, -1, k.p))])
        assert _ctx_cert(ctx, len(k.cert), k.cert) == 1 and _ctx_key(6, ctx, der, len(der)) == 1
        _ctx_ctrl(ctx, 123, 0x0304, None)  # TLS 1.3 at least, as adbd has it

        def check(_ok, store):
            buf = ctypes.c_void_p()
            n = _i2d(_current(store), ctypes.byref(buf))
            return 1 if allowed(ctypes.string_at(buf, n)) else 0
        self.keep = VERIFY(check)
        _ctx_verify(ctx, 3, self.keep)  # the client must send a certificate
        self.ssl = _new(ctx)
        _set_fd(self.ssl, sock.fileno())
        if _accept(self.ssl) != 1:
            raise ConnectionError("TLS handshake failed")

    def recv(self, n: int) -> bytes:
        buf = ctypes.create_string_buffer(n)
        got = _read(self.ssl, buf, n)
        return buf.raw[:got] if got > 0 else b""

    def sendall(self, data: bytes) -> None:
        if data and _write(self.ssl, data, len(data)) != len(data):
            raise ConnectionError("TLS write failed")

    def export(self, label: bytes, n: int) -> bytes:
        buf = ctypes.create_string_buffer(n)
        assert _export(self.ssl, buf, n, label, len(label), None, 0, 0) == 1
        return buf.raw


def exactly(s, n: int) -> bytes:
    out = b""
    while len(out) < n:
        part = s.recv(n - len(out))
        if not part:
            raise ConnectionError("closed")
        out += part
    return out


# ------------------------------------------------------------------ SPAKE2, the server's side (BoringSSL's spake25519.c)

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, P) % P


def decode(b: bytes):
    y = int.from_bytes(b, "little") & (1 << 255) - 1
    xx = (y * y - 1) * pow(D * y * y + 1, -1, P) % P
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P:
        x = x * pow(2, (P - 1) // 4, P) % P
    if (x * x - xx) % P:
        raise ValueError("not on the curve")
    return (P - x if x % 2 != b[31] >> 7 else x), y


def add(a, b):
    t = D * a[0] * b[0] * a[1] * b[1] % P
    return (a[0] * b[1] + b[0] * a[1]) * pow(1 + t, -1, P) % P, (a[1] * b[1] + a[0] * b[0]) * pow(1 - t, -1, P) % P


def mul(p, n: int):
    out = (0, 1)
    while n:
        if n & 1:
            out = add(out, p)
        p, n = add(p, p), n >> 1
    return out


def encode(p) -> bytes:
    return (p[1] | (p[0] & 1) << 255).to_bytes(32, "little")


def generate(seed: bytes):
    """How BoringSSL made its two constants."""
    v = hashlib.sha256(seed).digest()
    while True:
        try:
            if int.from_bytes(v, "little") & (1 << 255) - 1 < P:
                return decode(v)
        except ValueError:
            pass
        v = hashlib.sha256(v).digest()


M = generate(b"edwards25519 point generation seed (M)")
N = generate(b"edwards25519 point generation seed (N)")
B = decode(bytes.fromhex("58" + "66" * 31))
CLIENT, SERVER = b"adb pair client\0", b"adb pair server\0"


class Adbd:
    """Two ports, like a headset: .pair_port (with a 6-digit .code) and .port. run(script, stdin) -> (exit, output)."""

    def __init__(self, run):
        self.run = run
        self.code = "123456"
        self.known: set[int] = set()
        self.names: list[str] = []
        self.commands: list[str] = []
        self.errors: list[str] = []
        self.drop_when = lambda script: False
        self.pair_port, self.port = self._listen(self._pair), self._listen(self._serve)

    def _listen(self, handler) -> int:
        s = socket.create_server(("127.0.0.1", 0))

        def loop():
            while True:
                c, _ = s.accept()
                threading.Thread(target=self._guard, args=(handler, c), daemon=True).start()
        threading.Thread(target=loop, daemon=True).start()
        return s.getsockname()[1]

    def _guard(self, handler, c):
        try:
            handler(c)
        except (OSError, ValueError, struct.error) as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            c.close()

    # -------------------------------------------------------------- pairing

    def _pair(self, c) -> None:
        t = Tls(c)

        def receive(kind: int) -> bytes:
            version, got, size = struct.unpack(">BBI", exactly(t, 6))
            if (version, got) != (1, kind) or size > 16384:
                raise ValueError("bad pairing header")
            return exactly(t, size)

        def send(kind: int, data: bytes) -> None:
            t.sendall(struct.pack(">BBI", 1, kind, len(data)) + data)

        digest = hashlib.sha512(self.code.encode() + t.export(b"adb-label\0", 64)).digest()
        w = int.from_bytes(digest, "little") % L
        for bit in range(3):
            if w >> bit & 1:
                w += L << bit
        secret = secrets.randbelow(L) * 8
        mine = encode(add(mul(B, secret), mul(N, w)))
        theirs = receive(0)
        send(0, mine)
        x, y = mul(M, w)
        shared = encode(mul(add(decode(theirs), (P - x, y)), secret))
        h = hashlib.sha512()
        for part in (CLIENT, SERVER, theirs, mine, shared, digest):
            h.update(struct.pack("<Q", len(part)) + part)
        prk = hmac.digest(bytes(32), h.digest(), "sha256")
        key = hmac.digest(prk, b"adb pairing_auth aes-128-gcm key\1", "sha256")[:16]
        info = gcm(key, bytes(12), receive(1), decrypt=True)
        if info is None:
            raise ValueError("wrong code")
        blob, name = info[1:info.index(b"\0", 1)].split(b" ", 1)  # what follows is left over memory
        raw = base64.b64decode(blob)
        words, n0inv = struct.unpack_from("<II", raw)
        n = int.from_bytes(raw[8:264], "little")
        if (words, len(raw), struct.unpack_from("<I", raw, 520)[0]) != (64, 524, 65537) or n * n0inv % 2**32 != 2**32 - 1 \
                or int.from_bytes(raw[264:520], "little") != pow(2, 4096, n):
            raise ValueError("bad public key")
        self.known.add(n)
        self.names.append(name.decode())
        send(1, gcm(key, bytes(12), (b"\1" + b"fake-guid").ljust(8192, b"\0")))

    # -------------------------------------------------------------- the connection

    def _serve(self, s) -> None:
        def send(cmd: bytes, a: int, b: int, data: bytes = b"") -> None:
            magic = struct.unpack("<I", cmd)[0] ^ 0xFFFFFFFF
            s.sendall(struct.pack("<4sIIIII", cmd, a, b, len(data), sum(data) & 0xFFFFFFFF, magic) + data)

        def receive():
            cmd, a, b, size, _, magic = struct.unpack("<4sIIIII", exactly(s, 24))
            if magic != struct.unpack("<I", cmd)[0] ^ 0xFFFFFFFF:
                raise ValueError("bad magic")
            return cmd, a, b, exactly(s, size)

        raw = s
        if receive()[0] != b"CNXN":
            raise ValueError("no CNXN")
        send(b"STLS", 0x01000000, 0)
        if receive()[0] != b"STLS":
            raise ValueError("no STLS")
        s = Tls(raw, lambda cert: modulus(cert) in self.known)
        send(b"CNXN", 0x01000001, 1 << 20, b"device::ro.product.name=fake;ro.product.model=Quest 3;"
                                          b"ro.product.device=fake;features=shell_v2,cmd")
        ids = 100
        while True:
            cmd, theirs, _, data = receive()
            if cmd != b"OPEN":
                continue
            ids += 1
            service, script = data.rstrip(b"\0").decode().split(":", 1)
            if not service.startswith("shell,v2"):
                send(b"CLSE", 0, theirs)
                continue
            send(b"OKAY", ids, theirs)
            packets, stdin = b"", b""
            while True:
                cmd, _, _, data = receive()
                if cmd != b"WRTE":
                    continue
                send(b"OKAY", ids, theirs)
                packets += data
                done = False
                while len(packets) >= 5 and len(packets) >= 5 + struct.unpack_from("<I", packets, 1)[0]:
                    kind, size = struct.unpack_from("<BI", packets)
                    stdin += packets[5:5 + size] if kind == 0 else b""
                    done |= kind == 4
                    packets = packets[5 + size:]
                if done:
                    break
            self.commands.append(script)
            if self.drop_when(script):
                raise ConnectionError("Wi-Fi went away")
            code, output = self.run(script, stdin)
            for at in range(0, len(output), 200000):
                part = output[at:at + 200000]
                # split over two messages, so that packets don't line up with them
                packet = struct.pack("<BI", 1, len(part)) + part
                for piece in (packet[:len(packet) // 2], packet[len(packet) // 2:]):
                    send(b"WRTE", ids, theirs, piece)
                    while receive()[0] != b"OKAY":
                        pass
            send(b"WRTE", ids, theirs, struct.pack("<BIB", 3, 1, code & 0xFF))
            while receive()[0] != b"OKAY":
                pass
            send(b"CLSE", ids, theirs)
