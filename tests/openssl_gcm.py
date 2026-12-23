"""AES-128-GCM through the OpenSSL that comes with Python (Python has no AES of its own). Only for the tests."""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from pathlib import Path

_lib = ctypes.CDLL(str(next(Path(sys.base_prefix, "DLLs").glob("libcrypto-*.dll")))) if os.name == "nt" else \
    ctypes.CDLL(ctypes.util.find_library("crypto"))
for _n in ("EVP_CIPHER_CTX_new", "EVP_aes_128_gcm"):
    getattr(_lib, _n).restype = ctypes.c_void_p


def gcm(key: bytes, nonce: bytes, data: bytes, decrypt: bool = False):
    """Encrypted data + tag, or the plain data (None when the tag is wrong)."""
    tag = b""
    if decrypt:
        data, tag = data[:-16], data[-16:]
    ctx = ctypes.c_void_p(_lib.EVP_CIPHER_CTX_new())
    out, n = ctypes.create_string_buffer(len(data) + 16), ctypes.c_int()
    way = 0 if decrypt else 1
    _lib.EVP_CipherInit_ex(ctx, ctypes.c_void_p(_lib.EVP_aes_128_gcm()), None, key, nonce, way)
    _lib.EVP_CipherUpdate(ctx, out, ctypes.byref(n), data, len(data))
    if decrypt:
        _lib.EVP_CIPHER_CTX_ctrl(ctx, 0x11, 16, ctypes.create_string_buffer(tag, 16))
    end = ctypes.create_string_buffer(16)
    good = _lib.EVP_CipherFinal_ex(ctx, end, ctypes.byref(n))
    if not decrypt:
        found = ctypes.create_string_buffer(16)
        _lib.EVP_CIPHER_CTX_ctrl(ctx, 0x10, 16, found)
        tag = found.raw
    _lib.EVP_CIPHER_CTX_free(ctx)
    return out.raw[:len(data)] + tag if good == 1 else None
