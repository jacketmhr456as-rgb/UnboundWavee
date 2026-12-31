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

    def _strip_comments(s):
        # a commented-out directive is not a directive: substring matching
        # over the raw text counted "# add_header ..." as present, so a
        # route whose whole header set was commented out passed the
        # contract. Inline comments count too ("proxy_pass ...; # add_header
        # ..."), and a "#" inside a quoted string (a colour, a JSON body)
        # is not a comment.
        out, quote, i = [], "", 0
        while i < len(s):
            c = s[i]
            if quote:
                out.append(c)
                if c == "\\" and i + 1 < len(s):
                    out.append(s[i + 1])
                    i += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
                out.append(c)
            elif c == "#":
                while i < len(s) and s[i] != "\n":
                    i += 1
                continue
            else:
                out.append(c)
            i += 1
        return "".join(out)

    conf = _strip_comments(conf)

    def _norm(s):
        # presence must not depend on the template's exact spacing:
        # "add_header  X  \"y\"  always ;" is the same directive
        return re.sub(r"\s+;", ";", re.sub(r"\s+", " ", s)).strip()

    def _statements(block):
        # Whole directives only: substring matching also counted a contract
        # line quoted inside a return body ('return 200 "proxy_hide_header
        # Server;";') or glued onto another name ("xadd_header ...") as
        # present. Split on ; { } outside quotes and compare statements.
        stmts, cur, quote, i = set(), [], "", 0
        while i < len(block):
            c = block[i]
            if quote:
                cur.append(c)
                if c == "\\" and i + 1 < len(block):
                    cur.append(block[i + 1])
                    i += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
                cur.append(c)
            elif c in ";{}":
                stmts.add(_norm("".join(cur)))
                cur = []
            else:
                cur.append(c)
            i += 1
        stmts.add(_norm("".join(cur)))
        return stmts

    problems = []
    found = 0
    # every XHTTP-family location must carry the full header set. The
    # modifier/spacing are flexible: pinning the pattern to exactly
    # "location ^~ /path {" meant a reformatted (or exact-match) realtime
    # route was silently not checked at all.
    for m in re.finditer(r"location\s+(?:\^~|=|~|~\*)?\s*([^\s{]+)\s*\{", conf):
        start = m.start()
        # brace-match the location block: searching for a closing-brace line
        # cut the block at the first nested block and reported headers missing.
        # Braces inside quoted strings (a JSON return body, a regex) are not
        # block braces and must not move the depth either.
        depth, end, quote = 0, len(conf), ""
        i = conf.index("{", start)
        while i < len(conf):
            c = conf[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
            elif c in "{}":
                depth += 1 if c == "{" else -1
                if depth == 0:
                    end = i
                    break
            i += 1
        stmts = _statements(conf[start:end])
        if not any(s.startswith("proxy_pass http://realtime_") for s in stmts):
            continue
        found += 1
        for line in REALTIME_HEADERS:
            if _norm(line).rstrip(";") not in stmts:
                problems.append(f"{m.group(1)}: missing {line}")
        for line in REQUEST_CONTEXT:
            if _norm(line).rstrip(";") not in stmts:
                problems.append(f"{m.group(1)}: missing {line}")
        # ALL of HIDDEN_UPSTREAM, in the block itself: nginx inherits
        # proxy_hide_header from the server level only when the location
        # defines none of its own, so the server-level X-Powered-By /
        # X-Backend-Server / X-Runtime lines do NOT cover a realtime
        # location that hides Server/Via locally — those three leaked
        # while this check (Server/Via only) reported the contract fine
        for h in HIDDEN_UPSTREAM:
            if f"proxy_hide_header {h}" not in stmts:
                problems.append(f"{m.group(1)}: upstream {h} header can leak")
    if not found:
        # a config with no realtime route at all used to pass vacuously
        problems.append("no realtime location found")
    return problems


def describe():
    """One line for the boot log (quiet: says only that the check ran)."""
    return "realtime header contract enforced"