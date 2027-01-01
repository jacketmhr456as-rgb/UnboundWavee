"""Per-deploy WebSocket / HTTPUpgrade transport shape.

WebSocket and HTTPUpgrade are the two transports the subscription always
advertises (WAVE_SUB_FAMILIES=ws). Their Xray stream settings are fixed today —
path + heartbeat only — which means every deployment of this project speaks the
same transport language. This module varies the per-install shape:

  * the WS handshake's keep-alive rhythm (heartbeatPeriod already varies, but
    the connection's own idle/interval pair does not)
  * HTTPUpgrade's request reuse window
  * the padding window the WS/HTTPUpgrade bodies carry (xPaddingBytes is an
    XHTTP knob, but the same idea is applied to the WS frame size via
    wsSettings.maxBodyBytes where the core supports it)

The shape is drawn from the identity's per-deploy seed, so two deployments
never share a transport fingerprint, and it is kept in the volume so a restart
does not change it.
"""
import hashlib
import secrets

# WebSocket keep-alive rhythm: heartbeat period and the connection idle/interval
# pair that goes with it. A real browser keeps one socket open for minutes; a
# edge that drops it every 30 s looks different from one that keeps it 10 min.
WS_HEARTBEATS = (25, 30, 35, 40, 45)
WS_KEEPALIVES = ((20, 10), (30, 15), (45, 20), (60, 30), (75, 35))
# HTTPUpgrade request-reuse window (how long one upgraded connection is reused
# before a new one is opened). Bigger = fewer handshakes, steadier long streams.
HTTPU_REUSE = ((1200, 2400), (2400, 4800), (3600, 7200), (600, 1200))
# WS body padding window (xPaddingBytes is XHTTP-only, but the same range keeps
# WS frames looking like ordinary web payloads rather than fixed-size chunks)
WS_PADDING = ("120-600", "180-800", "80-450", "220-900", "100-500", "150-700", "260-1100")


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def transport(seed=None, edge=None):
    """The per-deploy WS / HTTPUpgrade transport shape (plain dicts, Xray-ready).

    When the install's edge profile is given, the pools are narrowed to it: a
    light (chat-like) install cannot land on a bulk-sized heartbeat window, so
    the transport never contradicts the site it belongs to.
    """
    seed = seed if seed is not None else secrets.token_hex(16)
    hbeat = WS_HEARTBEATS[_u32(seed, "hbeat") % len(WS_HEARTBEATS)]
    idle, interval = WS_KEEPALIVES[_u32(seed, "ka") % len(WS_KEEPALIVES)]
    reuse_lo, reuse_hi = HTTPU_REUSE[_u32(seed, "reuse") % len(HTTPU_REUSE)]
    pad = WS_PADDING[_u32(seed, "pad") % len(WS_PADDING)]
    if isinstance(edge, dict):
        # heartbeat and padding apply independently: coupling them meant one
        # malformed field silently discarded the other, valid one as well
        try:
            hb = int(edge["heartbeat"])
        except (KeyError, TypeError, ValueError, OverflowError):
            hb = 0        # int(float("inf")) raises OverflowError, not ValueError
        if 10 <= hb <= 120:
            hbeat = hb
            # the keep-alive pair is derived from the same heartbeat so the two agree
            idle = max(15, min(120, int(hbeat * 1.5)))
            interval = max(5, min(60, int(hbeat / 2)))
        try:
            plo, phi = (int(x) for x in str(edge["padding"]).split("-")[:2])
        except (KeyError, TypeError, ValueError, OverflowError):
            plo, phi = 0, 0
        if 0 < plo < phi <= 10000:
            pad = f"{plo}-{phi}"
    return {
        "ws_heartbeat": hbeat,
        "ws_keepalive": {"idle": idle, "interval": interval},
        "httpupgrade_reuse": {"lo": reuse_lo, "hi": reuse_hi},
        "ws_padding": pad,
    }


def fresh(seed=None, edge=None):
    """One dict holding the whole per-deploy transport fingerprint (flat)."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return transport(seed, edge)


if __name__ == "__main__":
    import json
    print(json.dumps(fresh(), indent=2))
