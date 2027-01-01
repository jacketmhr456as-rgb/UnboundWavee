"""Crawler credibility — what a search engine checks before it treats a site as real.

A crawler does not judge a site by its looks. It asks a short list of questions
that a placeholder site usually fails and a real product site always passes:

  * does `robots.txt` parse, name its sitemap, and give the same answer to two
    requests in a row?
  * is the sitemap a valid `urlset` whose URLs all answer 200 on the site itself?
  * does `/.well-known/security.txt` carry a contact and a future `Expires`?
  * do the pages declare canonical URLs that match where they are served?
  * does the site publish a feed the sitemap does not contradict?
  * does the 404 answer come back as 404 (not a 200 with a "not found" body)?

Two installs that answer these identically are the same template; the values
behind them are what this module draws per deploy, and `wave/site.py` writes them
out. It is deliberately a *file-producing* module: nothing here runs at request
time, so it cannot slow a page down.
"""
import hashlib
import re
import secrets

# robots.txt policy: how generous a real product site is
ROBOTS_POLICIES = (
    # (allow_all, disallow_common, named_bots)
    (True, True, True),      # permissive, names the usual AI crawlers
    (True, True, False),     # permissive, no named bots
    (True, False, False),    # minimal: just a sitemap line
)

# sitemap: how often the site says its pages change
CHANGEFREQ = ("weekly", "monthly", "daily", "weekly")

# security.txt: how long a contact stays valid (days from today)
SECURITY_VALID = (180, 365, 365, 730)

# the extra well-known files a real site ships
WELL_KNOWN = (True, True, False)


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def shape(seed=None, edge=None):
    """One per-deploy crawler-facing shape."""
    seed = seed if seed is not None else secrets.token_hex(16)
    allow_all, disallow_common, named = ROBOTS_POLICIES[_u32(seed, "rob") % len(ROBOTS_POLICIES)]
    return {
        "robots_allow_all": bool(allow_all),
        "robots_disallow_common": bool(disallow_common),
        "robots_named_bots": bool(named),
        "changefreq": CHANGEFREQ[_u32(seed, "cf") % len(CHANGEFREQ)],
        "security_valid_days": SECURITY_VALID[_u32(seed, "sec") % len(SECURITY_VALID)],
        "well_known": bool(WELL_KNOWN[_u32(seed, "wk") % len(WELL_KNOWN)]),
    }


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "crawlshape")."""
    return shape(seed, edge)


def valid(s):
    if not isinstance(s, dict):
        return False
    return bool(
        isinstance(s.get("robots_allow_all"), bool)
        and isinstance(s.get("robots_disallow_common"), bool)
        and isinstance(s.get("robots_named_bots"), bool)
        and s.get("changefreq") in ("daily", "weekly", "monthly")
        and isinstance(s.get("security_valid_days"), int) and not isinstance(s.get("security_valid_days"), bool)
        and 30 <= s["security_valid_days"] <= 3650
        and isinstance(s.get("well_known"), bool)
    )


def robots_txt(s, domain, disallow_paths):
    """The robots.txt body for one deploy.

    A real robots.txt names its sitemap, keeps the console and the login out, and
    optionally says a word about the crawlers that scrape for training data. The
    "disallow" list never names a config path: a robots file is public and would
    point a scanner straight at them.
    """
    if not isinstance(s, dict):
        s = {}
    # domain/paths land in a public text file verbatim: a newline in either
    # would forge extra robots directives, so only hostname/path shapes pass.
    # Hostnames are case-insensitive and may carry a trailing root dot:
    # "Example.COM." used to fail the lowercase pattern and silently lose
    # the Sitemap line; an over-long label/total is not a hostname either
    domain = domain.strip().lower().removesuffix(".") \
        if isinstance(domain, str) else ""
    if len(domain) > 253 or any(len(lbl) > 63 for lbl in domain.split(".")) \
            or not re.fullmatch(
                r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+",
                domain):
        domain = ""
    # a bare string is one path, not an iterable of characters: iterating
    # "/api/" yielded "/" twice and disallowed the whole site
    if isinstance(disallow_paths, str):
        disallow_paths = [disallow_paths]
    elif not isinstance(disallow_paths, (list, tuple)):
        disallow_paths = []
    disallow_paths = [p for p in disallow_paths
                      if isinstance(p, str) and re.fullmatch(r"/[A-Za-z0-9/_.-]*", p)]
    lines = ["User-agent: *"]
    if s.get("robots_allow_all") is True:      # the string "false" is truthy
        lines.append("Allow: /")
    if s.get("robots_disallow_common") is True:
        for p in disallow_paths:
            lines.append("Disallow: %s" % p)
    if s.get("robots_named_bots") is True:
        lines.append("")
        lines.append("User-agent: GPTBot")
        lines.append("Disallow: /")
    if domain:
        lines.append("")
        lines.append("Sitemap: https://%s/sitemap.xml" % domain)
    return "\n".join(lines) + "\n"