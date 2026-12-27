# UnboundWavee | traffic shaping

Design notes: how the container presents itself as an ordinary web app on every
axis — and how the persona system keeps that presentation coherent.

## The persona system (single source of truth)

`wave/personas.py` defines twelve web products. Each persona carries two halves:

- **site** — what a browser sees: name, kind, colors, copy, features, plans, posts
- **traffic** — what the wire shows: multiplexing shape, padding range, heartbeat,
  keepalive, cache family, ETag style, size bias, preferred transport, header set

One persona is picked per install (`wave/identity.py`, kept in the volume), and
everything is derived from it:

| Consumer | What it takes from the persona |
|---|---|
| `wave/site.py` | website content, favicon / OG card, asset cache policy |
| `runtime/runtime_build.py` | XHTTP multiplexing (`xmux`), padding, WS heartbeat, TCP keepalive |
| `runtime/nginx.tpl` (via `boot.sh`) | server keepalive timeout, per-IP connection ceiling |
| `runtime/route_sync.py` | config remark prefix (the brand) |

So the site, the transport and the headers all describe ONE product — a probe
sees a coherent web app instead of a random pile of parameters. Two installs
never share the same fingerprint (different persona, different random paths).

## The pattern a PaaS sees from a healthy web app

- a handful of long-lived TLS connections (browser tabs), reused, not thousands of short ones
- moderate concurrency, bursty, with quiet periods
- responses that look like a website: real status codes, cache headers, a mix of small/large bodies
- no idle TCP sockets lying open between requests

## What we do

1. nginx keeps connections to the core warm (upstream keepalive) so each user is one TLS session, not many
2. XHTTP with HTTP/2 multiplexing: one connection carries many requests (like a browser loading assets)
3. per-IP concurrency cap that is generous but finite (`limit_conn wave_perip`, value from the persona)
4. quiet defaults: no Reality/TCP noise unless you turn it on
5. the site itself answers with realistic headers (cache, ETag, compression) so even a probe sees a website

## Layers

### nginx
- `listen ... http2` — the public listener speaks HTTP/2, like any modern website origin
- warm-connection pool to the core (keepalive 128/64, requests 200k, idle 600 s)
- `keepalive_timeout` and `limit_conn` come from the install's persona
- brotli + gzip when the brotli module is present, gzip otherwise
- errors on the realtime paths (404/500) render as the website's own pages — a probe never sees a default nginx error page
- the panel lives on a secret path; without its cookie the panel, its API and its assets answer with the website's 404

### XHTTP transport
- real path segments (no `/e` suffix), so a proxy log or an edge probe sees words that exist on any realtime API
- browser-like multiplexing: a few concurrent streams over ONE warm HTTP/2 connection, keepalive between requests, the connection is dropped when the page goes quiet
- random padding on every request/response, sized by the persona, so bodies stay in the range of an ordinary API reply
- encrypted realtime transport only: ordinary HTTP/1.1 + HTTP/2 GET/POST with ciphertext bodies; no plaintext variant is served

### HTTP/3 (optional)
- `WAVE_HTTP3=1` makes Caddy advertise `h1 h2 h3` in VPS mode; the compose file maps `443/udp -> 7443/udp` for QUIC
- off by default: not every network carries UDP, and h2 alone already looks modern

### Timing
- a small random jitter (30-120 ms) on the account service's JSON responses — real apps do not answer at machine-precise intervals
- per-boot jitter: a small random pause before the stack starts, so the startup moment is not perfectly deterministic

### Privacy
- `bundle.dat` is an **ENC2** body: SHA-256 stream cipher (16-byte nonce) around gzip(JSON),
  plus an **HMAC-SHA256** integrity tag. Only ENC2 loads by default, so a corrupted or
  edited bundle is refused; legacy un-authenticated formats need `BUNDLE_ALLOW_LEGACY=1`
  for one upgrade. The key is public: the tag proves integrity, not authorship.
  The key comes from `BUNDLE_KEY` or `bundle.key`, with a built-in default and a legacy
  fallback (`ENCS`, plain gzip) so older bundles still load. Honest note: this is
  obfuscation, not a secret store — everything in the repo is public.
- The image build **regenerates the bundle from `runtime/`** (builder stage in the
  Dockerfile), so it can never drift from the sources; no committed artifact to forget.
- fresh installs without `WAVE_ADMIN_USER/PASS` get a random password written only to
  `/var/lib/marzban/wave_admin.txt` (never printed to the platform log). Even the
  admin-manager failure path mints a random password instead of falling back to a
  default login.
- panel session tokens live 7 days (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES=10080`), not a month
- a hidden internal admin (`wave-system`, sudo, random password rotated every start,
  credentials in a 0600 file) lets the watchdog and route sync call the panel API —
  it is not a human login
- quiet process name: the core runs as a generic web worker (`telemetry-worker`)
- the platform/docker log shows only an ordinary web server starting; everything real
  goes to a private file in the volume (`WAVE_QUIET=0` brings it back for debugging)

### Supply chain
- base image pinned by **tag + digest** (`gozargah/marzban:v0.8.4@sha256:8e422c…`)
- Caddy pinned to a **version** (2.11.9) from its GitHub release
- font (Vazirmatn 33.003) and QR library (segno 1.6.6) pinned by release
- optional pieces (brotli, Caddy, QR, fonts) never fail the build, but a **build
  summary** prints what actually landed — a green build never hides a missing piece
- CI (GitHub Actions) runs the unittest suite, `bash -n` on every shell script and
  `nginx -t` on the rendered config for every push

### Compatibility
- old `AIZEN_*` environment names still work (WAVE_* wins when both are set)
- old volume files (`aizen.json`, `aizen_admin.txt`, `aizen_resellers.json`, `aizen_path`) are read as a fallback
- old cookies (`aizen_k`) and headers (`X-Aizen-*`) are still accepted next to the new ones
- old config names (`AIZEN1`…`AIZEN12`) are renamed automatically to the new brand