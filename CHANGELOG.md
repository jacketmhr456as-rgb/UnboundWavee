# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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