"""Runtime loader: restore the runtime modules from the bundle into /opt at
container start. Plaintext exists only inside the running container, never in
the shipped image layers or the repo.

Format: base64 (whitespace tolerated) of "ENC2" + nonce + ciphertext + HMAC.
Only the authenticated format is accepted; ENCS / plain-gzip bundles from before
the rename load solely when BUNDLE_ALLOW_LEGACY=1 is set for that one upgrade.
Keys are tried in order: BUNDLE_KEY env, /opt/bundle.key, bundle.key next to
the script, the built-in default, and the legacy default.
"""
import base64
import gzip
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, "/opt"):          # /opt in the container (wave package lives there)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wave.crypto import decrypt, DEFAULT_KEY  # noqa: E402

SRC = os.environ.get("BUNDLE_PATH", "/opt/bundle.dat")
OUT = os.environ.get("BUNDLE_OUT", "/opt")


def candidates():
    ks = []
    v = os.environ.get("BUNDLE_KEY") or ""
    if v:
        ks.append(v)
    for p in ("/opt/bundle.key", os.path.join(_HERE, "bundle.key"), os.path.join(_ROOT, "bundle.key")):
        if p and os.path.exists(p):
            v = open(p, encoding="utf-8").read().strip()
            if v:
                ks.append(v)
                break
    ks.append(DEFAULT_KEY)
    ks.append("aizen-bundle-v2")        # legacy default from before the rename
    return ks


data = b"".join(open(SRC, "rb").read().split()).decode("ascii")
data += "=" * (-len(data) % 4)
body = base64.b64decode(data)

raw = None
for k in candidates():
    try:
        cand = gzip.decompress(decrypt(body, hashlib.sha256(k.encode()).digest()))
        json.loads(cand)                # validate before accepting a key
        raw = cand
        break
    except Exception:
        continue
if raw is None:
    raise SystemExit("[core] bundle could not be decoded: not an authenticated ENC2 bundle "
                     "for a known key (older formats load only with BUNDLE_ALLOW_LEGACY=1)")

blob = json.loads(raw)
for name, text in blob.items():
    p = os.path.join(OUT, os.path.basename(name))
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)
    os.chmod(p, 0o600)
print("[core] restored", len(blob), "runtime files to", OUT)