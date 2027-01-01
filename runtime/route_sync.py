# WAVE host guard (every 20s)
# 1) Locked inbound: every route is forced and reverted within 20s if anyone edits it
# 2) Other inbounds: get the same full route set automatically and are kept in sync,
#    as long as they still look like ours. Rename a host in the panel and the guard leaves it alone.
# Every config is a plain numbered name: UnboundWavee 1, UnboundWavee 2, ... (same order per inbound; the apps still pick
#   the fastest one with their ping test)
import hashlib, json, os, time, urllib.error, urllib.request, urllib.parse

API = "http://127.0.0.1:8000"
LOCKED_TAG = (os.environ.get("WAVE_TAG") or "").strip() or json.load(open(os.environ.get("RT", "/opt") + "/anchor.json"))["tag"]
LOCKED_REMARK = "UnboundWavee"   # every config name: UnboundWavee 1, UnboundWavee 2, ...
OLD_REMARKS = tuple(r for r in ("Wave", "WAVE", "Unbound Wave") if r != LOCKED_REMARK)   # older names -> renamed automatically
DOMAIN = (os.environ.get("PANEL_DOMAIN") or os.environ.get("RAILWAY_PUBLIC_DOMAIN", "")).strip().lower()
def _list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).replace(" ", ",").split(",") if x.strip()]

import re as _re_host
_HOST_RE = _re_host.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")
def _valid_host(v):
    return bool(v) and len(v) <= 253 and _HOST_RE.fullmatch(v) is not None
def _valid_address(v):
    # a relay address may be an IP or a host name; anything else (a URL, a
    # host:port, junk) makes the panel reject the WHOLE host write, so one
    # bad entry would freeze every route, not just the relay ones
    import ipaddress
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        # a dotted quad that is not a valid IPv4 is a typo'd IP, not a host name
        if _re_host.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", v):
            return False
        return _valid_host(v.lower())

if DOMAIN and not _valid_host(DOMAIN):
    print(f"[guard] WARNING: domain {DOMAIN!r} is not a host name -> TLS routes wait for a valid domain", flush=True)
    DOMAIN = ""
RELAY_IPS = []
for _ip in dict.fromkeys(_list("WAVE_RELAY_IP")):   # optional relay server(s), duplicates dropped (identical configs)
    if _valid_address(_ip):
        RELAY_IPS.append(_ip)
    else:
        print(f"[guard] WARNING: WAVE_RELAY_IP entry {_ip!r} is not an IP/host name -> skipped", flush=True)
try:
    RELAY_PORT = int(os.environ.get("WAVE_RELAY_PORT", "443") or 443)
    assert 1 <= RELAY_PORT <= 65535
except Exception:
    print("[guard] WARNING: WAVE_RELAY_PORT is not a valid port -> using 443", flush=True); RELAY_PORT = 443
FRAG = os.environ.get("WAVE_FRAGMENT", "10-20,10-20,tlshello").strip()   # "" disables the fragment route
# 🔐 secret path /cdn/<random id> + ?ed=2560 early data: exactly the WAVE config style
#    (vless://...@<app>.up.railway.app:443?type=ws&security=tls&path=/cdn/<id>?ed=2560&alpn=http/1.1&fp=ios)
import re as _re
def _P(k, default):
    v = (os.environ.get("WAVE_P_" + k) or "").strip()
    return v if _re.fullmatch(r"/[A-Za-z0-9/_-]{3,120}", v) else default
WSB = _P("CORE", "/cdn/wave")
_PX = {k: _P(k, WSB + "/" + k.lower()) for k in ("V", "M", "T", "U", "X", "S")}
# WS / HTTPUpgrade keep ?ed=2560 (0-RTT early data = one round trip less on every new connection)
PATHS = {LOCKED_TAG: WSB + "?ed=2560", "VLESS WS": _PX["V"] + "?ed=2560", "VMESS WS": _PX["M"] + "?ed=2560",
         "TROJAN WS": _PX["T"] + "?ed=2560", "VLESS HTTPUPGRADE": _PX["U"] + "?ed=2560",
         # encrypted XHTTP (VMess AEAD): same base paths with an /e suffix, see runtime_build.py
         "VMESS XHTTP": _PX["X"], "VMESS XHTTP SU": _PX["S"]}
# paths of v12 and before: hosts that still have them are ours too and get moved to the new path
OLD_PATHS = {LOCKED_TAG: "/panel-ws", "VLESS WS": "/vless", "VMESS WS": "/vmess", "TROJAN WS": "/trojan",
             "VLESS HTTPUPGRADE": "/vhu", "VLESS XHTTP": "/vxh", "VLESS XHTTP SU": ""}
