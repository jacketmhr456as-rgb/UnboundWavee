"""Shared configuration helpers: every setting is a WAVE_* name.

Everything reads through wave_env() so the prefix lives in exactly one place.
"""
import os

def wave_env(name, default=""):
    """Read WAVE_<name>. An empty value means "not set": compose files and
    deploy panels routinely pass WAVE_DATA_DIR= (etc.) for unset variables,
    and honouring that literally turned DATA_DIR into "" (identity at
    /wave_identity.json) instead of the documented default."""
    v = os.environ.get("WAVE_" + name)
    # whitespace-only is "not set" too: WAVE_DATA_DIR=" " otherwise became a
    # directory literally named " ", and WAVE_DOMAIN=" " shadowed the
    # PANEL_DOMAIN fallback in panel_domain() below. Surrounding whitespace
    # is stripped for the same reason: every caller wants a path, domain or
    # knob, and WAVE_DATA_DIR=" /var/lib/marzban " (a copy-paste artefact in
    # a deploy panel) otherwise pointed at a directory with spaces in it.
    return default if not v or not v.strip() else v.strip()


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
    return wave_env("DOMAIN").strip() or os.environ.get("PANEL_DOMAIN", "").strip()

# --- service constants shared across modules ---
SERVICE_NAME = "unboundwave"
DEFAULT_BRAND = "Unbound Wave"