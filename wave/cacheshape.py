"""Cache and ETag realism — the headers a real site's assets actually carry.

A generated site with one fixed `immutable` lifetime on every asset, and one fixed
`max-age` on every feed, is a shape that no real deployment has: a real site
builds its assets once, hashes their names most of the time, and revalidates the
handful it does not hash. The *values* behind that are what a cache-aware probe
reads, and two installs with the same set answer identically.

This module draws, per deploy:

  * the asset lifetime (`expires` for css/js/svg/ico/webmanifest/woff2), and
    whether `immutable` is claimed at all
  * the feed lifetime (xml/txt: sitemap, robots, the RSS feed)
  * the ETag strength a page revalidates with, and whether `Last-Modified` is
    advertised alongside it
  * the `Accept-Ranges` claim on static assets (a real static server has it; a
    generated endpoint often forgets)

Every value is a plain string or int so `boot.sh` can template it, and a bad one
falls back rather than producing an invalid directive.
"""
import hashlib
import secrets

# asset lifetime in seconds: what a real build pipeline ships
ASSET_TTL = (2592000, 31536000, 31536000, 7776000, 15552000)   # 30d / 1y / 1y / 90d / 180d
# whether the asset also claims `immutable` (only honest when the URL is hashed)
ASSET_IMMUTABLE = (True, True, False)
# feed lifetime: a sitemap or robots does not need a year, but it is not no-store either
FEED_TTL = (3600, 86400, 86400, 604800)
# a page revalidates; the strength of the ETag is what a probe reads
ETAG_STRENGTH = ("on", "on", "on")
# advertise Last-Modified next to the ETag
LAST_MODIFIED = (True, True, False)
# Accept-Ranges on a static asset (a real static host almost always has it)
ACCEPT_RANGES = ("bytes", "bytes", "bytes", None)


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def shape(seed=None, edge=None):
    """One per-deploy cache/ETag shape."""
    seed = seed if seed is not None else secrets.token_hex(16)
    fam = edge.get("family") if isinstance(edge, dict) else None
    ttl = ASSET_TTL[_u32(seed, "ttl") % len(ASSET_TTL)]
    immutable = ASSET_IMMUTABLE[_u32(seed, "imm") % len(ASSET_IMMUTABLE)]
    # a CDN-like product ships long-lived immutable assets; a chat-like one keeps
    # its assets short so a redeploy is visible quickly
    if fam == "bulk":
        ttl, immutable = max(ttl, 31536000), True
    elif fam == "light":
        ttl = min(ttl, 7776000)
    return {
        "asset_ttl": int(ttl),
        "asset_immutable": bool(immutable),
        "feed_ttl": FEED_TTL[_u32(seed, "fttl") % len(FEED_TTL)],
        "etag": ETAG_STRENGTH[_u32(seed, "etag") % len(ETAG_STRENGTH)],
        "last_modified": LAST_MODIFIED[_u32(seed, "lm") % len(LAST_MODIFIED)],
        "accept_ranges": ACCEPT_RANGES[_u32(seed, "ar") % len(ACCEPT_RANGES)],
    }


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "cacheshape")."""
    return shape(seed, edge)


def valid(s):
    if not isinstance(s, dict):
        return False
    return bool(
        isinstance(s.get("asset_ttl"), int) and not isinstance(s.get("asset_ttl"), bool)
        and 3600 <= s["asset_ttl"] <= 31536000
        and isinstance(s.get("asset_immutable"), bool)
        and isinstance(s.get("feed_ttl"), int) and not isinstance(s.get("feed_ttl"), bool)
        and 60 <= s["feed_ttl"] <= 2592000
        and s.get("etag") in ("on", "off")
        and isinstance(s.get("last_modified"), bool)
        and s.get("accept_ranges") in ("bytes", None)
    )


def asset_cache_header(s):
    """The Cache-Control value an asset carries."""
    if not isinstance(s, dict):
        s = {}
    ttl = s.get("asset_ttl")
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 3600 <= ttl <= 31536000:
        ttl = 2592000
    cc = "public, max-age=%d" % ttl
    if s.get("asset_immutable") is True:   # the string "false" is truthy
        cc += ", immutable"
    return cc