# UnboundWavee

A self-hosted web platform in one container: a website, a realtime API, and a private admin console — behind automatic HTTPS.

Deploys as-is on Railway or any Linux VPS with Docker.

## What's inside

- **Website** — a fast static site (home, pricing, docs, blog, changelog, status) served by nginx, with SEO basics and security headers.
- **Realtime API** — WebSocket and HTTP/2 streaming endpoints for live data.
- **Admin console** — a private console for managing users and settings, with rate limiting and no default credentials.
- **Traffic shaping** — every install picks one of eight web personas; the site, the transport and the response headers all describe one coherent product (details in `TRAFFIC.md`).

## Deploy on Railway

1. Create a new Railway project from this repository.
2. Add a persistent volume mounted at `/var/lib/marzban`.
3. In **Settings → Networking**, generate a public domain for port **8080**.
4. Set the variables:

```env
WAVE_MODE=edge
PORT=8080
PANEL_DOMAIN=your-app.up.railway.app
WAVE_ADMIN_USER=you
WAVE_ADMIN_PASS=a-long-strong-password
```

5. Deploy. Run a single replica (the data store is SQLite on the volume).

## Any Linux VPS

Open one TCP port (443 by default), then run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/jacketmhr456as-rgb/UnboundWavee/main/install.sh)
```

Without a domain, a free `IP.sslip.io` hostname is used. Pass `--http3` to also serve QUIC on the same port.

## Management

```bash
bash /opt/unboundwave/install.sh info     # console address and password
bash /opt/unboundwave/install.sh logs     # follow logs
bash /opt/unboundwave/install.sh update   # pull and rebuild
bash /opt/unboundwave/install.sh restart
bash /opt/unboundwave/install.sh uninstall
```

## Configuration

All variables are optional. The common ones (the older `AIZEN_*` names still work):

| Variable | Default | Description |
|---|---|---|
| `WAVE_MODE` | `edge` | `edge` runs behind a managed HTTPS edge on 8080; `vps` serves TLS itself on one port |
| `PANEL_DOMAIN` | auto | Public hostname |
| `WAVE_BRAND` | persona name | Name shown in the console |
| `WAVE_ADMIN_USER` / `WAVE_ADMIN_PASS` | random password on first boot | Admin login |
| `WAVE_PANEL_PATH` | random `/admin/<32 hex>` | A fixed console path (12+ characters) |
| `WAVE_HTTP3` | `0` | `1` also advertises HTTP/3 in VPS mode |

## Requirements

- Linux server with 1 vCPU and 1 GB RAM or more (or a Railway service)
- Docker 24+ for VPS installs (installed automatically by `install.sh`)

## License

Built on open-source components; each keeps its own license.