# Rebuilds the Xray config on every start from the repo files.
# The panel's Core Settings are read-only, so the repo is the single source of truth:
# no stale config from an old deploy, no corrupt JSON, and the locked inbound is always first.
# ⚡ Fast transports are added ONLY when this image's Xray AND Marzban both support them,
#    so a newer feature can never stop the core (all WS configs keep working no matter what).
import hashlib, json, os, re, shutil, subprocess, sys, time
DST = "/var/lib/marzban/runtime.json"
base = json.load(open(os.environ.get("RT", "/opt") + "/runtime.json"))
locked = json.load(open(os.environ.get("RT", "/opt") + "/anchor.json"))
if os.path.exists(DST):
    try:
        json.load(open(DST))
    except Exception:
        _broken = DST + f".broken-{int(time.time())}"
        shutil.copy(DST, _broken)
        try:
            os.chmod(_broken, 0o600)      # the broken copy may hold the Reality key
        except OSError:
            pass
        print("[lock] old config was corrupt, backed up and replaced", flush=True)

def xray_version():
    exe = os.environ.get("XRAY_EXECUTABLE_PATH") or shutil.which("xray") or "/usr/local/bin/xray"
    try:
        out = subprocess.run([exe, "version"], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"Xray (\d+)\.(\d+)\.(\d+)", out)
        return tuple(int(v) for v in m.groups()) if m else (0, 0, 0)
    except Exception:
        return (0, 0, 0)

_MARZBAN_KNOWS = {}
def marzban_knows(word):
    if word in _MARZBAN_KNOWS:
        return _MARZBAN_KNOWS[word]
    found = False
    for root, _, files in os.walk("/code/app"):
        for f in files:
            if f.endswith(".py"):
                try:
                    if word in open(os.path.join(root, f), encoding="utf-8", errors="ignore").read():
                        found = True
                        break
                except Exception:
                    pass
        if found:
            break
    _MARZBAN_KNOWS[word] = found
    return found

# the per-deploy transport shape (wave/transport.py, stored in wave_identity.json):
# WS/HTTPUpgrade inbounds carry this install's own keep-alive rhythm, so two
# deployments never share the same WebSocket/HTTPUpgrade fingerprint.
_T = {}
try:
    import json as _json
    _T = _json.load(open(os.path.join(os.environ.get("WAVE_RUN_DIR", "/run/wave"), "transport.json")))
except Exception:
    pass
_TT = (_T.get("transport") if isinstance(_T, dict) else None) or (_T if isinstance(_T, dict) else {})
if not isinstance(_TT, dict):
    _TT = {}


def _ka_int(v, default):
    # keepalive values land in Xray sockopt verbatim: a string/huge/negative
    # value from a malformed transport.json would make Xray refuse the config
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 3600 else default

