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
from wave.crypto import write_private  # noqa: E402
from wave.personas import PERSONAS, traffic_of  # noqa: E402
from wave import linkpath  # noqa: E402
from wave import webprofile  # noqa: E402
from wave import transport as _transport  # noqa: E402
from wave import healing as _healing  # noqa: E402
from wave import adminshape as _adminshape  # noqa: E402
from wave import edge as _edge  # noqa: E402
from wave import tlsfp as _tlsfp  # noqa: E402
from wave import beacon as _beacon  # noqa: E402
from wave import uashape as _uashape  # noqa: E402
from wave import h2shape as _h2shape  # noqa: E402
from wave import lifecycle as _lifecycle  # noqa: E402
from wave import txshape as _txshape  # noqa: E402
from wave import cacheshape as _cacheshape  # noqa: E402
from wave import crawlshape as _crawlshape  # noqa: E402
from wave import iconshape as _iconshape  # noqa: E402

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
# the console word pool lives in wave/adminshape.py (13 words), so the panel path
# and the cookie/login shape are drawn from one place instead of two lists that
# could drift apart
PANEL_PREFIXES = list(_adminshape.CONSOLE_PREFIXES)
SUB_PREFIXES = ["d", "s", "sub", "get", "link", "my"]
# nginx already owns these locations (runtime/nginx.tpl): a subscription path
# of "api"/"statics"/"wave-api" duplicates its `location ^~ /<sub>/` block,
# and a panel path equal to one of these exact locations duplicates that
# block — either way nginx refuses the whole config and the stack stays down.
RESERVED_SUB = {"api", "statics", "wave-api"}
RESERVED_PANEL = {"/healthz", "/api/v1/status", "/api/v1/version", "/assets/ping",
                  "/assets/qr", "/wave.css", "/wave.js", "/wave-status",
                  "/wave-metrics", "/wave-api/config.js", "/api/admin/token",
                  "/api/user", "/api/users/expired", "/api/core/config",
                  "/openapi.json", "/docs", "/redoc"}


def h(n):
    return secrets.token_hex(n)


