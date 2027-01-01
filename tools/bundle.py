"""Build-time bundler: fold the runtime modules into one encrypted file.

The image build runs this against runtime/ (see the Dockerfile builder stage),
so the bundle can never drift from the sources — there is no committed
artifact to forget to rebuild.

Format and cipher: wave/crypto.py (ENC2 = SHA-256 stream cipher + HMAC tag).
Key: BUNDLE_KEY env, else ./bundle.key, else the built-in default.

Run: python3 tools/bundle.py [runtime_dir] [out_dir]
"""
import base64
import gzip
import json
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in ("/opt", _ROOT):          # _ROOT first: a stray /opt/wave on the build
    if _p not in sys.path:          # host must not shadow this repo's crypto
        sys.path.insert(0, _p)

from wave.crypto import encrypt, key_from  # noqa: E402

FILES = ["runtime.json", "anchor.json", "runtime_build.py", "route_sync.py", "watchdog.py", "boot.sh", "nginx.tpl"]
if len(sys.argv) > 3:
    raise SystemExit("usage: python3 tools/bundle.py [runtime_dir] [out_dir]")
SRC = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BUNDLE_SRC", os.path.join(_ROOT, "runtime"))
OUT = sys.argv[2] if len(sys.argv) > 2 else _ROOT
if not OUT:
    raise SystemExit("bundle output directory is empty")
if os.path.isfile(OUT):
    raise SystemExit(f"bundle output is a file, not a directory: {OUT}")

if not os.path.isdir(SRC):
    raise SystemExit(f"bundle source directory not found: {SRC}")
# drift guard: a new runtime file that is not listed would silently not ship.
# Every entry counts, not just regular files/directories: a broken symlink or
# a FIFO with a runtime name used to slip past the guard unnoticed.
_extra = sorted(f for f in os.listdir(SRC)
                if f not in FILES and not f.startswith(("_", ".")))
if _extra:
    raise SystemExit(f"runtime files not in bundle FILES (add them or rename with _ prefix): {_extra}")
_missing = [f for f in FILES if not os.path.isfile(os.path.join(SRC, f))]
if _missing:
    raise SystemExit(f"bundle source files missing in {SRC}: {_missing}")
blob = {}
for _f in FILES:
    with open(os.path.join(SRC, _f), encoding="utf-8") as _fh:
        blob[_f] = _fh.read()
# A bundle.key that exists but is empty/unreadable is a configured key that
# lost its value: key_from() would silently fall through to the public
# default and ship a bundle anyone can open, while the operator believes
# their key is in force. hydrate.py refuses the same shape at load time;
# refuse it here too, at build time. (No key file at all is the documented
# public-key build and stays allowed.) The env check is on the STRIPPED
# value, matching key_from(): a whitespace-only BUNDLE_KEY ("  " from a
# deploy panel) is "not set" there and falls through to bundle.key/default,
# so testing the raw value let it bypass this guard entirely — an empty
# bundle.key next to it shipped a public-key bundle without a word.
if not (os.environ.get("BUNDLE_KEY") or "").strip():
    for _p in ("bundle.key", os.path.join(_ROOT, "bundle.key")):
        if os.path.lexists(_p):
            try:
                with open(_p, encoding="utf-8") as _fh:
                    _k = _fh.read().strip()
            except (OSError, UnicodeError) as _e:
                raise SystemExit(f"bundle key file {_p} is not readable: {_e}")
            if not _k:
                raise SystemExit(f"bundle key file {_p} is empty")
            break
raw = gzip.compress(json.dumps(blob, ensure_ascii=False).encode("utf-8"), 9, mtime=0)
body = encrypt(raw, key_from())
enc = base64.b64encode(body).decode("ascii")
wrapped = "\n".join(enc[i:i + 76] for i in range(0, len(enc), 76)) + "\n"

out = os.path.join(OUT, "bundle.dat")
os.makedirs(OUT, exist_ok=True)   # the Dockerfile builder passes /src/out, which does not exist yet
# atomic write (temp file in the same directory + os.replace): writing
# bundle.dat in place truncated the previous good bundle first, so a
# failure or kill mid-write left a corrupt bundle where a working one was
fd, _tmp = tempfile.mkstemp(dir=OUT, prefix=".bundle-", suffix=".tmp")
try:
    os.fchmod(fd, 0o644)   # mkstemp is 0600; bundle.dat was world-readable before
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(wrapped)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(_tmp, out)
except BaseException:
    try:
        os.unlink(_tmp)
    except OSError:
        pass
    raise
print(f"bundled {len(FILES)} files -> {out} ({len(wrapped)} bytes, ENC2)")