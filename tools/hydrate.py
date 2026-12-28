"""Runtime loader: restore the runtime modules from the bundle into /opt at
container start. Plaintext exists only inside the running container, never in
the shipped image layers or the repo.

Format: base64 (whitespace tolerated) of "ENC2" + nonce + ciphertext + HMAC.
Only the authenticated format is accepted; ENCS / plain-gzip bundles from before
the rename load solely when BUNDLE_ALLOW_LEGACY=1 is set for that one upgrade.

Keys are tried in order: BUNDLE_KEY env, /opt/bundle.key, bundle.key next to the
script, the built-in default, and the legacy default — but ONLY the built-in ones
while no explicit key is configured. A deployment that sets its own BUNDLE_KEY
must not be silently openable with the key that ships in this repository.
"""
import base64
import gzip
import hashlib
import io
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, "/opt"):          # /opt in the container (wave package lives there)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wave.crypto import decrypt, DEFAULT_KEY  # noqa: E402

SRC = os.environ.get("BUNDLE_PATH", "/opt/bundle.dat")
OUT = os.environ.get("BUNDLE_OUT", "/opt")

# a bundle is a handful of text files; anything bigger is an attack or a mistake
MAX_BUNDLE = int(os.environ.get("BUNDLE_MAX_BYTES") or 4 * 1024 * 1024)     # 4 MB base64
MAX_PLAIN = int(os.environ.get("BUNDLE_MAX_PLAIN") or 8 * 1024 * 1024)      # 8 MB after gunzip
# only these names may be restored; a name with a slash or a dot-dot could write
# outside OUT, which is exactly what the loader must never allow
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def candidates():
    """(key, is_explicit) pairs, in the order they are tried."""
    out = []
    v = os.environ.get("BUNDLE_KEY") or ""
    if v:
        out.append((v, True))
    for p in ("/opt/bundle.key", os.path.join(_HERE, "bundle.key"), os.path.join(_ROOT, "bundle.key")):
        if p and os.path.exists(p):
            v = open(p, encoding="utf-8").read().strip()
            if v:
                out.append((v, True))
                break
    explicit = any(e for _, e in out)
    if not explicit:
        # the public defaults are only a fallback for an image built without a key.
        # Once a key is configured, they are NOT tried: otherwise the key that ships
        # in the repository would open every install, which defeats the point.
        out.append((DEFAULT_KEY, False))
        out.append(("aizen-bundle-v2", False))
    return out


def gunzip_limited(data, limit):
    """gzip.decompress with a ceiling: a small compressed body can expand to
    gigabytes (a zip bomb), and the loader runs as the container's first process."""
    d = gzip.GzipFile(fileobj=io.BytesIO(data))
    out = bytearray()
    while True:
        chunk = d.read(1 << 20)
        if not chunk:
            break
        out += chunk
        if len(out) > limit:
            raise ValueError(f"bundle expands past {limit} bytes")
    return bytes(out)


def write_private(path, text):
    """Write one restored file: final mode from the first byte, atomic rename.

    The parent directory is created first. Only docker-compose mounts a tmpfs at
    /opt/wave/_gen; a plain `docker run` (and Railway, which does not use this
    compose file) has no such mount, so without this mkdir the very first write
    raised ENOENT and the container crash-looped. Creating it here makes the
    loader work under both, and on a read-only rootfs the mkdir fails loudly
    instead of the write failing with a less obvious message.
    """
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def main():
    try:
        size = os.path.getsize(SRC)
    except OSError as e:
        raise SystemExit(f"[core] bundle not readable at {SRC}: {e}")
    if size > MAX_BUNDLE:
        raise SystemExit(f"[core] bundle is {size} bytes (limit {MAX_BUNDLE}) — refusing to load it")

    data = b"".join(open(SRC, "rb").read().split()).decode("ascii", "ignore")
    if len(data) > MAX_BUNDLE:
        raise SystemExit("[core] bundle body is larger than the limit after base64 — refusing")
    data += "=" * (-len(data) % 4)
    try:
        body = base64.b64decode(data)
    except Exception as e:
        raise SystemExit(f"[core] bundle is not valid base64: {e}")

    raw = None
    for k, _explicit in candidates():
        try:
            plain = gunzip_limited(decrypt(body, hashlib.sha256(k.encode()).digest()), MAX_PLAIN)
            cand = json.loads(plain)                 # validate before accepting a key
            if isinstance(cand, dict) and cand:
                raw = cand
                break
        except Exception:
            continue
    if raw is None:
        raise SystemExit("[core] bundle could not be decoded: not an authenticated ENC2 bundle "
                         "for a configured key (older formats load only with BUNDLE_ALLOW_LEGACY=1)")

    # refuse the whole blob before writing anything: a half-restored runtime is worse
    # than a clear failure
    bad = [n for n in raw if not NAME_RE.match(n) or n in (".", "..")]
    if bad:
        raise SystemExit(f"[core] bundle names files this loader will not write: {bad[:3]}")

    out_real = os.path.realpath(OUT)
    todo = []
    for name in raw:
        p = os.path.join(OUT, name)
        if os.path.realpath(os.path.dirname(p)) != out_real:
            raise SystemExit(f"[core] refusing to write outside {OUT}: {name!r}")
        if not isinstance(raw[name], str):
            raise SystemExit(f"[core] bundle entry {name!r} is not text")
        todo.append((p, raw[name]))

    for p, text in todo:
        write_private(p, text)
    print(f"[core] restored {len(todo)} runtime files to {OUT}")


if __name__ == "__main__":
    main()