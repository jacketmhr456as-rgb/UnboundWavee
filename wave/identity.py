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

Old volumes (wave_path / existing database) keep their config
paths, subscription path and inbound tag, so every config already given to
users keeps working. Only the panel moves to a secret path.
"""
import json
import os
import re
import secrets
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wave.config import wave_env  # noqa: E402
from wave.personas import PERSONAS  # noqa: E402
from wave import linkpath  # noqa: E402
from wave import webprofile  # noqa: E402
from wave import transport as _transport  # noqa: E402
from wave import healing as _healing  # noqa: E402
from wave import adminshape as _adminshape  # noqa: E402

D = wave_env("DATA_DIR", "/var/lib/marzban")
F = D + "/wave_identity.json"
RUN_DIR = wave_env("RUN_DIR", "/run/wave")
RUN = RUN_DIR + "/identity.json"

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
# obvious template. The config paths themselves come from wave/linkpath.py.
PANEL_PREFIXES = ["/admin", "/console", "/manage", "/panel", "/dashboard", "/portal", "/control"]
SUB_PREFIXES = ["d", "s", "sub", "get", "link", "my"]


def h(n):
    return secrets.token_hex(n)


def fresh():
    legacy_id = ""
    try:
        legacy_id = re.sub(r"[^A-Za-z0-9-]", "", open(D + "/wave_path").read())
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
        # per-deploy web-edge fingerprint: the security header set (HSTS max-age,
        # CSP directives, Permissions-Policy features, X-Frame-Options) and the
        # VPS TLS policy. Same shape every restart, new for every deploy.
        "web": webprofile.fresh(),
        # per-deploy WS / HTTPUpgrade transport shape (wave/transport.py)
        "transport": _transport.fresh(),
        # per-deploy self-healing policy (wave/healing.py)
        "healing": _healing.fresh(),
        # per-deploy admin/console shape (wave/adminshape.py)
        "admin": _adminshape.fresh(),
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
        # one fresh shape per deployment (wave/linkpath.py): the URL family,
        # the prefix, the leaf words, the id format and the depth are all drawn
        # anew, so no two deployments share a URL pattern at all. A scanner
        # that learns one install's shape learns nothing about the next one.
        shape = linkpath.fresh_shape()
        cfg["shape"] = shape["fingerprint"]
        cfg.update(legacy=False, sub=f"{secrets.choice(SUB_PREFIXES)}/{h(6)}", tag=TAG,
                   **shape["paths"])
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
        if "shape" in c and not re.fullmatch(r"[a-z0-9]+:[a-z0-9]+", str(c["shape"])):
            return False
        if "web" in c:
            h = (c["web"] or {}).get("headers") or {}
            t = (c["web"] or {}).get("tls") or {}
            ad = (c.get("admin") or {}).get("admin") or {}
            if ad and not (ad.get("prefix", "").startswith("/") and len(ad["prefix"]) >= 2
                           and ad.get("depth") in (1, 2)
                           and ad.get("cookie_name", "").isidentifier()
                           and ad.get("same_site") in ("Strict", "Lax")
                           and isinstance(ad.get("login_rate"), int) and 4 <= ad["login_rate"] <= 60
                           and ad.get("cookie_max_age") in (21600, 43200, 86400)):
                return False
            hl = (c.get("healing") or {}).get("healing") or {}
            if hl and not (isinstance(hl.get("backup_every"), int) and 3600 <= hl["backup_every"] <= 604800
                           and isinstance(hl.get("backup_keep"), int) and 3 <= hl["backup_keep"] <= 30
                           and isinstance(hl.get("ram_limit"), int) and 80 <= hl["ram_limit"] <= 99
                           and isinstance(hl.get("xray_cooldown"), int) and 30 <= hl["xray_cooldown"] <= 600
                           and isinstance(hl.get("deep_every"), int) and 2 <= hl["deep_every"] <= 8):
                return False
            tr = c.get("transport") or {}
            if isinstance(tr.get("transport"), dict):
                tr = tr["transport"]   # identity written by the double-nesting bug
            if tr and not (isinstance(tr.get("ws_heartbeat"), int) and 10 <= tr["ws_heartbeat"] <= 120
                           and re.fullmatch(r"\d{1,5}-\d{1,5}", str(tr.get("ws_padding", "")))
                           and isinstance(tr.get("ws_keepalive"), dict)
                           and isinstance(tr.get("httpupgrade_reuse"), dict)):
                return False
            tm = (c["web"] or {}).get("timing") or {}
            if tm and not (isinstance(tm.get("median_ms"), int) and 20 <= tm["median_ms"] <= 120
                           and isinstance(tm.get("sigma"), (int, float)) and 0.2 <= tm["sigma"] <= 0.8
                           and isinstance(tm.get("burst_every"), int) and 3 <= tm["burst_every"] <= 12):
                return False
            if not (re.fullmatch(r"max-age=\d+; includeSubDomains(; preload)?", str(h.get("hsts", "")))
                    and isinstance(h.get("csp", ""), str) and h.get("csp")
                    and not re.search(r'["$\n\r{}]', h["csp"])
                    and h.get("xfo") in ("SAMEORIGIN", "DENY")
                    and isinstance(h.get("permissions", ""), str) and h.get("permissions")
                    and not re.search(r'["$\n\r{}]', h["permissions"])
                    and t.get("protocols") in ("h1 h2", "h1 h2 h3")
                    and t.get("key_type") in ("p256", "p384")
                    and t.get("min_version", "tls1.2") in ("tls1.2", "tls1.3")):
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
made = cfg is None
if made:
    cfg = fresh()
changed = False
if not isinstance(cfg.get("web"), dict) or not (cfg["web"].get("headers") or {}).get("hsts"):
    cfg["web"] = webprofile.fresh()
    changed = True
elif not isinstance(cfg["web"].get("timing"), dict):
    cfg["web"]["timing"] = webprofile.timing()
    changed = True
if isinstance(cfg.get("transport"), dict) and isinstance(cfg["transport"].get("transport"), dict):
    cfg["transport"] = cfg["transport"]["transport"]
    changed = True
if not isinstance(cfg.get("transport"), dict):
    cfg["transport"] = _transport.fresh()
    changed = True
if not isinstance(cfg.get("healing"), dict):
    cfg["healing"] = _healing.fresh()
    changed = True
if not isinstance(cfg.get("admin"), dict):
    cfg["admin"] = _adminshape.fresh()
    changed = True
# ROTATE=1 (a deploy-time variable): mint a brand-new URL shape for this boot.
# The old paths are kept in wave_identity.rotated-<n>.json so the previous links
# can still be matched by the nginx legacy route, while every new subscription
# uses the fresh shape.
if str(os.environ.get("ROTATE", "")).strip() in ("1", "true", "yes") and not made:
    try:
        import glob as _glob
        prev = sorted(_glob.glob(F + ".rotated-*"))
        _dst = f"{F}.rotated-{len(prev) + 1}"
        _fd = os.open(_dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(_fd, "w") as _f:
            json.dump(cfg, _f, indent=1)
        for _old in sorted(_glob.glob(F + ".rotated-*"))[:-3]:
            try:
                os.remove(_old)
            except Exception:
                pass
    except Exception:
        pass
    _shape = linkpath.fresh_shape(previous_fingerprint=cfg.get("shape"))
    cfg.update(_shape["paths"])
    cfg["shape"] = _shape["fingerprint"]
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
    # the transport shape the runtime helpers read (runtime_build.py, route_sync.py)
    tmp2 = RUN_DIR + "/transport.json.tmp"
    with open(tmp2, "w") as f:
        json.dump(cfg.get("transport") or {}, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp2, 0o600)
    os.replace(tmp2, RUN_DIR + "/transport.json")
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
    "WAVE_PATH_SHAPE": cfg.get("shape", ""),
    "WAVE_HSTS": (cfg.get("web") or {}).get("headers", {}).get("hsts", "max-age=31536000; includeSubDomains"),
    "WAVE_CSP": (cfg.get("web") or {}).get("headers", {}).get("csp", ""),
    "WAVE_XFO": (cfg.get("web") or {}).get("headers", {}).get("xfo", "SAMEORIGIN"),
    "WAVE_PERMISSIONS": (cfg.get("web") or {}).get("headers", {}).get("permissions", ""),
    "WAVE_TLS_PROTOCOLS": (cfg.get("web") or {}).get("tls", {}).get("protocols", "h1 h2"),
    "WAVE_TLS_KEYTYPE": (cfg.get("web") or {}).get("tls", {}).get("key_type", "p256"),
    "WAVE_TLS_MIN": (cfg.get("web") or {}).get("tls", {}).get("min_version", "tls1.2"),
    "WAVE_API_LATENCY_MS": str((cfg.get("web") or {}).get("timing", {}).get("median_ms", 55)),
    "WAVE_API_SIGMA": str((cfg.get("web") or {}).get("timing", {}).get("sigma", 0.45)),
    "WAVE_API_BURST_EVERY": str((cfg.get("web") or {}).get("timing", {}).get("burst_every", 6)),
    "WAVE_WS_HEARTBEAT": str((cfg.get("transport") or {}).get("ws_heartbeat", 30)),
    "WAVE_WS_KEEPALIVE_IDLE": str((cfg.get("transport") or {}).get("ws_keepalive", {}).get("idle", 30)),
    "WAVE_WS_KEEPALIVE_INTERVAL": str((cfg.get("transport") or {}).get("ws_keepalive", {}).get("interval", 15)),
    "WAVE_WS_PADDING": str((cfg.get("transport") or {}).get("ws_padding", "100-800")),
    "WAVE_HTTPU_REUSE_LO": str((cfg.get("transport") or {}).get("httpupgrade_reuse", {}).get("lo", 1200)),
    "WAVE_HTTPU_REUSE_HI": str((cfg.get("transport") or {}).get("httpupgrade_reuse", {}).get("hi", 2400)),
    "WAVE_BK_EVERY": str((cfg.get("healing") or {}).get("healing", {}).get("backup_every", 86400)),
    "WAVE_BK_KEEP": str((cfg.get("healing") or {}).get("healing", {}).get("backup_keep", 7)),
    "WAVE_RAM_LIMIT": str((cfg.get("healing") or {}).get("healing", {}).get("ram_limit", 97)),
    "WAVE_XRAY_COOLDOWN": str((cfg.get("healing") or {}).get("healing", {}).get("xray_cooldown", 120)),
    "WAVE_DEEP_EVERY": str((cfg.get("healing") or {}).get("healing", {}).get("deep_every", 4)),
    "WAVE_NGINX_BACKOFF": str((cfg.get("healing") or {}).get("healing", {}).get("nginx_backoff", 30)),
    "WAVE_PANEL_FAIL_LIMIT": str((cfg.get("healing") or {}).get("healing", {}).get("panel_fail_limit", 3)),
    "WAVE_RAM_FIX_MIN_GAP": str((cfg.get("healing") or {}).get("healing", {}).get("ram_fix_min_gap", 900)),
    "WAVE_COOKIE_NAME": (cfg.get("admin") or {}).get("admin", {}).get("cookie_name", "wave_k"),
    "WAVE_COOKIE_SAME_SITE": (cfg.get("admin") or {}).get("admin", {}).get("same_site", "Strict"),
    "WAVE_COOKIE_MAX_AGE": str((cfg.get("admin") or {}).get("admin", {}).get("cookie_max_age", 43200)),
    "WAVE_LOGIN_RATE": str((cfg.get("admin") or {}).get("admin", {}).get("login_rate", 12)),
}
for k in ("core", "v", "m", "t", "u", "x", "s"):
    env["WAVE_P_" + k.upper()] = cfg[k]
for k, v in env.items():
    print(f"export {k}={shlex.quote(v)}")