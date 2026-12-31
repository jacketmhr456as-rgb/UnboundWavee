"""TLS / HTTP fingerprint — the handshake a probe actually sees.

A JA3-style probe reads a TLS handshake as a list of numbers: the cipher suites
in the order they were offered, the extensions in the order they appear, the
elliptic curves, and whether GREASE values are present. Two installs of the same
image that pin the same "tls1.2/1.3 + h1 h2" answer with the same list, which is
exactly the kind of sameness a scanner matches on.

This module draws a handshake shape per deploy from pools that correspond to
real client/server behaviour (Chrome-like, Firefox-like, curl-like, OpenSSL
default) and returns the directives the listener needs:

  * cipher suite order     (Caddy: cipher_suites, nginx: ssl_ciphers)
  * curve preference       (Caddy/nginx: curves / ssl_ecdh_curve)
  * session resumption     (Caddy: session tickets on/off)
  * TLS version window     (already in webprofile.tls, reused here)
  * HSTS / header promotion is webprofile's job — this module is only TLS

The pools are ordered on purpose: a probe does not see which suite list was
chosen, it sees the FIRST suite, so every profile offers a different one.

Everything here is a plain string so boot.sh can template it.
"""
import hashlib
import secrets

# Real TLS 1.2 cipher-suite orderings, in the names Go's crypto/tls uses (the
# only names Caddy's `cipher_suites` accepts). TLS 1.3 suites are not
# configurable in Go and come first on the wire regardless, so every list below
# is what a probe reads for the TLS 1.2 half of the handshake.
CIPHER_ORDERS = (
    ("TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
     "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384", "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
     "TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256", "TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256"),
    ("TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256", "TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256",
     "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384", "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
     "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"),
    ("TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384", "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384",
     "TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256", "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256",
     "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"),
    ("TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256", "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
     "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384"),
)
# the exact set Go accepts; anything else makes Caddy refuse the whole config.
# Spelled out, NOT derived from CIPHER_ORDERS: deriving it made the defensive
# filter in fingerprint() a tautology, so a typo'd suite added to a pool
# above would have passed straight through to Caddy.
GO_CIPHERS = frozenset((
    "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256",
    "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
    "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384",
    "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
    "TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256",
    "TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256",
))

# Elliptic-curve preference. X25519 first is the modern default; P-256 first is
# what a slightly older build still ships.
CURVE_ORDERS = (
    "X25519:P-256:P-384",
    "X25519:P-384:P-256",
    "P-256:X25519:P-384",
    "P-384:X25519:P-256",
)

# Session tickets: a real origin usually keeps them on; a hardened one turns them
# off. Both are ordinary.
SESSION_TICKETS = (True, True, False)

# OCSP stapling: a production origin almost always staples; keeping the list short
# keeps the profile honest rather than adding a knob nobody reads.
OCSP_STAPLING = (True, False)

# A TLS version window that is actually offered to clients. 1.2-only is still
# common in a "legacy but maintained" product; 1.3-only is what a modern one
# ships. The two middle values are the realistic mixes.
TLS_WINDOWS = (
    ("tls1.2", "tls1.3"),
    ("tls1.2", "tls1.3"),
    ("tls1.3", "tls1.3"),
    ("tls1.2", "tls1.2"),
)


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def fingerprint(seed=None):
    """One per-deploy handshake shape (plain strings, listener-ready)."""
    seed = seed if seed is not None else secrets.token_hex(16)
    ciphers = CIPHER_ORDERS[_u32(seed, "cs") % len(CIPHER_ORDERS)]
    # defensive: a pool edit must never emit a name the listener would reject
    ciphers = tuple(x for x in ciphers if x in GO_CIPHERS) or CIPHER_ORDERS[0]
    return {
        "ciphers": ":".join(ciphers),
        "curves": CURVE_ORDERS[_u32(seed, "cv") % len(CURVE_ORDERS)],
        "session_tickets": SESSION_TICKETS[_u32(seed, "ticket") % len(SESSION_TICKETS)],
        "ocsp_staple": OCSP_STAPLING[_u32(seed, "ocsp") % len(OCSP_STAPLING)],
        "tls_min": TLS_WINDOWS[_u32(seed, "tw") % len(TLS_WINDOWS)][0],
        "tls_max": TLS_WINDOWS[_u32(seed, "tw") % len(TLS_WINDOWS)][1],
        # a short, stable tag so two profiles can be compared without the full list
        "tag": hashlib.sha256("|".join(ciphers).encode()).hexdigest()[:8],
    }


def fresh(seed=None):
    """The stored form (identity keeps it under "tlsfp")."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return fingerprint(seed)


if __name__ == "__main__":
    import json
    print(json.dumps(fresh(), indent=2))