"""Per-install identity — made once, kept in the volume forever.

Derives everything an outside observer cannot guess:
  - config paths that look like the endpoints of a normal web app
  - a secret panel path + a cookie key (without the cookie the panel, its API
    and its assets answer with the website's own 404)
  - a random subscription path
  - which persona this install shows (wave/personas.py), so two installs never
    share the same fingerprint

Prints shell "export" lines for runtime/boot.sh and writes
/run/wave/identity.json for the Python helpers.

Old volumes (wave_path / existing database / AIZEN_* files) keep their config
paths, subscription path and inbound tag, so every config already given to
users keeps working. Only the panel moves to a secret path.
"""
import json
import os
import re
import secrets
import shlex
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wave.config import wave_env  # noqa: E402
from wave.personas import PERSONAS  # noqa: E402

D = wave_env("DATA_DIR", "/var/lib/marzban")
F = D + "/wave_identity.json"
RUN_DIR = wave_env("RUN_DIR", "/run/wave")
RUN = RUN_DIR + "/identity.json"

# only to recognize volumes made by older versions
LEGACY_TAG = "آیزن | 𝗔𝗜𝗭𝗘𝗡"
NEW_TAG = "AIZEN CORE"
TAG = "Core"                          # the inbound tag shown in the panel
SITES = len(PERSONAS)
_PERSONA_KEYS = {p["id"].lower(): i for i, p in enumerate(PERSONAS)}
_PERSONA_KEYS.update({p["name"].lower(): i for i, p in enumerate(PERSONAS)})
PATH_RE = re.compile(r"^/[A-Za-z0-9/_-]{3,120}$")
# The console is documented as a long secret path; a three-character one is
# guessable in a handful of requests, so a configured panel path gets its own,
# stricter rule. The pool below always produces something far longer than 12.
PANEL_RE = re.compile(r"^/[A-Za-z0-9/_-]{12,120}$")

# Per-install variety pools: two installs never share the same URL structure, so
# a probe (or two deployments) sees two different products instead of one
# obvious template.
API_PREFIXES = ["/api/v2/telemetry", "/realtime/v1", "/v2/realtime", "/api/v2/rt",
                "/api/v1/data", "/api/v2/feed", "/live/v1"]
PANEL_PREFIXES = ["/admin", "/console", "/manage", "/panel", "/dashboard", "/portal", "/control"]
SUB_PREFIXES = ["d", "s", "sub", "get", "link", "my"]


def h(n):
    return secrets.token_hex(n)


def fresh():
    legacy_id = ""
    try:
        legacy_id = re.sub(r"[^A-Za-z0-9-]", "", open(D + "/wave_path").read())
    except Exception:
        try:
            legacy_id = re.sub(r"[^A-Za-z0-9-]", "", open(D + "/aizen_path").read())
        except Exception:
            pass
    legacy = bool(legacy_id) or os.path.exists(D + "/db.sqlite3")
    # Random panel path per install: two servers never share the same console
    # address. The prefix is picked per install from a pool, so it reads as an
    # ordinary admin route and blends with the site. WAVE_PANEL_PATH (per
    # deployment) and WAVE_PANEL_PATH_DEFAULT (force a fixed built-in default)
    # still override it.
    env_panel = (wave_env("PANEL_PATH_DEFAULT") or "").strip()
    panel = env_panel if (env_panel and PANEL_RE.match(env_panel)) else f"{secrets.choice(PANEL_PREFIXES)}/{h(16)}"
    cfg = {
        "version": 2,
        "panel": panel,
        # Two halves: the key that signs gate cookies and a separate gateway half.
        # The cookie carries both; nginx compares the whole string, so neither half
        # alone opens the console and a leaked one does not replay the other.
        "key": h(24),
        "sig": h(24),
        "site": secrets.randbelow(SITES),
    }
    if legacy:
        b = "/cdn/" + (legacy_id if 8 <= len(legacy_id) <= 64 else "wave")
        cfg.update(legacy=True, sub="sub", tag=TAG,
                   core=b, v=b + "/v", m=b + "/m", t=b + "/t", u=b + "/u", x=b + "/x", s=b + "/s")
    else:
        # each config gets its own long random id (a UUID, 122 random bits)
        # under a telemetry-style API prefix: it looks like a normal realtime
        # web app endpoint and can never be guessed or scanned. The prefix is
        # also picked per install, so two deployments never share the same URL
        # shape.
        u = lambda: str(uuid.uuid4())
        api = secrets.choice(API_PREFIXES)
        cfg.update(legacy=False, sub=f"{secrets.choice(SUB_PREFIXES)}/{h(6)}", tag=TAG,
                   core=f"{api}/stream/{u()}", v=f"{api}/socket/{u()}", m=f"{api}/events/{u()}",
                   t=f"{api}/ingest/{u()}", u=f"{api}/control/{u()}", x=f"{api}/batch/{u()}",
                   s=f"{api}/sync/{u()}")
    return cfg