def fresh():
    legacy_id = ""
    try:
        with open(D + "/wave_path") as _fh:
            legacy_id = re.sub(r"[^A-Za-z0-9-]", "", _fh.read())
    except Exception:
        pass
    legacy = bool(legacy_id) or os.path.exists(D + "/db.sqlite3")
    # Random panel path per install: two servers never share the same console
    # address. The prefix is picked per install from a pool, so it reads as an
    # ordinary admin route and blends with the site. WAVE_PANEL_PATH (per
    # deployment) and WAVE_PANEL_PATH_DEFAULT (force a fixed built-in default)
    # still override it.
    env_panel = (wave_env("PANEL_PATH_DEFAULT") or "").strip()
    # a two-segment depth is a shape real consoles use (/manage/v1/<id>); the
    # middle word comes from the same product vocabulary the site uses, so the
    # address reads like the rest of the install instead of "prefix + hex"
    _shape = _adminshape.admin()
    _leaf = h(16)
    if _shape.get("depth") == 2:
        _mid = secrets.choice(_adminshape.SEGMENT_WORDS)
        _candidate = f"{_shape['prefix']}/{_mid}/{_leaf}"
    else:
        _candidate = f"{_shape['prefix']}/{_leaf}"
    # same shape valid() demands on the next boot: PANEL_RE alone let
    # "/admin//<id>" and "/admin/<id>/" through, so the saved identity was
    # judged damaged on restart and a fresh panel/key minted every boot
    panel = env_panel if (env_panel and PANEL_RE.match(env_panel)
                          and "//" not in env_panel and not env_panel.endswith("/")
                          and env_panel not in RESERVED_PANEL) else _candidate
    if env_panel and panel != env_panel:
        # a malformed/reserved configured path used to fall back in silence,
        # which looks exactly like "the override does not work"
        print("[wave] WARNING: WAVE_PANEL_PATH_DEFAULT is not a usable panel path -> random panel path used",
              file=sys.stderr)
    # The persona is picked first: its size_bias decides the behaviour family, and
    # every per-deploy module below is narrowed by that family. Two installs of
    # the same persona stay different, but none of them can contradict itself.
    _site = secrets.randbelow(SITES)
    _tp = traffic_of(PERSONAS[_site])
    _ep = _edge.profile(_tp)
    cfg = {
        "version": 2,
        "panel": panel,
        "edge": _ep,
        # per-deploy web-edge fingerprint: the security header set (HSTS max-age,
        # CSP directives, Permissions-Policy features, X-Frame-Options) and the
        # VPS TLS policy. Same shape every restart, new for every deploy.
        # the icon set: mark family, radius, a real multi-size ICO (wave/iconshape.py)
        "iconshape": _iconshape.fresh(edge=_ep),
        # crawler-facing posture: robots policy, changefreq, security.txt
        "crawlshape": _crawlshape.fresh(edge=_ep),
        # cache and ETag realism for the site assets (wave/cacheshape.py)
        "cacheshape": _cacheshape.fresh(edge=_ep),
        # fingerprint / fragment variety the share-link builder may use
        "txshape": _txshape.fresh(seed=secrets.token_hex(8)),
        # connection lifecycle: slow-client deadlines, upstream idle, TCP probe
        "lifecycle": _lifecycle.fresh(edge=_ep),
        # the HTTP/2 and connection shape (wave/h2shape.py)
        "h2shape": _h2shape.fresh(edge=_ep),
        # the answer shape by client class (wave/uashape.py): desktop, phone,
        # crawler and everything else each get their own cache/vary hints
        "uashape": _uashape.fresh(edge=_ep),
        # the page-view beacon the site carries (wave/beacon.py): its path is
        # drawn per deploy like every other route
        "beacon": _beacon.fresh(),
        # per-deploy TLS handshake shape (wave/tlsfp.py): cipher order, curves,
        # session tickets, OCSP stapling and the version window
        "tlsfp": _tlsfp.fresh(),
        "web": webprofile.fresh(edge=_ep),
        # per-deploy WS / HTTPUpgrade transport shape (wave/transport.py)
        "transport": _transport.fresh(edge=_ep),
        # per-deploy self-healing policy (wave/healing.py)
        "healing": _healing.fresh(),
        # per-deploy admin/console shape (wave/adminshape.py)
        "admin": {"admin": _shape},
        # Two halves: the key that signs gate cookies and a separate gateway half.
        # The cookie carries both; nginx compares the whole string, so neither half
        # alone opens the console and a leaked one does not replay the other.
        "key": h(24),
        "sig": h(24),
        "site": _site,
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
    if _panel_collides(cfg, [cfg[k] for k in ("core", "v", "m", "t", "u", "x", "s")],
                       "/" + cfg["sub"]):
        # a configured panel path that lands on a config/subscription endpoint
        # would shadow it in nginx; fall back to a random secret path
        print("[wave] WARNING: configured panel path collides with an endpoint -> random panel path used",
              file=sys.stderr)
        _mid = secrets.choice(_adminshape.SEGMENT_WORDS)
        cfg["panel"] = (f"{secrets.choice(PANEL_PREFIXES)}/{_mid}/{h(16)}"
                        if secrets.randbelow(2) else f"{secrets.choice(PANEL_PREFIXES)}/{h(16)}")
    return cfg


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _int_in(v, lo, hi):
    return _is_int(v) and lo <= v <= hi


def _nested(c, *keys):
    cur = c
    for k in keys:
        if not isinstance(cur, dict):
            return {}
        cur = cur.get(k)
    return cur if isinstance(cur, dict) else {}


def _panel_collides(cfg, endpoints, sub_path):
    """Would `cfg["panel"]` swallow an endpoint, or be swallowed by one?

    nginx answers the console with `location ^~ <panel>/` and each endpoint with
    an exact `location = <path>`. An exact-match comparison was not enough: a
    panel path that merely prefixes an endpoint takes it over (the ^~ block wins),
    and an endpoint that prefixes the panel hides the console. Both directions
    count here.
    """
    p = cfg.get("panel") or ""
    if not p:
        return False
    for e in endpoints:
        if not e:
            continue
        if p == e or p == sub_path or e == sub_path:
            return True
        if e.startswith(p + "/") or p.startswith(e + "/"):
            return True
    return False


def _valid_edge(c):
    e = c.get("edge") if isinstance(c.get("edge"), dict) else {}
    # an identity written by the double-nesting version is unwrapped below
    if isinstance(e.get("edge"), dict):
        e = e["edge"]
    pad = re.fullmatch(r"(\d{1,5})-(\d{1,5})", str(e.get("padding", "")))
    return bool(e.get("family") in _edge.FAMILIES
                and pad and 0 < int(pad.group(1)) < int(pad.group(2)) <= 10000
                and _int_in(e.get("heartbeat"), 10, 120)
                and _int_in(e.get("keepalive"), 30, 1200)
                and isinstance(e.get("quiet"), list) and len(e["quiet"]) == 2
                and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in e["quiet"])
                and 0.5 <= e["quiet"][0] <= e["quiet"][1] <= 40
                and _int_in(e.get("burst_every"), 3, 12)
                and _int_in(e.get("latency_ms"), 20, 150))


def _valid_iconshape(c):
    return _iconshape.valid(c.get("iconshape"))


def _valid_crawlshape(c):
    return _crawlshape.valid(c.get("crawlshape"))


def _valid_cacheshape(c):
    return _cacheshape.valid(c.get("cacheshape"))


def _valid_txshape(c):
    return _txshape.valid(c.get("txshape"))


def _valid_lifecycle(c):
    return _lifecycle.valid(c.get("lifecycle"))


def _valid_h2shape(c):
    return _h2shape.valid(c.get("h2shape"))


