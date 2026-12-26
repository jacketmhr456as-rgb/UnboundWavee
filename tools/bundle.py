"""Build-time bundler: fold the runtime modules into one encrypted file and
split it into zero-padded parts for the repo (the Dockerfile rejoins them).

Format: base64("ENCS" + nonce[16] + stream-cipher(body)) where body = gzip(json).
The stream cipher is SHA-256 based (no third-party deps, works anywhere) and
lives in wave/crypto.py, shared with the runtime loader so the two sides can
never drift apart.

Key: BUNDLE_KEY env, else ./bundle.key, else the built-in default.

Run: python3 tools/bundle.py [runtime_dir] [out_dir]
"""
import base64
import gzip
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, "/opt"):          # /opt in the container (wave package lives there)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wave.crypto import encrypt, key_from  # noqa: E402

FILES = ["runtime.json", "anchor.json", "runtime_build.py", "route_sync.py", "watchdog.py", "boot.sh", "nginx.tpl"]
SRC = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BUNDLE_SRC", os.path.join(_ROOT, "runtime"))
OUT = sys.argv[2] if len(sys.argv) > 2 else _ROOT

blob = {f: open(os.path.join(SRC, f), encoding="utf-8").read() for f in FILES}
raw = gzip.compress(json.dumps(blob, ensure_ascii=False).encode("utf-8"), 9, mtime=0)
body = encrypt(raw, key_from())
enc = base64.b64encode(body).decode("ascii")
wrapped = ("\n".join(enc[i:i + 76] for i in range(0, len(enc), 76)) + "\n").encode("ascii")

# zero-padded part names so `ls | sort` reassembles them in order for any count
STEP = 5900
n = 0
for i in range(0, len(wrapped), STEP):
    with open(os.path.join(OUT, f"bundle.dat.{n:02d}"), "wb") as fh:
        fh.write(wrapped[i:i + STEP])
    n += 1
print(f"bundled {len(FILES)} files -> {n} parts in {OUT} (encrypted)")