# 🛰 Reality over a TCP proxy (only when the platform's TCP proxy is on; see runtime_build.py)
REALITY_TAG = "VLESS REALITY"
TCP_DOMAIN = os.environ.get("RAILWAY_TCP_PROXY_DOMAIN", "").strip()
try:
    TCP_PORT = int(os.environ.get("RAILWAY_TCP_PROXY_PORT") or 0)
    if not 1 <= TCP_PORT <= 65535:
        raise ValueError(TCP_PORT)
except ValueError:
    TCP_PORT = 0                   # an out-of-range port would make the panel reject every host write
# 🖥 VPS mode: everything (TLS configs, Reality, panel) shares ONE public port; certificate may be self-signed
VPS = os.environ.get("WAVE_MODE") == "vps"
try:
    PUB_PORT = int(os.environ.get("WAVE_PUBLIC_PORT") or 443)
    assert 1 <= PUB_PORT <= 65535
except Exception:
    print("[guard] WARNING: WAVE_PUBLIC_PORT is not a valid port -> using 443", flush=True); PUB_PORT = 443
SELF_SIGNED = VPS and os.environ.get("WAVE_TLS_SELF") == "1"
# no trusted certificate (VPS port other than 443): new Xray clients refuse such TLS, so only Reality is published
if VPS:
    TCP_DOMAIN = (os.environ.get("WAVE_PUBLIC_IP") or os.environ.get("PANEL_DOMAIN") or "").strip()
    TCP_PORT = PUB_PORT
REALITY_SNI = (os.environ.get("WAVE_REALITY_SNI") or "www.speedtest.net").strip().lower()
if not _re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", REALITY_SNI):
    # runtime_build.py falls back the same way; if the two disagreed, every
    # Reality share link would carry an SNI the inbound does not accept
    print(f"[guard] WARNING: WAVE_REALITY_SNI={REALITY_SNI!r} is not a hostname -> using www.speedtest.net", flush=True)
    REALITY_SNI = "www.speedtest.net"
if TCP_DOMAIN and not _valid_address(TCP_DOMAIN):
    # same poisoning as a bad relay entry: one invalid address makes the panel
    # reject the WHOLE host write, freezing every route, not just Reality's
    print(f"[guard] WARNING: Reality address {TCP_DOMAIN!r} is not an IP/host name -> Reality routes off", flush=True)
    TCP_DOMAIN = ""
# on a web edge Reality is off by default (see runtime_build.py); VPS mode keeps it on
if TCP_DOMAIN and TCP_PORT and os.environ.get("WAVE_REALITY", "1" if VPS else "0") != "0":
    PATHS[REALITY_TAG] = ""
PROTO = {REALITY_TAG: "Reality", LOCKED_TAG: "Core", "VLESS WS": "VLESS", "VMESS WS": "VMess", "TROJAN WS": "Trojan", "VLESS HTTPUPGRADE": "HTTPUpgrade", "VMESS XHTTP": "VMess XHTTP", "VMESS XHTTP SU": "VMess XHTTP"}
# route names (each config gets its own name; the apps still pick the fastest one with their ping test)
R_RELAY = "🚀 Relay"
# Railway region of this service (works in all 4; Amsterdam = lowest ping from Iran)
_REG = (os.environ.get("WAVE_REGION") or os.environ.get("RAILWAY_REPLICA_REGION") or "").lower()
REGION = (os.environ.get("WAVE_REGION_LABEL") or "").strip()[:24] or (
    "🇺🇸 Virginia" if "us-east" in _REG else "🇺🇸 California" if "us-west" in _REG else
    "🇸🇬 Singapore" if "asia" in _REG or "southeast" in _REG else "🇳🇱 Amsterdam" if "europe" in _REG or "ams" in _REG else
    "🇩🇪 Frankfurt" if "fra" in _REG else "🌍")
