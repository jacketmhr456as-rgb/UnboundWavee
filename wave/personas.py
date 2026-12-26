"""The eight UnboundWavee web personas — the single source of truth.

Each persona is one coherent web product. Everything an outside observer can see
(the website, the transport shape, the response headers, the connection lifecycle)
is derived from the persona, so two installs never share the same fingerprint and
one install never looks like a random collection of parameters.

A persona carries two halves:
    site     what a browser sees (name, kind, colors, copy, features, plans, posts)
    traffic  what the wire shows (multiplexing, padding, heartbeat, keepalive,
             cache family, ETag style, size bias, preferred transport, header set)

Selection is deterministic per install: wave/identity.py picks an index once and
keeps it in the volume, so a restart never changes the personality.
"""

PERSONAS = [
    {
        "id": "stream",
        "name": "Lumora",
        "kind": "video",
        "color": "#7c4dff",
        "accent": "#ff6d8a",
        "tag": "Video hosting and live streaming for independent creators",
        "lead": ("Upload once, stream everywhere. Lumora transcodes, packages and delivers "
                 "your videos with adaptive bitrate and no ads on your audience."),
        "features": [
            ("Adaptive streaming", "Every video is cut into chunks at six bitrates and served from the nearest edge."),
            ("Low-latency live", "Go live with under three seconds of delay, chat included."),
            ("Private libraries", "Signed links, domain locks and per-viewer watermarks."),
            ("Creator analytics", "Watch time, drop-off and revenue in one dashboard."),
        ],
        "plans": [("Creator", "$0", "50 videos, 720p"), ("Studio", "$15", "per month, 4K, 2 TB delivery"),
                  ("Network", "$49", "per month, live + 10 TB")],
        "posts": [("Chunked uploads that survive bad Wi-Fi", "Resumable uploads for 20 GB masters."),
                  ("Live chat at 100k viewers", "Fan-out over WebSockets."),
                  ("A cheaper 4K ladder", "Tuning AV1 for creators.")],
        "traffic": {
            "xmux": {"maxConcurrency": "8-16", "cMaxReuseTimes": "32-64", "hMaxRequestTimes": "240-600",
                     "hMaxReusableSecs": "1200-2400", "hKeepAlivePeriod": 120},
            "padding": "300-1200",
            "heartbeat": 40,
            "keepalive": 300,
            "cache": "public",
            "etag": "strong",
            "size_bias": "large",
            "transport": "xhttp",
            "max_conn": 96,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "chat",
        "name": "Signalbox",
        "kind": "messaging",
        "color": "#dc2626",
        "accent": "#0ea5e9",
        "tag": "Alerts and notifications for teams that cannot miss anything",
        "lead": ("Signalbox delivers your product events, alerts and digests over email, SMS and chat apps, "
                 "with delivery proof and retry logic built in."),
        "features": [
            ("Channels that work", "Email, SMS, push and chat from one template system."),
            ("Delivery proof", "Seen per recipient: sent, delivered, opened, clicked."),
            ("Smart retries", "Failed sends retry with backoff, never hammering a provider."),
            ("Quiet hours", "Respect time zones so alerts land at sensible moments."),
        ],
        "plans": [("Launch", "$0", "1k messages / month"), ("Grow", "$29", "per month, 50k messages"),
                  ("Scale", "$99", "per month, 500k messages")],
        "posts": [("Retry logic that does not annoy anyone", "Designing notification templates for six channels."),
                  ("Why delivery proof matters more than open rates", "What we measure instead of opens.")],
        "traffic": {
            "xmux": {"maxConcurrency": "4-8", "cMaxReuseTimes": "16-32", "hMaxRequestTimes": "120-300",
                     "hMaxReusableSecs": "600-1200", "hKeepAlivePeriod": 60},
            "padding": "80-400",
            "heartbeat": 30,
            "keepalive": 120,
            "cache": "no-store",
            "etag": "weak",
            "size_bias": "small",
            "transport": "ws",
            "max_conn": 64,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"},
        },
    },
    {
        "id": "telemetry",
        "name": "Solstice",
        "kind": "weather",
        "color": "#0ea5e9",
        "accent": "#f59e0b",
        "tag": "Weather and climate data for teams that plan around it",
        "lead": ("Solstice blends global forecast models with your own observations, so product, logistics "
                 "and field teams all work from the same numbers."),
        "features": [
            ("Merged forecasts", "Global models blended with station data, refreshed every fifteen minutes."),
            ("Alert rules", "Trigger workflows on rain, wind or temperature thresholds, no code required."),
            ("Historical API", "Thirty years of hourly history behind one JSON endpoint."),
            ("Maps that load fast", "Raster tiles served from the edge, first paint under a second."),
        ],
        "plans": [("Viewer", "$0", "1 seat, 7-day forecast"), ("Team", "$12", "per user / month, 30-year history"),
                  ("Enterprise", "$39", "per user / month, unlimited seats + webhook")],
        "posts": [("Blending eleven forecast models", "How we weight ECMWF, GFS and ICON per region."),
                  ("Alerts that do not cry wolf", "Tuning thresholds for a logistics customer."),
                  ("Tile servers at the edge", "Serving weather maps in under 200 ms.")],
        "traffic": {
            "xmux": {"maxConcurrency": "6-12", "cMaxReuseTimes": "24-48", "hMaxRequestTimes": "180-400",
                     "hMaxReusableSecs": "900-1800", "hKeepAlivePeriod": 90},
            "padding": "100-500",
            "heartbeat": 35,
            "keepalive": 180,
            "cache": "no-store",
            "etag": "strong",
            "size_bias": "medium",
            "transport": "xhttp",
            "max_conn": 96,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "docs",
        "name": "Orchard",
        "kind": "pm",
        "color": "#65a30d",
        "accent": "#e11d48",
        "tag": "Project planning for teams that ship weekly",
        "lead": ("Orchard turns messy backlogs into a plan your team can actually follow: sprints, owners "
                 "and burndown in one view, synced everywhere."),
        "features": [
            ("Sprints that plan themselves", "Auto-scheduled iterations from team capacity and past velocity."),
            ("Owners, not just tasks", "Every item has one name next to it, so nothing drifts."),
            ("Burndown without spreadsheets", "Live progress from committed work, updated as things change."),
            ("Roadmaps that stay true", "Quarterly plans that update as delivery changes."),
        ],
        "plans": [("Free", "$0", "3 projects"), ("Team", "$7", "per user / month, unlimited projects"),
                  ("Business", "$14", "per user / month, goals + reporting")],
        "posts": [("Velocity is a conversation, not a number", "How we design sprint plans that survive reality."),
                  ("Burndown charts people actually read", "Progress views teams stop ignoring.")],
        "traffic": {
            "xmux": {"maxConcurrency": "3-7", "cMaxReuseTimes": "20-40", "hMaxRequestTimes": "150-360",
                     "hMaxReusableSecs": "720-1440", "hKeepAlivePeriod": 75},
            "padding": "150-900",
            "heartbeat": 45,
            "keepalive": 240,
            "cache": "public",
            "etag": "weak",
            "size_bias": "large",
            "transport": "ws",
            "max_conn": 64,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "dashboard",
        "name": "Northbeam",
        "kind": "sync",
        "color": "#2f6fed",
        "accent": "#16b8a6",
        "tag": "File sync and backup for teams that move fast",
        "lead": ("Northbeam keeps every file on every device in step, with block-level sync, end-to-end "
                 "encryption and version history that never runs out."),
        "features": [
            ("Block-level sync", "Only the changed parts of a file travel, so a 4 GB project updates in seconds."),
            ("Live presence", "See who is editing what, as it happens, over a single persistent connection."),
            ("Zero-knowledge vaults", "Keys stay on your devices. We store ciphertext and nothing else."),
            ("Version history", "Roll any folder back to any minute of the last 180 days."),
        ],
        "plans": [("Starter", "$0", "2 GB, 3 devices"), ("Team", "$9", "per user / month, 2 TB pooled"),
                  ("Business", "$18", "per user / month, unlimited")],
        "posts": [("How we cut sync latency by 38%", "Moving our delta engine to streaming uploads."),
                  ("Designing a vault you cannot open", "Notes on our key-management model."),
                  ("Status page, rebuilt", "Why we publish raw uptime numbers.")],
        "traffic": {
            "xmux": {"maxConcurrency": "5-10", "cMaxReuseTimes": "28-56", "hMaxRequestTimes": "200-450",
                     "hMaxReusableSecs": "1080-2160", "hKeepAlivePeriod": 105},
            "padding": "200-1200",
            "heartbeat": 30,
            "keepalive": 300,
            "cache": "no-store",
            "etag": "strong",
            "size_bias": "medium",
            "transport": "xhttp",
            "max_conn": 128,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"},
        },
    },
    {
        "id": "commerce",
        "name": "Harbor",
        "kind": "shipping",
        "color": "#0891b2",
        "accent": "#f97316",
        "tag": "Shipping and order tracking that customers actually like",
        "lead": ("Harbor gives your store one place to quote, label, track and return orders, with carrier "
                 "rates compared automatically."),
        "features": [
            ("Carrier comparison", "Rates from every major carrier side by side, cheapest first."),
            ("Branded tracking", "A tracking page with your logo, not the carrier's."),
            ("Returns that work", "Prepaid labels and automatic refund rules."),
            ("Delivery windows", "Show customers a real arrival window, not a date guess."),
        ],
        "plans": [("Starter", "$0", "50 shipments / month"), ("Growth", "$24", "per month, 500 shipments"),
                  ("Business", "$79", "per month, 5000 shipments")],
        "posts": [("Choosing carriers by zone, not price", "How we cut delivery misses by a third."),
                  ("The returns flow that pays for itself", "Designing a tracking page people do not ignore.")],
        "traffic": {
            "xmux": {"maxConcurrency": "5-10", "cMaxReuseTimes": "28-56", "hMaxRequestTimes": "200-450",
                     "hMaxReusableSecs": "1080-2160", "hKeepAlivePeriod": 105},
            "padding": "200-1200",
            "heartbeat": 35,
            "keepalive": 180,
            "cache": "public",
            "etag": "strong",
            "size_bias": "large",
            "transport": "xhttp",
            "max_conn": 96,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "social",
        "name": "Tidepool",
        "kind": "collab",
        "color": "#ff7043",
        "accent": "#26a69a",
        "tag": "A real-time whiteboard for distributed teams",
        "lead": ("Tidepool is an infinite canvas where your team sketches, plans and decides together, "
                 "with every cursor live and every change saved."),
        "features": [
            ("Live cursors", "Dozens of people on one board, every stroke synced in under 50 ms."),
            ("Offline first", "Keep drawing on a plane; changes merge when you land."),
            ("Templates", "Retros, roadmaps and user-story maps ready to go."),
            ("Integrations", "Embed boards in your docs, tickets and chat."),
        ],
        "plans": [("Free", "$0", "3 boards"), ("Pro", "$8", "per user / month, unlimited boards"),
                  ("Org", "$16", "per user / month, SSO + audit")],
        "posts": [("CRDTs for drawing", "How strokes merge without conflicts."),
                  ("Keeping WebSockets alive on mobile", "Heartbeats, backoff and resumption."),
                  ("A faster canvas", "Moving rendering to the GPU.")],
        "traffic": {
            "xmux": {"maxConcurrency": "4-8", "cMaxReuseTimes": "16-32", "hMaxRequestTimes": "120-300",
                     "hMaxReusableSecs": "600-1200", "hKeepAlivePeriod": 60},
            "padding": "100-700",
            "heartbeat": 30,
            "keepalive": 150,
            "cache": "mixed",
            "etag": "weak",
            "size_bias": "medium",
            "transport": "xhttp",
            "max_conn": 96,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"},
        },
    },
    {
        "id": "cdn",
        "name": "Parcelwave",
        "kind": "cdn",
        "color": "#0f9d58",
        "accent": "#f4b400",
        "tag": "Image and media delivery for online stores",
        "lead": ("Parcelwave resizes, compresses and serves your product images and videos from 70 locations, "
                 "so pages load before shoppers lose interest."),
        "features": [
            ("On-the-fly transforms", "Resize, crop and convert with a URL parameter."),
            ("Smart formats", "AVIF and WebP for browsers that take them, JPEG for the rest."),
            ("Video for product pages", "Short loops packaged for instant start."),
            ("Real-time purge", "Push a change and every edge updates within a second."),
        ],
        "plans": [("Launch", "$0", "10k images, 25 GB"), ("Grow", "$29", "per month, 500 GB"),
                  ("Scale", "$99", "per month, 5 TB")],
        "posts": [("AVIF in production", "What a year of serving AVIF taught us."),
                  ("Purging 70 edges in 800 ms", "Our invalidation pipeline."),
                  ("Core Web Vitals for stores", "The three fixes that matter.")],
        "traffic": {
            "xmux": {"maxConcurrency": "10-20", "cMaxReuseTimes": "40-80", "hMaxRequestTimes": "300-720",
                     "hMaxReusableSecs": "1440-2880", "hKeepAlivePeriod": 150},
            "padding": "80-450",
            "heartbeat": 45,
            "keepalive": 600,
            "cache": "public",
            "etag": "strong",
            "size_bias": "huge",
            "transport": "xhttp",
            "max_conn": 128,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
]


def pick(index, domain=""):
    """Deterministic persona for an install: same index -> same persona, forever."""
    return PERSONAS[int(index) % len(PERSONAS)]


def traffic_of(persona):
    """The traffic half of a persona, with sane fallbacks for missing keys."""
    t = dict(persona.get("traffic") or {})
    t.setdefault("xmux", {"maxConcurrency": "4-8", "cMaxReuseTimes": "16-32", "hMaxRequestTimes": "120-300",
                          "hMaxReusableSecs": "600-1200", "hKeepAlivePeriod": 60})
    t.setdefault("padding", "100-800")
    t.setdefault("heartbeat", 30)
    t.setdefault("keepalive", 180)
    t.setdefault("cache", "public")
    t.setdefault("etag", "strong")
    t.setdefault("size_bias", "medium")
    t.setdefault("transport", "xhttp")
    t.setdefault("max_conn", 96)
    t.setdefault("headers", {"X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "strict-origin-when-cross-origin"})
    # TCP keepalive shape derived from the size bias: heavier products keep
    # their connections warmer, chat-like ones drop idle sockets sooner.
    if "tcp_keepalive" not in t:
        _tka = {"huge": (75, 35), "large": (60, 30), "medium": (45, 20), "small": (30, 15)}
        idle, interval = _tka.get(t.get("size_bias"), (45, 20))
        t["tcp_keepalive"] = {"idle": idle, "interval": interval}
    return t