"""APK Signature Scheme v2 in plain Python: the signing key, signing, and checking a signature.

This is the scheme the store APK itself uses; Android 7 and newer accept it on its own.
Format: https://source.android.com/docs/security/features/apksigning/v2
The key is a 2048-bit RSA key made on this PC with the operating system's random numbers. It only has to prove
that two patched APKs come from the same PC, so that a newer one can be installed over an older one.
"""
from __future__ import annotations

import base64
import hashlib
import mmap
import os
import secrets
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from . import H3Error

MAGIC = b"APK Sig Block 42"
V2_ID = 0x7109871A
RSA_PKCS1_SHA256 = 0x0103
CHUNK = 1 << 20
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
OID_RSA = bytes.fromhex("06092a864886f70d010101")
OID_SHA256_RSA = bytes.fromhex("06092a864886f70d01010b")
OID_CN = bytes.fromhex("0603550403")
SMALL_PRIMES = [p for p in range(3, 2000, 2) if all(p % d for d in range(3, int(p ** 0.5) + 1, 2))]


# ---------------------------------------------------------------- DER

def _der(tag: int, *parts: bytes) -> bytes:
    body = b"".join(parts)
    n = len(body)
    if n < 0x80:
        return bytes([tag, n]) + body
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(raw)]) + raw + body


