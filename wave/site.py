"""UnboundWavee website: what a browser or a crawler sees on this address.

A small but complete product site (home, pricing, docs, blog, changelog, about,
status, 404, robots, sitemap, security.txt, webmanifest, favicon, OG card).
The content comes from the chosen persona (wave/personas.py) — the single
source of truth — so the site, the traffic shape and the headers all describe
one coherent web product. Each install keeps its persona in the volume, so two
installs never look the same.

Usage: python wave/site.py <out_dir> <persona_index> <domain>
"""
import hashlib
import html
import json
import os
import random
import re
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import visuals  # noqa: E402

# make the wave package importable both in the container (/opt/wave/...) and in the repo
_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from wave.personas import PERSONAS, traffic_of  # noqa: E402

OUT = (sys.argv[1] if len(sys.argv) > 1 else "") or "/opt/unboundwave/site"  # "" would scatter pages into the cwd
try:
    IDX = int(sys.argv[2]) if len(sys.argv) > 2 else 0
except ValueError:
    IDX = 0
# normalize like pick() does: P was already IDX % len, but the seed/mtime
# below used the raw index, so index 12 and index 0 (the same persona)
# generated two different sites for one install identity
IDX %= len(PERSONAS)
DOMAIN = (sys.argv[3] if len(sys.argv) > 3 else "").strip().lower().removesuffix(".")
if DOMAIN and (len(DOMAIN) > 253 or any(len(lbl) > 63 for lbl in DOMAIN.split("."))
               or not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", DOMAIN)):
    DOMAIN = ""      # interpolated into HTML/robots/sitemap: a non-hostname is dropped, never escaped-around

P = PERSONAS[IDX % len(PERSONAS)]
T = traffic_of(P)
# small per-install details (seeded by the install, stable across restarts):
# two servers never share a fingerprint. The per-deploy path shape (wave/
# linkpath.py, exported as WAVE_PATH_SHAPE) feeds the seed too, so two
# deployments of the same repo with the same persona still get different copy,
# theme, city, version and imagery.
_SEED_SALT = os.environ.get("WAVE_PATH_SHAPE", "") or ""
R = random.Random(int(hashlib.sha256(f"{IDX}:{DOMAIN}:{_SEED_SALT}".encode()).hexdigest()[:12], 16))

THEME = R.choice(["aurora", "minimal", "editorial", "mono"])   # look & feel picked per install
CITY = R.choice(["Amsterdam", "Berlin", "Lisbon", "Dublin", "Copenhagen", "Zurich", "Tallinn", "Vienna", "Helsinki", "Oslo"])
THEMES = {
    "aurora":     ("system-ui,-apple-system,'Segoe UI',Roboto,sans-serif", "14px", "center", "gradient"),
    "minimal":    ("'Inter',system-ui,sans-serif",                          "8px",  "left",  "flat"),
    "editorial":  ("'Iowan Old Style','Palatino Linotype',Georgia,serif",  "2px",  "left",  "rule"),
    "mono":       ("ui-monospace,'SFMono-Regular',Menlo,Consolas,monospace","6px", "left", "border"),
}
FONT, RADIUS, ALIGN, _ACCENT_STYLE = THEMES[THEME]

FOUNDED = R.randint(2016, 2021)
TEAM = R.randint(14, 64)
VER = f"{R.randint(3, 6)}.{R.randint(0, 19)}.{R.randint(0, 9)}"
N = html.escape(P["name"])
YEAR = time.strftime("%Y")
NAV = [("/", "Product"), ("/pricing/", "Pricing"), ("/docs/", "Docs"), ("/blog/", "Blog"), ("/changelog/", "Changelog"), ("/about/", "About")]
NAV2 = [("/", "Product"), ("/pricing/", "Pricing"), ("/docs/", "Docs"), ("/blog/", "Blog"), ("/faq/", "FAQ"), ("/contact/", "Contact")]

CSS = """:root{--c:%(color)s;--a:%(accent)s;--bg:#0b0d12;--fg:#e8eaf0;--mut:#9aa3b2;--card:#141821;--line:#232a36;--radius:%(radius)s;--align:%(align)s;--font:%(font)s}
body{font-family:var(--font)}.hero{text-align:var(--align)}.card,.btn{border-radius:var(--radius)}
.hero h1{font-weight:%(weight)s;letter-spacing:%(tracking)s}
""" % {"color": P["color"], "accent": P["accent"], "radius": RADIUS, "align": ALIGN, "font": FONT,
       "weight": {"aurora": "700", "minimal": "600", "editorial": "400", "mono": "500"}[THEME],
       "tracking": {"aurora": "-.02em", "minimal": "-.01em", "editorial": "0", "mono": "-.03em"}[THEME]} + """:root{--c:%(color)s;--a:%(accent)s;--bg:#0b0d12;--fg:#e8eaf0;--mut:#9aa3b2;--card:#141821;--line:#232a36}
@media (prefers-color-scheme: light){:root{--bg:#fff;--fg:#121620;--mut:#5b6575;--card:#f5f7fb;--line:#e3e7ef}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%%}body{margin:0;font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--fg)}
a{color:var(--c);text-decoration:none}a:hover{text-decoration:underline}.w{max-width:1080px;margin:0 auto;padding:0 20px}
header{border-bottom:1px solid var(--line);position:sticky;top:0;background:color-mix(in srgb,var(--bg) 88%%,transparent);backdrop-filter:blur(8px);z-index:5}
header .w{display:flex;align-items:center;justify-content:space-between;height:60px}.logo{display:flex;align-items:center;gap:10px;font-weight:700;color:var(--fg)}
.logo i{width:22px;height:22px;border-radius:6px;background:linear-gradient(135deg,var(--c),var(--a));display:inline-block}
nav a{color:var(--mut);margin-left:22px;font-size:15px}nav a.on,nav a:hover{color:var(--fg);text-decoration:none}
.btn{display:inline-block;padding:11px 18px;border-radius:10px;background:var(--c);color:#fff;font-weight:600}.btn.g{background:transparent;border:1px solid var(--line);color:var(--fg)}
.hero{padding:88px 0 56px}.hero h1{font-size:clamp(32px,5vw,54px);line-height:1.1;margin:0 0 18px;letter-spacing:-.02em}.hero p{font-size:19px;color:var(--mut);max-width:640px}
.cta{display:flex;gap:12px;margin-top:28px;flex-wrap:wrap}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px;margin:40px 0 80px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px}.card h3{margin:0 0 6px;font-size:17px}.card p{margin:0;color:var(--mut);font-size:15px}
.price{font-size:34px;font-weight:700;margin:6px 0}.sec{padding:40px 0 80px}.sec h1{font-size:36px;margin:0 0 12px}.mut{color:var(--mut)}
code,pre{font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}pre{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;overflow:auto}
footer{border-top:1px solid var(--line);padding:28px 0;color:var(--mut);font-size:14px}footer .w{display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px}
input{width:100%%;padding:11px 12px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--fg);font:inherit;margin:6px 0 14px}
.form{max-width:380px;margin:0 auto}.btn.f{width:100%%;border:0;cursor:pointer;font:inherit;font-weight:600}.mt{margin-top:18px}.err{color:#ef4444;min-height:1.6em;font-size:14px}article p{max-width:720px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%%;background:#22c55e;margin-right:8px}
/* --- real product-page furniture: hero panel, stats band, quote, customer logos --- */
.pill{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:13px;color:var(--mut);margin-bottom:22px}
.hero-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:40px;align-items:center}
.hero-art svg{width:100%%;height:auto;display:block}
.hero-art{border-radius:20px}
.small{font-size:14px;margin-top:14px}
.bands{border-top:1px solid var(--line);border-bottom:1px solid var(--line);background:var(--card)}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;padding:28px 0;text-align:center}
.stats b{display:block;font-size:30px;line-height:1.1}
.stats span{font-size:14px;color:var(--mut)}
.card.f{display:flex;flex-direction:column;gap:4px}
.card.f svg{margin-bottom:10px;width:64px;height:64px}
.quote{max-width:760px;margin:0 auto;text-align:center}
.quote p{font-size:23px;line-height:1.5;margin:0 0 22px}
.quote footer{display:flex;align-items:center;justify-content:center;gap:12px;color:var(--mut);font-size:15px}
.av{display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:50%%;
    background:linear-gradient(135deg,var(--c),var(--a));color:#fff;font-weight:700;font-size:13px}
.center{text-align:center;margin-bottom:22px}
.logos{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px}
.logo-cell{display:flex;align-items:center;gap:10px;padding:14px 16px;border:1px solid var(--line);
           border-radius:12px;background:var(--card);color:var(--mut)}
.logo-badge{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:8px;
            background:color-mix(in srgb,var(--c) 22%%,transparent);color:var(--fg);font-weight:700;font-size:12px}
.logo-name{font-weight:600;color:var(--fg);font-size:15px}
@media (max-width:820px){.hero-grid{grid-template-columns:1fr}.hero-art{order:-1}.stats{grid-template-columns:1fr;gap:8px}}
@media (max-width:640px){nav a{margin-left:12px;font-size:14px}nav a:nth-child(n+3){display:none}nav a:last-child{display:inline}}
""" % P

MARKS = {"aurora": '<rect width="32" height="32" rx="8" fill="url(#g)"/><path d="M9 21l7-10 7 10" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
         "minimal": '<rect width="32" height="32" rx="2" fill="url(#g)"/><circle cx="16" cy="16" r="6" fill="none" stroke="#fff" stroke-width="3"/>',
         "editorial": '<rect width="32" height="32" rx="0" fill="url(#g)"/><line x1="8" y1="12" x2="24" y2="12" stroke="#fff" stroke-width="3"/><line x1="8" y1="20" x2="20" y2="20" stroke="#fff" stroke-width="3"/>',
         "mono": '<rect width="32" height="32" rx="6" fill="url(#g)"/><rect x="9" y="13" width="14" height="6" rx="1" fill="#fff"/>'}
# the icon set comes from the install identity (wave/iconshape.py): the mark,
# the corner radius and a real multi-size ICO. A second draw here would change
# the files on every restart and contradict what identity.py stored.
def _ienv(name, default):
    v = (os.environ.get(name) or "").strip()
    return v if v else default


def _ienv_int(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(_ienv(name, str(default)))))
    except ValueError:
        return default


