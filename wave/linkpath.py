"""Per-deploy URL shape — one fresh, unguessable route set per deployment.

Every deploy gets a new shape: the path family, the prefix, the leaf format and
the query string are all drawn fresh, so two deployments of the same source never
share a single URL pattern. The shape is chosen from pools wide enough that two
installs look like two unrelated products rather than one template.

Why this exists:
  - a fixed template (`/api/v2/telemetry/stream/<uuid>`) is a fingerprint. Two
    installs share it, and a probe that has seen one install recognises every
    other install.
  - the share link shape matters too: `?ed=2560` early data is a real Xray
    feature, but it is optional, and a randomised query string (a cache
    buster, an `ed` value, a signed-looking token) means even the query does
    not repeat across deployments.
  - a deployment is supposed to look like a page of one specific web product,
    not like "the same product with a new random id".

Everything is stdlib, deterministic-seedable, and safe to import at runtime.
"""
import base64
import hashlib
import re
import secrets
import string
import uuid

# ---------------------------------------------------------------------------
# alphabets
# ---------------------------------------------------------------------------
_HEX = "0123456789abcdef"
_B32 = "abcdefghijklmnopqrstuvwxyz234567"
_SAFE = string.ascii_lowercase + string.digits
_WORDS = (
    "stream", "socket", "events", "ingest", "batch", "sync", "feed", "live",
    "media", "control", "signal", "channel", "pulse", "flow", "beam", "relay",
    "edge", "node", "peer", "link", "gate", "route", "mesh", "core", "data",
    "session", "status", "update", "report", "notify", "streams", "sockets",
    "chunks", "frames", "tracks", "packets", "frameset", "segments", "window",
    "signal", "metric", "sample", "cursor", "delta", "event", "state", "queue",
    "worker", "thread", "bridge", "tunnel", "anchor", "carrier", "channel",
)

# The families an install can pick from. Each one is a *coherent* URL shape a
# normal web product would ship — not a random pile of words.
#
#   segments   depth     tail formats that make sense for that depth
# ---------------------------------------------------------------------------
FAMILIES = (
    # (id, segments, tail_formats)
    ("telemetry", ("api", "v2", "telemetry"), ("uuid", "hex24", "hex32", "b32", "word6")),
    ("realtime", ("realtime", "v1"), ("uuid", "hex32", "b32", "word6")),
    ("apiv2", ("api", "v2"), ("uuid", "hex24", "word6")),
    ("live", ("live", "v1"), ("uuid", "hex24", "b32")),
    ("events", ("events", "v1"), ("hex24", "hex32", "word6")),
    ("media", ("media", "v1"), ("uuid", "b32", "word6")),
    ("stream", ("stream", "v1"), ("uuid", "hex24", "b32")),
    ("v3", ("api", "v3"), ("uuid", "hex32")),
    ("feed", ("feed", "v1"), ("hex24", "word6")),
    ("ingest", ("ingest", "v1"), ("uuid", "b32")),
)

# The leaf that names one realtime channel. It is picked per install, never
# per path, so the four endpoints of one install read like siblings.
LEAVES = {
    "core": ("stream", "socket", "feed", "channel", "session", "live"),
    "v": ("socket", "stream", "feed", "channel", "session"),
    "m": ("events", "hooks", "batch", "queue", "dispatch"),
    "t": ("ingest", "upload", "collect", "submit", "push"),
    "u": ("control", "upgrade", "negotiate", "link", "switch"),
    "x": ("batch", "frames", "chunks", "packets", "segments"),
    "s": ("sync", "stream", "pull", "state", "mirror"),
}

# Query shapes. `ed` is Xray early data; the rest are ordinary web cache
# busters and API knobs that appear on any real endpoint.
QUERY_SHAPES = (
    "",                       # bare path
    "?ed=2560",               # early data (0-RTT) — the classic Xray shape
    "?ed=2048",
    "?ed=4096",
    "?v=2",
    "?format=json",
    "?t=<ts>",                # cache buster
    "?ed=2560&t=<ts>",
    "?ed=2048&v=2",
    "?since=<ts>",
)


def _rng(seed=None):
    """Return a random source: deterministic for a seed, fresh otherwise."""
    if isinstance(seed, (bytes, bytearray)):
        seed = seed.decode("utf-8", "ignore")
    return _SeededRandom(hashlib.sha256(str(seed).encode()).digest(), seeded=seed is not None)


