"""Shared configuration helpers: WAVE_* first, AIZEN_* legacy fallback.

Older installs (and hand-written .env files) may still carry AIZEN_* names.
Everything reads through wave_env() so a deployment never breaks on a rename.
"""
import os

# Legacy prefix kept for backwards compatibility only
LEGACY_PREFIX = "AIZEN"


def wave_env(name, default=""):
    """Read WAVE_<name>, falling back to the legacy AIZEN_<name>."""
    v = os.environ.get("WAVE_" + name)
    if v is None or v == "":
        v = os.environ.get(LEGACY_PREFIX + "_" + name)
    return default if v is None else v


def wave_int(name, default):
    try:
        v = int(wave_env(name, str(default)))
    except (TypeError, ValueError):
        return default
    # a negative or absurd value is a typo, not an instruction: every caller
    # of this helper wants a small non-negative knob (ports, counts, seconds)
    if v < 0 or v > 10_000_000:
        return default
    return v


def wave_bool(name, default=True):
    v = wave_env(name, "").strip().lower()
    if not v:
        return default
    if v in ("1", "true", "on", "yes"):
        return True
    if v in ("0", "false", "off", "no"):
        return False
    return default          # a typo must not silently mean "on"


# --- paths (container layout) ---
DATA_DIR = wave_env("DATA_DIR", "/var/lib/marzban")
RUN_DIR = wave_env("RUN_DIR", "/run/wave")
SITE_DIR = wave_env("SITE_DIR", "/opt/unboundwave/site")
def panel_domain():
    """The public hostname, read on demand (a reload or a test can change it)."""
    return wave_env("DOMAIN") or os.environ.get("PANEL_DOMAIN", "")

# --- service constants shared across modules ---
SERVICE_NAME = "unboundwave"
DEFAULT_BRAND = "Unbound Wave"