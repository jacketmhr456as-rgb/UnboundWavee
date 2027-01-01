"""HTTP/2 and connection shape — the numbers a probe reads from the session itself.

A probe that terminates TLS and speaks HTTP/2 to an origin reads more than the
headers of one answer: the SETTINGS frame values (max concurrent streams,
initial window, max frame size), whether the server pushes, how long it keeps an
idle connection, and the order in which the response headers leave. Two installs
of the same image that pin the same values answer with the same session
fingerprint, which is exactly the comparison a scanner makes.

This module draws, per deploy:

  * the nginx directives that shape the HTTP/2 session
    (`http2_max_concurrent_streams`, `large_client_header_buffers`, and the
    upstream keep-alive pool size),
  * the connection lifecycle (`keepalive_requests`, `keepalive_timeout`) when the
    edge profile does not already fix it,
  * the header order of the response on the public site (a real origin emits
    `Date` / `Server` / `Content-Type` / cache headers in a stable order; the
    order itself is a small part of what a probe records).

Everything here is a plain integer or a directive string, so boot.sh can
template it and a bad value can fall back without an unstartable config.
"""
import hashlib
import secrets

# HTTP/2 SETTINGS a real origin plausibly advertises. Values are what browsers
# and CDNs actually send; nothing exotic.
H2_STREAMS = (100, 128, 128, 200, 256)
# initial stream window a browser-sized origin advertises
H2_WINDOW = (1, 1, 2)          # multiplier choice: 65535 * this
# max frame size a server pushes (bytes): 16k is the common default
H2_FRAME = (16384, 16384, 32768)
# upstream keep-alive pool the site talks to (the core), per install
UPSTREAM_KEEPALIVE = (64, 96, 128, 160)
# request count before nginx closes a keep-alive connection
KEEPALIVE_REQUESTS = (50000, 100000, 100000, 200000)
# header budget: browsers send up to 16k of headers on a normal navigation
HEADER_BUFFERS = ("4 16k", "4 16k", "8 16k", "2 32k")

# the order a real origin emits the response headers it always sends. Every
# order here is one a server actually uses; the point is that two installs do
# not use the same one.
HEADER_ORDERS = (
    ("Date", "Content-Type", "Content-Length", "Cache-Control", "ETag", "Vary"),
    ("Date", "Cache-Control", "Content-Type", "ETag", "Vary", "Content-Length"),
    ("Date", "Vary", "Content-Type", "Cache-Control", "Content-Length", "ETag"),
    ("Date", "Content-Type", "Cache-Control", "Vary", "Content-Length", "ETag"),
)


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def shape(seed=None, edge=None):
    """One per-deploy HTTP/2 and connection shape."""
    seed = seed if seed is not None else secrets.token_hex(16)
    if not isinstance(edge, dict):
        edge = {}          # a non-dict edge raised AttributeError on .get
    fam = edge.get("family")
    _ka = edge.get("keepalive")
    try:
        # True is not the number 1 in a stored profile (cf. edge.clamp)
        keepalive = 180 if isinstance(_ka, bool) else int(_ka or 180)
    except OverflowError:
        keepalive = 3600 if _ka > 0 else 30   # int(inf) raises OverflowError
    except (TypeError, ValueError):
        keepalive = 180
    keepalive = max(30, min(3600, keepalive))
    # a bulk product keeps sockets far longer; a chat-like one drops them sooner
    if fam == "bulk":
        keepalive = max(keepalive, 600)
    elif fam == "light":
        keepalive = min(keepalive, 120)
    return {
        "h2_streams": H2_STREAMS[_u32(seed, "streams") % len(H2_STREAMS)],
        "h2_initial_window": 65535 * H2_WINDOW[_u32(seed, "win") % len(H2_WINDOW)],
        "h2_frame": H2_FRAME[_u32(seed, "frame") % len(H2_FRAME)],
        "upstream_keepalive": UPSTREAM_KEEPALIVE[_u32(seed, "upk") % len(UPSTREAM_KEEPALIVE)],
        "keepalive_requests": KEEPALIVE_REQUESTS[_u32(seed, "krq") % len(KEEPALIVE_REQUESTS)],
        "keepalive_timeout": keepalive,
        "header_buffers": HEADER_BUFFERS[_u32(seed, "hb") % len(HEADER_BUFFERS)],
        "header_order": list(HEADER_ORDERS[_u32(seed, "ho") % len(HEADER_ORDERS)]),
    }


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "h2shape")."""
    return shape(seed, edge)


def valid(s):
    """A shape a running nginx accepts (used by the identity repair path)."""
    if not isinstance(s, dict):
        return False
    def _int(v, lo, hi):
        return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi
    return bool(_int(s.get("h2_streams"), 16, 1024)
                and _int(s.get("h2_initial_window"), 65535, 262144)
                and _int(s.get("h2_frame"), 16384, 32768) and s["h2_frame"] in (16384, 32768)
                and _int(s.get("upstream_keepalive"), 8, 512)
                and _int(s.get("keepalive_requests"), 1000, 1000000)
                and _int(s.get("keepalive_timeout"), 30, 3600)
                # header_buffers is templated into an nginx directive: only
                # the drawn shapes may pass, not any string
                and s.get("header_buffers") in HEADER_BUFFERS
                and isinstance(s.get("header_order"), list)
                and tuple(s["header_order"]) in HEADER_ORDERS)