def inbound(tag, port, net, settings):
    ka = _TT.get("ws_keepalive") or {}
    if not isinstance(ka, dict):
        ka = {}
    return {"tag": tag, "listen": "127.0.0.1", "port": port, "protocol": "vless",
            "settings": {"clients": [], "decryption": "none"},
            "streamSettings": dict({"network": net, "security": "none",
                                    "sockopt": {"tcpKeepAliveIdle": _ka_int(ka.get("idle"), 30),
                                                "tcpKeepAliveInterval": _ka_int(ka.get("interval"), 15)}}, **settings),
            "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True}}

# 🔐 per-install config paths (wave_paths.py makes them once and keeps them in the Volume)
def P(k, default):
    v = (os.environ.get("WAVE_P_" + k) or "").strip()
    return v if re.fullmatch(r"/[A-Za-z0-9/_-]{3,120}", v) else default
B = P("CORE", "/cdn/wave")
PX = {k: P(k, B + "/" + k.lower()) for k in ("V", "M", "T", "U", "X", "S")}
SUB = {"VLESS WS": PX["V"], "VMESS WS": PX["M"], "TROJAN WS": PX["T"]}
locked["tag"] = (os.environ.get("WAVE_TAG") or locked.get("tag") or "Core").strip() or locked.get("tag") or "Core"
if not isinstance(locked.get("streamSettings"), dict):
    locked["streamSettings"] = {"network": "ws", "security": "none"}
if not isinstance(locked["streamSettings"].get("wsSettings"), dict):
    locked["streamSettings"]["wsSettings"] = {}
locked["streamSettings"]["wsSettings"]["path"] = B
for _i in base.get("inbounds", []) if isinstance(base.get("inbounds"), list) else []:
    if not isinstance(_i, dict):
        continue
    _ws = (_i.get("streamSettings") or {}).get("wsSettings") if isinstance(_i.get("streamSettings"), dict) else None
    if isinstance(_ws, dict) and _i.get("tag") in SUB:
        _ws["path"] = SUB[_i["tag"]]
if not isinstance(base.get("inbounds"), list):
    base["inbounds"] = []
base["inbounds"] = [i for i in base["inbounds"] if isinstance(i, dict)]
if not isinstance(base.get("outbounds"), list):
    base["outbounds"] = []
base["outbounds"] = [o for o in base["outbounds"] if isinstance(o, dict)]
print("[lock] config paths ready", flush=True)

ver = xray_version()
# persona-driven traffic shape: the install's persona (wave/personas.py) is the
# single source of truth — website, multiplexing, padding, heartbeat and
# keepalive all describe ONE coherent web product. The preset pools below are
# only a fallback for the rare case the package cannot be imported, so a
# config-builder failure can never stop a deploy.
import sys  # noqa: E402
for _p in ("/opt", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    from wave.crypto import write_private
except Exception:                    # the helper is optional at runtime; keep the same guarantees without it
    def write_private(path, data, mode=0o600):
        # atomic + owner-only from the first byte, like wave.crypto.write_private:
        # a plain open("w") follows a pre-planted symlink and a crash mid-write
        # leaves a corrupt runtime.json (which carries the Reality key)
        import secrets as _secrets
        d = os.path.dirname(path) or "."
        os.makedirs(d, exist_ok=True)
        raw = data if isinstance(data, bytes) else str(data).encode()
        fd = tmp = None
        for _ in range(16):
            tmp = f"{path}.tmp-{_secrets.token_hex(6)}"
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
                break
            except FileExistsError:
                continue
        if fd is None:
            raise FileExistsError(f"could not create a temporary file next to {path}")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try: os.remove(tmp)
            except OSError: pass
            raise
        return path
try:
    from wave.personas import PERSONAS, traffic_of
except Exception:
    PERSONAS, traffic_of = None, None
_site = (os.environ.get("WAVE_SITE") or "0")
_dom = (os.environ.get("PANEL_DOMAIN") or os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "")
_seed = int(hashlib.sha256(f"{_site}:{_dom}".encode()).hexdigest(), 16)
_persona = None
if PERSONAS:
    try:
        _pi = int(_site) % len(PERSONAS)
        _persona = traffic_of(PERSONAS[_pi])
        print(f"[lock] persona: {PERSONAS[_pi]['name']} ({PERSONAS[_pi]['id']})", flush=True)
    except Exception as e:
        print(f"[lock] persona lookup failed ({e}) -> preset pools", flush=True)
if not isinstance(_persona, dict):
    _persona = None            # malformed persona shape -> preset pools, never a crash further down
XMUX_PRESETS = [
    {"maxConcurrency": "4-8",  "cMaxReuseTimes": "16-32", "hMaxRequestTimes": "120-300", "hMaxReusableSecs": "600-1200",  "hKeepAlivePeriod": 60},
    {"maxConcurrency": "6-12", "cMaxReuseTimes": "24-48", "hMaxRequestTimes": "180-400", "hMaxReusableSecs": "900-1800",  "hKeepAlivePeriod": 90},
    {"maxConcurrency": "2-6",  "cMaxReuseTimes": "12-24", "hMaxRequestTimes": "90-240",  "hMaxReusableSecs": "480-960",   "hKeepAlivePeriod": 45},
    {"maxConcurrency": "8-16", "cMaxReuseTimes": "32-64", "hMaxRequestTimes": "240-600", "hMaxReusableSecs": "1200-2400", "hKeepAlivePeriod": 120},
    {"maxConcurrency": "3-7",  "cMaxReuseTimes": "20-40", "hMaxRequestTimes": "150-360", "hMaxReusableSecs": "720-1440",  "hKeepAlivePeriod": 75},
    {"maxConcurrency": "5-10", "cMaxReuseTimes": "28-56", "hMaxRequestTimes": "200-450", "hMaxReusableSecs": "1080-2160", "hKeepAlivePeriod": 105},
    {"maxConcurrency": "2-4",  "cMaxReuseTimes": "10-20", "hMaxRequestTimes": "60-180",  "hMaxReusableSecs": "360-720",   "hKeepAlivePeriod": 30},
]
XPAD_PRESETS = ["100-800", "150-900", "80-600", "200-1200", "120-700", "90-450", "180-1100"]
HB_PRESETS = [30, 25, 40, 35, 28, 45, 32]
# per-install TCP keepalive shape: idle/interval vary so connection-lifecycle patterns differ between installs
TCPKA_PRESETS = [
    {"tcpKeepAliveIdle": 30, "tcpKeepAliveInterval": 15},
    {"tcpKeepAliveIdle": 45, "tcpKeepAliveInterval": 20},
    {"tcpKeepAliveIdle": 60, "tcpKeepAliveInterval": 30},
    {"tcpKeepAliveIdle": 20, "tcpKeepAliveInterval": 10},
    {"tcpKeepAliveIdle": 50, "tcpKeepAliveInterval": 25},
    {"tcpKeepAliveIdle": 35, "tcpKeepAliveInterval": 18},
    {"tcpKeepAliveIdle": 75, "tcpKeepAliveInterval": 35},
]
_tcpka = (_persona or {}).get("tcp_keepalive")
TCPKA = dict(_tcpka) if isinstance(_tcpka, dict) else {}
TCPKA = {"tcpKeepAliveIdle": _ka_int(TCPKA.get("idle"), 30), "tcpKeepAliveInterval": _ka_int(TCPKA.get("interval"), 15)} if TCPKA else TCPKA_PRESETS[(_seed >> 24) % len(TCPKA_PRESETS)]

def _range_shift(rng, factor, add=1):
    """Shift a "lo-hi" range so the two endpoints of one install differ.

    `factor` scales both ends (2 = the second endpoint allows about twice the
    concurrency of the first, 1 = unchanged); `add` is the minimum width kept
    after the floor, because a window that collapsed to "4-4" is not a range a
    real client could use. Everything stays inside 1..100000.
    """
    try:
        _parts = str(rng or "").split("-")
        if len(_parts) != 2:
            raise ValueError(rng)
        lo, hi = (int(x) for x in _parts)
    except (TypeError, ValueError):
        return rng   # junk in, junk out; _xmux_clean keeps junk from reaching here
    if lo > hi:
        lo, hi = hi, lo
    lo = max(1, min(100000, int(lo * factor)))
    hi = max(1, min(100000, int(hi * factor)))
    if hi - lo < add:
        hi = min(100000, lo + add)
        if hi - lo < add:
            lo = max(1, hi - add)
    return f"{lo}-{hi}"


def _scale_window(win, lo_f, hi_f):
    """Scale both ends of a "lo-hi" padding window (guarded: lo < hi, 20..10000,
    the same ceiling the XPAD clamp below applies: a scaled window past it made
    Xray refuse the config and the fallback dropped BOTH XHTTP inbounds)."""
    try:
        _parts = str(win or "").split("-")
        if len(_parts) != 2:
            raise ValueError(win)
        lo, hi = (int(x) for x in _parts)
    except (TypeError, ValueError):
        return win   # junk in, junk out; XPAD is validated before it reaches here
    lo = max(20, min(10000, int(lo * lo_f)))
    hi = max(20, min(10000, int(hi * hi_f)))
    if lo >= hi:
        hi = min(10000, lo + 40)
        lo = max(20, hi - 40)
    return f"{lo}-{hi}"


def _xmux_clean(xmux, preset):
    """Persona xmux, field by field: only validated values reach Xray.

    The dict used to be copied verbatim, so one malformed field (a string
    where a range belongs, a negative/huge number, a nested dict) made Xray
    refuse the whole config and the xray-test fallback dropped BOTH XHTTP
    inbounds instead of just repairing that field. Unknown keys are dropped
    for the same reason."""
    out = dict(preset)
    if isinstance(xmux, dict):
        for k in ("maxConcurrency", "cMaxReuseTimes", "hMaxRequestTimes", "hMaxReusableSecs"):
            v = xmux.get(k)
            if isinstance(v, str) and re.fullmatch(r"\d{1,6}-\d{1,6}", v):
                lo, hi = (int(x) for x in v.split("-"))
                if lo <= hi <= 100000:
                    out[k] = v
        v = xmux.get("hKeepAlivePeriod")
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 3600:
            out["hKeepAlivePeriod"] = v
    out["maxConnections"] = 0
    return out


extra = []
if os.environ.get("WAVE_FAST", "1") != "0":
    # HTTPUpgrade: same path as WS through any HTTPS edge, but lighter (no WS framing) -> faster
    if ver >= (1, 8, 9) and marzban_knows("httpupgrade"):
        extra.append(inbound("VLESS HTTPUPGRADE", 2005, "httpupgrade", {"httpupgradeSettings": {"path": PX["U"]}}))
    # 🔒 Encrypted XHTTP only: ordinary HTTP/1.1 + HTTP/2 requests whose bodies are VMess AEAD ciphertext.
    #   An edge that ends TLS sees random bytes, not the sites the user opens. No plaintext XHTTP is created.
    #     packet-up  = many short uploads + one download stream (passes every web edge, best on strict operators)
    #     stream-up  = one long upload + one download stream (needs h2 end to end; see mode note below)
    #   Each has its own path so nginx sends it to its own port.
    #   disableInsecureEncryption rejects legacy non-AEAD VMess clients.
    XH = os.environ.get("WAVE_XHTTP", "1") != "0"
    # random padding on every XHTTP request/response: sizes look like ordinary web requests, not fixed-size chunks
    XPAD = (os.environ.get("WAVE_XPADDING") or "").strip() or (_persona or {}).get("padding") or XPAD_PRESETS[(_seed >> 8) % len(XPAD_PRESETS)]
    if not isinstance(XPAD, str) or not re.fullmatch(r"\d{1,5}-\d{1,5}", XPAD):
        XPAD = XPAD_PRESETS[0]
    # Per-request padding, not per-persona: Xray picks a fresh random size in this
    # window for EVERY request and response, so two consecutive requests of the
    # same install never carry the same body size. A fixed pad (or one narrow
    # range shared by every install) is exactly what a size histogram would show.
    # The window itself is widened a little per install, seeded from the persona,
    # so even the distribution shape differs between deployments.
    try:
        _plo, _phi = (int(x) for x in XPAD.split("-")[:2])
    except Exception:
        _plo, _phi = 100, 800
    if _plo > _phi:
        _plo, _phi = _phi, _plo
    # clamp to a window Xray accepts: an out-of-range env/persona value used
    # to make the xray test drop BOTH XHTTP inbounds instead of just fixing
    # the padding (the per-endpoint scaling below clamps the same way)
    _plo = max(20, min(10000, _plo))
    _phi = max(_plo + 1, min(10000, _phi))
    if _phi <= _plo:
        _plo = _phi - 1
    _jitter = (_seed >> 12) % 3
    if _jitter == 0:                       # wider: occasional large replies
        _phi = int(_phi * 1.6)
    elif _jitter == 1:                     # narrower and lower: chat-like
        _plo = max(40, int(_plo * 0.7))
        _phi = int(_phi * 0.8)
    else:                                  # mostly small with a rare burst
        _phi = max(_phi, _plo + 200)
    # the jitter runs AFTER the clamp above, so re-clamp: _phi * 1.6 pushed a
    # valid 8000-10000 window to 16000, and the narrower branch could invert a
    # tiny window (20-21 -> 40-16)
    _phi = max(21, min(10000, _phi))
    _plo = max(20, min(_phi - 1, _plo))
    XPAD = f"{_plo}-{_phi}"

    if XH and ver >= (24, 11, 0) and marzban_knows("xhttp"):
        # client-side connection reuse (goes into the share link "extra"): one HTTP/2 connection is reused for
        # many requests, like a browser loading media, instead of a fresh handshake for every chunk
        # browser-like multiplexing: a few requests at a time over ONE warm HTTP/2 connection,
        # shape picked per install so two servers never look identical
        _xmux = (_persona or {}).get("xmux")
        XMUX = _xmux_clean(_xmux, XMUX_PRESETS[_seed % len(XMUX_PRESETS)])
        # Burst shape: a real product page opens a handful of streams at once and
        # then goes quiet. Deriving the concurrency range from the persona's
        # request mix keeps that "page load, pause, page load" rhythm instead of a
        # flat stream that a traffic analyser reads as a tunnel.
        _burst = (_persona or {}).get("burst")
        if isinstance(_burst, (list, tuple)) and len(_burst) >= 3 and isinstance(_burst[2], (int, float)) \
                and not isinstance(_burst[2], bool):
            _parts = str(XMUX.get("maxConcurrency", "4-8")).split("-")[:2]
            try:
                lo, hi = int(_parts[0]), int(_parts[1])
            except (ValueError, IndexError):
                lo, hi = 4, 8
            # share of large fetches, clamped to 0..1: NaN/inf/huge values from
            # a malformed persona crashed int() and took the whole builder down
            big = min(1.0, max(0.0, float(_burst[2])))
            hi = max(hi, 4 + int(big * 16))                   # heavy personas burst more
            lo = max(2, min(lo, hi - 1))
            XMUX["maxConcurrency"] = f"{lo}-{hi}"
        # Each XHTTP path gets its OWN shape, not one shared value: a probe that
        # compares the two endpoints of one install would otherwise see the same
        # padding window, the same concurrency range and the same post cadence on
        # both — a pattern no real API repeats across two different endpoints.
        #
        #   X  (batch/packet-up)   : many short posts, so a narrow window and more concurrency
        #   S  (sync/stream-up)    : one long upload + one long download, so a wider window and
        #                            a low concurrency (it carries a stream, not a burst)
        #
        # scMaxEachPostBytes / scMinPostsIntervalMs are Xray 24.9+ knobs that bound
        # how a client may post; they are only written when the installed core
        # advertises them, so an older image never gets an unstartable config.
        _xy = 0
        # mode MUST be packet-up, not auto: Marzban copies this mode into the share
        # link, and an "auto" client that negotiates h2 with the TLS edge picks
        # stream-up (one never-ending streaming POST). The edge and nginx both
        # speak HTTP/1.1 to this inbound, so that upload stalls at the middlebox
        # and the config never pings. packet-up (short POSTs + one GET stream)
        # is the mode that survives an HTTP/1.1 reverse-proxy hop.
        for _tag, _port, _key, _mode in (("VMESS XHTTP", 2008, "X", "packet-up"), ("VMESS XHTTP SU", 2009, "S", "packet-up")):
            _xm = dict(XMUX)
            _pad = XPAD
            if _key == "X":
                # burst endpoint: clamp the concurrency toward the higher half
                _xm["maxConcurrency"] = _range_shift(_xm.get("maxConcurrency"), 1.6)
                _pad = _scale_window(XPAD, 0.7, 0.85)
            else:
                # streaming endpoint: few streams, a wider body window
                _xm["maxConcurrency"] = _range_shift(_xm.get("maxConcurrency"), 0.5)
                _xm["cMaxReuseTimes"] = _range_shift(_xm.get("cMaxReuseTimes"), 2, 2)
                _pad = _scale_window(XPAD, 1.35, 1.5)
            _xhttp = {"path": PX[_key], "mode": _mode, "xPaddingBytes": _pad, "xmux": _xm}
            if ver >= (24, 9, 0):
                # a real client posts in a bounded window; both endpoints get a
                # different bound so the two read as different API calls
                _xhttp["scMaxEachPostBytes"] = (1000000 if _key == "X" else 5000000) + (_seed % 7) * 250000
                _xhttp["scMinPostsIntervalMs"] = 30 + (_seed % 5) * 10 if _key == "X" else 60 + (_seed % 4) * 15
            extra.append({"tag": _tag, "listen": "127.0.0.1", "port": _port, "protocol": "vmess",
                          "settings": {"clients": [], "disableInsecureEncryption": True},
                          "streamSettings": {"network": "xhttp", "security": "none",
                                             "xhttpSettings": _xhttp,
                                             "sockopt": dict(TCPKA)},
                          "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True}})
            _xy += 1

# 🛰 VLESS REALITY on a Railway TCP Proxy (optional): raw TCP, no web edge in between -> the lowest overhead.
#    Only when you turn on Settings > Networking > TCP Proxy for this service (Railway then sets these variables).
#    On a web edge it is OFF by default: raw TLS to an SNI that does not match the Railway domain does not look
#    like an HTTPS app. WAVE_REALITY=1 turns it on when you accept that; VPS mode keeps it on by default.
REALITY_TAG = "VLESS REALITY"
def reality_keys():
    for kf in ("/var/lib/marzban/wave_reality.json",):
        try:
            k = json.load(open(kf))
        except Exception:
            continue
        if isinstance(k, dict) and k.get("private") and k.get("sid") and re.fullmatch(r"[A-Za-z0-9_-]{40,50}", str(k["private"])) \
                and re.fullmatch(r"([0-9a-fA-F]{2}){1,8}", str(k["sid"])):
            return k
    exe = os.environ.get("XRAY_EXECUTABLE_PATH") or shutil.which("xray") or "/usr/local/bin/xray"
    out = subprocess.run([exe, "x25519"], capture_output=True, text=True, timeout=10).stdout
    m = re.search(r"Private\s*key:\s*(\S+)", out, re.I)
    if not m:
        raise RuntimeError("xray x25519 gave no key")
    k = {"private": m.group(1), "sid": os.urandom(4).hex()}
    kf = "/var/lib/marzban/wave_reality.json"
    write_private(kf, json.dumps(k), 0o600)   # 0600 from the first byte: same key forever = configs never break
    return k
VPS = os.environ.get("WAVE_MODE") == "vps"
try:
    _rp = int(os.environ.get("RAILWAY_TCP_APPLICATION_PORT") or 0)
except ValueError:
    _rp = 0
if VPS:
    _rp = 2010          # VPS mode: nginx stream sends the Reality SNI here from the one public port (with PROXY protocol)
if _rp and os.environ.get("WAVE_REALITY", "1" if VPS else "0") != "0":
    if _rp in (8080, 8000, 8090, 8081, 8088, 7443, 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009) or not 1024 <= _rp <= 65535:
        print(f"[lock] TCP Proxy port {_rp} is already used inside -> set the TCP Proxy port to 2010 (Reality skipped)", flush=True)
    elif ver >= (1, 8, 0) and marzban_knows("reality"):
        try:
            k = reality_keys(); sni = (os.environ.get("WAVE_REALITY_SNI") or "www.speedtest.net").strip().lower()
            if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", sni):
                print(f"[lock] WAVE_REALITY_SNI={sni!r} is not a hostname -> using www.speedtest.net", flush=True)
                sni = "www.speedtest.net"
            extra.append({"tag": REALITY_TAG, "listen": "127.0.0.1" if VPS else "0.0.0.0", "port": _rp, "protocol": "vless",
                          "settings": {"clients": [], "decryption": "none"},
                          "streamSettings": {"network": "tcp", "security": "reality",
                                             "realitySettings": {"show": False, "dest": sni + ":443", "xver": 0, "serverNames": [sni],
                                                                 "privateKey": k["private"], "shortIds": [k["sid"]]},
                                             "sockopt": dict({"tcpFastOpen": True, "tcpKeepAliveIdle": 30, "tcpKeepAliveInterval": 15},
                                                             **({"acceptProxyProtocol": True} if VPS else {}))},
                          "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True}})
            print(f"[lock] Reality on {'the public VPS port' if VPS else f'TCP Proxy port {_rp}'} (sni {sni})", flush=True)
        except Exception as e:
            print(f"[lock] Reality skipped: {e}", flush=True)
elif _rp and not VPS:
    print("[lock] Reality off on this web edge (set WAVE_REALITY=1 to turn it on)", flush=True)

# 🚀 BBR: much steadier speed on lossy mobile networks. Turned on ONLY if this server's kernel allows it for us
#    (otherwise Xray would refuse to connect, so we never guess).
def bbr_ok():
    try:
        allowed = open("/proc/sys/net/ipv4/tcp_allowed_congestion_control").read().split()
        avail = open("/proc/sys/net/ipv4/tcp_available_congestion_control").read().split()
        return "bbr" in allowed and "bbr" in avail and os.environ.get("WAVE_BBR", "1") != "0"
    except Exception:
        return False
BBR = bbr_ok()
if BBR:
    for o in base.get("outbounds", []):
        if o.get("protocol") == "freedom":
            if not isinstance(o.get("streamSettings"), dict):
                o["streamSettings"] = {}
            if not isinstance(o["streamSettings"].get("sockopt"), dict):
                o["streamSettings"]["sockopt"] = {}
            o["streamSettings"]["sockopt"]["tcpcongestion"] = "bbr"
    for i in extra:
        if i.get("tag") == "VLESS REALITY":
            i["streamSettings"]["sockopt"]["tcpcongestion"] = "bbr"
print(f"[lock] BBR {'on' if BBR else 'not allowed by this server, normal TCP'}", flush=True)

# 🧩 WS / HTTPUpgrade body padding: the per-deploy window (xPaddingBytes on WS in
#    newer Xray; ignored by older cores, which simply keep their fixed framing) so
#    frame sizes vary per request instead of being a fixed chunk a histogram shows.
_ws_pad = str(_TT.get("ws_padding") or "").strip()
_ws_pad_m = re.fullmatch(r"(\d{1,5})-(\d{1,5})", _ws_pad)
if _ws_pad_m and 0 < int(_ws_pad_m.group(1)) < int(_ws_pad_m.group(2)) <= 10000:
    for _i in [locked] + base.get("inbounds", []) + extra:
        _ss = _i.get("streamSettings") or {}
        if isinstance(_ss, dict) and _ss.get("network") == "ws":
            for _k in ("wsSettings",):
                if isinstance(_ss.get(_k), dict):
                    # overwrite, like heartbeat below: route_sync advertises
                    # this exact window, a stale baked-in value would mismatch it
                    _ss[_k]["xPaddingBytes"] = _ws_pad

_hb = (os.environ.get("WAVE_WS_HEARTBEAT") or os.environ.get("WAVE_HEARTBEAT") or "").strip() \
       or str((_persona or {}).get("heartbeat") or _TT.get("ws_heartbeat") or HB_PRESETS[(_seed >> 16) % len(HB_PRESETS)])
# length-capped before int(): a thousands-of-digits env value raises
# ValueError from int() itself (the 4300-digit limit) and crashed the builder
_hb_digits = _hb.lstrip("0") or "0"
HB = int(_hb_digits) if _hb.isdigit() and len(_hb_digits) <= 4 else 30   # WAVE_HEARTBEAT=0 turns it off
if HB > 3600:
    HB = 30                                     # an absurd heartbeat is a typo, not a rhythm Xray should carry
for i in [locked] + base.get("inbounds", []) + extra:
    ss = i.get("streamSettings") or {}
    if isinstance(ss, dict) and ss.get("network") == "ws" and isinstance(ss.get("wsSettings"), dict):
        if HB > 0:
            ss["wsSettings"]["heartbeatPeriod"] = HB
        else:
            ss["wsSettings"].pop("heartbeatPeriod", None)

base["inbounds"] = [locked] + [i for i in base["inbounds"]
                               if i.get("tag") != locked["tag"] and i.get("port") != locked.get("port")] + extra
_seen_t, _seen_p, _seen_path, _keep = set(), set(), set(), []
for i in base["inbounds"]:                       # a duplicate tag/port would stop Xray -> keep the first, drop the copy
    _ss = i.get("streamSettings") or {}
    _path = None
    if isinstance(_ss, dict):
        for _k in ("wsSettings", "xhttpSettings", "httpupgradeSettings", "grpcSettings"):
            if isinstance(_ss.get(_k), dict) and _ss[_k].get("path"):
                _path = _ss[_k]["path"]
    if not i.get("tag") or not i.get("port") or i["tag"] in _seen_t or i["port"] in _seen_p or (_path and _path in _seen_path):
        print(f"[lock] WARNING: duplicate/invalid inbound {i.get('tag')} / {i.get('port')} / {_path} skipped", flush=True); continue
    _seen_t.add(i["tag"]); _seen_p.add(i["port"])
    if _path:
        _seen_path.add(_path)
    _keep.append(i)
if not isinstance(base.get("routing"), dict):
    base["routing"] = {}
if not isinstance(base["routing"].get("rules"), list):
    base["routing"]["rules"] = []
# 🚫 ad blocker: ads and trackers of sites and apps are dropped on the server (less data, pages open faster).
#    Turned on only if this image's geosite file really has the ads list (a missing list would stop Xray).
def geosite_has(word):
    dirs = [os.environ.get("XRAY_ASSETS_PATH") or "", "/usr/local/share/xray", "/usr/share/xray", "/usr/local/lib/xray",
            os.path.dirname(os.environ.get("XRAY_EXECUTABLE_PATH") or "/usr/local/bin/xray")]
    for d in dirs:
        f = os.path.join(d, "geosite.dat") if d else ""
        if f and os.path.exists(f):
            try:
                with open(f, "rb") as fh:
                    data = fh.read().upper()
                # whole-token match: CATEGORY-IR must not match CATEGORY-IRAN-*
                return re.search(rb"(?<![A-Z0-9-])" + re.escape(word.upper().encode()) + rb"(?![A-Z0-9-])", data) is not None
            except Exception:
                continue       # unreadable copy here: another assets dir may still have a good one
    return False
if os.environ.get("WAVE_ADBLOCK", "1") != "0" and geosite_has("category-ads-all"):
    rules = base.setdefault("routing", {}).setdefault("rules", [])
    rule = {"type": "field", "domain": ["geosite:category-ads-all"], "outboundTag": "BLOCK"}
    if rule not in rules:
        rules.insert(0, rule)
    print("[lock] ad blocker on (geosite:category-ads-all)", flush=True)
else:
    print("[lock] ad blocker off (no ads list in this image, or WAVE_ADBLOCK=0)", flush=True)

# 🇮🇷 Iranian sites are never opened from this server (WAVE_BLOCK_IR=0 turns it off):
#    they block foreign IPs anyway, and a foreign server talking to Iranian sites for an Iranian user
#    is exactly the pattern that gets a server noticed. The user's app should open those sites directly.
if os.environ.get("WAVE_BLOCK_IR", "1") != "0":
    rules = base.setdefault("routing", {}).setdefault("rules", [])
    ir = {"type": "field", "ip": ["geoip:ir"], "outboundTag": "BLOCK"}
    if ir not in rules:
        rules.insert(0, ir)
    if geosite_has("category-ir"):
        irs = {"type": "field", "domain": ["geosite:category-ir", "regexp:\\.ir$"], "outboundTag": "BLOCK"}
    else:
        irs = {"type": "field", "domain": ["regexp:\\.ir$"], "outboundTag": "BLOCK"}
    if irs not in rules:
        rules.insert(0, irs)
    print("[lock] Iranian destinations blocked on this server (WAVE_BLOCK_IR=0 to allow)", flush=True)

# order = order in the subscription: lightest / steadiest first (the locked inbound always stays first)
_RANK = {locked["tag"]: 0, "VLESS REALITY": 1, "VLESS HTTPUPGRADE": 2, "VMESS XHTTP": 3, "VMESS XHTTP SU": 4,
         "VLESS WS": 5, "TROJAN WS": 6, "VMESS WS": 7}
base["inbounds"] = sorted(_keep, key=lambda i: _RANK.get(i["tag"], 50))

# 🧷 TCP Fast Open: kept only if this server's kernel really accepts it (a refused socket option = no connection at all)
def tfo_ok():
    import socket
    try:
        for opt, val in ((30, 1), (getattr(socket, "TCP_FASTOPEN", 23), 256)):   # 30 = TCP_FASTOPEN_CONNECT (outbound)
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.setsockopt(socket.IPPROTO_TCP, opt, val)
            finally:
                s.close()
        return True
    except OSError:
        return False

def all_sockopts(cfg):
    for part in (cfg.get("inbounds") or []) + (cfg.get("outbounds") or []):
        ss = part.get("streamSettings") if isinstance(part, dict) else None
        so = ss.get("sockopt") if isinstance(ss, dict) else None
        if isinstance(so, dict):
            yield so

# TCP Fast Open is OFF unless WAVE_TFO=1: on Railway's network it can make new connections fail silently
#   (the proven WAVE setup runs without it), and the WS keep-alive already removes most reconnects
if os.environ.get("WAVE_TFO", "0") != "1" or not tfo_ok():
    for so in all_sockopts(base):
        so.pop("tcpFastOpen", None)
    print("[lock] TCP Fast Open off", flush=True)

# 🧪 the final config is tested by this image's own Xray BEFORE it is saved.
#    If Xray would refuse it, optional extras are switched off one at a time (newest first) until Xray accepts it.
#    The base WS configs + the locked inbound are never removed, and the 12 configs stay 12 (route_sync fills in).
XRAY_EXE = os.environ.get("XRAY_EXECUTABLE_PATH") or shutil.which("xray") or "/usr/local/bin/xray"
def xray_test(cfg):
    """(True, msg) = accepted or no way to test; (False, msg) = Xray refused it"""
    if not (os.path.isfile(XRAY_EXE) and os.access(XRAY_EXE, os.X_OK)):
        return True, "no xray binary to test with"
    t = "/run/wave/xray_test.json"
    try:
        os.makedirs("/run/wave", exist_ok=True)
        write_private(t, json.dumps(cfg, ensure_ascii=False), 0o600)  # holds the Reality key too
        env = dict(os.environ)
        assets = os.environ.get("XRAY_ASSETS_PATH") or next((d for d in ("/usr/local/share/xray", "/usr/share/xray", "/usr/local/lib/xray")
                                                             if os.path.exists(os.path.join(d, "geoip.dat"))), "")
        if assets:
            env["XRAY_LOCATION_ASSET"] = assets
        r = subprocess.run([XRAY_EXE, "run", "-test", "-c", t], capture_output=True, text=True, timeout=40, env=env)
        out = (r.stdout + r.stderr).strip().splitlines()
        return r.returncode == 0, (out[-1] if out else f"exit {r.returncode}")[:300]
    except Exception as e:
        return True, f"test skipped ({e})"
    finally:
        try: os.remove(t)
        except OSError: pass

def drop_inbound(tag):
    def f(cfg):
        cfg["inbounds"] = [i for i in cfg["inbounds"] if i.get("tag") != tag]
    return f
def drop_adblock(cfg):
    r = cfg.get("routing") if isinstance(cfg.get("routing"), dict) else {}
    r["rules"] = [x for x in r.get("rules") or [] if not isinstance(x, dict) or "geosite:category-ads-all" not in (x.get("domain") or [])]
def drop_ir(cfg):
    r = cfg.get("routing") if isinstance(cfg.get("routing"), dict) else {}
    r["rules"] = [x for x in r.get("rules") or [] if not isinstance(x, dict) or ("geoip:ir" not in (x.get("ip") or []) and "regexp:\\.ir$" not in (x.get("domain") or []))]
def drop_sockopt(key):
    def f(cfg):
        for so in all_sockopts(cfg): so.pop(key, None)
    return f
def drop_heartbeat(cfg):
    for i in cfg.get("inbounds") or []:
        ss = i.get("streamSettings") if isinstance(i, dict) else None
        ws = ss.get("wsSettings") if isinstance(ss, dict) else None
        if isinstance(ws, dict): ws.pop("heartbeatPeriod", None)
def drop_ws_padding(cfg):
    for i in cfg.get("inbounds") or []:
        ss = i.get("streamSettings") if isinstance(i, dict) else None
        ws = ss.get("wsSettings") if isinstance(ss, dict) else None
        if isinstance(ws, dict): ws.pop("xPaddingBytes", None)

ok, why = xray_test(base)
if ok:
    print(f"[lock] xray test: config accepted ({why})" if "skip" in why or "no xray" in why else "[lock] xray test: config OK", flush=True)
else:
    print(f"[lock] WARNING: xray refused the config: {why}", flush=True)
    import copy
    EXTRAS = [("Reality", drop_inbound("VLESS REALITY")),
              ("VMess XHTTP", lambda c: (drop_inbound("VMESS XHTTP")(c), drop_inbound("VMESS XHTTP SU")(c))),
              ("HTTPUpgrade", drop_inbound("VLESS HTTPUPGRADE")), ("ad blocker", drop_adblock), ("Iran block", drop_ir),
              ("BBR", drop_sockopt("tcpcongestion")), ("TCP Fast Open", drop_sockopt("tcpFastOpen")),
              ("WS heartbeat", drop_heartbeat), ("WS padding", drop_ws_padding),
              ("TCP keepalive", drop_sockopt("tcpKeepAliveInterval")), ("TCP keepalive idle", drop_sockopt("tcpKeepAliveIdle"))]
    def without(labels):
        c = copy.deepcopy(base)
        for label, fn in EXTRAS:
            if label in labels: fn(c)
        return c
    present = [l for l, fn in EXTRAS if json.dumps(without({l}), sort_keys=True) != json.dumps(base, sort_keys=True)]
    fixed, off = None, set()
    # 1) only ONE extra is the problem (the usual case): switch off just that one
    for l in present:
        if xray_test(without({l}))[0]:
            fixed, off = without({l}), {l}; break
    # 2) more than one: switch them off one by one, then turn back on every one that was not needed
    if fixed is None:
        for l in present:
            off.add(l)
            if xray_test(without(off))[0]:
                for back in [x for x in present if x in off and x != l]:
                    if xray_test(without(off - {back}))[0]:
                        off.discard(back)
                fixed = without(off); break
    if fixed is not None:
        print(f"[lock] switched off: {', '.join(l for l in present if l in off)} (everything else stays on)", flush=True)
    if fixed is not None:
        base = fixed
        print(f"[lock] fixed: Xray accepts the config now ({len(base['inbounds'])} inbounds)", flush=True)
    else:
        # not caused by our extras (e.g. a broken image): keep the full config, the panel shows Xray's own error
        print("[lock] WARNING: not caused by an optional extra -> full config kept, check the Xray error above", flush=True)
tags = [i["tag"] for i in base["inbounds"]]
# runtime.json carries the Reality private key: written 0600 from the first
# byte (write_private), never a default-mode temp file renamed into place
write_private(DST, json.dumps(base, indent=2, ensure_ascii=False), 0o600)
print(f"[lock] xray {'.'.join(map(str, ver))} | config ready: {len(tags)} inbounds "
      f"({', '.join(tags)}) | locked = {locked['tag']}", flush=True)