# two fragment profiles: strong (SNI-filtered operators) and light (almost no speed cost)
FRAG_LIGHT = os.environ.get("WAVE_FRAGMENT_LIGHT", "100-200,1-3,tlshello").strip()
# ⚡ direct methods, each one different (transport x TLS fingerprint x ALPN x fragment) -> one of them always flies
#    WebSocket / HTTPUpgrade connections stay open forever on Railway (steadiest); XHTTP uses HTTP/2 multiplexing
#    (fastest to open new connections) but Railway caps one HTTP request at 15 min, so it gets only 2 of the 12
#    (inbound, name, fingerprint, alpn, fragment profile)
METHODS = [
    (None,                "🚀 Edge",          "ios",        "http/1.1", ""),        # 1  locked WAVE Core (= the WAVE config)
    (None,                "👻 Realtime", "chrome",   "http/1.1", "strong"),  # 2
    ("VLESS WS",          "💫 Stream",     "firefox",    "http/1.1", ""),        # 3
    ("VLESS WS",          "🌪 Media",    "chrome",     "http/1.1", "light"),   # 4
    ("VMESS WS",          "🌀 Events",          "safari",     "http/1.1", ""),        # 5
    ("TROJAN WS",         "🔱 Ingest",         "edge",       "http/1.1", ""),        # 6
    ("TROJAN WS",         "📦 Batch",   "random",     "http/1.1", "strong"),  # 7
    ("VLESS HTTPUPGRADE", "⚡ Control",       "chrome",     "http/1.1", ""),        # 8
    ("VLESS HTTPUPGRADE", "🌠 Sync",          "ios",        "http/1.1", "light"),   # 9
    ("VMESS XHTTP",       "🔐 Secure Stream",    "chrome",     "http/1.1", ""),     # 10 (encrypted XHTTP packet-up)
    ("VLESS HTTPUPGRADE", "🌌 Secure Sync",          "firefox",    "http/1.1", ""),        # 11 (upgrade: no per-request time cap on the edge)
    ("VMESS XHTTP SU",    "🛡 Secure Tunnel",    "firefox",    "http/1.1", ""),     # 12 (encrypted XHTTP, second endpoint shape)
]
# 🔁 Mux (only in apps that get the full Xray JSON: v2rayNG, v2rayN, Streisand, Happ; sing-box / Clash ignore it):
#    new connections reuse an open tunnel -> no new handshake to Amsterdam -> pages and the in-app test answer faster.
#    The other half stays without Mux for the highest single-download speed.
# Mux is OFF by default: Hiddify / sing-box / Clash would use THEIR mux (smux / h2mux), which the Xray server does not
#   speak -> those configs never connect there. WAVE_MUX=1 turns it on (only safe if your users use v2rayNG with JSON).
MUX_ON = os.environ.get("WAVE_MUX", "0") == "1"
# the fastest picks (Rocket, Lightning, Vortex, Warp Speed) stay WITHOUT Mux: one tunnel per connection = full download speed
MUX = {"💫 Stream", "🔱 Ingest", "🌌 Secure Sync", "🛰 Primary"}
SAFE_FP = False                                     # True after the panel refused a fingerprint value
SAFE_PLAIN = False
NO_TRANSPORT_FIELDS = False   # True after panel 422 on heartbeat/padding fields                                  # True if the panel refused even that: plain http/1.1, no mux (last safe step)
AVAILABLE = set()                                   # inbound tags this panel really has (filled from the panel every round)
OLD_AUTO = {"🚀 Rocket", "👻 Quiet Lane", "💫 Hyper Drive", "🌪 Swift Shield", "🌀 Vortex", "🔱 Trident", "🥷 Fast Lane", "⚡ Lightning", "🌠 Meteor", "🔐 Vault Stream", "🌌 Stream Lane", "🛡 Vault Route", "🛰 Reality Pulse", "🌑 Dark Matter"}      # current names, recognised as ours
# names from earlier releases: an install upgraded onto this one still carries them,
# so they stay recognised (otherwise the guard would rewrite every host twice)
OLD_NAMES = {"🚀 Rocket", "👻 Ghost Anti-Filter", "💫 Hyper Drive", "🌪 Swift Shield", "🌀 Vortex", "🔱 Trident", "🥷 Ninja Stealth", "⚡ Lightning", "🌠 Meteor", "🔐 Vault Stream", "🌌 Nebula", "🛡 Vault Tunnel", "🛰 Reality Pulse", "🌑 Dark Matter"}

# 🌐 mirrors: more Railway domains for the same service (Settings > Domains). If an operator or a city ever blocks
#    one domain name, the same server is still reachable through the others -> nothing goes down.
_RW = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()
# dedupe AFTER lower-casing: "A.example.com,a.example.com" used to publish the
# same mirror twice under two different config numbers
MIRRORS = [d for d in dict.fromkeys(x.lower() for x in _list("WAVE_EXTRA_DOMAINS") + ([_RW] if _RW and DOMAIN else []))
           if d and d != DOMAIN and "." in d and _valid_host(d)]
HAS_RAILWAY_DOMAIN = bool(DOMAIN)

