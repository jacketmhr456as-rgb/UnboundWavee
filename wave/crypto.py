"""ENCS: the stream cipher shared by the bundler (tools/bundle.py) and the
runtime loader (tools/hydrate.py), so both sides can never drift apart.

Format:  "ENCS" + nonce[16] + stream(body)
         body = gzip(json)
Key:     BUNDLE_KEY env, else ./bundle.key, else the built-in default.
The keystream is SHA-256 based: no third-party dependencies, works anywhere.
"""
import hashlib
import os

DEFAULT_KEY = "unboundwave-bundle-v1"


def key_from(env_name="BUNDLE_KEY", key_file="bundle.key"):
    k = os.environ.get(env_name) or ""
    if not k:
        for p in (key_file, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", key_file)):
            if os.path.exists(p):
                k = open(p, encoding="utf-8").read().strip()
                break
    return hashlib.sha256((k or DEFAULT_KEY).encode()).digest()


def _xor(data, key, nonce):
    out = bytearray(len(data))
    for i in range(0, len(data), 32):
        ks = hashlib.sha256(key + nonce + (i // 32).to_bytes(4, "big")).digest()
        chunk = data[i:i + 32]
        for j, b in enumerate(chunk):
            out[i + j] = b ^ ks[j]
    return bytes(out)


def encrypt(plain, key):
    """plain bytes -> ENCS body bytes"""
    nonce = os.urandom(16)
    return b"ENCS" + nonce + _xor(plain, key, nonce)


def decrypt(body, key):
    """ENCS body bytes -> plain bytes (also accepts a raw legacy gzip body)"""
    if body[:4] == b"ENCS":
        return _xor(body[4 + 16:], key, body[4:20])
    return body