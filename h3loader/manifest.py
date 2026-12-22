"""Reads and edits the compiled (binary AXML) AndroidManifest.xml.

H3VR2MP's voice chat needs android.permission.RECORD_AUDIO, which the store APK doesn't declare. add_permissions()
copies the manifest's own <uses-permission android:name="android.permission.INTERNET"/> element, changes only the
name string and inserts the copy right after it. The new string goes at the end of the string pool, past the
resource map, which only covers attribute names.
"""
from __future__ import annotations

import struct

RES_XML = 0x0003
STRING_POOL = 0x0001
START_ELEMENT = 0x0102
END_ELEMENT = 0x0103
UTF8_FLAG = 0x100
TYPE_STRING = 0x03
NO_INDEX = 0xFFFFFFFF


class _Pool:
    def __init__(self, data: bytes, off: int):
        (self.type, self.header_size, self.size, self.count, self.style_count, self.flags,
         self.strings_start, self.styles_start) = struct.unpack_from("<HHIIIIII", data, off)
        if self.type != STRING_POOL:
            raise ValueError("no string pool after the XML header")
        self.off = off
        self.utf8 = bool(self.flags & UTF8_FLAG)
        self.header = data[off:off + self.header_size]
        p = off + self.header_size
        self.offsets = list(struct.unpack_from(f"<{self.count}I", data, p))
        self.style_offsets = list(struct.unpack_from(f"<{self.style_count}I", data, p + 4 * self.count))
        end = off + self.size
        s0 = off + self.strings_start
        s1 = off + self.styles_start if self.style_count else end
        self.string_data = data[s0:s1]
        self.style_data = data[s1:end] if self.style_count else b""
        self.strings = [self._read(o) for o in self.offsets]

    def _read(self, o: int) -> str:
        d = self.string_data
        if self.utf8:
            def length(i: int) -> tuple[int, int]:
                n = d[i]
                return ((n & 0x7F) << 8 | d[i + 1], i + 2) if n & 0x80 else (n, i + 1)
            _, i = length(o)          # length in UTF-16 units
            nbytes, i = length(i)     # length in bytes
            return d[i:i + nbytes].decode("utf-8", "replace")
        n = struct.unpack_from("<H", d, o)[0]
        i = o + 2
        if n & 0x8000:
            n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", d, i)[0]
            i += 2
        return d[i:i + 2 * n].decode("utf-16-le", "replace")

    def add(self, s: str) -> int:
        """Appends a string; returns its index."""
        data = bytearray(self.string_data)
        o = len(data)
        if self.utf8:
            raw = s.encode("utf-8")
            def enc(n: int) -> bytes:
                return bytes([n]) if n < 0x80 else bytes([0x80 | (n >> 8), n & 0xFF])
            data += enc(len(s.encode("utf-16-le")) // 2) + enc(len(raw)) + raw + b"\0"
        else:
            raw = s.encode("utf-16-le")
            data += struct.pack("<H", len(raw) // 2) + raw + b"\0\0"
        while len(data) % 4:
            data += b"\0"
        self.string_data = bytes(data)
        self.offsets.append(o)
        self.strings.append(s)
        self.count += 1
        return self.count - 1

    def build(self) -> bytes:
        offsets = struct.pack(f"<{self.count}I", *self.offsets) + struct.pack(f"<{self.style_count}I", *self.style_offsets)
        strings_start = self.header_size + len(offsets)
        styles_start = strings_start + len(self.string_data) if self.style_count else 0
        size = strings_start + len(self.string_data) + len(self.style_data)
        head = struct.pack("<HHIIIIII", STRING_POOL, self.header_size, size, self.count, self.style_count, self.flags,
                           strings_start, styles_start) + self.header[28:]
        return head + offsets + self.string_data + self.style_data


def _chunks(data: bytes, start: int):
    """(offset, type, size) of each chunk after the string pool."""
    p = start
    while p + 8 <= len(data):
        ctype, _, size = struct.unpack_from("<HHI", data, p)
        if size < 8:
            raise ValueError(f"bad chunk at {p}")
        yield p, ctype, size
        p += size


def _attr_string(data: bytes, p: int, pool: _Pool, name: str) -> tuple[int, int] | None:
    """(offset of the attribute, its string index) of attribute `name` on the START_ELEMENT at p."""
    header_size = struct.unpack_from("<H", data, p + 2)[0]
    ext = p + header_size
    attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, ext + 8)
    for i in range(attr_count):
        a = ext + attr_start + i * attr_size
        _, aname, raw = struct.unpack_from("<III", data, a)
        if aname < pool.count and pool.strings[aname] == name and raw != NO_INDEX:
            return a, raw
    return None


def permissions(manifest: bytes) -> list[str]:
    """Every <uses-permission android:name> in the manifest."""
    if struct.unpack_from("<H", manifest, 0)[0] != RES_XML:
        raise ValueError("not a binary AndroidManifest.xml")
    pool = _Pool(manifest, 8)
    out = []
    for p, ctype, _ in _chunks(manifest, 8 + pool.size):
        if ctype != START_ELEMENT:
            continue
        name = struct.unpack_from("<I", manifest, p + struct.unpack_from("<H", manifest, p + 2)[0] + 4)[0]
        if pool.strings[name] == "uses-permission":
            a = _attr_string(manifest, p, pool, "name")
            if a:
                out.append(pool.strings[a[1]])
    return out


def add_permissions(manifest: bytes, wanted: list[str]) -> bytes:
    """The manifest with each permission in `wanted` declared (unchanged if they all are)."""
    have = permissions(manifest)
    missing = [w for w in wanted if w not in have]
    if not missing:
        return manifest
    pool = _Pool(manifest, 8)
    body_start = 8 + pool.size
    # the template: the first <uses-permission android:name="..."/> start + end element pair
    template = None
    for p, ctype, size in _chunks(manifest, body_start):
        if ctype != START_ELEMENT:
            continue
        hs = struct.unpack_from("<H", manifest, p + 2)[0]
        name = struct.unpack_from("<I", manifest, p + hs + 4)[0]
        if pool.strings[name] != "uses-permission":
            continue
        a = _attr_string(manifest, p, pool, "name")
        q = p + size
        if a and struct.unpack_from("<H", manifest, q)[0] == END_ELEMENT:
            end_size = struct.unpack_from("<I", manifest, q + 4)[0]
            template = (p, size, a[0] - p, q + end_size)
            break
    if template is None:
        raise ValueError("no <uses-permission> element to copy")
    p, size, attr_rel, insert_at = template
    element = manifest[p:insert_at]
    added = b""
    for perm in missing:
        idx = pool.add(perm)
        e = bytearray(element)
        struct.pack_into("<I", e, attr_rel + 8, idx)                        # rawValue
        struct.pack_into("<HBBI", e, attr_rel + 12, 8, 0, TYPE_STRING, idx)  # typedValue
        added += bytes(e)
    new_pool = pool.build()
    body = manifest[body_start:insert_at] + added + manifest[insert_at:]
    out = bytearray(manifest[:8] + new_pool + body)
    struct.pack_into("<I", out, 4, len(out))
    result = bytes(out)
    got = permissions(result)
    for perm in wanted:
        if perm not in got:
            raise ValueError(f"adding {perm} failed")
    if [g for g in got if g not in wanted] != [h for h in have if h not in wanted]:
        raise ValueError("the other permissions changed")
    return result


def attributes(manifest: bytes, element: str) -> dict[str, object]:
    """Attributes of the first <element>: a string for string values, the raw 32-bit number for the rest."""
    if struct.unpack_from("<H", manifest, 0)[0] != RES_XML:
        raise ValueError("not a binary AndroidManifest.xml")
    pool = _Pool(manifest, 8)
    for p, ctype, _ in _chunks(manifest, 8 + pool.size):
        if ctype != START_ELEMENT:
            continue
        ext = p + struct.unpack_from("<H", manifest, p + 2)[0]
        if pool.strings[struct.unpack_from("<I", manifest, ext + 4)[0]] != element:
            continue
        start, size, count = struct.unpack_from("<HHH", manifest, ext + 8)
        out: dict[str, object] = {}
        for i in range(count):
            a = ext + start + i * size
            name = struct.unpack_from("<I", manifest, a + 4)[0]
            kind, value = struct.unpack_from("<BI", manifest, a + 15)
            out[pool.strings[name]] = pool.strings[value] if kind == TYPE_STRING else value
        return out
    return {}
