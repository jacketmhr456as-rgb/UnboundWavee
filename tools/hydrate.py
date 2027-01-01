"""Runtime loader: restore the runtime modules from the bundle into /opt at
container start. Plaintext exists only inside the running container, never in
the shipped image layers or the repo.

Format: base64 (whitespace tolerated) of "ENC2" + nonce + ciphertext + HMAC.
Only the authenticated format is accepted; ENCS / plain-gzip bundles from before
the rename load solely when BUNDLE_ALLOW_LEGACY=1 is set for that one upgrade.

Keys are tried in order: BUNDLE_KEY env, /opt/bundle.key, bundle.key next to the
script, and the built-in default — but ONLY the built-in one while no explicit
key is configured. A deployment that sets its own BUNDLE_KEY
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
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in ("/opt", _ROOT):          # _ROOT first when run from the repo; in the
    if _p not in sys.path:          # container _ROOT is / and /opt/wave is found
        sys.path.insert(0, _p)

from wave.crypto import decrypt, DEFAULT_KEY  # noqa: E402

SRC = os.environ.get("BUNDLE_PATH", "/opt/bundle.dat")
OUT = os.environ.get("BUNDLE_OUT", "/opt")

# a bundle is a handful of text files; anything bigger is an attack or a mistake
def _limit(name, default):
    try:
        v = int(os.environ.get(name) or default)
    except ValueError:
        raise SystemExit(f"[core] {name} must be a number")
    if v <= 0:
        raise SystemExit(f"[core] {name} must be positive")
    return v


MAX_BUNDLE = _limit("BUNDLE_MAX_BYTES", 4 * 1024 * 1024)     # 4 MB base64
MAX_PLAIN = _limit("BUNDLE_MAX_PLAIN", 8 * 1024 * 1024)      # 8 MB after gunzip
# only these names may be restored; a name with a slash or a dot-dot could write
# outside OUT, which is exactly what the loader must never allow
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def candidates():
    """(key, is_explicit) pairs, in the order they are tried."""
    out = []
    # stripped, exactly as the builder's key_from() strips it: a key pasted
    # with surrounding whitespace built a bundle this loader then could not
    # open (it hashed the unstripped value), and a whitespace-only value
    # counted as an explicit key here while the builder treated it as
    # unset — suppressing the public-default fallback for a public bundle
    v = (os.environ.get("BUNDLE_KEY") or "").strip()
    if v:
        out.append((v, True))
    for p in ("/opt/bundle.key", os.path.join(_HERE, "bundle.key"), os.path.join(_ROOT, "bundle.key")):
        # lexists, not exists: a dangling symlink is a configured key that
        # lost its target, and silently falling through to the public
        # default would hide exactly that
        if p and os.path.lexists(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    v = fh.read().strip()
            except (OSError, UnicodeError) as e:
                # a broken key file is fatal only when it is the sole
                # explicit source: with BUNDLE_KEY set, the env key is
                # already a candidate and the public default is never
                # tried, so a stray empty/unreadable file must not stop
                # a boot that has a working key
                if out:
                    break
                raise SystemExit(f"[core] bundle key file {p} is not readable: {e}")
            if not v:
                # an empty key file is a configured key that lost its value;
                # silently falling back to the public default would hide it
                if out:
                    break
                raise SystemExit(f"[core] bundle key file {p} is empty")
            out.append((v, True))
            break
    explicit = any(e for _, e in out)
    if not explicit:
        # the public defaults are only a fallback for an image built without a key.
        # Once a key is configured, they are NOT tried: otherwise the key that ships
        # in the repository would open every install, which defeats the point.
        out.append((DEFAULT_KEY, False))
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


def stage_private(path, text):
    """Write one restored file to a temp file next to its target; return the
    temp path. The caller renames it into place (os.replace) once EVERY file
    is staged, so a failure while writing (disk full, read-only mount)
    leaves the previous runtime untouched instead of half new, half old.

    The parent directory is created first. Only docker-compose mounts a tmpfs at
    /opt/wave/_gen; a plain `docker run` (and Railway, which does not use this
    compose file) has no such mount, so without this mkdir the very first write
    raised ENOENT and the container crash-looped. Creating it here makes the
    loader work under both, and on a read-only rootfs the mkdir fails loudly
    instead of the write failing with a less obvious message.
    """
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, mode=0o755, exist_ok=True)
    # unpredictable temp name, O_EXCL: a pre-planted symlink at a fixed
    # path + ".tmp" must not redirect the write
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".hydrate-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return tmp


def write_private(path, text):
    """Write one restored file: final mode from the first byte, atomic rename."""
    tmp = stage_private(path, text)
    try:
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main():
    if not OUT:
        # BUNDLE_OUT="" used to write the runtime into the current directory
        raise SystemExit("[core] bundle output directory is empty (BUNDLE_OUT)")
    if os.path.isfile(OUT):
        raise SystemExit(f"[core] bundle output is a file, not a directory: {OUT}")
    # read at most MAX_BUNDLE+1 bytes: getsize-then-read-all trusted the
    # size a moment ago and loaded an unbounded file into memory first
    try:
        with open(SRC, "rb") as fh:
            blob = fh.read(MAX_BUNDLE + 1)
    except OSError as e:
        raise SystemExit(f"[core] bundle not readable at {SRC}: {e}")
    if len(blob) > MAX_BUNDLE:
        raise SystemExit(f"[core] bundle is over {MAX_BUNDLE} bytes (limit {MAX_BUNDLE}) — refusing to load it")

    data = b"".join(blob.split()).decode("ascii", "ignore")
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

    for p, _text in todo:   # preflight: no half-restored runtime
        if os.path.isdir(p):
            raise SystemExit(f"[core] bundle target is a directory: {p}")
    # stage EVERY file before renaming ANY: writing file by file meant a
    # failure partway (disk full on file 5 of 7) left a mixed old/new
    # runtime that the next boot would try to run. Now the renames — the
    # only step that touches live files — happen after every write has
    # already succeeded, and a staging failure cleans up its temp files.
    staged = []
    try:
        for p, text in todo:
            staged.append((stage_private(p, text), p))
        for tmp, p in staged:
            os.replace(tmp, p)
    except BaseException:
        for tmp, _p in staged:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise
    print(f"[core] restored {len(todo)} runtime files to {OUT}")


if __name__ == "__main__":
    main()