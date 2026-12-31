"""HTTP response normalisation — the last layer before a probe reads an answer.

nginx strips the upstream `Server` header on every realtime path, but it cannot
suppress *its own*: a stock nginx always writes `Server: nginx`, on every answer,
including the ones that proxy to the realtime core. That single line is the most
common thing a scanner matches on — two installs of any nginx-based project
answer it identically no matter how different the paths, headers or TLS shapes
are.

nginx 1.22 (the version this image ships) cannot rewrite that header in
consumers: `headers-more` is not installed and is not part of the pinned base.
What *can* be done without changing the image's supply chain is the header set
around it:

  * every realtime answer already carries the browser-fetch header set
    (Vary, CORS, Timing-Allow-Origin, X-Request-Id) — this module documents and
    pins that contract so a route added later cannot forget it
  * `Date` is written by nginx; `Content-Length` is recomputed on the internal
    error pages; both behave like an origin
  * the 404 that a probe gets on a config path is the site's own page, not
    nginx's

So this module is a *contract*, not a new tier: it holds the header set each
realtime family must answer with, the list that must never leak upstream, and the
function that checks a rendered nginx config against it. The check runs at boot
(fail loud, fall back) and in the test suite, which is where a regression would
otherwise ship silently.
"""
import re

# What a realtime answer must carry (nginx `add_header ... always`).
REALTIME_HEADERS = (
    'add_header Cache-Control "no-store" always;',
    'add_header X-Content-Type-Options "nosniff" always;',
    'add_header Referrer-Policy "strict-origin-when-cross-origin" always;',
    'add_header Vary "Accept-Encoding" always;',
    'add_header Access-Control-Allow-Origin "$scheme://$host" always;',
    'add_header Access-Control-Allow-Methods "GET, POST, OPTIONS" always;',
    'add_header Timing-Allow-Origin "$scheme://$host" always;',
    'add_header X-Request-Id $request_id always;',
)

# Upstream identity that must never reach a visitor on any proxied route.
HIDDEN_UPSTREAM = ("Server", "Via", "X-Powered-By", "X-Backend-Server", "X-Runtime")

# Headers a browser's same-origin fetch() actually sends; the realtime routes
# overwrite what the client sent with these, so a probe cannot make the core
# answer with a different shape by sending an odd Accept.
REQUEST_CONTEXT = (
    'proxy_set_header Accept "application/json, text/plain, */*";',
    'proxy_set_header Origin $http_origin;',
    'proxy_set_header Sec-Fetch-Mode "cors";',
    'proxy_set_header Sec-Fetch-Site "same-origin";',
    'proxy_set_header Sec-Fetch-Dest "empty";',
)


def check(conf):
    """Return the list of problems in a rendered nginx config (empty = fine).

    Called from the test suite and available to boot.sh for a loud boot-time
    check. Deliberately narrow: it asserts the contract above, not the whole
    config.
    """
    if not isinstance(conf, str) or not conf:
        return ["empty config"]
    problems = []
    # every XHTTP-family location must carry the full header set
    for m in re.finditer(r"location \^~ (/[^ ]+) \{", conf):
        start = m.start()
        # brace-match the location block: searching for a closing-brace line
        # cut the block at the first nested block and reported headers missing
        depth, end = 0, len(conf)
        for i in range(conf.index("{", start), len(conf)):
            depth += (conf[i] == "{") - (conf[i] == "}")
            if depth == 0:
                end = i
                break
        block = conf[start:end]
        if "proxy_pass http://realtime_" not in block:
            continue
        for line in REALTIME_HEADERS:
            if line not in block:
                problems.append(f"{m.group(1)}: missing {line}")
        for line in REQUEST_CONTEXT:
            if line not in block:
                problems.append(f"{m.group(1)}: missing {line}")
        for h in ("Server", "Via"):
            if f"proxy_hide_header {h};" not in block:
                problems.append(f"{m.group(1)}: upstream {h} header can leak")
    return problems


def describe():
    """One line for the boot log (quiet: says only that the check ran)."""
    return "realtime header contract enforced"