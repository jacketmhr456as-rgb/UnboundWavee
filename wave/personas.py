"""The twelve UnboundWavee web personas — the single source of truth.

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
    # ---- four more products so two installs draw from a wider pool ----
    {
        "id": "music",
        "name": "Cadenza",
        "kind": "audio",
        "color": "#a855f7",
        "accent": "#f43f5e",
        "tag": "Music streaming and artist tools for independent labels",
        "lead": ("Cadenza delivers albums, singles and podcasts from one library, with gapless playback, "
                 "offline downloads and payouts your artists can actually read."),
        "features": [
            ("Gapless playback", "Album transitions stream without a break, even on mobile data."),
            ("Artist payouts", "Per-stream revenue split, published monthly, no black box."),
            ("Offline library", "Downloaded tracks play on a plane and sync back when you land."),
            ("Waveform previews", "Thirty-second previews rendered from the master, not a transcode."),
        ],
        "plans": [("Listener", "$0", "ad-free 320 kbps"), ("Studio", "$11", "per month, lossless + offline"),
                  ("Label", "$46", "per month, unlimited artists")],
        "posts": [("Lossless without the bandwidth bill", "How we edge-cache FLAC ranges."),
                  ("Payouts people trust", "Publishing the split table we actually use.")],
        "traffic": {
            "xmux": {"maxConcurrency": "8-18", "cMaxReuseTimes": "36-72", "hMaxRequestTimes": "260-620",
                     "hMaxReusableSecs": "1300-2600", "hKeepAlivePeriod": 135},
            "padding": "260-1400",
            "heartbeat": 40,
            "keepalive": 420,
            "cache": "public",
            "etag": "strong",
            "size_bias": "large",
            "transport": "xhttp",
            "max_conn": 112,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "fitness",
        "name": "Kettle",
        "kind": "health",
        "color": "#16a34a",
        "accent": "#f97316",
        "tag": "Training plans and live classes that fit a real week",
        "lead": ("Kettle builds a plan around the days you actually train, then adjusts it every week "
                 "from what you logged — no streaks to break, no guilt."),
        "features": [
            ("Plans that adapt", "Miss a day and the week rebalances instead of collapsing."),
            ("Live classes", "Scheduled sessions with a few dozen people, not a thousand strangers."),
            ("Watch sync", "Workout data lands on our side within a second of finishing."),
            ("Form notes", "Short clips from your coach on the movement you keep missing."),
        ],
        "plans": [("Free", "$0", "1 plan, 10 classes"), ("Plus", "$9", "per month, unlimited plans"),
                  ("Coach", "$24", "per month, 4 check-ins")],
        "posts": [("Why streaks fail", "Designing plans around missed days."),
                  ("Reading heart-rate data honestly", "What a resting HR really tells you.")],
        "traffic": {
            "xmux": {"maxConcurrency": "3-7", "cMaxReuseTimes": "18-36", "hMaxRequestTimes": "130-320",
                     "hMaxReusableSecs": "650-1300", "hKeepAlivePeriod": 70},
            "padding": "90-420",
            "heartbeat": 25,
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
        "id": "travel",
        "name": "Wayfare",
        "kind": "booking",
        "color": "#2563eb",
        "accent": "#06b6d4",
        "tag": "Rail and hotel booking for trips with more than one stop",
        "lead": ("Wayfare holds a whole itinerary open while you compare trains, hotels and transfers, "
                 "with prices that do not jump at checkout."),
        "features": [
            ("One itinerary", "Trains, hotels and transfers in a single booking flow."),
            ("Price hold", "Twenty minutes to decide without the fare moving under you."),
            ("Disruption help", "A missed connection is rebooked before you ask."),
            ("Printable plans", "Offline copies with every confirmation number on one page."),
        ],
        "plans": [("Basic", "$0", "no fee on bookings"), ("Frequent", "$12", "per month, free changes"),
                  ("Business", "$38", "per month, team itineraries")],
        "posts": [("Price holds without a markup", "How we reserve inventory for twenty minutes."),
                  ("Rebooking a missed connection", "The rules we give the ops desk.")],
        "traffic": {
            "xmux": {"maxConcurrency": "5-11", "cMaxReuseTimes": "24-52", "hMaxRequestTimes": "190-430",
                     "hMaxReusableSecs": "1000-2000", "hKeepAlivePeriod": 95},
            "padding": "150-950",
            "heartbeat": 35,
            "keepalive": 240,
            "cache": "mixed",
            "etag": "strong",
            "size_bias": "medium",
            "transport": "xhttp",
            "max_conn": 96,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
    {
        "id": "finance",
        "name": "Ledgerline",
        "kind": "finance",
        "color": "#0f766e",
        "accent": "#eab308",
        "tag": "Invoicing and cash-flow tracking for small studios",
        "lead": ("Ledgerline turns projects into invoices, chases the late ones politely and shows the one "
                 "number a studio actually needs: what is coming in next month."),
        "features": [
            ("Invoices that chase", "Reminders on a schedule you set, never twice in a day."),
            ("Cash-flow view", "Committed work, sent invoices and expected payments on one line."),
            ("Bank feed", "Matches incoming transfers to the invoice they belong to."),
            ("Export anything", "CSV, PDF or a spreadsheet your accountant will accept."),
        ],
        "plans": [("Solo", "$0", "5 invoices / month"), ("Studio", "$14", "per month, unlimited invoices"),
                  ("Agency", "$32", "per month, bank feed + roles")],
        "posts": [("Chasing a late invoice without burning the client", "Template and schedule."),
                  ("What cash flow should mean for a studio", "Committed versus invoiced.")],
        "traffic": {
            "xmux": {"maxConcurrency": "4-9", "cMaxReuseTimes": "20-44", "hMaxRequestTimes": "170-390",
                     "hMaxReusableSecs": "840-1680", "hKeepAlivePeriod": 85},
            "padding": "120-700",
            "heartbeat": 45,
            "keepalive": 300,
            "cache": "no-store",
            "etag": "strong",
            "size_bias": "medium",
            "transport": "xhttp",
            "max_conn": 80,
            "headers": {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin"},
        },
    },
]


def pick(index, domain=""):
    """Deterministic persona for an install: same index -> same persona, forever."""
    try:
        # bool is not persona 1, and int(float("inf")) raises OverflowError
        i = 0 if isinstance(index, bool) else int(index)
    except (TypeError, ValueError, OverflowError):
        i = 0
    return PERSONAS[i % len(PERSONAS)]


def traffic_of(persona):
    """The traffic half of a persona, with sane fallbacks for missing keys."""
    import copy
    raw = persona.get("traffic") if isinstance(persona, dict) else None
    # Deep copy: a shallow dict() shared the nested xmux/headers dicts with the
    # module-level PERSONAS, so a caller tweaking its copy (runtime_build does
    # adjust per-install values) silently rewrote the persona for every later
    # caller in the process.
    t = copy.deepcopy(raw) if isinstance(raw, dict) else {}
    if not isinstance(t.get("xmux"), dict) or not t["xmux"] or not all(
            isinstance(k, str) and isinstance(v, (str, int, float))
            and not isinstance(v, bool)
            # a numeric xmux value lands in the share-link JSON: inf/nan
            # serialised as bare Infinity/NaN, which the client rejects
            and (isinstance(v, str) or 0 <= v < float("inf"))
            for k, v in t["xmux"].items()):
        t.pop("xmux", None)         # present-but-wrong-type/empty gets the fallback too
    if not isinstance(t.get("headers"), dict) or not t["headers"] or not all(
            isinstance(k, str) and isinstance(v, str)
            # header text is written into response headers: a CR/LF in a
            # name or value is response splitting, an empty name is invalid
            and k and all(c not in k + v for c in "\r\n")
            for k, v in t["headers"].items()):
        t.pop("headers", None)
    _ka = t.get("tcp_keepalive")
    if not (isinstance(_ka, dict)
            and all(isinstance(_ka.get(k), (int, float)) and not isinstance(_ka.get(k), bool)
                    and 0 < _ka[k] < float("inf") for k in ("idle", "interval"))):
        t.pop("tcp_keepalive", None)   # {} / {"idle": "x"} used to pass through as-is
    if "size_bias" in t and not isinstance(t["size_bias"], str):
        # a list/dict size_bias raised TypeError (unhashable) in the
        # _BURST/_tka lookups below instead of taking the medium fallback
        t["size_bias"] = "medium"
    _burst = t.get("burst")
    if "burst" in t and not (isinstance(_burst, (list, tuple)) and len(_burst) == 5
                             and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                     and abs(x) < float("inf") for x in _burst)
                             and min(_burst[:3]) >= 0 and max(_burst[:3]) <= 1
                             and 0 < _burst[3] <= _burst[4]):
        t.pop("burst", None)        # a present-but-malformed burst kept its bad shape
    # The remaining scalars get the same treatment: present-but-malformed
    # used to pass through verbatim, so a list "cache" raised TypeError
    # (unhashable) in site.py's _CACHE lookup and a string/negative
    # heartbeat/keepalive/max_conn reached the config builders as-is.
    import re as _re
    _pad = _re.fullmatch(r"(\d{1,5})-(\d{1,5})", t["padding"]) \
        if isinstance(t.get("padding"), str) else None
    # hi capped at 10000 like every other padding validator (identity,
    # transport): "1-99999" passed here and reached the config builders
    if "padding" in t and not (_pad and 0 < int(_pad.group(1)) < int(_pad.group(2)) <= 10000):
        t.pop("padding", None)
    for _k in ("heartbeat", "keepalive", "max_conn"):
        _v = t.get(_k)
        if _k in t and not (isinstance(_v, (int, float))
                            and not isinstance(_v, bool) and 0 < _v < float("inf")):
            t.pop(_k, None)
    # allowlists, not just str: a bogus cache/etag/transport string passed
    # through to the site/config builders, which each had to guess a fallback
    for _k, _allowed in (("cache", ("public", "mixed", "no-store")),
                         ("etag", ("strong", "weak")),
                         ("transport", ("ws", "xhttp"))):
        if _k in t and t[_k] not in _allowed:
            t.pop(_k, None)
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
    # Request mix: the shape of a session, not one flat stream. A real product
    # page is a burst of small requests (HTML, CSS, JS, icons), then quiet, then
    # an occasional larger fetch (a document, a feed page, a media chunk). These
    # weights drive the client's xmux/burst behaviour and keep the wire from
    # looking like a single uninterrupted transfer.
    if "burst" not in t:
        t["burst"] = _BURST.get(t.get("size_bias"), _BURST["medium"])
    return t


# (small_share, medium_share, large_share, quiet_seconds_low, quiet_seconds_high)
# Share of requests that are small (headers/icons), medium (page/API), large
# (media/document); then the idle window a real browser leaves between page loads.
_BURST = {
    "small":  (0.62, 0.32, 0.06, 1.5, 6.0),
    "medium": (0.45, 0.42, 0.13, 2.0, 8.0),
    "large":  (0.30, 0.40, 0.30, 3.0, 12.0),
    "huge":   (0.22, 0.36, 0.42, 4.0, 16.0),
}