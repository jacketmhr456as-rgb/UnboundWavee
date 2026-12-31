"""Per-deploy admin console shape — the private surface every install gets.

The console is already secret-path + cookie-gated, but the *shape* of that
surface is identical across installs: the same prefix pool, the same cookie
flags, the same login rate limit. This module varies the admin surface per
deploy:

  * the console prefix (admin/console/manage/…) — a wider pool than the
    identity's seven, so two installs never share a console word
  * the cookie name and flags (Max-Age, SameSite) — a real product's session
    cookie differs from another's
  * the login rate limit (requests per minute) — a stricter or looser brake
  * the panel path depth (1 vs 2 segments) — some consoles live at
    /console/<id>, others at /manage/v1/<id>

Everything is plain strings/ints so boot.sh and nginx.tpl can read them from
the environment with a fallback, and they are stored in wave_identity.json so
a restart never changes the console shape.
"""
import hashlib
import secrets

CONSOLE_PREFIXES = (
    "/admin", "/console", "/manage", "/panel", "/dashboard", "/portal", "/control",
    "/workspace", "/studio", "/office", "/hq", "/backoffice", "/operator",
)
COOKIE_NAMES = ("wave_k", "wave_session", "wave_auth", "wave_gate", "wave_access")
# the middle word of a two-segment console path (/manage/v1/<id>): the same
# product vocabulary the site uses, never a random string
SEGMENT_WORDS = (
    "v1", "v2", "app", "web", "site", "admin", "ops", "team", "org", "internal",
    "staff", "backend", "service", "console", "workspace", "account", "settings",
)
SAME_SITE = ("Strict", "Lax")
LOGIN_RATES = (8, 12, 16, 20)          # requests per minute on the login call
PANEL_DEPTHS = (1, 2)                  # /prefix/<id> or /prefix/v1/<id>
COOKIE_MAX_AGE = (21600, 43200, 86400)  # 6h, 12h, 24h


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def admin(seed=None):
    """The per-deploy admin/console shape (plain values)."""
    seed = seed if seed is not None else secrets.token_hex(16)
    prefix = CONSOLE_PREFIXES[_u32(seed, "prefix") % len(CONSOLE_PREFIXES)]
    depth = PANEL_DEPTHS[_u32(seed, "depth") % len(PANEL_DEPTHS)]
    return {
        "prefix": prefix,
        "depth": depth,
        "cookie_name": COOKIE_NAMES[_u32(seed, "cookie") % len(COOKIE_NAMES)],
        "same_site": SAME_SITE[_u32(seed, "ss") % len(SAME_SITE)],
        "login_rate": LOGIN_RATES[_u32(seed, "rate") % len(LOGIN_RATES)],
        "cookie_max_age": COOKIE_MAX_AGE[_u32(seed, "age") % len(COOKIE_MAX_AGE)],
    }


def fresh(seed=None):
    """One dict holding the whole per-deploy admin surface."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return {"admin": admin(seed)}


if __name__ == "__main__":
    import json
    print(json.dumps(fresh(), indent=2))
