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
    # stripped like the key file below: a blank/whitespace env value is "not
    # set" (deploy panels pass it for unset vars) and must fall through to
    # the file/default instead of becoming the key itself, and surrounding
    # whitespace from a copy-paste must not silently change the key
    k = (os.environ.get(env_name) or "").strip()
    if not k:
        # a bytes/Path key_file: os.path.join(str, bytes) raised TypeError
        # when the first location missed, instead of trying the second
        key_file = os.fsdecode(os.fspath(key_file))
        for p in (key_file, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", key_file)):
            try:
                with open(p, encoding="utf-8") as fh:
                    k = fh.read().strip()
            except (OSError, UnicodeError):
                continue    # missing, a directory, unreadable, not UTF-8: try the next location
            if k:
                break
    return hashlib.sha256((k or DEFAULT_KEY).encode()).digest()


def _xor(data, key, nonce):
    # bytes-like key/nonce/data (bytearray/memoryview) must not change the
    # result or raise on concatenation: bytearray key + bytes nonce did
    data, key, nonce = bytes(data), bytes(key), bytes(nonce)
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
    # a memoryview/bytearray body sliced/compares unlike bytes (a memoryview
    # ENC2 bundle was refused as "not ENC2"); normalise bytes-like input,
    # refuse anything else instead of returning it as legacy plaintext
    if not isinstance(body, (bytes, bytearray, memoryview)):
        raise ValueError("bundle body is not bytes")
    body, key = bytes(body), bytes(key)
    if body[:4] == MAGIC:
        if len(body) < 4 + 16 + 32:
            raise ValueError("bundle is truncated (shorter than an ENC2 header + tag)")
        nonce, rest = body[4:20], body[20:]
        ct, tag = rest[:-32], rest[-32:]
        want = hmac.new(key, nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, want):
            raise ValueError("bundle failed its ENC2 integrity check (HMAC mismatch)")
        return _xor(ct, key, nonce)
    if allow_legacy:
        if body[:4] == LEGACY_MAGIC:
            if len(body) < 4 + 16:
                # a truncated ENCS body used to "decrypt" to b"" with a short
                # nonce instead of being refused as damaged
                raise ValueError("bundle is truncated (shorter than an ENCS header)")
            return _xor(body[4 + 16:], key, body[4:20])
        return body
    raise ValueError("bundle is not in the authenticated ENC2 format "
                     "(legacy formats need BUNDLE_ALLOW_LEGACY=1)")

def write_private(path, data, mode=0o600):
    """Write a secret file so that it is never readable by anyone else, even for
    the instant between creation and the final rename.

    The old pattern was `open(path, "w")` then `chmod`: on a world-readable
    directory that leaves a window where the file exists with the default mode
    (0666 & ~umask). Here the temporary file is created with the final mode through
    O_CREAT|O_EXCL, written, fsynced and renamed over the target.
    """
    import os as _os
    import secrets as _secrets
    # str(b"/run/wave/x") is "b'/run/wave/x'" — a bytes path silently wrote
    # the secret into a relative directory literally named "b'" instead
    p = _os.fsdecode(_os.fspath(path))
    d = _os.path.dirname(p) or "."
    _os.makedirs(d, exist_ok=True)
    # A predictable "<path>.tmp" could be pre-created (a directory, or a symlink
    # raced in after the old unlink) to make every secret write fail. Use a
    # random suffix with O_EXCL instead: no pre-planted name can block or
    # redirect the write, and concurrent writers do not clobber each other.
    fd = tmp = None
    for _ in range(16):
        tmp = f"{p}.tmp-{_secrets.token_hex(6)}"
        try:
            fd = _os.open(tmp, _os.O_WRONLY | _os.O_CREAT | _os.O_EXCL, mode)
            break
        except FileExistsError:
            continue
    if fd is None:
        raise FileExistsError(f"could not create a temporary file next to {p}")
    try:
        with _os.fdopen(fd, "wb") as f:
            # bytes-like must go out verbatim: str(bytearray(b"x")) would
            # write the repr "bytearray(b'x')" as the secret
            f.write(bytes(data) if isinstance(data, (bytes, bytearray, memoryview))
                    else str(data).encode())
            f.flush()
            _os.fsync(f.fileno())
        _os.chmod(tmp, mode)
        _os.replace(tmp, p)
        # fsync the directory too, or a crash can lose the rename itself and
        # resurrect the previous secret (or none) despite the file fsync
        try:
            dfd = _os.open(d, _os.O_RDONLY)
            try:
                _os.fsync(dfd)
            finally:
                _os.close(dfd)
        except OSError:
            pass
    except BaseException:
        # BaseException, not Exception: a KeyboardInterrupt/SystemExit
        # mid-write otherwise left the secret sitting in the tmp file
        try:
            _os.unlink(tmp)
        except OSError:
            pass
        raise
    return p
