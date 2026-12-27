"""ENC2: the stream cipher + integrity tag shared by the bundler (tools/bundle.py)
and the runtime loader (tools/hydrate.py), so both sides can never drift apart.

Format (ENC2):  "ENC2" + nonce[16] + ciphertext + hmac[32]
                ciphertext = stream-cipher(gzip(json))
                hmac       = SHA-256 HMAC over nonce + ciphertext (authenticity:
                             silent tampering with a bundle is now detectable)

Legacy formats, still accepted on read:
    ENCS:  "ENCS" + nonce[16] + ciphertext        (no integrity tag)
    gzip:  raw gzip body                          (pre-encryption bundles)

Key: BUNDLE_KEY env, else ./bundle.key, else the built-in default.
The cipher is SHA-256 based: no third-party dependencies, works anywhere.
Honest note: this is obfuscation, not a secret store — everything committed
to the repository is public. The HMAC at least makes tampering visible.
"""
import hashlib
import hmac
import os

DEFAULT_KEY = "unboundwave-bundle-v1"
MAGIC = b"ENC2"
LEGACY_MAGIC = b"ENCS"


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
    """plain bytes -> ENC2 body bytes"""
    nonce = os.urandom(16)
    ct = _xor(plain, key, nonce)
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return MAGIC + nonce + ct + tag


def decrypt(body, key, allow_legacy=None):
    """ENC2/ENCS body bytes -> plain bytes.

    ENC2 is the only format accepted by default: it is authenticated (HMAC), so a
    tampered or truncated bundle is refused instead of half-loaded. The older
    formats are read only when allow_legacy is set explicitly — that is for the
    one release that upgrades an existing install, never for normal operation.

    Honest note: the key is public (it ships in this repository), so the HMAC
    proves the bundle was not corrupted in transit or storage, not who built it.
    """
    if allow_legacy is None:
        allow_legacy = os.environ.get("BUNDLE_ALLOW_LEGACY", "") == "1"
    if body[:4] == MAGIC:
        nonce, rest = body[4:20], body[20:]
        ct, tag = rest[:-32], rest[-32:]
        want = hmac.new(key, nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, want):
            raise ValueError("bundle failed its ENC2 integrity check (HMAC mismatch)")
        return _xor(ct, key, nonce)
    if allow_legacy:
        if body[:4] == LEGACY_MAGIC:
            return _xor(body[4 + 16:], key, body[4:20])
        return body
    raise ValueError("bundle is not in the authenticated ENC2 format "
                     "(legacy formats need BUNDLE_ALLOW_LEGACY=1)")