_NOS = {}
# allocation order = subscription order (same rank runtime_build.py sorts the
# inbounds by), so the numbers read 1..N top to bottom in the subscription
_TAG_RANK = {LOCKED_TAG: 0, REALITY_TAG: 1, "VLESS HTTPUPGRADE": 2, "VMESS XHTTP": 3,
             "VMESS XHTTP SU": 4, "VLESS WS": 5, "TROJAN WS": 6, "VMESS WS": 7}
def name(route, tag):
    # numbered names: UnboundWavee 1, UnboundWavee 2, ... one number per route.
    # Only relay/mirror labels repeat across inbounds, so only they are keyed by
    # tag: a method that moves to a fallback transport (its inbound missing in
    # one round, present in the next) keeps its number instead of consuming a
    # fresh one and leaving a gap in the published 1..N sequence.
    key = (route, tag) if route.startswith((R_RELAY, "🌐 Mirror")) else route
    if key not in _NOS:
        _NOS[key] = len(_NOS) + 1
    return f"{LOCKED_REMARK} {_NOS[key]}"

# the per-deploy transport shape (wave/transport.py): WS heartbeat + body padding
# that go into the share link, so the client config matches the server's rhythm
_T = {}
try:
    _T = json.load(open(os.environ.get("WAVE_RUN_DIR", "/run/wave") + "/transport.json"))
except Exception:
    pass
_TT = (_T.get("transport") if isinstance(_T, dict) else None) or (_T if isinstance(_T, dict) else {})
if not isinstance(_TT, dict):
    _TT = {}


def base(path, address=None, sni=None, port=443, frag="", alpn="http/1.1", remark=LOCKED_REMARK, fp="chrome", mux=False, tag=None):
    sni = sni or DOMAIN
    own = VPS and sni == DOMAIN and (address or sni) in (DOMAIN, os.environ.get("WAVE_PUBLIC_IP") or DOMAIN)
    if own:
        port = PUB_PORT          # straight to this VPS: its one public port
    h = {"remark": remark, "path": path, "address": address or sni, "port": port, "sni": sni, "host": sni,
         "security": "tls", "alpn": "http/1.1" if SAFE_PLAIN else alpn, "fingerprint": "chrome" if SAFE_FP else fp,
         "allowinsecure": False, "is_disabled": False, "mux_enable": bool(mux and MUX_ON and not SAFE_PLAIN),
         "fragment_setting": frag or None}   # explicit, so no config ever inherits a fragment by accident
    # heartbeat/padding are WebSocket fields. On XHTTP hosts xPaddingBytes would
    # override the inbound's own padding window with the WS one and the server
    # refuses padding outside its range; on HTTPUpgrade/Reality they are invalid.
    # An unknown/absent tag gets neither (fail closed, not "probably WS"), and
    # the transport values are validated before they reach a share link: a
    # malformed padding window would otherwise be handed to every client.
    if tag in ("VLESS WS", "VMESS WS", "TROJAN WS") or tag == LOCKED_TAG:
        _hb = _TT.get("ws_heartbeat")
        if isinstance(_hb, int) and not isinstance(_hb, bool) and 1 <= _hb <= 3600 and not NO_TRANSPORT_FIELDS:
            h["heartbeatPeriod"] = _hb
        _pad = str(_TT.get("ws_padding") or "")
        _m = _re.fullmatch(r"(\d{1,5})-(\d{1,5})", _pad)
        if _m and 0 < int(_m.group(1)) < int(_m.group(2)) <= 10000 and not NO_TRANSPORT_FIELDS:
            h["xPaddingBytes"] = _pad
    return h

def reality_hosts():
    out = []
    for label, fp in (("🛰 Primary", "chrome"), ("🌑 Secondary", "firefox")):
        h = {"remark": name(label, REALITY_TAG), "address": TCP_DOMAIN, "port": TCP_PORT, "sni": REALITY_SNI, "host": "",
             "path": "", "security": "inbound_default", "alpn": "", "fingerprint": "chrome" if SAFE_FP else fp,
             "allowinsecure": False, "is_disabled": False, "mux_enable": bool(label in MUX and MUX_ON and not SAFE_PLAIN), "fragment_setting": None}
        out.append(h)
    return out

def wanted(tag):
    if SELF_SIGNED and tag != REALITY_TAG:
        # Build the full route list only to take its first entry, then roll the
        # numbering back: the unpublished routes must not consume numbers, or
        # the published placeholders read 1, 3, 5, 6, 8, ... instead of 1..N.
        saved = dict(_NOS)
        w = _wanted(tag)
        _NOS.clear(); _NOS.update(saved)
        if not w:
            return w
        h = dict(w[0]); h["is_disabled"] = True       # one switched-off host: no broken TLS link in any subscription
        h["remark"] = name(f"__disabled__:{tag}", tag)
        return [h]
    return _wanted(tag)