_ICON = {
    "mark": _ienv("WAVE_ICON_MARK", "summit"),
    "radius": _ienv_int("WAVE_ICON_RADIUS", 4, 0, 8),
    "gradient": _ienv("WAVE_ICON_GRADIENT", "1") == "1",
    "sizes": [16, 32, 48],
}
try:
    from wave import iconshape as _icons
except Exception:
    _icons = None

FAV = (_icons.svg(_ICON, P["color"], P["accent"]) if _icons else
       '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
       f'<rect width="32" height="32" rx="6" fill="{P["color"]}"/></svg>')

JS = """(function(){var y=document.getElementById('y');if(y)y.textContent=new Date().getFullYear();
var f=document.getElementById('lf');if(f){f.addEventListener('submit',function(e){e.preventDefault();var b=f.querySelector('button'),m=document.getElementById('er');b.disabled=true;m.textContent='';
setTimeout(function(){b.disabled=false;m.textContent=f.dataset.k==='up'?'Sign-ups are invite-only right now. We have added you to the waitlist.':'Incorrect email or password.';},700+Math.random()*900);});}
var s=document.getElementById('st');if(s){var t=new Date();s.textContent=t.toUTCString().replace('GMT','UTC');}})();"""


# the page-view beacon: one call per page view, path drawn per deploy
try:
    from wave import beacon as _beacon
    BEACON_JS = _beacon.snippet(os.environ.get("WAVE_BEACON_PATH") or "/api/v1/events")
