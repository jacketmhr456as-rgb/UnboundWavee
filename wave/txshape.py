"""Per-config fingerprint and fragment variety (NOT the ALPN window).

`route_sync.py` gives each of the twelve share-link configs a transport, a TLS
fingerprint spelling and an optional fragment profile. The current table hard-codes
both, so two installs of the same release hand out the same twelve fingerprint
spellings in the same order — a pattern a probe can compare across installs.

This module draws, per deploy, only the two fields that can safely vary:

  * the TLS fingerprint name a config advertises (a value the panel accepts; a
    real client can be any of them)
  * the fragment profile a config carries (applied client-side, so it never
    touches the server)

The ALPN window is deliberately NOT here. Every transport this image builds goes
through an HTTP/1.1 edge hop, so every config must advertise `http/1.1` and only
`http/1.1`: a config that claimed h2 would make an "auto" client pick stream-up,
which then dies at that hop. Varying it was a wrong idea and is recorded here so
it is not attempted again.

Nothing in this module touches the server side; it only decides what the twelve
share links say.
"""
import hashlib
import re
import secrets

# TLS fingerprint spellings Xray's uTLS accepts
FINGERPRINTS = ("chrome", "firefox", "safari", "ios", "android", "edge", "random")

# fragment profiles the apps understand: none, the light one, the strong one
FRAGMENTS = ("", "light", "strong")

# the locked inbound (config #1) keeps a stable, conservative spelling: it is the
# one config every user is handed, so it must not change between instals
LOCKED_FP = "chrome"


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def fingerprint_for(seed, index, transport=None):
    """A fingerprint name for one config, varied across the twelve.

    The XHTTP configs keep a modern browser spelling because that is what an
    HTTP/2-capable client looks like; WebSocket configs spread across the pool.
    """
    if not isinstance(index, int) or isinstance(index, bool) or index <= 0:
        return LOCKED_FP
    pool = ("chrome", "firefox", "safari", "ios") if "xhttp" in str(transport or "").lower() else FINGERPRINTS
    return pool[_u32(seed, "fp", index) % len(pool)]


def fragment_for(seed, index):
    """A fragment profile: most configs carry none, a couple carry one."""
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        return ""
    return FRAGMENTS[_u32(seed, "fr", index) % len(FRAGMENTS)]


def shape(seed=None):
    """The stored per-deploy form."""
    seed = seed if seed is not None else secrets.token_hex(16)
    # the hint must satisfy valid() below: seed[:8] verbatim made a short,
    # uppercase or non-string seed ("abc", 12345678) produce a stored form
    # identity judged damaged and redrew, losing the per-deploy draw
    hint = seed[:8] if isinstance(seed, str) and re.fullmatch(r"[0-9a-f]{8,}", seed) \
        else hashlib.sha256(str(seed).encode()).hexdigest()[:8]
    return {
        "fingerprints": list(FINGERPRINTS),
        "fragments": list(FRAGMENTS),
        "locked_fp": LOCKED_FP,
        "seed_hint": hint,
    }


def fresh(seed=None):
    """Stored form (identity keeps it under "txshape")."""
    return shape(seed)


def valid(s):
    if not isinstance(s, dict):
        return False
    return bool(
        # exact list, not set equality: a duplicated spelling passed and
        # skewed every later draw from the stored pool
        s.get("fingerprints") == list(FINGERPRINTS)
        and s.get("fragments") == list(FRAGMENTS)
        and s.get("locked_fp") == LOCKED_FP
        # the seed hint is the per-deploy draw route_sync reads; an empty or
        # arbitrary one makes every install hand out the same spellings
        and isinstance(s.get("seed_hint"), str)
        and re.fullmatch(r"[0-9a-f]{8,64}", s["seed_hint"])
    )