def valid(c):
    try:
        keys = ("panel", "core", "v", "m", "t", "u", "x", "s")
        if not PANEL_RE.match(c["panel"]):
            return False
        if not all(PATH_RE.match(c[k]) for k in keys if k != "panel"):
            return False
        if len({c[k] for k in keys}) != len(keys):
            return False
        # `sig` is optional on read: an identity written before the two-part cookie
        # has only `key`. It is minted on load (see the migration below) and the
        # key is kept, so an upgraded install does not invalidate what it handed out.
        if "sig" in c and not re.fullmatch(r"[a-f0-9]{32,64}", c["sig"]):
            return False
        if not isinstance(c.get("site", 0), int) or isinstance(c.get("site"), bool):
            return False
        if not isinstance(c.get("legacy", False), bool):
            return False
        if not isinstance(c.get("version", 2), int):
            return False
        return (bool(re.fullmatch(r"[a-f0-9]{32,64}", c["key"]))
                and bool(re.fullmatch(r"[A-Za-z0-9/_-]{3,64}", c["sub"]))
                and isinstance(c.get("tag"), str) and bool(c.get("tag")))
    except Exception:
        return False


def load(path):
    try:
        c = json.load(open(path))
        return c if valid(c) else None
    except Exception:
        return None


# --- load or create (with a backup copy: a damaged file never changes paths) ---
_legacy = (D + "/aizen.json", D + "/aizen.json.bak")   # identity file from before the rename
cfg = load(F)
if cfg is None and os.path.exists(F):
    print("[wave] saved identity is damaged -> trying the backup copy", file=sys.stderr)
    try:
        os.replace(F, F + ".broken")
    except Exception:
        pass
if cfg is None:
    cfg = load(F + ".bak")
    if cfg is not None:
        print("[wave] identity restored from the backup copy", file=sys.stderr)
if cfg is None:
    for _lf in _legacy:
        cfg = load(_lf)
        if cfg is not None:
            print("[wave] identity restored from the legacy file", file=sys.stderr)
            break
made = cfg is None
if made:
    cfg = fresh()
changed = False
if cfg.get("tag") in (LEGACY_TAG, NEW_TAG):          # old brand names -> neutral tag
    cfg["tag"] = TAG
    changed = True
if not re.fullmatch(r"[a-f0-9]{32,64}", cfg.get("sig", "")):
    # an install from before the two-part cookie keeps its key (existing links stay
    # valid) and gets a fresh gateway half, so the cookie it hands out is new
    cfg["sig"] = h(24)
    changed = True
# optional persona override from the environment (persona id or name)
_pkey = (wave_env("PERSONA") or "").strip().lower()
if _pkey and _pkey not in _PERSONA_KEYS:
    # a typo used to be dropped in silence, which looks exactly like "the override
    # does not work"; say which value was ignored and what the valid ones are
    print(f"[wave] WARNING: WAVE_PERSONA='{_pkey}' is not a known persona -> ignored "
          f"(valid: {', '.join(sorted(_PERSONA_KEYS))})", file=sys.stderr)
elif _pkey in _PERSONA_KEYS and cfg.get("site") != _PERSONA_KEYS[_pkey]:
    cfg["site"] = _PERSONA_KEYS[_pkey]
    changed = True
if made or changed or not os.path.exists(F) or not os.path.exists(F + ".bak"):
    try:
        os.makedirs(D, exist_ok=True)
        for dst in (F, F + ".bak"):
            tmp = dst + ".tmp"
            with open(tmp, "w") as f:
                json.dump(cfg, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, dst)
    except Exception as e:
        print(f"[wave] WARNING: could not save identity ({e}); it changes on every restart until the volume works", file=sys.stderr)

# --- optional overrides from the environment (never stored) ---
sub_env = (wave_env("SUB_PATH") or os.environ.get("XRAY_SUBSCRIPTION_PATH") or "").strip("/")
if sub_env and re.fullmatch(r"[A-Za-z0-9/_-]{3,64}", sub_env):
    cfg["sub"] = sub_env
pan_env = (wave_env("PANEL_PATH") or "").rstrip("/")
if pan_env and PANEL_RE.match(pan_env):
    cfg["panel"] = pan_env

# The runtime copy is a convenience for the helpers; it must not be a requirement.
# Importing this module (a test, a tool, a read-only checkout) should never fail or
# leave a file behind just because /run is not writable.
try:
    os.makedirs(RUN_DIR, exist_ok=True)
    tmp = RUN + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, RUN)
except Exception as e:                       # noqa: BLE001 - the exports below still work
    print(f"[wave] note: runtime copy not written ({e})", file=sys.stderr)

# --- shell exports for boot.sh ---
persona = PERSONAS[cfg["site"] % SITES]
env = {
    "WAVE_PANEL": cfg["panel"],
    "WAVE_KEY": f'{cfg["key"]}{cfg["sig"]}',
    "WAVE_SUB": cfg["sub"],
    "WAVE_TAG": cfg["tag"],
    "WAVE_SITE": str(cfg["site"]),
    "WAVE_SITE_NAME": persona["name"],
    "WAVE_LEGACY": "1" if cfg.get("legacy") else "0",
}
for k in ("core", "v", "m", "t", "u", "x", "s"):
    env["WAVE_P_" + k.upper()] = cfg[k]
for k, v in env.items():
    print(f"export {k}={shlex.quote(v)}")