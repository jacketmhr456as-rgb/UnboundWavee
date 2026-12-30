"""Self-healing tuning — the per-deploy watchdog / backup / recovery policy.

The watchdog already heals (nginx, panel, xray, sub page, donation page, RAM).
What it does not do is VARY: every install of this project heals with the same
thresholds, the same backup cadence and the same retention, which is exactly
what a pattern-match sees. This module draws the per-deploy policy:

  * the backup cadence and how many sets to keep
  * the RAM ceiling at which the core is restarted gently
  * the xray-restart cooldown (seconds between automatic core restarts)
  * the deep-check interval (how often a full WebSocket handshake is done)
  * the nginx-restart backoff when the config is broken

Everything is plain integers/strings so boot.sh / watchdog.py can read them
from the environment with a fallback, and the values are stored in
wave_identity.json so a restart never changes the policy.
"""
import hashlib
import secrets

BACKUP_CADENCES = (43200, 86400, 86400, 129600)      # 12h, 1d, 1d, 36h
BACKUP_KEEP = (5, 7, 10, 14)
RAM_LIMITS = (94, 96, 97, 98)
XRAY_COOLDOWNS = (90, 120, 150, 180)
DEEP_CHECKS = (3, 4, 5)                               # every Nth loop = deep WS check
NGINX_BACKOFFS = (20, 30, 45)

# a couple of extra knobs that make two installs heal differently
PANEL_FAIL_LIMITS = (2, 3, 3, 4)                      # panel failures before kill
RAM_FIX_MIN_GAP = (600, 900, 1200)                    # min seconds between RAM fixes


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def policy(seed=None):
    """The per-deploy self-healing policy (plain values)."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return {
        "backup_every": BACKUP_CADENCES[_u32(seed, "bk") % len(BACKUP_CADENCES)],
        "backup_keep": BACKUP_KEEP[_u32(seed, "bkp") % len(BACKUP_KEEP)],
        "ram_limit": RAM_LIMITS[_u32(seed, "ram") % len(RAM_LIMITS)],
        "xray_cooldown": XRAY_COOLDOWNS[_u32(seed, "xrc") % len(XRAY_COOLDOWNS)],
        "deep_every": DEEP_CHECKS[_u32(seed, "deep") % len(DEEP_CHECKS)],
        "nginx_backoff": NGINX_BACKOFFS[_u32(seed, "ngb") % len(NGINX_BACKOFFS)],
        "panel_fail_limit": PANEL_FAIL_LIMITS[_u32(seed, "pfl") % len(PANEL_FAIL_LIMITS)],
        "ram_fix_min_gap": RAM_FIX_MIN_GAP[_u32(seed, "rfg") % len(RAM_FIX_MIN_GAP)],
    }


def fresh(seed=None):
    """One dict holding the whole per-deploy healing policy."""
    seed = seed if seed is not None else secrets.token_hex(16)
    return {"healing": policy(seed)}


if __name__ == "__main__":
    import json
    print(json.dumps(fresh(), indent=2))
