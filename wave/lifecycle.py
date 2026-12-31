"""Connection lifecycle — how long the backend connection lives, and how it ends.

A tunnel keeps a connection open with no traffic and reconnects in a tight loop
when it drops; a real web origin lets an idle browser tab go after a set period,
answers a half-open request on a deadline, and does not reconnect on its own.
The *timing* of that lifecycle is what a passive observer reads from a session,
and two installs that pin the same numbers answer with the same timing.

`wave/h2shape.py` already draws the request count and idle timeout of the public
listener. This module draws the rest, which follows the same idea for the
*other* half of the lifecycle — the deadlines and the upstream behaviour:

  client_body_timeout    how long a slow upload may take
  client_header_timeout  how long a slow header may take
  send_timeout           how long a stalled download may take
  reset_timedout_connection  whether a timed-out socket is reset or closed
  proxy_read_timeout     how long the origin waits on the core
  upstream_keepalive_timeout  how long the warm pool to the core lives
  tcp_keepalive_idle/interval  what the kernel probes an idle socket with

Every value is a plain integer so boot.sh can template it and a bad value falls
back without an unstartable config.
"""
import hashlib
import secrets

# Slow-client deadlines (seconds). A real origin is generous for an upload and
# tighter for headers; these are the ranges nginx deployments actually ship.
# ordered light -> bulk: the family band indexes into these, so a chat-like
# product may only take the early entries and a CDN-like one the late entries.
CLIENT_BODY = (30, 45, 60, 75, 90)
CLIENT_HEADER = (15, 20, 25, 30, 45)
SEND_TIMEOUT = (30, 45, 60, 75)
# a timed-out socket: reset is the common production setting, close is the other
RESET_TIMEDOUT = (True, True, True, False)
# how long the warm pool keeps an idle upstream (seconds), light -> bulk
UPSTREAM_IDLE = (300, 600, 900, 1200)
# the core is a stream, so its read deadline is long; the value only has to be
# finite and differ between installs
PROXY_READ = (3600, 7200, 14400)

# kernel TCP probe for an idle socket (idle, interval), light -> bulk: a chat
# product drops an idle socket sooner, a CDN keeps it warm
TCPKA = ((30, 15), (45, 20), (60, 30), (75, 35))

# the tightest and the most relaxed profile. A tunnel-like loop would sit at the
# bottom of this range, so the drawn value stays inside a real origin's band.
_FAMILY_BAND = {
    "light": (0, 2),     # a chat-like product answers promptly and drops sooner
    "medium": (1, 3),
    "heavy": (2, 4),
    "bulk": (3, 4),      # a CDN holds sockets the longest
}


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def _pick(pool, seed, name, band=None):
    """Pick from a pool, optionally inside a family's index band."""
    idx = _u32(seed, name) % len(pool)
    if band and isinstance(band, tuple):
        lo, hi = band
        idx = min(max(idx, lo), min(hi, len(pool) - 1))
    return pool[idx]


def shape(seed=None, edge=None):
    """One per-deploy connection lifecycle."""
    seed = seed if seed is not None else secrets.token_hex(16)
    fam = (edge or {}).get("family")
    band = _FAMILY_BAND.get(fam) if fam else None
    idle, interval = _pick(TCPKA, seed, "tcpka", band)
    return {
        "client_body_timeout": _pick(CLIENT_BODY, seed, "cbt", band),
        "client_header_timeout": _pick(CLIENT_HEADER, seed, "cht", band),
        "send_timeout": _pick(SEND_TIMEOUT, seed, "st", band),
        "reset_timedout": _pick(RESET_TIMEDOUT, seed, "rt"),
        "upstream_idle": _pick(UPSTREAM_IDLE, seed, "ui", band),
        "proxy_read_timeout": _pick(PROXY_READ, seed, "prt"),
        "tcp_keepalive_idle": idle,
        "tcp_keepalive_interval": interval,
    }


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "lifecycle")."""
    return shape(seed, edge)


def valid(s):
    """Values a running nginx accepts."""
    if not isinstance(s, dict):
        return False
    return bool(
        isinstance(s.get("client_body_timeout"), int) and 5 <= s["client_body_timeout"] <= 600
        and isinstance(s.get("client_header_timeout"), int) and 5 <= s["client_header_timeout"] <= 600
        and isinstance(s.get("send_timeout"), int) and 5 <= s["send_timeout"] <= 600
        and isinstance(s.get("reset_timedout"), bool)
        and isinstance(s.get("upstream_idle"), int) and 60 <= s["upstream_idle"] <= 3600
        and isinstance(s.get("proxy_read_timeout"), int) and 60 <= s["proxy_read_timeout"] <= 86400
        and isinstance(s.get("tcp_keepalive_idle"), int) and 5 <= s["tcp_keepalive_idle"] <= 600
        and isinstance(s.get("tcp_keepalive_interval"), int) and 1 <= s["tcp_keepalive_interval"] <= 300
    )