def _valid_uashape(c):
    # strict allowlist: these strings are templated into nginx add_header
    # directives, so any truthy string used to pass and be exported verbatim
    return _uashape.valid(c.get("uashape"))


def _valid_beacon(c):
    b = c.get("beacon") if isinstance(c.get("beacon"), dict) else {}
    return bool(b.get("path") in _beacon.PREFIXES
                and _int_in(b.get("max_body"), 128, 65536))


def _valid_tlsfp(c):
    t = c.get("tlsfp") if isinstance(c.get("tlsfp"), dict) else {}
    if not t:
        return False
    suites = str(t.get("ciphers", "")).split(":")
    curves = str(t.get("curves", "")).split(":")
    # suites/curves must be names the listener accepts, not just well-formed:
    # an unknown suite makes Caddy refuse the whole config at boot
    return bool(len(suites) >= 3 and all(x in _tlsfp.GO_CIPHERS for x in suites)
                and len(curves) >= 2
                and all(x in ("X25519", "P-256", "P-384", "P-521") for x in curves)
                and re.fullmatch(r"[a-f0-9]{0,16}", str(t.get("tag", "")))
                and isinstance(t.get("session_tickets"), bool)
                and isinstance(t.get("ocsp_staple"), bool)
                and t.get("tls_min") in ("tls1.2", "tls1.3")
                and t.get("tls_max") in ("tls1.2", "tls1.3")
                and t["tls_min"] <= t["tls_max"])


def _valid_web(c):
    h, t, tm = _nested(c, "web", "headers"), _nested(c, "web", "tls"), _nested(c, "web", "timing")
    m = re.fullmatch(r"max-age=(\d+); includeSubDomains(; preload)?", str(h.get("hsts", "")))
    # the CSP / Permissions-Policy strings land inside nginx add_header
    # directives: a character-class regex still let a corrupt identity export
    # an arbitrary policy ("default-src 'none'", 'unsafe-eval'), so only the
    # blocks/features webprofile actually draws may pass (cf. _valid_uashape)
    _perms = h.get("permissions")
    _perm_feats = [p[:-3] for p in _perms.split("; ")] if isinstance(_perms, str) else []
    return bool(m and 86400 <= int(m.group(1)) <= 63072000
                and h.get("csp") in webprofile.CSP_BLOCKS
                and h.get("xfo") in ("SAMEORIGIN", "DENY")
                and _perm_feats and len(set(_perm_feats)) == len(_perm_feats)
                and all(p.endswith("=()") and p[:-3] in webprofile.PERMISSIONS
                        for p in _perms.split("; "))
                and t.get("protocols") in ("h1 h2", "h1 h2 h3")
                and t.get("key_type") in ("p256", "p384")
                and t.get("min_version", "tls1.2") in ("tls1.2", "tls1.3")
                # 150, not 120: _valid_edge and webprofile.timing both accept
                # an edge latency up to 150, so a repaired web section drew a
                # median this check then rejected — the whole header set was
                # redrawn on every restart instead of being kept
                and _int_in(tm.get("median_ms"), 20, 150)
                and isinstance(tm.get("sigma"), (int, float)) and not isinstance(tm.get("sigma"), bool)
                and 0.2 <= tm["sigma"] <= 0.8
                and _int_in(tm.get("burst_every"), 3, 12))


def _valid_admin(c):
    ad = _nested(c, "admin", "admin")
    return bool(re.fullmatch(r"/[a-z]{2,20}", str(ad.get("prefix", "")))
                # _is_int, not `in (1, 2)`: 1.0 == 1 passed, and the same
                # float-equality hole let cookie_max_age 43200.0 through to
                # be exported verbatim as Max-Age=43200.0
                and _is_int(ad.get("depth")) and ad.get("depth") in (1, 2)
                # isidentifier() also accepted unicode names ("café") and
                # unbounded lengths, which the emergency nginx config writes
                # raw into `map $cookie_<name>` / Set-Cookie — match the
                # ASCII shape boot.sh itself accepts
                and isinstance(ad.get("cookie_name"), str)
                and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", ad["cookie_name"])
                and ad.get("same_site") in ("Strict", "Lax")
                and _int_in(ad.get("login_rate"), 4, 60)
                and _is_int(ad.get("cookie_max_age"))
                and ad.get("cookie_max_age") in (21600, 43200, 86400))


def _valid_healing(c):
    hl = _nested(c, "healing", "healing")
    return bool(_int_in(hl.get("backup_every"), 3600, 604800)
                and _int_in(hl.get("backup_keep"), 3, 30)
                and _int_in(hl.get("ram_limit"), 80, 99)
                and _int_in(hl.get("xray_cooldown"), 30, 600)
                and _int_in(hl.get("deep_every"), 2, 8)
                and _int_in(hl.get("nginx_backoff"), 5, 600)
                and _int_in(hl.get("panel_fail_limit"), 1, 20)
                and _int_in(hl.get("ram_fix_min_gap"), 60, 86400))