except Exception:
    BEACON_JS = ""


def page(path, title, body, desc=None):
    nav = "".join(f'<a href="{h}"{" class=on" if h == path else ""}>{t}</a>' for h, t in NAV)
    d = html.escape(desc or P["tag"])
    canon = f'<link rel="canonical" href="https://{DOMAIN}{path}">' if DOMAIN else ""
    # browser-like meta: a real product site carries these; a bare generated page usually does not.
    # og:image points at a generated social card so link previews look like a real app.
    site = f"https://{DOMAIN}" if DOMAIN else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><meta name="description" content="{d}">{canon}
<meta property="og:title" content="{html.escape(title)}"><meta property="og:description" content="{d}"><meta property="og:type" content="website">
<meta property="og:site_name" content="{N}"><meta property="og:url" content="{site}{path}"><meta property="og:image" content="{site}/assets/og.svg">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{html.escape(title)}"><meta name="twitter:description" content="{d}"><meta name="twitter:image" content="{site}/assets/og.svg">
<meta name="robots" content="index, follow"><meta name="color-scheme" content="dark light">
<link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48"><link rel="apple-touch-icon" href="/favicon.svg"><link rel="manifest" href="/site.webmanifest">
<link rel="stylesheet" href="/assets/site.css"><meta name="theme-color" content="{P['color']}">
<link rel="alternate" type="application/rss+xml" title="{N} — Engineering" href="/blog/feed.xml">
<script type="application/ld+json">{{"@context":"https://schema.org","@type":"WebSite","name":"{N}","url":"{site}/"}}</script>
</head><body><header><div class="w"><a class="logo" href="/"><i style="border-radius:{'8px' if THEME == 'aurora' else '2px' if THEME == 'minimal' else '0' if THEME == 'editorial' else '6px'}"></i>{N}</a><nav>{nav}<a href="/login/">Sign in</a></nav></div></header>
<main>{body}</main>
<footer><div class="w"><span>&copy; <span id="y">{YEAR}</span> {N}, Inc.</span><span><a href="/status/">Status</a> &middot; <a href="/privacy/">Privacy</a> &middot; <a href="/terms/">Terms</a></span></div></footer>
<script src="/assets/site.js" defer></script></body></html>
"""


# deterministic, realistic file timestamps: every asset gets a stable mtime
# derived from the install seed, so ETag / Last-Modified look natural and never
# change between restarts (a real site's files do not rewrite themselves)
_MTIME_REF = 1796083200.0   # 2026-12-01T00:00:00Z — fixed reference, stamps never move
_MTIME_BASE = int(hashlib.sha256(f"mtime:{IDX}:{DOMAIN}".encode()).hexdigest()[:8], 16)


def _stamp(rel):
    h = int(hashlib.sha256(rel.encode()).hexdigest()[:8], 16)
    days = (_MTIME_BASE + h) % 120          # spread over roughly the last four months
    hours = (h >> 8) % 24
    return _MTIME_REF - days * 86400 - hours * 3600


def write(rel, data):
    p = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(data)
    os.utime(p, (_stamp(rel), _stamp(rel)))


_art_rng = random.Random(R.randint(0, 10 ** 9))     # drawing seed, independent of the text seed

# ---- per-deploy wording: the copy a visitor reads is not a constant either.
#      Each block below has 3-4 variants; the install's seeded R picks one, so
#      two deployments of the same persona do not answer with the same text.
_V = lambda seq: R.choice(seq)
HEADLINE_CTA = _V(["Start free", "Try it free", "Get started", "Create account"])
CTA_NOTE = _V(["No card required &middot; Free for 14 days",
               "No credit card &middot; 14-day trial",
               "Free to start &middot; No card needed",
               "Start free &middot; Cancel any time"])
H1_SIGNIN = _V(["Sign in", "Log in", "Welcome back"])
SIGNIN_LEAD = _V(["Welcome back to {n}.", "Good to see you again at {n}.", "Pick up where you left off on {n}."])
SIGNUP_H1 = _V(["Create your account", "Get started with {n}", "Start your free trial"])
SIGNUP_LEAD = _V(["Free for 14 days. No card required.", "14 days free. No credit card.", "Try {n} free for two weeks."])
SIGNUP_CTA = _V(["Get started", "Create account", "Start free trial", "Continue"])
SUBMIT_SIGNIN = _V(["Sign in", "Log in", "Continue"])
PLAN_NOTE = _V(["Simple plans. Cancel any time. Prices in USD.",
                "Clear pricing. Switch or cancel whenever you like. Prices in USD.",
                "Straightforward plans, billed monthly. Prices in USD."])
DOCS_LEAD = _V(["Everything you need to integrate {n}.", "The endpoints and examples for {n}.", "How to build on {n}."])
DOCS_RATE = _V(["600 requests per minute per token. Realtime connections are not counted.",
                "600 calls a minute per token; long-lived realtime sessions are exempt.",
                "Rate limit: 600 requests/min per token, realtime streams excluded."])
ABOUT_LEAD = _V(["Founded in {y} in {c}. We are a team of {t}, mostly remote, building infrastructure we would want to use ourselves.",
                 "We started in {y}, based in {c} — {t} people, remote-first, building tools we use every day.",
                 "Since {y} we have been {t} people across {c} and beyond, working on infrastructure that should just work."])
ABOUT_PRIV = _V(["We collect the minimum needed to run the service. We never sell data. Content is encrypted in transit and at rest.",
                 "Only what is needed to operate the service is stored. Nothing is sold, and content is encrypted in transit and at rest.",
                 "We keep the least data possible, sell none of it, and encrypt content in transit and at rest."])
ABOUT_CONTACT = _V(["hello@{d}", "support@{d}", "team@{d}"])
STATUS_TAG = _V(["All systems operational", "Everything is running normally", "No active incidents", "All services operational"])
NF_LEAD = _V(["This page could not be found.", "That page is not here.", "We could not find that page.", "Nothing lives at this address."])
NF_BACK = _V(["Back to home", "Return to the homepage", "Go home", "Take me back"])
BUSY_H1 = _V(["We will be right back", "Hang on a moment", "Back shortly"])
BUSY_LEAD = _V(["Something went wrong on our side. Please try again in a minute.",
                "A brief hiccup on our servers — retry in a minute.",
                "This should not take long. Try again in a moment."])
BLOG_LEAD = _V(["Notes from the team building {n}.", "Engineering notes from {n}.", "Writing from the team behind {n}."])
CONTACT_LEAD = _V(["Questions about plans, billing or the API — send a note and we answer within one working day.",
                  "Tell us what you are building and we will point you at the right plan and docs.",
                  "Reach the team directly. We usually reply the same day."])

feat = "".join(
    f'<div class="card f">{visuals.feature_art(P["kind"], P["color"], P["accent"], _art_rng, i)}'
    f'<h3>{html.escape(a)}</h3><p>{html.escape(b)}</p></div>'
    for i, (a, b) in enumerate(P["features"]))
HERO = visuals.hero_art(P["kind"], P["color"], P["accent"], _art_rng)
LOGOS = visuals.customer_logos(_art_rng)
STATS = visuals.stat_row(_art_rng)
QUOTE = visuals.quote(_art_rng)
home = f"""<section class="hero"><div class="w hero-grid"><div>
<span class="pill">Now in v{VER}</span>
<h1>{html.escape(P['tag'])}</h1><p>{html.escape(P['lead'])}</p>
<div class="cta"><a class="btn" href="/pricing/">{HEADLINE_CTA}</a><a class="btn g" href="/docs/">Read the docs</a></div>
<p class="mut small">{CTA_NOTE}</p></div>
<div class="hero-art">{HERO}</div></div></section>
<section class="bands"><div class="w">{STATS}</div></section>
<section><div class="w"><div class="grid">{feat}</div></div></section>
<section class="sec"><div class="w">{QUOTE}</div></section>
<section class="sec"><div class="w"><p class="mut center">Used by teams at</p>{LOGOS}</div></section>"""
plans = "".join(f'<div class="card"><h3>{html.escape(a)}</h3><div class="price">{html.escape(b)}</div><p>{html.escape(c)}</p></div>' for a, b, c in P["plans"])
pricing = f'<section class="sec"><div class="w"><h1>Pricing</h1><p class="mut">{PLAN_NOTE}</p><div class="grid">{plans}</div></div></section>'
docs = f"""<section class="sec"><div class="w"><h1>Documentation</h1><p class="mut">{DOCS_LEAD.format(n=N)}</p>
<h3>Authentication</h3><p>Create an API token in your workspace settings and send it as a bearer token.</p>
<pre>curl https://api.{DOMAIN or 'example.com'}/v1/me \\
  -H "Authorization: Bearer $TOKEN"</pre>
