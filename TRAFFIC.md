# UnboundWavee | traffic shaping

Design notes: how the container behaves like a well-run production web service
on every axis — and how the per-deploy systems keep every install distinct.

## The TLS handshake (per deploy)

`wave/tlsfp.py` draws the handshake a probe actually reads: the TLS 1.2 cipher
suites in the order they are offered (JA3 hashes the first one), the elliptic
curves and their order, whether session tickets are on, OCSP stapling, and the
version window (1.2 only, 1.3 only, or both). The pool is written in Go's cipher
names — the only names Caddy's `cipher_suites` accepts — and `boot.sh` drops any
list that is not exactly one of them, so a bad profile falls back to Caddy's
default instead of an unstartable config.

## The edge profile (one coherent family per deploy)

`wave/edge.py` draws ONE behaviour family per install — `light`, `medium`,
`heavy` or `bulk` — from the persona's size bias. Every per-deploy module below
is then narrowed by that family, so the halves can never contradict each other:

| Module | What the family constrains |
|---|---|
| `wave/transport.py` | the WS heartbeat, the keep-alive pair and the body padding window |
| `wave/webprofile.py` | the answer latency, the burst length and the quiet window |
| `wave/timing.py` | the quiet window actually applied to the account service |

The two end families are pinned: a chat-like product can never receive a bulk
profile, and a CDN-like one can never receive a light profile. The two middle
families may drift one step toward the middle, which keeps two installs of the
same persona different without ever making one of them incoherent.

The profile is stored in `wave_identity.json` as `"edge"`, is never redrawn on
restart, and is exported as `WAVE_EDGE_*` for the runtime helpers.

## The persona system (single source of truth)

`wave/personas.py` defines twelve web products. Each persona carries two halves:

- **site** — what a browser sees: name, kind, colors, copy, features, plans, posts
- **traffic** — what the wire shows: multiplexing shape, padding range, heartbeat,
  keepalive, cache family, ETag style, size bias, preferred transport, header set

One persona is picked per install (`wave/identity.py`, kept in the volume), and
everything is derived from it:

## The icon set (per deploy)

`wave/iconshape.py` draws the mark family (eight product-shaped marks, independent
of the theme, so two installs on the same theme still differ), the corner radius,
whether the SVG uses a gradient, and a **real multi-size ICO**: 16, 32 and 48 px
bodies, each drawn at its own size. The previous single-body ICO was the thing an
icon checker reports as broken — a 16 px image stretched into a 48 px entry.

The generated pages link both files and the web manifest lists them, which is
what a browser and a crawler both read.

## Crawler credibility (per deploy)

A search engine does not judge a site by its looks; it checks a short list that a
placeholder fails and a real product passes. `wave/crawlshape.py` draws the values
behind that list, and `wave/site.py` writes them out:

- the `robots.txt` policy (permissive / common disallows / minimal) and whether
  the AI crawlers are named — the file never lists a config path, because it is
  public and would point a scanner at the console
- the `changefreq` every sitemap entry carries
- how far in the future the `security.txt` `Expires` sits (a crawler checks that
  it is in the future, so a hard-coded year eventually fails)

The site builder reads the stored identity values rather than drawing its own —
a second random draw would contradict what `identity.py` saved and change the
files on every restart.

## Cache and ETag posture (per deploy)

`wave/cacheshape.py` draws the values a cache-aware probe reads from the site's
own assets: the asset lifetime and whether `immutable` is claimed, the feed
lifetime for `sitemap.xml` / `robots.txt` / the RSS feed, whether a page
revalidates with an ETag (and whether `Last-Modified` is advertised next to it),
and whether static assets advertise `Accept-Ranges`. A CDN-like product ships
long immutable assets, a chat-like one keeps them short.

`boot.sh` validates every value before it reaches a directive, and the "off"
states render as a comment rather than an empty line, so a missing feature can
never produce a broken config.

## Fingerprint and fragment variety (per deploy)

`wave/txshape.py` decides the two fields of a share link that can safely differ
between installs: the **TLS fingerprint spelling** a config advertises
(chrome / firefox / safari / ios / android / edge / random; the XHTTP configs stay
on the modern four, because that is what an HTTP/2-capable client looks like) and
the **client-side fragment profile** (none / light / strong). The locked inbound
— the one config every user is handed — keeps a fixed spelling, so an upgraded
install never changes what its users already have.

