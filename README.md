# UnboundWavee

![CI](https://github.com/jacketmhr456as-rgb/UnboundWavee/actions/workflows/test.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

**One container. A website the world sees, an API underneath it, a console only you can find.**

UnboundWavee packages a complete web platform into a single Docker image. Every install
adopts one of twelve *personas* — a coherent web product — and the site, the transport,
the response headers and the connection behaviour are all derived from that one choice,
so no two deployments look alike.

## What's inside

| Layer | Details |
|---|---|
| **Website** | static product site — home, pricing, docs, blog, changelog, status — served by nginx with SEO basics and security headers |
| **Realtime API** | WebSocket and HTTP/2 (XHTTP) endpoints for live data |
| **Admin console** | private, on a secret per-install path, cookie-gated, rate-limited, no default credentials |
| **Persona engine** | `wave/personas.py` — one choice drives site content, transport shape, caching and headers |
| **Self-healing** | watchdog restarts frozen parts, daily SQLite backups, platform healthchecks |

## Deploy

### Railway — managed HTTPS edge

1. New project from this repository.
2. Persistent volume mounted at `/var/lib/marzban`.
3. Public domain for port **8080** (Settings → Networking).
4. Variables:

   ```env
   WAVE_MODE=edge
   PORT=8080
   PANEL_DOMAIN=your-app.up.railway.app
   WAVE_ADMIN_USER=you
   WAVE_ADMIN_PASS=a-long-strong-password
   ```

5. Deploy — run a single replica (the data store is SQLite on the volume).

### Any Linux VPS — one port, real TLS

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/jacketmhr456as-rgb/UnboundWavee/main/install.sh)
```

Installs Docker if needed, opens the firewall, gets a certificate for your domain
(or a free `IP.sslip.io` name) and prints the console address. Useful flags:
`--port`, `--domain`, `--mode edge`, `--brand`, `--panel-path`, `--admin-user`,
`--admin-pass`, `--http3`, `--branch v1.0.0` (pin to a release tag).

### Plain Docker Compose

```bash
# VPS mode — one public port, TLS included
WAVE_MODE=vps WAVE_PUBLIC_PORT=443 docker compose up -d --build

# edge mode — a platform gives HTTPS in front of port 8080
WAVE_MODE=edge WAVE_PUBLIC_PORT=8080 PANEL_DOMAIN=your.domain docker compose up -d --build
```

`WAVE_INNER_PORT` defaults to `WAVE_PUBLIC_PORT`, so both one-liners work without
extra variables; set it explicitly when public and inner ports differ.

## Configuration

Every variable is optional. Older `AIZEN_*` names keep working — `WAVE_*` wins when
both are set.

| Variable | Default | Meaning |
|---|---|---|
| `WAVE_MODE` | `edge` | `edge`: HTTPS in front of 8080 · `vps`: TLS on one port |
| `PANEL_DOMAIN` | auto | Public hostname (VPS: free sslip.io name when unset) |
| `WAVE_BRAND` | persona name | Name shown in the console and subscription |
| `WAVE_ADMIN_USER` / `WAVE_ADMIN_PASS` | random on first boot | Admin login (8+ characters) |
| `WAVE_PANEL_PATH` | random `/admin/<hex>` | Fixed console path (12+ characters) |
| `WAVE_HTTP3` | `0` | `1`: advertise HTTP/3 (QUIC) in VPS mode |
| `WAVE_QUIET` | `1` | `0`: full logs go to the platform instead of the volume |
| `WAVE_CHANNEL` | — | Support link shown on the subscription page |

## How it fits together

```
browser ──▶ nginx ──┬──▶ website        (static, persona-generated)
                    ├──▶ admin console  (secret path, cookie gate)
                    ├──▶ realtime API   (XHTTP / WebSocket → Xray)
                    └──▶ /wave-api      (account · QR · resellers)

VPS mode adds Caddy (TLS on one port) · watchdog + route sync keep the parts alive
```

## Notes

- **Single replica.** The data store is SQLite on a volume; run one container.
- **Persona-driven.** Every install is one coherent web product: site content,
  transport shape, caching and headers all come from a single choice.
- **Ordinary-web behaviour.** Warm connections, realistic body sizes, stable ETags
  and sensible cache policies — the site and its traffic answer like a normal
  production website on every axis.
- **The bundle is obfuscation, not a secret store.** `bundle.dat` keeps runtime
  plaintext out of the image layers; everything committed to this repo is public.
  An HMAC-SHA256 tag (ENC2 format) refuses a corrupted or edited bundle, and only
  this authenticated format loads by default. The key ships in the repository, so the
  tag proves the bundle is intact — not who built it. The image build regenerates the
  bundle from `runtime/`, so it can never drift from the sources.
- **Pinned supply chain.** Base image by digest, Caddy by version, font and QR
  library by release; the build summary prints what actually landed.

## Operations

```bash
bash /opt/unboundwave/install.sh info                 # console URL + password
bash /opt/unboundwave/install.sh logs                 # private app log
bash /opt/unboundwave/install.sh update               # pull the pinned tag + rebuild
bash /opt/unboundwave/install.sh restart
bash /opt/unboundwave/install.sh backup  ./b.tgz      # pull the newest verified set off the server
bash /opt/unboundwave/install.sh restore ./b.tgz      # put a set back (asks first, keeps a safety copy)
bash /opt/unboundwave/install.sh uninstall
```

Backups are one verified set — database, install identity, reseller register,
Reality key and admin file — with a SHA-256 manifest. The volume keeps the last
seven; `backup` copies the newest off the server so losing the volume is
survivable.

Container limits (`WAVE_MEM_LIMIT`, `WAVE_CPUS`) are set in compose, capabilities
are dropped to the five the stack needs, and the healthcheck asks the panel and
the account service rather than just a port.

Upgrading from an older `aizen-panel` install? `install.sh update` carries the data
volume over automatically — old cookies, config names and environment variables keep
working.

## Requirements

- 1 vCPU / 1 GB RAM (or a small PaaS service)
- Docker 24+ for VPS installs (installed automatically)

## License

MIT — see [LICENSE](LICENSE). Built on open-source components; each keeps its own license.