def _wanted(tag):
    """All routes for one inbound, best first (MCI / Irancell / TCI / Rightel each have a winner)."""
    if not in_family(tag):
        return []                       # built and running, just not advertised
    if tag == REALITY_TAG:
        return reality_hosts() if REALITY_TAG in PATHS else []
    path = PATHS.get(tag)
    if not path:
        return []
    alpn = "http/1.1"   # XHTTP too: h2 makes an auto client pick stream-up, which dies at the HTTP/1.1 edge hop
    out = []
    n = lambda r: name(r, tag)
    if HAS_RAILWAY_DOMAIN and tag in tunnel_tags():
        for k, ip in enumerate(RELAY_IPS):                             # 🇮🇷 Iran relay = lowest ping
            out.append(base(path, address=ip, port=RELAY_PORT, alpn=alpn, tag=tag, remark=n(R_RELAY + (f" {k + 1}" if len(RELAY_IPS) > 1 else ""))))
    if HAS_RAILWAY_DOMAIN:
        out.extend(direct(tag, path))                               # ⚡ straight to Railway: the 12 methods
        if tag in tunnel_tags():
            for k, d in enumerate(MIRRORS):                        # 🌐 same server, other domain names
                out.append(base(path, address=d, sni=d, alpn=alpn, mux=True, tag=tag, remark=n(f"🌐 Mirror {k + 1}")))
    return out

def tunnel_tags():
    """relay routes go on the 2 strongest transports only (WAVE Core + the fastest one this image has),
       so the list stays short (HTTPUpgrade first: never cut by Railway)"""
    if not HAS_RAILWAY_DOMAIN:
        return set(PATHS)
    fast = next((t for t in ("VMESS XHTTP", "VLESS WS", "VLESS HTTPUPGRADE")
                 if in_family(t) and (not AVAILABLE or t in AVAILABLE)), "VLESS WS")
    # the encrypted XHTTP pair also gets the relay routes (their payload is ciphertext end to end)
    base = {LOCKED_TAG, fast, "VMESS XHTTP", "VMESS XHTTP SU"}
    return {t for t in base if in_family(t)}

def frag_of(profile):
    if not FRAG or not profile:
        return ""
    return FRAG if profile == "strong" else (FRAG_LIGHT or FRAG)

# 🎚 which transport FAMILIES may appear in a subscription.
# Every inbound keeps running (a config handed out before is never broken), but the
# subscription only advertises the families the operator asked for. The default is
# the two that survive the strictest web edges: WebSocket (http/1.1 upgrade, one
# long-lived connection) and XHTTP (HTTP/2 multiplexing, ciphertext bodies).
# HTTPUpgrade and Reality are built and kept, they just do not show up in the sub.
#   WAVE_SUB_FAMILIES=ws,xhttp     (default)
#   WAVE_SUB_FAMILIES=ws,xhttp,httpupgrade,reality   (everything this image builds)
_DEFAULT_FAMILIES = "ws,xhttp"
FAMILY_OF = {
    "VLESS WS": "ws", "VMESS WS": "ws", "TROJAN WS": "ws", "Core": "ws",
    "VMESS XHTTP": "xhttp", "VMESS XHTTP SU": "xhttp",
    "VLESS HTTPUPGRADE": "httpupgrade",
    "VLESS REALITY": "reality",
}

def _families():
    # Unset means the default. A value that is SET is taken literally: unknown
    # entries are dropped with a loud warning and the known remainder stands —
    # falling back to the default silently re-advertised families the operator
    # had just excluded (WAVE_SUB_FAMILIES=reality,typo turned ws+xhttp back
    # on). An explicitly empty value advertises nothing.
    if "WAVE_SUB_FAMILIES" not in os.environ:
        return {x for x in _DEFAULT_FAMILIES.split(",") if x}
    raw = (os.environ.get("WAVE_SUB_FAMILIES") or "").strip().lower()
    fams = {x.strip() for x in raw.replace(" ", ",").split(",") if x.strip()}
    known = set(FAMILY_OF.values())
    unknown = fams - known
    if unknown:
        print(f"[guard] WARNING: WAVE_SUB_FAMILIES has unknown values {sorted(unknown)} "
              f"(known: {sorted(known)}) -> ignoring them, advertising {sorted(fams & known)}", flush=True)
    return fams & known

SUB_FAMILIES = _families()