**The ALPN window is deliberately NOT varied.** Every transport this image builds
goes through an HTTP/1.1 edge hop, so a config that claimed `h2` would make an
"auto" client pick stream-up and then never connect. The single value is recorded
here, with the reason, so it is not "improved" again later.

## The connection lifecycle (per deploy)

`wave/lifecycle.py` draws the other half of the session: the slow-client
deadlines (`client_body_timeout`, `client_header_timeout`, `send_timeout`),
whether a timed-out socket is reset or closed, how long the warm pool to the core
stays idle, the realtime read deadline, and the kernel's TCP probe pair. A tunnel
keeps a socket open with no traffic and reconnects in a loop; these values keep
the lifecycle inside the band a real web origin uses.

The pools are ordered light → bulk and indexed by the edge family, so a chat
product takes the earlier entries and a CDN-like one the later ones — the family
band can never hand a chat product the most generous deadline.

## The HTTP/2 session shape (per deploy)

A probe that speaks HTTP/2 reads the session itself: the SETTINGS a server
advertises and how long it keeps a connection. `wave/h2shape.py` draws, per
install: `http2_max_concurrent_streams` (100–256), the initial stream window,
the max frame size (16k or 32k), the upstream keep-alive pool, the request count
and idle timeout of a client connection, and the header buffer budget
(`4 16k`, `8 16k`, `2 32k`). The values are bounded by the edge family: a
CDN-like product keeps sockets far longer than a chat-like one.

Every value is range-checked in `boot.sh`; an out-of-range one falls back to the
default instead of producing a config nginx refuses.

## The answer shape by client (per deploy)

A real site answers a desktop, a phone and a crawler a little differently — and a
site that returns one identical answer to every user agent is the thing no real
deployment does. `wave/uashape.py` draws, per install:

- the `Vary` header the origin sends,
- a page cache hint per client class (desktop / mobile / crawler), narrowed by the
  edge family (a CDN-like product caches longer, a chat-like one revalidates),
- the `Accept-CH` client-hint set (or none).

nginx resolves the class with one `map $http_user_agent $wave_ua_class` lookup —
no process per request, so the difference is a header and not a delay. The four
classes are matched in order: crawler, mobile, desktop, then everything else.

## The page-view beacon (per deploy)

A product site reports page views; a site with a stats band and a status page
that emits nothing is doing something no product does. `wave/beacon.py` supplies
the smallest honest version: `site.js` sends one beacon per page view (via
`sendBeacon`, a `keepalive` fetch otherwise) carrying a timestamp and the page
path — and nothing that could identify a visitor. The endpoint is a per-deploy
route that answers `204` from nginx itself: it stores no body, proxies nowhere,
has no cookie and no third-party destination. A public page that collected real
visitor data would stop being an ordinary public page.

## The site content (per deploy)

A generated page carries the signals a real product ships and a template does
not: a **blog feed** (`/blog/feed.xml`, valid RSS with GUIDs and pubDates), a
**sitemap** with `lastmod` and `priority` that includes the posts, **JSON-LD**
(`Organization` and `WebSite`, linked from every page head), a
`rel="alternate"` feed link, and a `robots.txt` that names the sitemap while
keeping the login, the console and the subscription helpers out. All of it is
derived from the persona, so it never repeats across installs.


The site generator (`wave/site.py`) is seeded by the persona index, the domain
**and the install's path shape**, so two deployments of the same persona still
differ in theme, city, founding year, team size, version number and — per block
of copy — the wording itself: the CTA, the 404/500 lines, the pricing note,
the docs rate-limit line, the about/privacy/contact paragraphs all draw from
3–4 variants per install. The page set is fixed (product, pricing, docs, blog,
changelog, about, status, FAQ, contact, team, privacy, terms, login, signup)
and every deployment ships all of them, because a scanner that finds one page
and not the others learns something.

