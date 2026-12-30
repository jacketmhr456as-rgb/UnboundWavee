"""UnboundWavee — persona-driven web platform services.

Modules:
    personas  the twelve web personas (site content + traffic shape) — single source of truth
    crypto    the ENC2 stream cipher shared by the bundler and the runtime loader
    config    shared environment helpers (WAVE_* names)
    identity  per-install identity: secret paths, cookie key, subscription path, persona pick
    linkpath  per-deploy endpoint path shape
    webprofile / transport / healing / adminshape
              per-deploy header, transport, self-healing and console shapes
    timing    per-answer latency rhythm
    visuals   generated artwork for the website
    site      decoy website generator driven by the chosen persona
    admin     first-boot admin bootstrap (no default credentials)
    api/      the account service: account changes, reseller panels, QR codes, HTTP server
"""