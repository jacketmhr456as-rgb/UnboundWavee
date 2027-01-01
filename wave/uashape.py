"""Response shape by client class — what a real site does, and a flat generator does not.

A real product site answers a desktop browser, a phone and a crawler slightly
differently: the caching hint differs, the client-hint set (`Accept-CH`)
differs, and a crawler gets a crawler-shaped answer. A site that returns one
identical answer to every user agent is the thing that does not happen in the
wild — and the thing a probe compares across installs.

This module draws, per deploy, the small differences for each client class:

  desktop  (Chrome / Firefox / Safari / Edge on a computer)
  mobile   (the same engines on a phone)
  crawler  (Googlebot / Bingbot / generic)
  other    (curl, fetchers, anything unrecognised)

nginx evaluates the class with a `map` on `$http_user_agent`, so no
per-request process runs — the differences are a header, not a delay.
"""
import hashlib
import secrets

CLASSES = ("desktop", "mobile", "crawler", "other")

# a real origin varies on these
VARYS = ("Accept-Encoding", "Accept-Encoding, User-Agent", "Accept-Encoding, Accept-Language")

# cache hints a product site plausibly sends for a page
PAGE_CACHE = (
    "public, max-age=0, must-revalidate",
    "public, max-age=0, must-revalidate",
    "no-cache",
    "public, max-age=60",
)

# client-hint sets a real deployment asks the browser for
ACCEPT_CH = (
    "Sec-CH-UA, Sec-CH-UA-Mobile, Sec-CH-UA-Platform",
    "Width, Viewport-Width, DPR",
    "Sec-CH-UA, Sec-CH-UA-Mobile, Sec-CH-UA-Platform, Sec-CH-UA-Arch, Sec-CH-UA-Bitness",
    "",
)

# the crawler answer: a shorter or a longer cache, never the page hint
CRAWLER_CACHE = ("public, max-age=3600", "public, max-age=86400", "public, max-age=300")

# a UA regex a real nginx deployment carries; ordered, first match wins
UA_MAP = {
    "desktop": "~*(Windows NT|Macintosh|X11|CrOS)",
    "mobile": "~*(Android|iPhone|iPad|Mobile|CriOS|FxiOS)",
    "crawler": "~*(Googlebot|bingbot|BingPreview|Slurp|YandexBot|DuckDuckBot|facebookexternalhit|Twitterbot)",
}


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def shape(seed=None, edge=None):
    """One per-deploy answer shape for the four client classes."""
    seed = seed if seed is not None else secrets.token_hex(16)
    out = {
        "vary": VARYS[_u32(seed, "vary") % len(VARYS)],
        "page_cache": PAGE_CACHE[_u32(seed, "pc") % len(PAGE_CACHE)],
        "accept_ch": ACCEPT_CH[_u32(seed, "ach") % len(ACCEPT_CH)],
        "crawler_cache": CRAWLER_CACHE[_u32(seed, "cc") % len(CRAWLER_CACHE)],
        "mobile_cache": PAGE_CACHE[_u32(seed, "mc") % len(PAGE_CACHE)],
    }
    # the edge family narrows the cache hint: a bulk or heavy product caches more,
    # a chat-like one revalidates every time
    fam = edge.get("family") if isinstance(edge, dict) else None
    if fam in ("bulk", "heavy"):
        out["page_cache"] = "public, max-age=60"
        out["crawler_cache"] = "public, max-age=86400"
    elif fam == "light":
        out["page_cache"] = "no-cache"
    return out


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "uashape")."""
    return shape(seed, edge)


def nginx_map():
    """The body of `map $http_user_agent $wave_ua_class`, ordered first-match-wins."""
    lines = []
    for cls in ("crawler", "mobile", "desktop"):
        lines.append('    "%s" %s;' % (UA_MAP[cls], cls))
    lines.append("    default other;")
    return "\n".join(lines)

def valid(s):
    """Only the drawn values may pass: these strings land inside nginx
    add_header directives, so a corrupt identity must not export arbitrary
    header text."""
    if not isinstance(s, dict):
        return False
    return bool(s.get("vary") in VARYS
                and s.get("page_cache") in PAGE_CACHE
                and s.get("mobile_cache") in PAGE_CACHE
                and s.get("crawler_cache") in CRAWLER_CACHE
                and s.get("accept_ch") in ACCEPT_CH)
