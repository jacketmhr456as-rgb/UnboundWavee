"""The edge profile — one coherent fingerprint per deployment.

Six per-deploy modules already exist (linkpath, webprofile, transport, timing,
healing, adminshape). Each of them draws its own values from its own seed, which
means two things go wrong at once:

  1. the six halves can contradict each other. A "chat"-shaped persona can end up
     with a streaming-sized padding window, a 16 s burst pause and a 300 s
     keepalive; a real web product never does that, and a traffic analyser reads
     the contradiction as a machine rather than a product.
  2. more seeds mean more independent random draws, so the total shape is a
     mixture instead of a product — the same thing a template would produce.

This module fixes both: it draws ONE persona-shaped "behaviour family" first
(light / medium / heavy / bulk), and every later choice is filtered through it.
The six modules keep their own pools; `edge.py` only narrows what they are
allowed to pick, so nothing about their public shape changes.

Deterministic by seed: same seed -> same profile, forever. Safe to import.
"""
import hashlib
import secrets

# The four behaviour families a web product can sit in. The persona's size_bias
# maps onto one of them; the family then constrains padding, burst, keepalive,
# heartbeat and the request mix, so the wire never contradicts the site.
FAMILIES = ("light", "medium", "heavy", "bulk")

# persona size_bias -> family
_BIAS_TO_FAMILY = {
    "small": "light",
    "medium": "medium",
    "large": "heavy",
    "huge": "bulk",
}

# Ranges each family allows. A value outside its family's range is a contradiction
# (a chat product does not pad 1.2 kB per frame), so the profile clamps to it.
FAMILY_RANGES = {
    "light": {
        "padding": (60, 600),
        "heartbeat": (20, 40),
        "keepalive": (90, 240),
        "quiet": (1.2, 6.0),
        "burst_every": (7, 12),
        "latency_ms": (35, 70),
    },
    "medium": {
        "padding": (100, 900),
        "heartbeat": (25, 45),
        "keepalive": (150, 360),
        "quiet": (2.0, 9.0),
        "burst_every": (5, 9),
        "latency_ms": (45, 85),
    },
    "heavy": {
        "padding": (180, 1300),
        "heartbeat": (30, 50),
        "keepalive": (240, 600),
        "quiet": (3.0, 13.0),
        "burst_every": (4, 7),
        "latency_ms": (55, 100),
    },
    "bulk": {
        "padding": (250, 1600),
        "heartbeat": (35, 55),
        "keepalive": (400, 900),
        "quiet": (4.0, 16.0),
        "burst_every": (3, 6),
        "latency_ms": (65, 120),
    },
}


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


class _R:
    """Tiny deterministic random source (no random.Random internals)."""

    def __init__(self, seed=None):
        self._seeded = seed is not None
        self._key = hashlib.sha256(str(seed if seed is not None else "").encode()).digest()
        self._n = 0

    def _block(self):
        self._n += 1
        if not self._seeded:
            return secrets.token_bytes(32)
        return hashlib.sha256(self._key + str(self._n).encode()).digest()

    def u32(self):
        return int.from_bytes(self._block()[:4], "big")

    def choice(self, seq):
        return seq[self.u32() % len(seq)]

    def randint(self, lo, hi):
        return lo + self.u32() % (hi - lo + 1)

    def hex(self, n):
        return "".join("%02x" % b for b in self._block())[:n]


def family_for(size_bias, seed=None):
    """The behaviour family a persona's size bias implies.

    The base family is fixed by the persona. A second draw is allowed to move
    exactly ONE step, and only for the two middle families, outward toward
    their nearest end (medium may become light, heavy may become bulk). That
    keeps two installs of the same persona different while making a
    contradiction impossible: a "small" (chat-like) product can never end up
    with a bulk profile, and a "huge" (CDN-like) one never with a light
    profile.
    """
    base = _BIAS_TO_FAMILY.get(str(size_bias or "medium"), "medium")
    if seed is None:
        return base
    r = _R(seed)
    # The two ends are pinned: a chat-like product stays light, a CDN-like one
    # stays bulk. Only the two middle families may drift, one step outward.
    if base == "medium":
        return r.choice(("medium", "medium", "light"))
    if base == "heavy":
        return r.choice(("heavy", "heavy", "bulk"))
    return base