| Consumer | What it takes from the persona |
|---|---|
| `wave/site.py` | website content, favicon / OG card, asset cache policy |
| `wave/visuals.py` | the illustrations: hero composition, feature marks, customer logos, stats, quote |
| `runtime/runtime_build.py` | XHTTP multiplexing (`xmux`), padding, WS heartbeat, TCP keepalive |
| `wave/api/server.py` | the pause rhythm between answers (the burst window) |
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

## The path shape (one fresh fingerprint per deployment)

Config paths are not a fixed template. `wave/linkpath.py` draws a whole URL
shape per install — the URL family (10 coherent families such as
`api/v2/telemetry/…`, `realtime/v1/…`, `live/v1/…`), the prefix depth, the leaf
words (shared across that install's seven endpoints so they read like siblings
of one product), the id format (UUID v4, 24/32-char hex, base32, or
`word-6char`), and the query string (`?ed=2560`, `?v=2`, `?t=<ts>`, …).
Two deployments therefore share no URL pattern at all, so no observer can tie
one install's traffic shape to another's.

`WAVE_PATH_SHAPE=rotate` / `ROTATE=1` on a deploy mints a new shape for that
boot and keeps the old one in `wave_identity.json.rotated-N` so previously
handed-out links can still be matched by the legacy route.

## The web-edge profile (headers + TLS per deploy)

`wave/webprofile.py` draws a second per-deploy fingerprint, stored next to the
path shape in `wave_identity.json` as `"web"`:

- **HSTS** — `max-age` picked from 30d/90d/180d/1y/2y, `preload` on about a
  third of installs;
- **Content-Security-Policy** — one of six directive sets a real product site
  ships (frame-ancestors, base-uri, connect-src, …);
- **X-Frame-Options** — `SAMEORIGIN` or `DENY`;
- **Permissions-Policy** — 4–7 denied features, shuffled per install;
- **TLS policy** (VPS mode, Caddy) — certificate key type (`p256`/`p384`),
  minimum version (TLS 1.2 or 1.3) and the advertised protocols.

A fixed header block is the easiest thing for a scanner to match across
installs; this makes two deployments answer differently without changing a
single line of source. The header values are plain strings rendered by
`boot.sh` into `site.inc`; a bad value falls back to the defaults.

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

### WebSocket / HTTPUpgrade transport
- `wave/transport.py` draws the per-deploy shape: WS heartbeat (25–45 s), the
  connection's own idle/interval pair (20/10 … 75/35), the HTTPUpgrade request
  reuse window and the WS body padding window. Two deployments never share a
  WebSocket/HTTPUpgrade fingerprint; the shape is stored in `wave_identity.json`
  (`transport`) and read by `runtime_build.py` (server side) and `route_sync.py`
  (share-link side, `heartbeatPeriod` + `xPaddingBytes`).

### XHTTP transport — one shape per endpoint
- the two XHTTP endpoints of one install do **not** share a shape: the
  burst endpoint (many short posts) keeps a narrower padding window and a higher
  concurrency, the streaming endpoint keeps a wider window and a low concurrency,
  and its reuse window is doubled
- on a core that supports them (Xray 24.9+), each endpoint also carries its own
  `scMaxEachPostBytes` and `scMinPostsIntervalMs`, so two probes comparing the
  endpoints see two different APIs instead of one repeated value
- every bound is computed defensively: a junk value returns unchanged, and a
  collapsed window is widened back so it is never `lo == hi`

### XHTTP transport
- real path segments (no `/e` suffix), so a log or an intermediary sees words that exist on any realtime API
- browser-like multiplexing: a few concurrent streams over ONE warm HTTP/2 connection, keepalive between requests, the connection is dropped when the page goes quiet
- random padding on every request/response, sized by the persona, so bodies stay in the range of an ordinary API reply
- encrypted realtime transport only: ordinary HTTP/1.1 + HTTP/2 GET/POST with ciphertext bodies; no plaintext variant is served

### HTTP/3 (optional)
- `WAVE_HTTP3=1` makes Caddy advertise `h1 h2 h3` in VPS mode; the compose file maps `443/udp -> 7443/udp` for QUIC
- off by default: not every network carries UDP, and h2 alone already looks modern