def _int(n: int) -> bytes:
    return _der(0x02, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def _read(data: bytes, pos: int = 0) -> tuple[int, bytes, int]:
    """(tag, content, end) of the DER value at pos."""
    tag, n = data[pos], data[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(data[pos:pos + k], "big")
        pos += k
    if pos + n > len(data):
        raise ValueError("truncated DER")
    return tag, data[pos:pos + n], pos + n


def _items(data: bytes) -> list[bytes]:
    out, pos = [], 0
    while pos < len(data):
        _, content, pos = _read(data, pos)
        out.append(content)
    return out


# ---------------------------------------------------------------- RSA key

def _is_prime(n: int) -> bool:
    if any(n % p == 0 for p in SMALL_PRIMES):
        return False
    d, s = n - 1, 0
    while d % 2 == 0:
        d, s = d // 2, s + 1
    for _ in range(40):
        x = pow(secrets.randbelow(n - 3) + 2, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int, e: int) -> int:
    while True:
        n = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if n % e != 1 and _is_prime(n):
            return n


@dataclass
class Key:
    n: int
    e: int
    d: int
    p: int
    q: int
    cert: bytes

    @classmethod
    def create(cls) -> "Key":
        e = 65537
        p = _prime(1024, e)
        q = _prime(1024, e)
        while abs(p - q).bit_length() < 1000:
            q = _prime(1024, e)
        key = cls(p * q, e, pow(e, -1, (p - 1) * (q - 1)), p, q, b"")
        key.cert = key._certificate()
        return key

    @property
    def public(self) -> bytes:
        """SubjectPublicKeyInfo"""
        return _der(0x30, _der(0x30, OID_RSA, b"\x05\x00"),
                    _der(0x03, b"\0", _der(0x30, _int(self.n), _int(self.e))))

    def _certificate(self) -> bytes:
        name = _der(0x30, _der(0x31, _der(0x30, OID_CN, _der(0x0C, b"H3Loader local key"))))
        now = time.time()
        dates = [_der(0x18, time.strftime("%Y%m%d%H%M%SZ", time.gmtime(t)).encode())
                 if time.gmtime(t).tm_year >= 2050 else
                 _der(0x17, time.strftime("%y%m%d%H%M%SZ", time.gmtime(t)).encode())
                 for t in (now - 86400, now + 40 * 365.25 * 86400)]
        alg = _der(0x30, OID_SHA256_RSA, b"\x05\x00")
        tbs = _der(0x30, _der(0xA0, _int(2)), _int(secrets.randbits(63) | 1), alg, name, _der(0x30, *dates),
                   name, self.public)
        return _der(0x30, tbs, alg, _der(0x03, b"\0", self.sign(tbs)))

    def sign(self, data: bytes) -> bytes:
        size = (self.n.bit_length() + 7) // 8
        m = int.from_bytes(_pkcs1(data, size), "big")
        a, b = pow(m, self.d % (self.p - 1), self.p), pow(m, self.d % (self.q - 1), self.q)
        s = b + self.q * ((a - b) * pow(self.q, -1, self.p) % self.p)
        if pow(s, self.e, self.n) != m:
            raise H3Error("The signing key is damaged.")
        return s.to_bytes(size, "big")

    def save(self, path: Path) -> None:
        private = _der(0x30, _int(0), _int(self.n), _int(self.e), _int(self.d), _int(self.p), _int(self.q),
                       _int(self.d % (self.p - 1)), _int(self.d % (self.q - 1)), _int(pow(self.q, -1, self.p)))
        pkcs8 = _der(0x30, _int(0), _der(0x30, OID_RSA, b"\x05\x00"), _der(0x04, private))
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(_pem("PRIVATE KEY", pkcs8) + _pem("CERTIFICATE", self.cert))

    @classmethod
    def load(cls, path: Path) -> "Key":
        try:
            blocks = _unpem(path.read_text("ascii"))
            info = _items(_read(blocks["PRIVATE KEY"])[1])
            nums = [int.from_bytes(v, "big") for v in _items(_read(info[2])[1])]
            key = cls(nums[1], nums[2], nums[3], nums[4], nums[5], blocks["CERTIFICATE"])
            if key.p * key.q != key.n:
                raise ValueError("bad key")
            return key
        except (KeyError, IndexError, ValueError) as exc:
            raise H3Error(f"The signing key {path} can't be read ({exc}). Put your copy of it back, or move it away "
                          "to make a new key (the patched game must then be uninstalled once).") from exc


def load_or_create_key(path: Path) -> tuple[Key, bool]:
    if path.is_file():
        return Key.load(path), False
    key = Key.create()
    key.save(path)
    return key, True


def _pem(label: str, der: bytes) -> bytes:
    b = base64.b64encode(der)
    lines = b"\n".join(b[i:i + 64] for i in range(0, len(b), 64))
    return b"-----BEGIN %s-----\n%s\n-----END %s-----\n" % (label.encode(), lines, label.encode())


def _unpem(text: str) -> dict[str, bytes]:
    out = {}
    for part in text.split("-----BEGIN ")[1:]:
        label, rest = part.split("-----", 1)
        out[label] = base64.b64decode(rest.split("-----END", 1)[0])
    return out


def _pkcs1(data: bytes, size: int) -> bytes:
    t = SHA256_PREFIX + hashlib.sha256(data).digest()
    return b"\0\1" + b"\xff" * (size - len(t) - 3) + b"\0" + t


# ---------------------------------------------------------------- APK Signature Scheme v2

def _lp(*parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack("<I", len(body)) + body


def _split(data: bytes) -> list[bytes]:
    """The 32-bit length-prefixed values in data."""
    out, pos = [], 0
    while pos < len(data):
        n = struct.unpack_from("<I", data, pos)[0]
        if pos + 4 + n > len(data):
            raise ValueError("truncated signature block")
        out.append(data[pos + 4:pos + 4 + n])
        pos += 4 + n
    return out


def _find_eocd(data) -> int:
    pos = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if pos < 0:
        raise H3Error("This file is not a complete APK.")
    return pos


def _digest(data, contents_end: int, cd: int, eocd: int) -> bytes:
    end = bytearray(data[eocd:])
    struct.pack_into("<I", end, 16, contents_end)  # signed as if the signature block weren't there
    view = memoryview(data)
    digests = []
    try:
        for start, stop, part in ((0, contents_end, view), (cd, eocd, view), (0, len(end), memoryview(end))):
            for p in range(start, stop, CHUNK):
                piece = part[p:min(p + CHUNK, stop)]
                h = hashlib.sha256(b"\xa5" + struct.pack("<I", len(piece)))
                h.update(piece)
                piece.release()
                digests.append(h.digest())
    finally:
        view.release()
    return hashlib.sha256(b"\x5a" + struct.pack("<I", len(digests)) + b"".join(digests)).digest()


def sign_apk(path: Path, key: Key) -> None:
    """Adds the v2 signature block to an unsigned, aligned APK (in place)."""
    with open(path, "r+b") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            eocd = _find_eocd(data)
            cd = struct.unpack_from("<I", data, eocd + 16)[0]
            digest = _digest(data, cd, cd, eocd)
            tail, end = data[cd:eocd], bytearray(data[eocd:])
        signed = (_lp(_lp(struct.pack("<I", RSA_PKCS1_SHA256), _lp(digest))) + _lp(_lp(key.cert)) + _lp())
        signature = _lp(struct.pack("<I", RSA_PKCS1_SHA256), _lp(key.sign(signed)))
        value = _lp(_lp(_lp(signed), _lp(signature), _lp(key.public)))
        pair = struct.pack("<QI", len(value) + 4, V2_ID) + value
        size = struct.pack("<Q", len(pair) + 24)
        block = size + pair + size + MAGIC
        struct.pack_into("<I", end, 16, cd + len(block))
        f.seek(cd)
        f.write(block + tail + end)


def verify_apk(path: Path) -> str:
    """Checks the v2 signature over the whole file. Returns the signer certificate's SHA-256."""
    bad = H3Error(f"{path.name}: the APK's signature is missing or doesn't match. The file is damaged or was changed.")
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            eocd = _find_eocd(data)
            cd = struct.unpack_from("<I", data, eocd + 16)[0]
            if data[cd - 16:cd] != MAGIC:
                raise bad
            size = struct.unpack_from("<Q", data, cd - 24)[0]
            start = cd - size - 8
            if start < 0 or struct.unpack_from("<Q", data, start)[0] != size:
                raise bad
            pos, value = start + 8, None
            while pos < cd - 24:
                n, ident = struct.unpack_from("<QI", data, pos)
                if ident == V2_ID:
                    value = data[pos + 12:pos + 8 + n]
                pos += 8 + n
            if value is None:
                raise bad
            signers = _split(_split(value)[0])
            if len(signers) != 1:
                raise bad
            signed, signatures, public = _split(signers[0])
            digests, certs = _split(signed)[:2]
            want = {struct.unpack_from("<I", d)[0]: _split(d[4:])[0] for d in _split(digests)}
            sigs = {struct.unpack_from("<I", s)[0]: _split(s[4:])[0] for s in _split(signatures)}
            cert = _split(certs)[0]
            spki = _items(_read(public)[1])
            n, e = (int.from_bytes(v, "big") for v in _items(_read(spki[1][1:])[1]))
            width = (n.bit_length() + 7) // 8
            opened = pow(int.from_bytes(sigs[RSA_PKCS1_SHA256], "big"), e, n).to_bytes(width, "big")
            if opened != _pkcs1(signed, width) or public not in cert:
                raise bad
            if _digest(data, start, cd, eocd) != want[RSA_PKCS1_SHA256]:
                raise bad
            return hashlib.sha256(cert).hexdigest()
    except (ValueError, KeyError, IndexError, struct.error, OverflowError) as exc:
        raise bad from exc