def in_family(tag):
    # An inbound this build does not know is not advertised: defaulting an
    # unknown tag to "ws" put routes the operator never asked for into every
    # subscription. The locked inbound keeps its ws family under any tag.
    fam = FAMILY_OF.get(tag) or ("ws" if tag == LOCKED_TAG else None)
    return fam is not None and fam in SUB_FAMILIES

# when an inbound is missing in this image, its methods move to the next best transport WITH THE SAME NAME,
# so the 12 names never change and never repeat (XHTTP -> HTTPUpgrade -> WebSocket, HTTPUpgrade -> WebSocket).
# The fallback chain is filtered by WAVE_SUB_FAMILIES too, so a method never
# silently lands on a transport the operator asked to keep out of the subscription.
XH_TAGS = {"VMESS XHTTP", "VMESS XHTTP SU"}
FALLBACK = {"VMESS XHTTP SU": ("VMESS XHTTP", "VLESS HTTPUPGRADE", "VLESS WS"),
            "VMESS XHTTP": ("VLESS HTTPUPGRADE", "VLESS WS"),
            "VLESS HTTPUPGRADE": ("VLESS WS",)}

def _fallback_of(tag):
    return tuple(t for t in FALLBACK.get(tag, ()) if in_family(t))

# per-deploy fingerprint + fragment variety (wave/txshape.py). The ALPN window is
# deliberately NOT varied: every transport here goes through an HTTP/1.1 edge
# hop, so a config that claimed h2 would make an "auto" client pick stream-up
# and then never connect.
_TX = {}
try:
    _TX = json.load(open(os.environ.get("WAVE_RUN_DIR", "/run/wave") + "/txshape.json"))
except Exception:
    pass
_AS = (_TX.get("seed_hint") or "") if isinstance(_TX, dict) else ""
if not isinstance(_AS, str):
    _AS = ""
# validate the pools before they reach a share link: a malformed txshape.json
# (a string instead of a list) made _fp_for/_fr_for pick single CHARACTERS as
# the fingerprint/fragment, and an unknown fingerprint value makes the panel
# reject the whole host write
_KNOWN_FP = {"chrome", "firefox", "safari", "ios", "android", "edge", "random"}
_TX_FPS = [x for x in (_TX.get("fingerprints") if isinstance(_TX, dict) else None) or []
           if isinstance(x, str) and x in _KNOWN_FP] or [
    "chrome", "firefox", "safari", "ios", "android", "edge", "random"]
_TX_FRS = [x for x in (_TX.get("fragments") if isinstance(_TX, dict) else None) or []
           if x in ("", "light", "strong")] or ["", "light", "strong"]


def _fp_for(transport, index, fallback):
    """A fingerprint spelling for one config. Config #1 keeps its fixed one."""
    if not _AS or index == 0:
        return fallback
    import hashlib as _h
    pool = ("chrome", "firefox", "safari", "ios") if "xhttp" in str(transport or "").lower() else _TX_FPS
    key = ("%s|fp|%s" % (_AS, index)).encode()
    return pool[int(_h.sha256(key).hexdigest()[:8], 16) % len(pool)]


def _fr_for(index, fallback):
    """A fragment profile for one config (client-side only, never the server)."""
    if not _AS or index == 0:
        return fallback
    import hashlib as _h
    key = ("%s|fr|%s" % (_AS, index)).encode()
    return _TX_FRS[int(_h.sha256(key).hexdigest()[:8], 16) % len(_TX_FRS)]


def plan_12():
    out = []
    for _i, m in enumerate(METHODS):
        t, label, fp, alpn, prof = (m[0] or LOCKED_TAG), m[1], m[2], m[3], m[4]
        # the two fields that can safely vary: the fingerprint spelling and the
        # client-side fragment profile. alpn stays http/1.1 (see the note above).
        fp = _fp_for(t, _i, fp)
        prof = _fr_for(_i, prof)
        # a method whose own transport family is not advertised is dropped outright;
        # it must not be moved onto another family either
        if not in_family(t):
            continue
        if AVAILABLE and t not in AVAILABLE:
            alt = next((x for x in _fallback_of(t) if x in AVAILABLE), None)
            if not alt:
                continue
            t, alpn = alt, "http/1.1"   # everything through the edge = http/1.1 only (see _wanted)
            taken = [((x[0] or LOCKED_TAG), x[2], x[4]) for x in METHODS] + [(o[0], o[2], o[4]) for o in out]
            if (t, fp, prof) in taken:         # moved onto a transport that already has this exact setup: keep it a different config
                fp = next((f for f in ("android", "safari", "edge", "firefox", "ios", "chrome", "random") if (t, f, prof) not in taken), "android")
        out.append((t, label, fp, alpn, prof))
    return out

