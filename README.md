# UnboundWavee

![CI](https://github.com/jacketmhr456as-rgb/UnboundWavee/actions/workflows/test.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

**One container. A public website, an API behind it, and a private console.**

UnboundWavee packages a complete web platform into a single Docker image. Every install adopts one of twelve *personas* — a coherent web product — and the site, the transport, the response headers and the connection behaviour are all derived from that one choice, so no two deployments look alike.

## What's inside

| Layer | Details |
|---|---|
| **Public website** | A static product site — home, pricing, docs, blog, changelog, status, FAQ, contact, team, privacy, terms — with generated illustrations, a stats band, a customer quote and invented logos, served by nginx with SEO basics and security headers. Copy wording, theme, city, version and page set are drawn per deploy, so no two installs read identically |
| **Realtime API** | WebSocket and HTTP/2 (XHTTP) endpoints for live data; per-deploy heartbeat, keep-alive, reuse window and body padding (`wave/transport.py`) |
| **Admin console** | Private, on a secret per-install path, cookie-gated, rate-limited, no default credentials; the cookie name, SameSite, max-age, login rate and console prefix are drawn per deploy (`wave/adminshape.py`) |
| **Persona engine** | `wave/personas.py` — twelve coherent products; one choice drives site content, artwork, transport shape, caching and headers |
| **Visual engine** | `wave/visuals.py` — vector artwork drawn from the persona, so every install carries its own illustrations, never a placeholder |
| **Self-healing** | A watchdog restarts a frozen panel/nginx/core, takes daily SQLite backups and keeps a status file; the platform health probe watches the same two services. Backup cadence, retention, RAM ceiling and restart cooldowns are drawn per deploy (`wave/healing.py`) |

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

> **Check the platform's policy.** Every hosting platform has its own acceptable-use policy. Read the one you deploy on and make sure your workload fits it. Keep backups off the platform — a VPS you control is the supported home for a long-lived install.

### Any Linux VPS — one port, real TLS

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/jacketmhr456as-rgb/UnboundWavee/main/install.sh)
```

Installs Docker if needed, opens the firewall, gets a certificate for your domain (or a free `IP.sslip.io` name) and prints the console address. Useful flags: `--port`, `--domain`, `--mode edge`, `--brand`, `--panel-path`, `--admin-user`, `--admin-pass`, `--http3`, `--branch v1.0.0` (pin to a release tag).

On a hosted platform the domain is picked up automatically (`RAILWAY_PUBLIC_DOMAIN`, `RENDER_EXTERNAL_HOSTNAME`, `FLY_APP_NAME`, `HEROKU_APP_NAME`, `APP_DOMAIN`), so `--domain` is only needed when the platform does not advertise one.

### Plain Docker Compose

```bash
# VPS mode — one public port, TLS included
WAVE_MODE=vps WAVE_PUBLIC_PORT=443 docker compose up -d --build

# edge mode — a platform gives HTTPS in front of port 8080
WAVE_MODE=edge WAVE_PUBLIC_PORT=8080 PANEL_DOMAIN=your.domain docker compose up -d --build
```

`WAVE_INNER_PORT` defaults to `WAVE_PUBLIC_PORT`, so both one-liners work without extra variables; set it explicitly when public and inner ports differ.

## Configuration

Every variable is optional and uses the `WAVE_*` prefix.

| Variable | Default | Meaning |
|---|---|---|
| `WAVE_MODE` | `edge` | `edge`: HTTPS in front of 8080 · `vps`: TLS on one port |
| `PANEL_DOMAIN` | auto | Public hostname (VPS: free sslip.io name when unset) |
| `WAVE_BRAND` | persona name | Name shown in the console and subscription |
| `WAVE_ADMIN_USER` / `WAVE_ADMIN_PASS` | random on first boot | Admin login (8+ characters) |
| `WAVE_PANEL_PATH` | random `/admin/<hex>` | Fixed console path (12+ characters) |
| `WAVE_HTTP3` | `0` | `1`: advertise HTTP/3 (QUIC) in VPS mode — needs the UDP mapping too: use `install.sh --http3` (writes the compose override) |
| `WAVE_QUIET` | `1` | `0`: full logs go to the platform instead of the volume |
| `WAVE_CHANNEL` | — | Support link shown on the subscription page |
| `WAVE_SITE_SOURCE` | — | Mirror a public site into `/` (a plain `https://` URL); the site is served from there instead of the generated pages |
| `WAVE_SUB_FAMILIES` | `ws,xhttp` | Which transport families the subscription advertises. Every inbound keeps running; a family left out is simply not offered |
| `WAVE_TZ` | host | Timezone the container reports (compose passes it from `.env`) |
| `WAVE_MEM_LIMIT` / `WAVE_CPUS` | `1g` / `2.0` | Container ceiling set in compose |
| `WAVE_PERSONA` | random | Pin a persona by id or name (`cdn`, `music`, …) — useful for previews |
| `WAVE_API_LATENCY_MS` | per deploy | Median answer delay of the account service (ms); `WAVE_API_SIGMA` and `WAVE_API_BURST_EVERY` set the spread and the burst length |