class _SeededRandom:
    """Small deterministic helper (avoids depending on random.Random internals)."""

    def __init__(self, digest, seeded=True):
        self._key = digest
        self._seeded = seeded
        self._n = 0

    def _block(self):
        self._n += 1
        if not self._seeded:
            return secrets.token_bytes(32)
        return hashlib.sha256(self._key + str(self._n).encode()).digest()

    def _u32(self):
        return int.from_bytes(self._block()[:4], "big")

    def choice(self, seq):
        return seq[self._u32() % len(seq)]

    def randbelow(self, n):
        return self._u32() % n

    def token(self, alphabet, n):
        out = ""
        while len(out) < n:
            b = self._block()
            for x in b:
                out += alphabet[x % len(alphabet)]
                if len(out) >= n:
                    break
        return out


def _uuid(r):
    b = b"".join(r._block() for _ in range(2))
    return str(uuid.UUID(bytes=b[:16], version=4))


def _tail(r, fmt):
    """One leaf token, in the shape the family asked for."""
    if fmt == "uuid":
        return _uuid(r)
    if fmt == "hex24":
        return r.token(_HEX, 24)
    if fmt == "hex32":
        return r.token(_HEX, 32)
    if fmt == "b32":
        raw = b"".join(r._block() for _ in range(3))[:20]
        return base64.b32encode(raw).decode().rstrip("=").lower()
    if fmt == "word6":
        return r.choice(_WORDS) + "-" + r.token(_SAFE, 6)
    return r.token(_SAFE, 24)


def _query(r, shape=None):
    """Resolve a query template into a concrete query string (or '')."""
    shape = shape if shape is not None else r.choice(QUERY_SHAPES)
    if "<ts>" in shape:
        # a plausible unix timestamp in seconds, in the recent past/present
        ts = 1700000000 + r.randbelow(4_000_000)
        shape = shape.replace("<ts>", str(ts))
    return shape


def with_queries(paths, seed=None):
    """Attach a query string to each path (for share links / subscriptions)."""
    r = _rng(seed)
    out = {}
    for k, p in paths.items():
        q = _query(r)
        if q:
            # a path that already carries a query/fragment must not get a
            # second "?": "/x?ed=1?ed=4096" parses as one ed value, and
            # "/y#frag?ed=…" puts the query inside the fragment (never sent)
            base, sep, frag = p.partition("#")
            joiner = "&" if "?" in base and not base.endswith(("?", "&")) else \
                "" if base.endswith(("?", "&")) else "?"
            p = base + joiner + q[1:] + (sep + frag if sep else "")
        out[k] = p
    return out


def build(seed=None, keys=("core", "v", "m", "t", "u", "x", "s")):
    """Build one complete, freshly-shaped path set.

    Returns the seven endpoint paths (without query), the family and tail
    format chosen, and a `fingerprint` string identifying this shape.
    """
    keys = tuple(keys)
    if not keys or len(set(keys)) != len(keys) or any(k not in LEAVES for k in keys):
        # duplicate keys silently collapsed to one path, unknown keys raised a
        # bare KeyError from deep inside the leaf pick
        raise ValueError(f"keys must be unique members of {sorted(LEAVES)}, got {keys!r}")
    r = _rng(seed)
    fid, segments, tails = r.choice(FAMILIES)
    prefix = "/" + "/".join(segments)
    # leaf names are picked once per install and reused, so the endpoints read
    # like siblings of one product rather than seven unrelated URLs
    leaves = {k: r.choice(LEAVES[k]) for k in keys}
    tail = r.choice(tails)
    out, used = {}, set()
    for k in keys:
        for _ in range(64):
            p = f"{prefix}/{leaves[k]}/{_tail(r, tail)}"
            if p not in used:
                break
        else:
            # never hand back two endpoints on one path: identity.valid()
            # rejects that, so the install would mint a fresh identity (new
            # panel path and key) on every restart instead of failing here
            raise RuntimeError("could not draw distinct endpoint paths")
        used.add(p)
        out[k] = p
    return {"family": fid, "tail": tail, "paths": out,
            "fingerprint": f"{fid}:{tail}"}


def fresh_shape(previous_fingerprint=None, seed=None):
    """Public entry point: a new install shape, never a repeat of the last."""
    r = _rng(seed)
    cand = None
    for _ in range(24):
        cand = build(r._block().hex())
        if cand["fingerprint"] != previous_fingerprint:
            return cand
    return cand


if __name__ == "__main__":      # small CLI for inspection
    import json
    print(json.dumps(fresh_shape(), indent=2))
