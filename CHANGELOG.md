# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.5.0] - 2026-12-29

### Fixed
- the image builds and boots in CI for the first time (plain docker run and
  the read-only compose stack both serve the site and pass /healthz):
  bundle.py creates its output directory, an inline comment no longer breaks
  the Caddy download step, the cleartext listen accepts HTTP/1.1 again,
  healthz asks the panel at its real dashboard path, and compose gives nginx
  a tmpfs for its temp paths
- resellers can no longer read the full Xray core config (Reality private
  key) or other sensitive panel reads; those are sudo-only through the gate
- login and gated writes fail closed when the gate store is broken
- on-hold/quota/expiry cap escapes closed (unbounded on-hold, timeout-only
  edits, status flips, reset, next-plan and reset-strategy bypasses)
- backup returns only the set it created, archives are 0600, restore rejects
  files missing from the manifest and caps extracted size
- panel/API are not served on an arbitrary Host when a domain is configured
  (the public site root still answers); JWT lifetime clamped to 24h
- assorted: rename fail-closed, .env keep-extras, WAVE_SUB_FAMILIES literal
  handling and stale-host removal, QR/Referer log redaction, decoy-mirror
  cookie leak, watchdog argument/alert caps, runtime.json 0600, per-IP login
  lockout, benchmark probes, compose env pass-through, emergency-config
  client-IP, operator status/metrics sudo-only, .dockerignore secrets,
  config parsing fail-safe, gate proxy body/response caps

## [1.4.0] - 2026-12-28

### Fixed
- a `status` field in a reseller write no longer crashes the gate (it read `cur`
  before it was assigned, so every user form answered 503)
- the expiry cap covers the "never expires" case and an `on_hold` account's real
  end (now + hold timeout + duration), and no longer blocks a DELETE or an edit
  that does not touch the expiry
- `install.sh backup` no longer hangs: the watchdog's one-shot handler was
  unreachable behind a module-level sleep and loop
- a read-only rootfs no longer stops the stack from booting: the generated nginx
  includes and the built site live on a tmpfs
- the emergency nginx config is fail-closed (it used to send /api/ straight to the
  panel with no gate and answer "ok" without asking anything)
- the console no longer has a direct, ungated API path (it could not work, and
  making it work would have let a reseller skip the gate)
- the host redirect uses https (behind an edge `$scheme` is always http, which
  downgraded every wrong-Host request) and never emits an empty alternation
- a disabled or expired reseller can no longer mint a token by changing its own
  password
- `active-next` stays closed for a capped reseller: the body's `data_limit` is not
  the plan the panel actually applies

### Changed
- the access log replaces the console, subscription and config paths with a
  placeholder, so a log drain or a support paste cannot leak them
- `install.sh benchmark` prints the transport name, not the secret path
- the gate cookie carries two independent halves, lives 12 hours and is
  SameSite=Strict; an existing install keeps its key and has the second half
  minted on load

## [Unreleased]

### Added
- `WAVE_SUB_FAMILIES` (default `ws,xhttp`): the subscription advertises only the
  families you name; every inbound keeps running and a config already handed out
  keeps working. A fallback never moves a method onto an excluded family
- `/wave-metrics`: panel-gated JSON counters (uptime, healthy parts, memory,
  restarts) shaped like an ordinary admin dashboard
- `install.sh benchmark`: measures every configured path and prints them fastest
  first, so the subscription order is measured rather than assumed
- four more personas (music, fitness, travel, finance) — twelve products in the pool
- `wave/visuals.py`: generated vector artwork per persona (hero panel, feature marks,
  invented customer logos, stats band, customer quote) — no stock asset, no placeholder
- `WAVE_TZ` — the container reports the host timezone, so log lines and headers do not
  stand out from the machine around it
- automatic domain discovery in `install.sh` for Railway, Render, Fly and Heroku

### Changed
- HTTP/2 origin shape on the nginx 1.22 the image ships (128 streams, 16k large-client
  header buffers) plus real range, body and timeout limits
- realtime API paths answer with a same-origin `fetch()` header set: `Vary`,
  `Access-Control-Allow-*`, `Timing-Allow-Origin`, `X-Request-Id`
- website assets send `Accept-Ranges` and `Vary` next to their cache policy
- personas carry a request mix (small / medium / large share and a quiet window); the
  XHTTP concurrency range and the account-service jitter both follow it, so a session
  looks like page loads with pauses instead of a tunnel
- every Nth account answer gets a browser-like pause
- home page rebuilt: split hero with illustration, stats band, feature grid with art,
  quote and customer row
- compose passes `TZ`/`LANG`, labels the container `com.unboundwave.role=web`

## [1.1.0] - 2026-12-27

### Added
- `WAVE_PERSONA` environment override — pin an install to a persona by id or name
- deterministic asset timestamps — stable ETag / Last-Modified across restarts
- `WAVE_MAXCONN` / `WAVE_KEEPALIVE` overrides for the persona-shaped connection policy
- CHANGELOG, .editorconfig, repository topics; CI + license badges in the README

### Changed
- public API surface (`/api/v1/status`, `/api/v1/version`) reports 2.0.0
- README notes reframed around the ordinary-web-platform story

## [1.0.0] - 2026-12-26

### Added
- persona-driven web platform: twelve coherent web personas drive site content,
  transport shape, headers and connection behaviour (`wave/personas.py`)
- single-container deployment: website + realtime API + private admin console
- ENC2 runtime bundle (SHA-256 stream cipher + HMAC-SHA256 integrity), rebuilt
  from sources at image build time — no committed artifact can drift
- pinned supply chain: base image by tag + digest, Caddy by version, font and
  QR library by release; build summary reports what actually landed
- `install.sh` one-command installer (VPS + edge modes) with automatic volume
  migration from older installs
- test suite (unittest, stdlib only) + GitHub Actions CI (tests, `bash -n`,
  `nginx -t` on the rendered config)
- MIT LICENSE

### Compatibility
- older `AIZEN_*` environment names, volume files, cookies and config names
  keep working next to the new `WAVE_*` ones