## Architecture

```
browser ──▶ nginx ──┬──▶ public site      (static, persona-generated)
                    ├──▶ admin console    (secret path, cookie gate)
                    ├──▶ realtime API     (XHTTP / WebSocket → Xray)
                    └──▶ /wave-api        (account · QR · resellers)

VPS mode adds Caddy (TLS on one port) · watchdog + route sync keep the parts alive
```

## Design notes

- **Single replica.** The data store is SQLite on a volume; run one container.
- **Persona-driven.** Every install is one coherent web product: site content, artwork, transport shape, caching and headers all come from a single choice.
- **One behaviour family per deployment.** `wave/edge.py` picks a family (light / medium / heavy / bulk) from the persona and narrows every other per-deploy shape to it, so the transport, the latency, the quiet window and the padding all describe the same product instead of six unrelated draws.
- **A fresh web-edge profile per deployment.** HSTS max-age, CSP directives, X-Frame-Options, the Permissions-Policy feature list and (VPS) the TLS key type / minimum version come from `wave/webprofile.py` and are drawn per install, so no two deployments answer a header probe identically.
- **A real icon set per deployment.** `wave/iconshape.py` picks the mark, the
  radius and a genuine multi-size ICO (16/32/48, each drawn at its size), so the
  site ships an icon a browser and an icon checker both accept.
- **A crawler-facing posture per deployment.** `wave/crawlshape.py` varies the
  `robots.txt` policy, the sitemap `changefreq` and the `security.txt` lifetime,
  and the generated files always answer what a crawler checks.
- **A cache and ETag posture per deployment.** `wave/cacheshape.py` varies the
  asset lifetime, the `immutable` claim, the feed lifetime, the revalidation
  posture and the `Accept-Ranges` claim per install.
- **Fingerprint and fragment variety per deployment.** `wave/txshape.py` varies
  the TLS fingerprint spelling and the client-side fragment profile across the
  twelve share links, while the ALPN window stays `http/1.1` — the edge hop is
  HTTP/1.1, so a config claiming h2 would never connect.
- **A connection lifecycle per deployment.** `wave/lifecycle.py` varies the
  slow-client deadlines, the reset policy, the warm-pool idle time and the TCP
  probe pair per install, bounded by the edge family.
- **An HTTP/2 session shape per deployment.** `wave/h2shape.py` varies the
  stream limit, window, frame size, connection lifetime and header budget per
  install, so two deployments do not advertise the same session.
- **An answer shape per client class.** `wave/uashape.py` gives a desktop, a
  phone and a crawler their own cache hint and client-hint set per deploy, so
  the same address does not return one identical answer to every user agent.