<h3>Realtime</h3><p>Clients keep one WebSocket open per session for presence and change events. Connections are resumed automatically after network changes.</p>
<h3>Uploads</h3><p>Large uploads are split into chunks and sent in parallel over HTTP/2. Interrupted uploads resume from the last confirmed chunk.</p>
<h3>Rate limits</h3><p>{DOCS_RATE}</p></div></section>"""


def slug(t):
    # collapse every run of separators (one replace("--","-") pass left
    # "a---b" as "a--b") and do not let the 60-char cut end on a hyphen
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60].rstrip("-")


# sort by timestamp, not by the formatted string: "%B %d, %Y" sorted
# alphabetically by month name (October before December before April)
# from the same fixed stamps as the files/feed: time.time() here re-dated
# the blog on every restart and disagreed with the feed's pubDate.
# Each post keeps ITS OWN stamp: sorting the dates alone and zipping them
# back onto the unsorted posts gave two posts each other's date, so the
# blog/article date disagreed with that post's feed pubDate.
POSTS = sorted(((a, b, _stamp(f"blog/{slug(a)}/index.html")) for a, b in P["posts"]),
               key=lambda x: x[2], reverse=True)
PDATES = [time.strftime("%B %d, %Y", time.gmtime(ts)) for _, _, ts in POSTS]
# regenerating into an existing output dir (a persona override on restart)
# left the previous persona's blog posts in place and reachable, describing
# a different product than every other page; drop stale post dirs
_blog_dir = os.path.join(OUT, "blog")
if os.path.isdir(_blog_dir):
    _live_slugs = {slug(a) for a, _, _ in POSTS}
    for _entry in os.listdir(_blog_dir):
        _stale = os.path.join(_blog_dir, _entry, "index.html")
        if _entry not in _live_slugs and os.path.isfile(_stale):
            try:
                os.remove(_stale)
                os.rmdir(os.path.join(_blog_dir, _entry))
            except OSError:
                pass
BODY = ["When we started {n}, the hard part was never the happy path. It was the long tail: flaky mobile networks, laptops that sleep mid-transfer, and proxies that cut idle connections without warning.",
        "Our first version opened a new connection for every operation. It worked in the office and fell apart on hotel Wi-Fi. We moved to one long-lived connection per session, with heartbeats every 25 seconds and resumable state on the server.",
        "The second change was chunking. Large payloads are now split into pieces of 64 to 512 KB, sent in parallel over HTTP/2, and confirmed one by one, so an interrupted transfer resumes from the last confirmed piece instead of starting again.",
        "The result: median latency fell, retries dropped by more than half, and support tickets about stuck transfers almost disappeared. We are publishing the numbers on our status page and will keep doing so."]
posts = "".join(f'<div class="card"><h3><a href="/blog/{slug(a)}/">{html.escape(a)}</a></h3><p>{html.escape(b)}</p><p class="mut">{d}</p></div>' for (a, b, _ts), d in zip(POSTS, PDATES))
blog = f'<section class="sec"><div class="w"><h1>Engineering blog</h1><p class="mut">{BLOG_LEAD.format(n=N)}</p><div class="grid">{posts}</div></div></section>'
about = f"""<section class="sec"><div class="w"><h1>About {N}</h1><p>{ABOUT_LEAD.format(y=FOUNDED, c=CITY, t=TEAM)}</p>
<h3 id="privacy">Privacy</h3><p>{ABOUT_PRIV}</p>
<h3 id="terms">Terms</h3><p>Use of the service is subject to our acceptable use policy. Contact us for the full agreement.</p>
<h3>Contact</h3><p>{ABOUT_CONTACT.format(d=DOMAIN or "example.com")}</p></div></section>"""
status = f"""<section class="sec"><div class="w"><h1>System status</h1><p><span class="dot"></span>{STATUS_TAG}</p>
<div class="grid"><div class="card"><h3>API</h3><p>Operational &middot; 99.98% (90 days)</p></div><div class="card"><h3>Realtime</h3><p>Operational &middot; 99.97% (90 days)</p></div>
<div class="card"><h3>Edge delivery</h3><p>Operational &middot; 99.99% (90 days)</p></div><div class="card"><h3>Dashboard</h3><p>Operational &middot; 99.98% (90 days)</p></div></div>
<p class="mut">Last checked <span id="st"></span></p></div></section>"""
nf = f'<section class="sec"><div class="w"><h1>404</h1><p class="mut">{NF_LEAD}</p><p><a class="btn g" href="/">{NF_BACK}</a></p></div></section>'

# method="post" on both forms: the JS intercepts the submit, but with JS
# off/blocked a form defaults to GET and the named password field would land
# in the URL (browser history, access logs)
login = f"""<section class="sec"><div class="w form"><h1>{H1_SIGNIN}</h1><p class="mut">{SIGNIN_LEAD.format(n=N)}</p>
<form id="lf" data-k="in" method="post" autocomplete="on"><label>Email<input type="email" name="email" required autocomplete="username"></label>
<label>Password<input type="password" name="password" required autocomplete="current-password"></label><div class="err" id="er"></div>
<button class="btn f" type="submit">{SUBMIT_SIGNIN}</button></form>
<p class="mut mt">New here? <a href="/signup/">Create an account</a> &middot; <a href="/login/">Forgot password?</a></p></div></section>"""
signup = f"""<section class="sec"><div class="w form"><h1>{SIGNUP_H1.format(n=N)}</h1><p class="mut">{SIGNUP_LEAD.format(n=N)}</p>
<form id="lf" data-k="up" method="post"><label>Work email<input type="email" name="email" required></label><label>Password<input type="password" name="password" minlength="8" required></label>
<div class="err" id="er"></div><button class="btn f" type="submit">{SIGNUP_CTA}</button></form></div></section>"""
CH = [("Faster reconnects on mobile networks", "Sessions now resume in under a second after a network change."), ("HTTP/2 chunked uploads", "Large transfers are split and sent in parallel."),
      ("New regions", "Two more edge locations in Europe."), ("Dark mode", "The dashboard follows your system theme."), ("Audit log export", "Download a CSV of every workspace event.")]
# step back through minor versions, borrowing from the major: clamping the
# minor at 0 printed the same "v4.0.0" heading three times whenever VER's
# minor was smaller than the number of changelog entries
_ver_total = int(VER.split(".")[0]) * 20 + int(VER.split(".")[1])
# the newest entry is the current release: it printed v<major>.<minor>.0
# while the page header (and hero pill) said v<major>.<minor>.<patch>
chg = "".join(f'<div class="card"><h3>v{VER if i == 0 else f"{(_ver_total - i) // 20}.{(_ver_total - i) % 20}.0"} &middot; {html.escape(a)}</h3><p>{html.escape(b)}</p></div>' for i, (a, b) in enumerate(CH))
changelog = f'<section class="sec"><div class="w"><h1>Changelog</h1><p class="mut">What is new in {N}. Current release: v{VER}.</p>{chg}</div></section>'''

FAQS = [("What is included?", "Every plan includes the full API, realtime connections and one integration key per workspace."),
        ("Can I change plans later?", "Yes — upgrade or downgrade whenever the workspace settings are open; the change takes effect at the next billing cycle."),
        ("How are usage metrics measured?", "Usage is counted per request at the edge; realtime connections are metered separately so they never inflate the API figures."),
        ("Is there a data export?", "Every workspace exports a CSV of its events; the API exposes the same fields for anything that does not fit."),
        ("Do you offer annual billing?", "Annual billing exists for teams that plan ahead — it applies at checkout and can be added later without losing history.")]
faq = f"""<section class="sec"><div class="w"><h1>FAQ</h1><p class="mut">Common questions about {N}.</p>
{"".join(f'<div class="card"><h3>{html.escape(a)}</h3><p>{html.escape(b)}</p></div>' for a, b in FAQS)}</div></section>"""

# the support card reused the general local-part at a support. subdomain,
# producing support@support.<domain> (or hello@support.<domain>)
_general = ABOUT_CONTACT.format(d=DOMAIN or 'example.com')
if _general.startswith("support@"):
    _general = "hello@" + _general[len("support@"):]
contact = f"""<section class="sec"><div class="w"><h1>Contact</h1><p class="mut">{CONTACT_LEAD}</p>
<div class="grid"><div class="card"><h3>General</h3><p>{_general}</p></div>
<div class="card"><h3>Support</h3><p>support@{DOMAIN or 'example.com'}</p></div>
<div class="card"><h3>Status</h3><p><a href="/status/">Live status page</a></p></div></div></div></section>"""

TEAM_SIZES = [14, 18, 23, 27, 34, 41, 52]
privacy = f"""<section class="sec"><div class="w"><h1>Privacy</h1>
<p>{ABOUT_PRIV}</p>
<h3>What we store</h3><p>Account details, the usage counters a dashboard needs and the content of what you upload. Nothing else is collected.</p>
<h3>What we never do</h3><p>We do not sell personal data, do not build advertising profiles and do not share usage figures with third parties without an explicit setting.</p>
<h3>Deletion</h3><p>Deleting a workspace removes its data within 30 days, backups excepted; the backup window is published on the status page.</p></div></section>"""

terms = f"""<section class="sec"><div class="w"><h1>Terms</h1>
<p>These terms describe the relationship between {N} and the workspace that uses it. The short version:</p>
<h3>Account</h3><p>You are responsible for the credentials of your workspace and for the content it stores.</p>
<h3>Fair use</h3><p>The plans include reasonable usage. Sustained abuse is flagged on the dashboard before any action is taken.</p>
<h3>Availability</h3><p>We aim for high availability; the status page carries the numbers, and maintenance windows are announced there in advance.</p>
<h3>Changes</h3><p>Material changes are announced on the changelog and to workspace owners by email.</p></div></section>"""

team = f"""<section class="sec"><div class="w"><h1>Team</h1>
<p>{ABOUT_LEAD.format(y=FOUNDED, c=CITY, t=TEAM)}</p>
<div class="grid">{"".join(f'<div class="card"><h3>{html.escape(r)}</h3><p>{html.escape(d)}</p></div>' for r, d in
   [("Product", "Roadmap, priorities and the release notes you actually read."),
    ("Engineering", "The API, the transport layer and the edge behaviour."),
    ("Design", "The site, the dashboard and the subscription page."),
    ("Operations", "Deploys, monitoring, incident response and the status page.")])}</div></div></section>"""


for (a, b, _ts), d in zip(POSTS, PDATES):
    art = "".join(f"<p>{html.escape(x.format(n=P['name']))}</p>" for x in BODY)
    write(f"blog/{slug(a)}/index.html", page("/blog/", f"{a} | {P['name']}", f'<section class="sec"><div class="w"><article><p class="mut">{d}</p><h1>{html.escape(a)}</h1><p class="mut">{html.escape(b)}</p>{art}</article><p><a href="/blog/">&larr; All posts</a></p></div></section>', b))
write("login/index.html", page("/login/", f"Sign in | {P['name']}", login))
write("signup/index.html", page("/signup/", f"Sign up | {P['name']}", signup))
write("changelog/index.html", page("/changelog/", f"Changelog | {P['name']}", changelog))
write("faq/index.html", page("/faq/", f"FAQ | {P['name']}", faq))
write("contact/index.html", page("/contact/", f"Contact | {P['name']}", contact))
write("team/index.html", page("/team/", f"Team | {P['name']}", team))
write("privacy/index.html", page("/privacy/", f"Privacy | {P['name']}", privacy))
write("terms/index.html", page("/terms/", f"Terms | {P['name']}", terms))
write("index.html", page("/", f"{P['name']} | {P['tag']}", home))
write("pricing/index.html", page("/pricing/", f"Pricing | {P['name']}", pricing))
write("docs/index.html", page("/docs/", f"Docs | {P['name']}", docs))
write("blog/index.html", page("/blog/", f"Blog | {P['name']}", blog))
write("about/index.html", page("/about/", f"About | {P['name']}", about))
write("status/index.html", page("/status/", f"Status | {P['name']}", status))
write("__wave_404.html", page("/404", f"Not found | {P['name']}", nf))
write("404.html", page("/404", f"Not found | {P['name']}", nf))
busy = f'<section class="sec"><div class="w"><h1>{BUSY_H1}</h1><p class="mut">{BUSY_LEAD}</p><p><a class="btn g" href="/status/">System status</a></p></div></section>'''
rate = f'<section class="sec"><div class="w"><h1>Slow down a little</h1><p class="mut">Your account has made more requests than the plan allows for this minute. The limit resets shortly; try again in a moment.</p><p><a class="btn g" href="/pricing/">See the plans</a></p></div></section>'
write("__wave_50x.html", page("/500", f"Temporarily unavailable | {P['name']}", busy))
write("__wave_429.html", page("/429", f"Too many requests | {P['name']}", rate))
write("assets/site.css", CSS)
write("assets/site.js", JS + BEACON_JS)
write("favicon.svg", FAV)

# Open Graph social card (1200x630) — link previews on social/professional networks look like a real
# product site instead of a bare page. Uses the persona's brand colors and the chosen theme mark.
OG = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{P['color']}"/><stop offset="1" stop-color="{P['accent']}"/></linearGradient>
<linearGradient id="card" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#141821"/><stop offset="1" stop-color="#0b0d12"/></linearGradient></defs>
<rect width="1200" height="630" fill="url(#card)"/>
<rect x="0" y="0" width="1200" height="14" fill="url(#bg)"/>
<rect x="80" y="120" width="96" height="96" rx="22" fill="url(#bg)"/>
<path d="M104 188l24-34 24 34" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
<text x="80" y="300" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="72" font-weight="700" fill="#e8eaf0">{html.escape(P['name'])}</text>
<text x="80" y="360" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="34" fill="#9aa3b2">{html.escape(P['tag'][:70])}</text>
<text x="80" y="430" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="26" fill="#9aa3b2">{html.escape(P['lead'][:90])}</text>
<rect x="80" y="480" width="220" height="56" rx="12" fill="url(#bg)"/>
<text x="190" y="516" text-anchor="middle" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="26" font-weight="600" fill="#fff">Get started</text>
<text x="1120" y="590" text-anchor="end" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="24" fill="#5b6575">{html.escape(DOMAIN or P['name'].lower() + '.com')}</text>
</svg>'''
write("assets/og.svg", OG)

# cache policy follows the persona: public sites cache long, no-store sites never
_CACHE = {"public": "Cache-Control: public, max-age=31536000, immutable",
          "mixed": "Cache-Control: public, max-age=86400",
          "no-store": "Cache-Control: no-store"}
write("assets/.headers", _CACHE.get(T["cache"], _CACHE["public"]) + "\n")


def ico():
    """A real multi-size ICO (16/32/48), each body drawn at its own size."""
    if _icons:
        return _icons.ico(_ICON, P["color"], P["accent"])
    c = P["color"].lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    px = bytes([b, g, r, 255]) * 256
    bmp = struct.pack("<IiiHHIIiiII", 40, 16, 32, 1, 32, 0, len(px), 0, 0, 0, 0) + px + b"\0" * 64
    return struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 16, 16, 0, 0, 1, 32, len(bmp), 22) + bmp


os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "favicon.ico"), "wb") as fh:
    fh.write(ico())
os.utime(os.path.join(OUT, "favicon.ico"), (_stamp("favicon.ico"),) * 2)
# robots.txt: the policy a real site publishes (wave/crawlshape.py). The
# disallow list never names a config path — a robots file is public, and pointing
# a scanner at the console would defeat the point.
# The values come from the install identity (wave_identity.json -> WAVE_ROBOTS_*,
# WAVE_CHANGEFREQ, WAVE_SECURITY_DAYS), not from a fresh draw: the site must say
# the same thing on every restart, and a second random draw here would contradict
# what identity.py stored.
def _cenv(name, default):
    v = (os.environ.get(name) or "").strip()
    return v if v else default


_CS = {
    "robots_allow_all": _cenv("WAVE_ROBOTS_ALLOW", "1") == "1",
    "robots_disallow_common": _cenv("WAVE_ROBOTS_DISALLOW", "1") == "1",
    "robots_named_bots": _cenv("WAVE_ROBOTS_BOTS", "0") == "1",
    # changefreq lands raw in sitemap XML: only the sitemap vocabulary passes
    "changefreq": _cenv("WAVE_CHANGEFREQ", "weekly") if _cenv("WAVE_CHANGEFREQ", "weekly")
                  in ("daily", "weekly", "monthly") else "weekly",
    "security_valid_days": _ienv_int("WAVE_SECURITY_DAYS", 365, 30, 3650),
    "well_known": _cenv("WAVE_WELL_KNOWN", "1") == "1",
}
try:
    from wave import crawlshape as _crawl
except Exception:
    _crawl = None
write("robots.txt",
      _crawl.robots_txt(_CS, DOMAIN, ["/api/", "/login/", "/signup/", "/assets/qr"])
      if _crawl else
      "User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /login/\nDisallow: /signup/\nDisallow: /assets/qr\n")
if DOMAIN:
    # a real sitemap carries lastmod and a priority, and lists the blog posts and
    # the feed — a bare list of URLs is what a template ships
    pages = [(h, 1.0 if h == "/" else 0.8) for h, _ in NAV]
    pages += [(h, 0.5) for h in ("/status/", "/faq/", "/contact/", "/team/", "/privacy/", "/terms/")]
    pages += [(f"/blog/{slug(a)}/", 0.6) for a, _ in P["posts"]]
    urls = "".join(
        f"<url><loc>https://{DOMAIN}{h}</loc>"
        f"<lastmod>{time.strftime('%Y-%m-%d', time.gmtime(_stamp(h.lstrip('/') + 'index.html')))}</lastmod>"
        f"<changefreq>{_CS.get('changefreq', 'weekly')}</changefreq>"
        f"<priority>{pr:.1f}</priority></url>"
        for h, pr in pages)
    write("sitemap.xml",
          f'<?xml version="1.0" encoding="UTF-8"?>'
          f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    # security.txt: a contact and an Expires that really is in the future, which
    # is the one thing a crawler checks about it
    _days = int(_CS.get("security_valid_days") or 365)
    _seen = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + _days * 86400))
    if not _CS.get("well_known", True):
        # the identity drew no well-known set for this deploy; a stale
        # security.txt from a previous draw must not stay published
        try:
            os.remove(os.path.join(OUT, ".well-known", "security.txt"))
        except OSError:
            pass
    else:
        write(".well-known/security.txt",
          f"Contact: mailto:security@{DOMAIN}\n"
          f"Expires: {_seen}\n"
          f"Preferred-Languages: en\n"
          f"Canonical: https://{DOMAIN}/.well-known/security.txt\n")
else:
    # regenerating without a domain left the previous domain's sitemap and
    # security.txt in place, still naming (and pointing at) that domain
    for _stale in ("sitemap.xml", os.path.join(".well-known", "security.txt")):
        try:
            os.remove(os.path.join(OUT, _stale))
        except OSError:
            pass

# ---- structured data + a real feed: the two things a hand-written template
#      almost never ships, and the two a crawler uses to tell a product site
#      from a shell. Both are generated from the persona, so they never repeat
#      across installs.
_HOME = f"https://{DOMAIN}/" if DOMAIN else "/"
_ORG = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "name": P["name"],
    "url": _HOME,
    "logo": _HOME + "assets/og.svg",
    "foundingDate": str(FOUNDED),
    "address": {"@type": "PostalAddress", "addressLocality": CITY},
    "sameAs": [],
}
write("assets/organization.jsonld", json.dumps(_ORG, ensure_ascii=False, indent=1))
_WEBSITE = {
    "@context": "https://schema.org",
    "@type": "WebSite",
    "name": P["name"],
    "url": _HOME,
    "description": P["tag"],
    "publisher": {"@type": "Organization", "name": P["name"]},
}
write("assets/website.jsonld", json.dumps(_WEBSITE, ensure_ascii=False, indent=1))

# an RSS feed is a strong "this is a real site" signal: it carries dates, GUIDs
# and a stable channel description, none of which a placeholder page bothers with
def _rfc822(stamp):
    return time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(stamp))

_items = []
for (a, b, _ts), d in zip(POSTS, PDATES):
    published = int(_stamp(f"blog/{slug(a)}/index.html"))
    _items.append(
        "    <item>\n"
        f"      <title>{html.escape(a)}</title>\n"
        f"      <link>{_HOME}blog/{slug(a)}/</link>\n"
        # without a domain the guid is a bare path, not a permalink
        f"      <guid isPermaLink=\"{'true' if DOMAIN else 'false'}\">{_HOME}blog/{slug(a)}/</guid>\n"
        f"      <pubDate>{_rfc822(published)}</pubDate>\n"
        f"      <description>{html.escape(b)}</description>\n"
        "    </item>")
_feed = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
         "<rss version=\"2.0\" xmlns:atom=\"http://www.w3.org/2005/Atom\">\n"
         "  <channel>\n"
         f"    <title>{html.escape(P['name'])} — Engineering</title>\n"
         f"    <link>{_HOME}blog/</link>\n"
         f"    <description>{html.escape(P['tag'])}</description>\n"
         "    <language>en</language>\n"
         f"    <lastBuildDate>{_rfc822(max(int(_stamp(f'blog/{slug(a)}/index.html')) for a, _ in P['posts']))}</lastBuildDate>\n"
         f"    <atom:link href=\"{_HOME}blog/feed.xml\" rel=\"self\" type=\"application/rss+xml\" />\n"
         + "\n".join(_items) + "\n"
         "  </channel>\n"
         "</rss>\n")
write("blog/feed.xml", _feed)

write("site.webmanifest", json.dumps({"name": P["name"], "short_name": P["name"], "icons": [
    {"src": "/favicon.svg", "type": "image/svg+xml", "sizes": "any"},
    {"src": "/favicon.ico", "type": "image/x-icon", "sizes": "16x16 32x32 48x48"}],
                                       "theme_color": P["color"], "background_color": "#0b0d12", "display": "standalone"}))
print(f"[site] website ready: {P['name']} ({P['kind']})")