def _range(family, field):
    # an unhashable family/field (a list from a damaged stored profile)
    # raised TypeError on dict.get instead of falling back to medium
    fam = FAMILY_RANGES.get(family, FAMILY_RANGES["medium"]) \
        if isinstance(family, str) else FAMILY_RANGES["medium"]
    return fam.get(field) if isinstance(field, str) else None


def clamp(family, field, value):
    """Clamp one numeric value into the family's allowed range."""
    rng = _range(family, field)
    if rng is None:
        return value
    lo, hi = rng
    if isinstance(value, bool):
        return lo          # True is not the number 1 in a stored profile
    try:
        value = float(value)
    except OverflowError:
        # a huge int (10**400 from a damaged profile) is past the ceiling,
        # not a parse failure: clamp it to the end it actually overshoots
        return hi if value > 0 else lo
    except (TypeError, ValueError):
        return lo
    if value != value:
        return lo
    # +/-inf clamp to hi/lo through max/min; returning lo for +inf put a
    # ceiling value at the floor (and reset the quiet window in profile())
    return max(lo, min(hi, value))


def clamp_window(family, field, window):
    """Clamp a "lo-hi" string into the family's range, keeping a valid window."""
    # same fallback as clamp(): an unknown family/field raised KeyError here
    rng = _range(family, field)
    if rng is None:
        return str(window)
    lo, hi = rng
    try:
        a, b = (int(x) for x in str(window).split("-")[:2])
    except Exception:
        return f"{lo}-{hi}"
    if a > b:
        a, b = b, a
    a, b = max(lo, min(hi, a)), max(lo, min(hi, b))
    if a >= b:
        # a window clamped entirely outside the family range landed on lo-lo
        # or hi-hi, which downstream (Xray padding) rejects as an empty
        # window; widen around where it actually landed, not always at hi
        a = max(lo, min(b - 1, hi - 1))
        b = a + 1
    return f"{a}-{b}"


def profile(persona, seed=None):
    """One coherent edge profile for a persona.

    Returns the family plus the derived windows; callers write these into the
    environment so every later module (transport, timing, webprofile) agrees on
    the same shape instead of drawing its own.
    """
    seed = seed if seed is not None else secrets.token_hex(16)
    r = _R(seed)
    if not isinstance(persona, dict):
        persona = {}        # a non-dict persona raised AttributeError on .get
    fam = family_for(persona.get("size_bias", "medium"), seed)
    t = persona
    padding = clamp_window(fam, "padding", t.get("padding") or "100-800")
    quiet = t.get("burst")
    if not isinstance(quiet, (list, tuple)) or len(quiet) < 5:
        quiet = (0, 0, 0, 2.0, 8.0)
    qlo = clamp(fam, "quiet", quiet[3])
    qhi = clamp(fam, "quiet", quiet[4])
    if qlo >= qhi:
        qlo, qhi = FAMILY_RANGES[fam]["quiet"]
    burst_every = r.randint(*FAMILY_RANGES[fam]["burst_every"])
    lat = r.randint(*FAMILY_RANGES[fam]["latency_ms"])
    return {
        "family": fam,
        "padding": padding,
        "heartbeat": r.randint(*FAMILY_RANGES[fam]["heartbeat"]),
        "keepalive": r.randint(*FAMILY_RANGES[fam]["keepalive"]),
        "quiet": [round(qlo, 2), round(qhi, 2)],
        "burst_every": burst_every,
        "latency_ms": lat,
        "fingerprint": f"{fam}:{padding}:{burst_every}",
    }


def fresh(persona=None, seed=None):
    """The stored form: one flat profile dict (identity stores it under "edge")."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return profile(persona, seed)


if __name__ == "__main__":
    import json
    import sys
    sys.path.insert(0, ".")
    from wave.personas import PERSONAS, traffic_of
    print(json.dumps(fresh(traffic_of(PERSONAS[0])), indent=2))