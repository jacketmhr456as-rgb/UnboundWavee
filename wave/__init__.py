"""UnboundWavee — persona-driven web platform services.

Modules:
    personas  the twelve web personas (site content + traffic shape) — single source of truth
    crypto    the ENCS stream cipher shared by the bundler and the runtime loader
    config    shared environment helpers (WAVE_* with AIZEN_* legacy fallback)
    identity  per-install identity: secret paths, cookie key, subscription path, persona pick
    site      decoy website generator driven by the chosen persona
    admin     first-boot admin bootstrap (no default credentials)
    api/      the account service: account changes, reseller panels, QR codes, HTTP server
"""