- **A fresh TLS handshake per deployment.** `wave/tlsfp.py` orders the cipher suites, the curves, the session-ticket setting and the version window per install, so a JA3-style probe does not read the same list from two deployments.
- **A fresh URL shape per deployment.** Config paths come from `wave/linkpath.py`: the URL family, prefix depth, leaf words, id format (UUID / hex / base32 / word-6) and query string are drawn anew on every install, so two deployments share no URL pattern. `ROTATE=1` on a deploy mints a new shape and keeps the old one for redirect matching.
- **Ordinary-web behaviour.** Warm connections, realistic body sizes, stable ETags and sensible cache policies — the site and its traffic answer like a normal production website on every axis. Sessions carry a page-load rhythm (a burst of requests, then quiet) rather than a flat stream, and a real HTTP/2 origin shape (the rhythm itself comes from `wave/timing.py`, seeded per deploy).
- **A page-view beacon that stores nothing.** The generated site reports page views the way a product site does, at a per-deploy route that answers `204` from the web server and proxies nowhere — no identifier, no cookie, no stored event log.
- **The bundle is not a secret store.** `bundle.dat` keeps runtime plaintext out of the image layers; everything committed to this repo is public. An HMAC-SHA256 tag (ENC2 format) refuses a corrupted or edited bundle, and only this authenticated format loads by default. The key ships in the repository, so the tag proves the bundle is intact — not who built it. The image build regenerates the bundle from `runtime/`, so it can never drift from the sources.
- **Pinned supply chain.** Base image by digest, Caddy by version, font and QR library by release; the build summary prints what actually landed.

## Operations

```bash
bash /opt/unboundwave/install.sh info                 # console URL + password
bash /opt/unboundwave/install.sh benchmark            # latency of each configured path, fastest first
bash /opt/unboundwave/install.sh logs                 # private app log
bash /opt/unboundwave/install.sh update               # pull the pinned tag + rebuild
bash /opt/unboundwave/install.sh restart
bash /opt/unboundwave/install.sh backup  ./b.tgz      # pull the newest verified set off the server
bash /opt/unboundwave/install.sh restore ./b.tgz      # verified restore (manifest checked, scratch-extracted, swapped in)
bash /opt/unboundwave/install.sh uninstall
```

Backups are one verified set — database, install identity, reseller register, Reality key and admin file — with a SHA-256 manifest. The volume keeps the last seven; `backup` copies the newest off the server so losing the volume is survivable.

Container limits (`WAVE_MEM_LIMIT`, `WAVE_CPUS`) are set in compose, capabilities are dropped to the five the stack needs, and the healthcheck asks the panel and the account service rather than just a port.

## Requirements

- 1 vCPU / 1 GB RAM (or a small PaaS service)
- Docker 24+ for VPS installs (installed automatically)

## Design limits

Honest limits, so nobody builds an expectation the code does not meet:

- **The bundle key is public.** Its key ships in this repository. Everything committed here is public; the ENC2 tag proves the bundle is intact, not that it came from anyone in particular.
- **The internal admin is documented.** It is how the watchdog restarts a frozen core through the panel API. Its password is random per start and written to a 0600 file; it is not a human login and it is not a second "admin/admin".
- **The single-instance limit is real.** The store is SQLite on one volume; the image refuses to start when a platform reports more than one replica rather than corrupt the database quietly.
- **Design choices reduce the obvious patterns, they do not erase them.** The site, the headers, the session rhythm and the multiplexing all look like a normal web origin; a determined observer who already knows what to look for can still find patterns. Nothing here claims otherwise.
- **Demo copy is demo copy.** The customer names, the quote and the stats block on the generated site are labelled illustrative placeholders, not endorsements.
- **The panel core is end-of-life upstream.** This image ships Marzban 0.8.4, the last upstream release (January 2025); it receives no upstream security fixes. The gate in front of it limits what a reseller can reach, but a future Marzban vulnerability would need a migration (its successor is PasarGuard), not an update.
- **The console token lives in `localStorage`.** That is how the Marzban dashboard works; moving it to an httpOnly cookie means replacing the dashboard's auth, which this project does not do. The mitigations in place are a token lifetime capped at 24 hours and session revocation on password change and rename.

## License

MIT — see [LICENSE](LICENSE). Built on open-source components; each keeps its own license.