def direct(tag, path):
    """this inbound's share of the 12 direct methods (names stay the same even when a transport is missing).

    Two filters apply: the inbound must exist in this image (AVAILABLE) and its
    transport FAMILY must be advertised (WAVE_SUB_FAMILIES). A disabled family
    keeps its inbound running for configs already handed out, but the subscription
    stops offering it."""
    out, seen = [], set()
    if not in_family(tag):
        return out
    for t, label, fp, alpn, prof in plan_12():
        if t != tag or label in seen:
            continue
        seen.add(label)
        mux = label in MUX and t not in XH_TAGS          # XHTTP has its own multiplexing
        if label == "🚀 Edge":
            label = REGION + " Rocket"
        out.append(base(path, frag=frag_of(prof), alpn=alpn, fp=fp, remark=name(label, tag), mux=mux, tag=tag))
    return out

CORE = ("remark", "address", "port", "sni", "host", "path", "security", "alpn", "fingerprint", "heartbeatPeriod", "xPaddingBytes")

def same(cur, want):
    # core fields must match; extra fields only if this Marzban version has them (no endless re-writes).
    # Stale transport fields in cur that want omits (XHTTP/HTTPUpgrade/Reality) ARE drift:
    # left alone, a pre-fix host keeps the invalid padding forever.
    if any(cur.get(k) not in (None, 0, "") and k not in want for k in ("heartbeatPeriod", "xPaddingBytes")):
        return False   # 0/"" is a panel-normalised "unset", not drift to rewrite every round
    return all(cur.get(k) == v for k, v in want.items() if k in CORE or k in cur)

def is_default(h):
    # a malformed (non-dict) entry counts as default so sync() rewrites it
    # clean instead of crashing the whole guard round on h.get
    return (not h) or not isinstance(h, dict) or "{SERVER_IP}" in str(h.get("address", ""))

def ours(tag, lst):
    """Still managed by us: every host has our name (numbered or an old auto name) and our path."""
    if not isinstance(lst, list) or not all(isinstance(h, dict) for h in lst):
        return False
    p = {(PATHS.get(tag) or "").split("?")[0], OLD_PATHS.get(tag, "")} - {""}
    pre = tuple(r + " ✦ " for r in (LOCKED_REMARK,) + OLD_REMARKS)
    # \d+, not \d{1,3}: with enough relay/mirror routes name() passes 999, and
    # a capped pattern stopped recognising our own hosts, leaving them stale
    num = _re.compile(r"^(?:{0}) ?\d+$".format("|".join(_re.escape(x) for x in (LOCKED_REMARK,) + OLD_REMARKS)))
    def named(h):
        r = str(h.get("remark") or "")
        return h.get("remark") in OLD_AUTO | OLD_NAMES | {LOCKED_REMARK} | set(OLD_REMARKS) or r.startswith(pre) or bool(num.match(r))
    if tag == REALITY_TAG:
        # Reality hosts carry no path; named-by-us is the ownership signal,
        # otherwise stale Reality routes never leave the subscription.
        return bool(lst) and all(named(h) for h in lst)
    return bool(lst) and all(named(h) and str(h.get("path") or "").split("?")[0] in p for h in lst)

def req(method, path, data=None, token=None, form=False):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if data is not None:
        if form:
            data = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(data).encode()
            h["Content-Type"] = "application/json"
    r = urllib.request.Request(API + path, data=data, headers=h, method=method)
    return json.loads(urllib.request.urlopen(r, timeout=10).read() or b"null")

def sync(hosts, tag):
    want = wanted(tag)
    cur = hosts.get(tag) if isinstance(hosts.get(tag), list) else []
    if not want:
        # Nothing may be advertised for this inbound (its family was excluded,
        # or Reality was switched off): the stale hosts must actually leave
        # the subscription. Returning False here kept yesterday's routes in
        # every subscription forever. Only our own hosts are cleared; a list
        # the operator renamed is theirs and stays.
        if cur and (tag == LOCKED_TAG or ours(tag, cur) or
                    all(is_default(h) for h in cur)):
            hosts[tag] = []
            return True
        return False
    if len(cur) == len(want) and all(isinstance(c, dict) and same(c, w) for c, w in zip(cur, want)):
        return False
    tmpl = cur[0] if cur and isinstance(cur[0], dict) else {}
    new = []
    for w in want:
        h = dict(tmpl); h.update(w)
        for k in ("heartbeatPeriod", "xPaddingBytes"):
            if k not in w:
                h.pop(k, None)   # template must not re-inject WS-only fields
        new.append(h)
    hosts[tag] = new
    return True