### Admin console shape (per deploy)
- `wave/adminshape.py` draws the per-deploy console surface, stored in
  `wave_identity.json` (`admin`) and exported to the environment: the console
  prefix (12 choices: admin/console/manage/panel/dashboard/portal/control/
  workspace/studio/office/hq/backoffice/operator), the cookie name (wave_k /
  wave_session / wave_auth / wave_gate / wave_access), SameSite (Strict/Lax),
  the login rate limit (8–20 requests/min) and the cookie max-age (6/12/24h).
  Two installs therefore hand out a different console cookie and a different
  login brake, and never share a console prefix.

### Self-healing policy (per deploy)
- `wave/healing.py` draws the per-deploy healing policy, stored in
  `wave_identity.json` (`healing`) and exported to the environment:
  backup cadence (12h–36h), how many sets to keep (5–14), the RAM ceiling at
  which the core restarts (94–98%), the xray-restart cooldown (90–180 s), the
  deep-check interval (every 3–5 loops), the nginx backoff after a failed
  restart, the panel-failure limit before a container kill, and the minimum
  gap between RAM fixes. Two installs therefore heal with different thresholds.

### Timing
- the answer rhythm lives in `wave/timing.py`: a log-normal per-answer delay
  (median and sigma seeded per deploy, 38–90 ms), a thin slow tail (~3% of
  answers add 80–220 ms) and a **burst/quiet** alternation — every N-th answer
  (N is per deploy, 5–9) adds the persona's quiet window (1.5–16 s, drawn from
  `burst[3:5]`), so the service answers like a page load then goes quiet.
  The burst counter is process-wide and thread-safe, so the rhythm is coherent
  across concurrent requests instead of per-thread noise.
- a small random jitter (30-120 ms) on the account service's JSON responses — real apps do not answer at machine-precise intervals
- a log-normal tail, so a latency histogram shows the occasional slow answer a real
  service has instead of a flat floor
- every sixth answer carries a longer pause: a live product page answers in a burst and
  then goes quiet while the reader looks at it. An even answer rate is the one pattern a
  real site never produces.
- per-boot jitter: a small random pause before the stack starts, so the startup moment is not perfectly deterministic

### Session shape
- each persona carries a request mix: what share of a session is small (headers, icons),
  medium (pages, API calls) and large (documents, media chunks), plus the idle window a
  browser leaves between page loads
- the XHTTP concurrency range follows that mix, so a heavy product (video, CDN, music)
  opens more streams at once and a light one (messaging, fitness) opens fewer
- the padding window is widened or narrowed per install (seeded), and Xray picks a fresh
  size inside it for every single request and response — two consecutive requests never
  carry the same body size, and two installs never share the same size distribution
- TCP keepalive idle/interval are derived from the same bias, so heavy products keep
  sockets warmer and chat-like ones drop them sooner — two unrelated installs never show
  the same connection lifecycle

### Subscription families
- `WAVE_SUB_FAMILIES` (`ws,xhttp` by default) decides which transport families a
  subscription advertises. WebSocket is the single long-lived connection a browser
  keeps; XHTTP is HTTP/2 multiplexing with ciphertext bodies
- every inbound the image builds keeps running — HTTPUpgrade and Reality included —
  so a config handed out before is never broken; a family left out of the list simply
  stops being offered to new clients
- a method never falls back onto a family the operator excluded: the fallback chain is
  filtered by the same list

### Operator metrics
- `/wave-metrics` (panel cookie required) is a plain JSON counter file — uptime, how many
  parts answer, memory, restart count — in the shape an ordinary admin dashboard exposes.
  It names no protocol, no product and no path, and it is not linked from the site

### HTTP/2 origin shape
- 128 concurrent streams and a 16k large-client header buffer: the budget a real web
  origin gives a browser, not nginx's small default
- real range support (`Accept-Ranges: bytes` on static assets), a 50 MB body ceiling and
  sensible client/keepalive timeouts — an endpoint that refuses ranges or a payload
  limit is the first thing an intermediary notices
- a stock MIME table and charset mapping, so no extension answers with a missing type
- realtime API responses carry the header set a same-origin `fetch()` sees: `Vary`,
  `Access-Control-Allow-Origin`/`-Methods`, `Timing-Allow-Origin`, `X-Request-Id`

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