def _valid_transport(c):
    tr = c.get("transport") if isinstance(c, dict) else None
    if isinstance(tr, dict) and isinstance(tr.get("transport"), dict):
        tr = tr["transport"]   # identity written by the double-nesting bug
    if not isinstance(tr, dict):
        return False
    pad = re.fullmatch(r"(\d{1,5})-(\d{1,5})", str(tr.get("ws_padding", "")))
    ka, ru = tr.get("ws_keepalive"), tr.get("httpupgrade_reuse")
    return bool(_int_in(tr.get("ws_heartbeat"), 10, 120)
                # 0-0 / 500-500 passed before: an empty padding window is
                # what Xray rejects (cf. _valid_edge's strict window)
                and pad and 0 < int(pad.group(1)) < int(pad.group(2)) <= 10000
                and isinstance(ka, dict) and _int_in(ka.get("idle"), 1, 600)
                and _int_in(ka.get("interval"), 1, 600)
                and isinstance(ru, dict) and _int_in(ru.get("lo"), 60, 86400)
                and _int_in(ru.get("hi"), 60, 86400) and ru["lo"] <= ru["hi"])


def valid(c):
    """Is the *core* identity (panel, endpoint paths, key, sub, tag) usable?

    Optional per-deploy sections (web/admin/healing/transport, sig, shape,
    site) are deliberately NOT judged here: a corrupt or half-written one
    used to invalidate the whole file, so the install minted a brand-new
    panel path and cookie key on restart. Those sections are repaired in
    place below, preserving everything users were handed; only a damaged
    core falls back to the backup copy / a fresh identity."""
    try:
        if not isinstance(c, dict):
            return False
        keys = ("panel", "core", "v", "m", "t", "u", "x", "s")
        if not PANEL_RE.match(c["panel"]) or "//" in c["panel"] or c["panel"].endswith("/"):
            return False
        if not all(PATH_RE.match(c[k]) and "//" not in c[k] and not c[k].endswith("/")
                   for k in keys if k != "panel"):
            return False
        if len({c[k] for k in keys}) != len(keys):
            return False
        return (bool(re.fullmatch(r"[a-f0-9]{32,64}", c["key"]))
                and bool(re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", c["sub"]))
                and 3 <= len(c["sub"]) <= 64
                and "/" + c["sub"] not in {c[k] for k in keys}
                and isinstance(c.get("tag"), str)
                and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,63}", c["tag"])))
    except Exception:
        return False

def load(path):
    try:
        with open(path) as fh:
            c = json.load(fh)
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
if not _is_int(cfg.get("site")):
    cfg["site"] = 0
    changed = True
elif not 0 <= cfg["site"] < SITES:
    cfg["site"] %= SITES
    changed = True
# Repair optional sections in place (see valid()): an empty/incomplete section
# used to pass validation and then export shared defaults forever, and a
# corrupt value (ws_keepalive idle "x;evil", reuse lo>hi, nginx_backoff
# "evil") was exported verbatim into boot.sh / nginx / xray config.
if isinstance(cfg.get("edge"), dict) and isinstance(cfg["edge"].get("edge"), dict):
    # _valid_edge unwrapped this locally, so a double-nested profile passed
    # validation and was never repaired — while every export read the outer
    # dict and came out empty. Unwrap it in place, like transport below.
    cfg["edge"] = cfg["edge"]["edge"]
    changed = True
if not _valid_edge(cfg):
    # an install from before the edge profile: derive it from its own persona, so
    # the values are coherent with the site it already shows
    cfg["edge"] = _edge.fresh(traffic_of(PERSONAS[cfg.get("site", 0) % SITES]))
    changed = True
# only an exact-match location duplicates the beacon's `location = <path>`.
# The x/s endpoints are ^~ prefix locations, but their clients POST to the
# exact path, so a beacon path equal to one of those steals every such
# request (exact match wins) and the endpoint is dead; the subscription is
# the one true coexist case (^~ /<sub>/ serves /<sub>/<token>, never the
# bare /<sub> the beacon would take)
if not _valid_iconshape(cfg):
    cfg["iconshape"] = _iconshape.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_crawlshape(cfg):
    cfg["crawlshape"] = _crawlshape.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_cacheshape(cfg):
    cfg["cacheshape"] = _cacheshape.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_txshape(cfg):
    cfg["txshape"] = _txshape.fresh()
    changed = True
if not _valid_lifecycle(cfg):
    cfg["lifecycle"] = _lifecycle.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_h2shape(cfg):
    cfg["h2shape"] = _h2shape.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_uashape(cfg):
    cfg["uashape"] = _uashape.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
_taken = {cfg.get(k) for k in ("panel", "core", "v", "m", "t", "u", "x", "s")}
if not _valid_beacon(cfg) or cfg["beacon"].get("path") in _taken:
    _free = [x for x in _beacon.PREFIXES if x not in _taken]
    cfg["beacon"] = {"path": secrets.choice(_free or list(_beacon.PREFIXES)),
                     "max_body": _beacon.MAX_BODY}
    changed = True
if not _valid_tlsfp(cfg):
    cfg["tlsfp"] = _tlsfp.fresh()
    changed = True
if not _valid_web(cfg):
    cfg["web"] = webprofile.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if isinstance(cfg.get("transport"), dict) and isinstance(cfg["transport"].get("transport"), dict):
    cfg["transport"] = cfg["transport"]["transport"]
    changed = True
if not _valid_transport(cfg):
    cfg["transport"] = _transport.fresh(edge=cfg.get("edge") if isinstance(cfg.get("edge"), dict) else None)
    changed = True
if not _valid_healing(cfg):
    cfg["healing"] = _healing.fresh()
    changed = True
if not _valid_admin(cfg):
    cfg["admin"] = _adminshape.fresh()
    changed = True
if not isinstance(cfg.get("legacy"), bool):
    # bool("false") is True: a stored string flag used to turn legacy mode
    # (and its old routes) ON whatever it said
    _legacy = cfg.get("legacy")
    cfg["legacy"] = _legacy == 1 or (isinstance(_legacy, str)
                                     and _legacy.strip().lower() in ("1", "true", "yes", "on"))
    changed = True
if not _is_int(cfg.get("version")):
    cfg["version"] = 2
    changed = True
if "shape" in cfg and not (isinstance(cfg["shape"], str)
                           and re.fullmatch(r"[a-z0-9]+:[a-z0-9]+", cfg["shape"])):
    cfg.pop("shape", None)
    changed = True
# ROTATE=1 (a deploy-time variable): mint a brand-new URL shape for this boot.
# The old paths are kept in wave_identity.rotated-<n>.json so the previous links
# can still be matched by the nginx legacy route, while every new subscription
# uses the fresh shape.
if str(os.environ.get("ROTATE", "")).strip().lower() in ("1", "true", "yes", "on") and not made:
    # draw first: the backup used to be written (and the older backups
    # pruned) before the collision check, so a rotation that was then
    # skipped still destroyed the oldest recorded shape
    # the fresh paths must not land on the panel/subscription/beacon:
    # a configured panel or sub path can sit inside a linkpath family,
    # and an unchecked draw would shadow it (or duplicate its nginx
    # location) with no warning
    _shape = None
    for _ in range(24):
        _cand = linkpath.fresh_shape(previous_fingerprint=cfg.get("shape"))
        _paths = list(_cand["paths"].values())
        if (cfg["panel"] in _paths or "/" + cfg["sub"] in _paths
                or (cfg.get("beacon") or {}).get("path") in _paths
                or _panel_collides(cfg, _paths, "/" + cfg["sub"])):
            continue
        _shape = _cand
        break
    if _shape is None:
        print("[wave] WARNING: ROTATE skipped, every drawn shape collided "
              "with the panel/subscription paths", file=sys.stderr)
    else:
        _rotated = False
        try:
            import glob as _glob
            # numeric order: lexicographic sort put rotated-10 before rotated-8,
            # so pruning deleted the newest backup and len()+1 reused old numbers
            # glob.escape: a DATA_DIR containing [ ] * ? made the pattern match
            # nothing, so every rotation overwrote rotated-1 and pruned none
            def _num(pth):
                m = re.search(r"\.rotated-(\d+)$", pth)
                return int(m.group(1)) if m else -1
            prev = sorted(_glob.glob(_glob.escape(F) + ".rotated-*"), key=_num)
            _dst = f"{F}.rotated-{(_num(prev[-1]) + 1) if prev else 1}"
            write_private(_dst, json.dumps(cfg, indent=1), 0o600)
            for _old in sorted(_glob.glob(_glob.escape(F) + ".rotated-*"), key=_num)[:-3]:
                try:
                    os.remove(_old)
                except Exception:
                    pass
            _rotated = True
        except Exception as e:
            # do not rotate if the old shape could not be recorded: the legacy
            # route would have nothing to match previous links against
            print(f"[wave] WARNING: ROTATE skipped, could not save previous identity ({e})", file=sys.stderr)
        if _rotated:
            cfg.update(_shape["paths"])
            cfg["shape"] = _shape["fingerprint"]
            changed = True
if not (isinstance(cfg.get("sig"), str) and re.fullmatch(r"[a-f0-9]{32,64}", cfg["sig"])):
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
# a stored endpoint on an nginx-owned exact location (see RESERVED_PANEL)
# duplicates that `location = ...` block and nginx refuses the whole config;
# valid() never checked endpoints against it, and only panel/sub were moved.
# Move just that endpoint, preserving the panel/key/sub/the other endpoints.
for _k in ("core", "v", "m", "t", "u", "x", "s"):
    if cfg.get(_k) not in RESERVED_PANEL:
        continue
    print(f"[wave] WARNING: saved {_k} path is an nginx-owned location -> moved", file=sys.stderr)
    for _ in range(64):
        _cand = linkpath.fresh_shape()["paths"][_k]
        _others = [cfg[j] for j in ("panel", "core", "v", "m", "t", "u", "x", "s") if j != _k]
        if (_cand not in RESERVED_PANEL
                and _cand != (cfg.get("beacon") or {}).get("path")
                and not any(_cand == e or _cand.startswith(e + "/") or e.startswith(_cand + "/")
                            for e in _others + ["/" + cfg["sub"]])):
            cfg[_k] = _cand
            changed = True
            break
# a stored panel/sub on an nginx-owned location (see RESERVED_*) breaks the
# whole config; move just that one path, preserving key/endpoints/the other
_eps = [cfg[k] for k in ("core", "v", "m", "t", "u", "x", "s")]
_subp = "/" + str(cfg.get("sub", ""))
if cfg.get("panel") in RESERVED_PANEL or _panel_collides(cfg, _eps, _subp):
    # valid() only compared paths for equality: a stored panel that merely
    # prefixes an endpoint (or sits under one) passed, then nginx's ^~ panel
    # block shadowed that endpoint (or the endpoint hid the console)
    print("[wave] WARNING: saved panel path is an nginx-owned location or shadows an endpoint -> moved", file=sys.stderr)
    for _ in range(64):
        _cand = f"{secrets.choice(PANEL_PREFIXES)}/{h(16)}"
        if not _panel_collides({"panel": _cand},
                               [cfg[k] for k in ("core", "v", "m", "t", "u", "x", "s")],
                               "/" + cfg["sub"]):
            cfg["panel"] = _cand
            break
    else:
        # every pool prefix is covered by a stored endpoint (e.g. /admin,
        # /console, ... as endpoint paths): a random first segment cannot
        # be covered that way, so the move always lands somewhere usable
        # instead of leaving the colliding panel in place boot after boot
        for _ in range(64):
            _cand = f"/console-{h(4)}/{h(16)}"
            if not _panel_collides({"panel": _cand},
                                   [cfg[k] for k in ("core", "v", "m", "t", "u", "x", "s")],
                                   "/" + cfg["sub"]):
                cfg["panel"] = _cand
                break
    changed = True
_subp = "/" + str(cfg.get("sub", ""))
_sub_collides = any(_subp == e or _subp.startswith(e + "/") or e.startswith(_subp + "/")
                    for e in [cfg.get("panel", "")] + _eps if e)
if cfg.get("sub") in RESERVED_SUB or _sub_collides:
    print("[wave] WARNING: saved subscription path is an nginx-owned location or shadows an endpoint -> moved", file=sys.stderr)
    for _ in range(64):
        _cand = f"{secrets.choice(SUB_PREFIXES)}/{h(6)}"
        _cp = "/" + _cand
        if not any(_cp == e or _cp.startswith(e + "/") or e.startswith(_cp + "/")
                   for e in [cfg[k] for k in ("panel", "core", "v", "m", "t", "u", "x", "s")]):
            cfg["sub"] = _cand
            break
    else:
        # same covered-pool case as the panel above: six stored paths can
        # cover all six SUB_PREFIXES first segments
        for _ in range(64):
            _cand = f"s{h(4)}/{h(6)}"
            _cp = "/" + _cand
            if not any(_cp == e or _cp.startswith(e + "/") or e.startswith(_cp + "/")
                       for e in [cfg[k] for k in ("panel", "core", "v", "m", "t", "u", "x", "s")]):
                cfg["sub"] = _cand
                break
    changed = True
# a corrupt .bak used to survive forever (only a MISSING one triggered a
# rewrite), so the first later damage to F had no usable backup to restore.
# A stale-but-valid .bak survived too: if the F write landed and the .bak
# write failed once, every later boot saw a loadable backup and never
# resynced it, so a later restore resurrected the pre-change identity.
if made or changed or not os.path.exists(F) or load(F + ".bak") != cfg:
    try:
        os.makedirs(D, exist_ok=True)
        # write_private: 0600 from the first byte and no symlink following.
        # The old open(tmp,"w")+chmod left the cookie key briefly readable
        # under a permissive umask and followed a pre-planted tmp symlink.
        for dst in (F, F + ".bak"):
            write_private(dst, json.dumps(cfg, indent=1), 0o600)
    except Exception as e:
        print(f"[wave] WARNING: could not save identity ({e}); it changes on every restart until the volume works", file=sys.stderr)

# --- optional overrides from the environment (never stored) ---
_endpoints = {cfg[k] for k in ("panel", "core", "v", "m", "t", "u", "x", "s")}
sub_env = (wave_env("SUB_PATH") or os.environ.get("XRAY_SUBSCRIPTION_PATH") or "").strip("/")
if sub_env and not (re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", sub_env)
                    and 3 <= len(sub_env) <= 64):
    print("[wave] WARNING: WAVE_SUB_PATH is not a usable subscription path -> ignored", file=sys.stderr)
elif sub_env:
    if sub_env in RESERVED_SUB or any(
            "/" + sub_env == e or ("/" + sub_env).startswith(e + "/") or e.startswith("/" + sub_env + "/")
            for e in _endpoints):
        print("[wave] WARNING: WAVE_SUB_PATH collides with the panel/endpoint paths -> ignored", file=sys.stderr)
    else:
        cfg["sub"] = sub_env
pan_env = (wave_env("PANEL_PATH") or "").rstrip("/")
if pan_env and not (PANEL_RE.match(pan_env) and "//" not in pan_env):
    print("[wave] WARNING: WAVE_PANEL_PATH is not a usable panel path -> ignored", file=sys.stderr)
elif pan_env:
    # the beacon path too: it is an exact nginx location like the panel's,
    # so WAVE_PANEL_PATH=<beacon> duplicated that block and nginx refused
    # the whole config (the stored-panel case is repaired via the beacon
    # move above, but this override runs after it)
    if pan_env in RESERVED_PANEL or pan_env == (cfg.get("beacon") or {}).get("path") or \
            pan_env.startswith("/" + cfg["sub"] + "/") or \
            _panel_collides({"panel": pan_env}, list(_endpoints - {cfg["panel"]}), "/" + cfg["sub"]):
        print("[wave] WARNING: WAVE_PANEL_PATH collides with a subscription/endpoint path -> ignored", file=sys.stderr)
    else:
        cfg["panel"] = pan_env

# The runtime copy is a convenience for the helpers; it must not be a requirement.
# Importing this module (a test, a tool, a read-only checkout) should never fail or
# leave a file behind just because /run is not writable.
try:
    os.makedirs(RUN_DIR, exist_ok=True)
    write_private(RUN, json.dumps(cfg, ensure_ascii=False), 0o600)
    # the transport shape the runtime helpers read (runtime_build.py, route_sync.py)
    write_private(RUN_DIR + "/transport.json",
                  json.dumps(cfg.get("transport") or {}, ensure_ascii=False), 0o600)
    # the per-config fingerprint/fragment draw route_sync.py reads: it was
    # never written, so route_sync always saw an empty seed and every
    # install handed out the same fingerprint spellings in the same order
    write_private(RUN_DIR + "/txshape.json",
                  json.dumps(cfg.get("txshape") or {}, ensure_ascii=False), 0o600)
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
    "WAVE_EDGE_FAMILY": str((cfg.get("edge") or {}).get("family") or ""),
    "WAVE_EDGE_PADDING": str((cfg.get("edge") or {}).get("padding") or ""),
    "WAVE_EDGE_HEARTBEAT": str((cfg.get("edge") or {}).get("heartbeat") or ""),
    "WAVE_EDGE_KEEPALIVE": str((cfg.get("edge") or {}).get("keepalive") or ""),
    "WAVE_EDGE_BURST_EVERY": str((cfg.get("edge") or {}).get("burst_every") or ""),
    "WAVE_EDGE_LATENCY_MS": str((cfg.get("edge") or {}).get("latency_ms") or ""),
    "WAVE_EDGE_QUIET_LO": str(((cfg.get("edge") or {}).get("quiet") or ["", ""])[0]),
    "WAVE_EDGE_QUIET_HI": str(((cfg.get("edge") or {}).get("quiet") or ["", ""])[1]),
    "WAVE_HSTS": (cfg.get("web") or {}).get("headers", {}).get("hsts", "max-age=31536000; includeSubDomains"),
    "WAVE_CSP": (cfg.get("web") or {}).get("headers", {}).get("csp", ""),
    "WAVE_XFO": (cfg.get("web") or {}).get("headers", {}).get("xfo", "SAMEORIGIN"),
    "WAVE_PERMISSIONS": (cfg.get("web") or {}).get("headers", {}).get("permissions", ""),
    "WAVE_TLS_PROTOCOLS": (cfg.get("web") or {}).get("tls", {}).get("protocols", "h1 h2"),
    "WAVE_TLS_KEYTYPE": (cfg.get("web") or {}).get("tls", {}).get("key_type", "p256"),
    "WAVE_TLS_MIN": (cfg.get("tlsfp") or {}).get("tls_min")
                          or (cfg.get("web") or {}).get("tls", {}).get("min_version", "tls1.2"),
    "WAVE_TLS_MAX": (cfg.get("tlsfp") or {}).get("tls_max", "tls1.3"),
    "WAVE_TLS_CIPHERS": (cfg.get("tlsfp") or {}).get("ciphers", ""),
    "WAVE_TLS_CURVES": (cfg.get("tlsfp") or {}).get("curves", ""),
    "WAVE_TLS_TICKETS": "1" if (cfg.get("tlsfp") or {}).get("session_tickets", True) else "0",
    "WAVE_TLS_OCSP": "1" if (cfg.get("tlsfp") or {}).get("ocsp_staple", True) else "0",
    "WAVE_TLS_TAG": (cfg.get("tlsfp") or {}).get("tag", ""),
    "WAVE_BEACON_PATH": (cfg.get("beacon") or {}).get("path", "/api/v1/events"),
    "WAVE_ICON_MARK": (cfg.get("iconshape") or {}).get("mark", "summit"),
    "WAVE_ICON_RADIUS": str((cfg.get("iconshape") or {}).get("radius", 4)),
    "WAVE_ICON_GRADIENT": "1" if (cfg.get("iconshape") or {}).get("gradient", True) else "0",
    "WAVE_ROBOTS_ALLOW": "1" if (cfg.get("crawlshape") or {}).get("robots_allow_all", True) else "0",
    "WAVE_ROBOTS_DISALLOW": "1" if (cfg.get("crawlshape") or {}).get("robots_disallow_common", True) else "0",
    "WAVE_ROBOTS_BOTS": "1" if (cfg.get("crawlshape") or {}).get("robots_named_bots", False) else "0",
    "WAVE_CHANGEFREQ": (cfg.get("crawlshape") or {}).get("changefreq", "weekly"),
    "WAVE_SECURITY_DAYS": str((cfg.get("crawlshape") or {}).get("security_valid_days", 365)),
    "WAVE_WELL_KNOWN": "1" if (cfg.get("crawlshape") or {}).get("well_known", True) else "0",
    "WAVE_ASSET_CACHE": _cacheshape.asset_cache_header(cfg.get("cacheshape") or {}),
    "WAVE_FEED_TTL": str((cfg.get("cacheshape") or {}).get("feed_ttl", 86400)),
    "WAVE_ETAG": (cfg.get("cacheshape") or {}).get("etag", "on"),
    "WAVE_LAST_MODIFIED": "on" if (cfg.get("cacheshape") or {}).get("last_modified", True) else "off",
    "WAVE_ACCEPT_RANGES": (cfg.get("cacheshape") or {}).get("accept_ranges") or "none",
    "WAVE_ALPN_SEED": (cfg.get("txshape") or {}).get("seed_hint", ""),
    "WAVE_CLIENT_BODY_TIMEOUT": str((cfg.get("lifecycle") or {}).get("client_body_timeout", 60)),
    "WAVE_CLIENT_HEADER_TIMEOUT": str((cfg.get("lifecycle") or {}).get("client_header_timeout", 30)),
    "WAVE_SEND_TIMEOUT": str((cfg.get("lifecycle") or {}).get("send_timeout", 60)),
    "WAVE_RESET_TIMEDOUT": "on" if (cfg.get("lifecycle") or {}).get("reset_timedout", True) else "off",
    "WAVE_UPSTREAM_IDLE": str((cfg.get("lifecycle") or {}).get("upstream_idle", 600)),
    "WAVE_PROXY_READ_TIMEOUT": str((cfg.get("lifecycle") or {}).get("proxy_read_timeout", 7200)),
    "WAVE_TCPKA_IDLE": str((cfg.get("lifecycle") or {}).get("tcp_keepalive_idle", 45)),
    "WAVE_TCPKA_INTERVAL": str((cfg.get("lifecycle") or {}).get("tcp_keepalive_interval", 20)),
    "WAVE_H2_STREAMS": str((cfg.get("h2shape") or {}).get("h2_streams", 128)),
    "WAVE_H2_WINDOW": str((cfg.get("h2shape") or {}).get("h2_initial_window", 65535)),
    "WAVE_H2_FRAME": str((cfg.get("h2shape") or {}).get("h2_frame", 16384)),
    "WAVE_UPSTREAM_KEEPALIVE": str((cfg.get("h2shape") or {}).get("upstream_keepalive", 128)),
    "WAVE_CONN_KEEPALIVE": str((cfg.get("h2shape") or {}).get("keepalive_timeout", 180)),
    "WAVE_CONN_REQUESTS": str((cfg.get("h2shape") or {}).get("keepalive_requests", 100000)),
    "WAVE_HEADER_BUFFERS": (cfg.get("h2shape") or {}).get("header_buffers", "4 16k"),
    "WAVE_UA_VARY": (cfg.get("uashape") or {}).get("vary", "Accept-Encoding"),
    "WAVE_UA_PAGE_CACHE": (cfg.get("uashape") or {}).get("page_cache", "public, max-age=0, must-revalidate"),
    "WAVE_UA_MOBILE_CACHE": (cfg.get("uashape") or {}).get("mobile_cache", "public, max-age=0, must-revalidate"),
    "WAVE_UA_CRAWLER_CACHE": (cfg.get("uashape") or {}).get("crawler_cache", "public, max-age=3600"),
    "WAVE_UA_ACCEPT_CH": (cfg.get("uashape") or {}).get("accept_ch", ""),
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