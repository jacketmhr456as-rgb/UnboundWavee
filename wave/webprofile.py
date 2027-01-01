"""Per-deploy random values for the web edge — the "what a scanner sees" layer.

Two things need to vary between deployments even when the source code and the
persona are identical:

  * the security-header set (HSTS max-age, the CSP directives, Permissions-Policy
    features, the X-Frame-Options value) — a fixed header block is a shared
    fingerprint across every install of this project;
  * the TLS policy on the VPS listener (the Caddy TLS protocol window and the
    certificate's key type) — a TLS 1.2-only or a TLS 1.3-only origin looks like
    a different, ordinary server.

Both are drawn once per identity file (wave/identity.py) and kept in the
volume, so a restart never changes what a scanner sees and two deployments
never share a header block.

Everything here is stdlib and string-only: the renderers (boot.sh) only print
what they are handed, so nothing on this path can break a deploy.
"""
import hashlib
import secrets

# ---------------------------------------------------------------------------
# feature lists a real product site plausibly restricts
# ---------------------------------------------------------------------------
PERMISSIONS = (
    "camera", "microphone", "geolocation", "payment", "usb", "gyroscope",
    "accelerometer", "magnetometer", "fullscreen", "autoplay", "clipboard-read",
    "clipboard-write", "display-capture", "encrypted-media", "idle-detection",
    "local-fonts", "midi", "notifications", "picture-in-picture", "publickey-credentials-get",
)

# directive blocks that real sites actually ship, in the order a CMS/CDN template
# would write them (not a list of everything the spec allows)
CSP_BLOCKS = (
    "img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'self'",
    "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; frame-ancestors 'self'",
    "img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
    "img-src 'self' data:; style-src 'self'; script-src 'self'; font-src 'self'; connect-src 'self'; frame-ancestors 'self'",
    "img-src 'self' data:; style-src 'self'; script-src 'self'; manifest-src 'self'; frame-ancestors 'self'",
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'self'",
)

XFO = ("SAMEORIGIN", "DENY")

# HSTS in seconds: 30d .. 2y, always "includeSubDomains" (a site that sets HSTS
# on a product domain does), preload on roughly a third of installs
HSTS_MAX_AGE = (2592000, 7776000, 15552000, 31536000, 63072000)

# TLS version floors a normal origin plausibly pins (Caddy: h1 h2 is already
# TLS 1.2+, so the floor is what actually differs)
TLS_PROTOCOLS = ("h1 h2", "h1 h2", "h1 h2")

# X509 key types for the VPS certificate (Caddy's classic `tls` knobs)
KEY_TYPES = ("p256", "p384")


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def headers(seed=None):
    """The per-deploy security header set (plain strings, nginx-ready)."""
    seed = seed if seed is not None else secrets.token_hex(16)
    perms = list(PERMISSIONS)
    # a stable, seeded shuffle: same install -> same header block
    for i in range(len(perms) - 1, 0, -1):
        j = _u32(seed, "perm", i) % (i + 1)
        perms[i], perms[j] = perms[j], perms[i]
    allowed = perms[:4 + (_u32(seed, "np") % 4)]            # 4..7 restricted features
    denied = PERMISSIONS[:1] if _u32(seed, "nd") % 3 == 0 else ()
    policy = "; ".join(f"{f}=()" for f in sorted(set(allowed) | set(denied)))
    age = HSTS_MAX_AGE[_u32(seed, "hsts") % len(HSTS_MAX_AGE)]
    hsts = f"max-age={age}; includeSubDomains" + ("; preload" if age >= 31536000 and _u32(seed, "preload") % 3 == 0 else "")
    return {
        "hsts": hsts,
        "csp": CSP_BLOCKS[_u32(seed, "csp") % len(CSP_BLOCKS)],
        "xfo": XFO[_u32(seed, "xfo") % len(XFO)],
        "permissions": policy,
    }


def tls(seed=None):
    """TLS policy for the VPS listener (Caddy): the version/protocol window."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return {
        "protocols": TLS_PROTOCOLS[_u32(seed, "protos") % len(TLS_PROTOCOLS)],
        "key_type": KEY_TYPES[_u32(seed, "keyt") % len(KEY_TYPES)],
        "min_version": "tls1.2" if _u32(seed, "tmin") % 4 else "tls1.3",
    }


# Latency medians a small JSON API plausibly shows (ms). The persona shape is
# added on top in wave/timing.py; this is the per-deploy seed value.
LATENCY_MEDIAN_MS = (38, 45, 52, 55, 62, 70, 78, 90)
LATENCY_SIGMA = (0.38, 0.42, 0.45, 0.5, 0.55)
BURST_EVERY = (5, 6, 7, 8, 9)


def timing(seed=None, edge=None):
    """Per-deploy answer rhythm: latency distribution + burst window.

    With an edge profile the latency and the burst length come from it, so the
    rhythm matches the product the site claims to be (a chat app answers
    promptly and often; a media product answers in longer, quieter bursts).
    """
    seed = seed if seed is not None else secrets.token_hex(16)
    tm = {
        "median_ms": LATENCY_MEDIAN_MS[_u32(seed, "lat") % len(LATENCY_MEDIAN_MS)],
        "sigma": LATENCY_SIGMA[_u32(seed, "sig") % len(LATENCY_SIGMA)],
        "burst_every": BURST_EVERY[_u32(seed, "burst") % len(BURST_EVERY)],
    }
    if isinstance(edge, dict):
        for key, lo, hi in (("latency_ms", 20, 150), ("burst_every", 3, 12)):
            try:
                v = int(edge[key])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue        # int(float("inf")) raises OverflowError
            if lo <= v <= hi:
                tm["median_ms" if key == "latency_ms" else "burst_every"] = v
        q = edge.get("quiet")
        if isinstance(q, (list, tuple)) and len(q) == 2:
            try:
                # bool is not a quiet bound: float(True) == 1.0 slipped
                # through the range check below as a plausible window
                if isinstance(q[0], bool) or isinstance(q[1], bool):
                    raise ValueError("bool quiet bound")
                qlo, qhi = float(q[0]), float(q[1])
            except (TypeError, ValueError):
                qlo = qhi = 0.0
            if 0.2 <= qlo < qhi <= 40:
                tm["quiet"] = [qlo, qhi]
    return tm


def fresh(seed=None, edge=None):
    """One dict holding the whole per-deploy web-edge fingerprint."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return {"headers": headers(seed), "tls": tls(seed), "timing": timing(seed, edge)}


if __name__ == "__main__":
    import json
    print(json.dumps(fresh(), indent=2))
