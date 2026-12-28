# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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