if not DOMAIN:
    print("[guard] WARNING: no domain yet. Generate a Railway domain (port 8080) and redeploy.", flush=True)
else:
    print(f"[guard] region {REGION} | {len(METHODS)} direct methods | relay routes on 2 transports: "
          f"relay {len(RELAY_IPS)}, mirrors {len(MIRRORS)}"
          f" | fragment {'on' if FRAG else 'off'}", flush=True)

while True:
    try:
        cred = json.load(open("/run/wave/system.json"))
        tok = req("POST", "/api/admin/token", cred, form=True)["access_token"]
        hosts = req("GET", "/api/hosts", token=tok)
        AVAILABLE = {t for t in hosts if t in PATHS}
        changed = False
        changed_tags = set()
        # renumber from scratch every round, in subscription order: a number
        # kept from an earlier round (an inbound that appeared late, a relay
        # route that moved transport, a list the operator took over) left a
        # permanent gap in the published UnboundWavee 1..N sequence
        _NOS.clear()
        for tag in sorted(hosts, key=lambda t: (_TAG_RANK.get(t, 50), t)):
            lst = hosts[tag]
            # Reality routes need no web domain (TCP proxy / VPS port): sync
            # them even before a domain exists, or their stale/default hosts
            # stay in the subscription. TLS routes still wait for the domain.
            if not DOMAIN and tag != REALITY_TAG:
                continue
            lst = lst if isinstance(lst, list) else []
            if tag == LOCKED_TAG or is_default(lst[0] if lst else None) and all(is_default(h) for h in lst) or ours(tag, lst):
                if sync(hosts, tag):
                    changed = True
                    changed_tags.add(tag)
                    print(f"[guard] {'locked inbound restored' if tag == LOCKED_TAG else 'routes updated for ' + tag}", flush=True)
        if DOMAIN and LOCKED_TAG not in hosts:
            print("[guard] locked inbound not loaded yet", flush=True)
        if changed:
            try:
                # re-read: an operator edit in the panel since our GET must not
                # be silently overwritten for tags we did not change
                fresh = req("GET", "/api/hosts", token=tok)
                for tag in fresh:
                    if hosts.get(tag) == fresh.get(tag):
                        continue
                    if tag in changed_tags:
                        # exactly the tags sync() rewrote -- including a list it
                        # CLEARED to [] (ours() is False for [], which used to
                        # discard the clearing and PUT the stale hosts back)
                        fresh[tag] = hosts[tag]
                hosts = fresh
                req("PUT", "/api/hosts", hosts, token=tok)
            except urllib.error.HTTPError as he:
                if he.code in (400, 422):
                    # this Marzban version rejected a fragment / fingerprint value -> plain chrome + no fragment,
                    # every config keeps working (and keeps its own name)
                    why = he.read().decode(errors="ignore")[:300]
                    print(f"[guard] panel rejected a host value ({he.code}): {why}", flush=True)
                    print("[guard] retrying with safe values (chrome, no fragment); every config keeps its name", flush=True)
                    FRAG = ""; SAFE_FP = True; NO_TRANSPORT_FIELDS = True
                    for tag in list(hosts):
                        if tag == LOCKED_TAG or ours(tag, hosts[tag]):
                            for h in hosts[tag]:
                                h["fragment_setting"] = None; h["fingerprint"] = "chrome"
                                h.pop("heartbeatPeriod", None); h.pop("xPaddingBytes", None)
                    try:
                        req("PUT", "/api/hosts", hosts, token=tok)
                    except urllib.error.HTTPError as he2:
                        if he2.code not in (400, 422):
                            raise
                        # still refused: last safe step = plain http/1.1 and no Mux (works on every Marzban version)
                        print(f"[guard] still rejected ({he2.code}): {he2.read().decode(errors='ignore')[:300]}", flush=True)
                        print("[guard] last safe step: http/1.1 + no Mux on our configs", flush=True)
                        SAFE_PLAIN = True
                        for tag in list(hosts):
                            if tag == LOCKED_TAG or ours(tag, hosts[tag]):
                                for h in hosts[tag]:
                                    # Reality hosts carry alpn "" by design; stamping
                                    # http/1.1 here made same() see drift next round
                                    # and rewrite (and re-reject) them every 20s
                                    if tag != REALITY_TAG:
                                        h["alpn"] = "http/1.1"
                                    if "mux_enable" in h: h["mux_enable"] = False
                        req("PUT", "/api/hosts", hosts, token=tok)
                else:
                    raise
    except Exception as e:
        print("[guard] waiting for panel:", e, flush=True)
    time.sleep(20)

