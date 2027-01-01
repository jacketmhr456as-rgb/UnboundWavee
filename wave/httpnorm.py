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

    def _quote_open(s, i):
        # A quote only opens a quoted parameter at a token boundary (after
        # whitespace or =({;,). An apostrophe inside an unquoted regex
        # (location ~ ^/it's$ {) is a literal character in nginx, but
        # treating it as a quote opener swallowed the rest of the block —
        # the route was then silently not checked at all.
        return s[i] in "\"'" and (i == 0 or s[i - 1] in " \t\r\n=({;,")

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
            elif _quote_open(s, i):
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

    def _quoted_spans(s):
        spans, quote, start, i = [], "", 0, 0
        while i < len(s):
            c = s[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    spans.append((start, i + 1))
                    quote = ""
            elif _quote_open(s, i):
                quote, start = c, i
            i += 1
        if quote:
            spans.append((start, len(s)))
        return spans

    def _in_spans(pos, spans):
        return any(a <= pos < b for a, b in spans)

    def _statements(block):
        # Whole directives only: substring matching also counted a contract
        # line quoted inside a return body ('return 200 "proxy_hide_header
        # Server;";') or glued onto another name ("xadd_header ...") as
        # present. Split on ; { } outside quotes and compare statements.
        # A list, not a set: duplicate/conflicting directives must stay
        # visible to the duplicate check below.
        stmts, cur, quote, i = [], [], "", 0
        while i < len(block):
            c = block[i]
            if quote:
                cur.append(c)
                if c == "\\" and i + 1 < len(block):
                    cur.append(block[i + 1])
                    i += 1
                elif c == quote:
                    quote = ""
            elif _quote_open(block, i):
                quote = c
                cur.append(c)
            elif c in ";{}":
                stmts.append(_norm("".join(cur)))
                cur = []
            else:
                cur.append(c)
            i += 1
        stmts.append(_norm("".join(cur)))
        return stmts

    def _block_end(s, brace):
        # brace-match from s[brace] == "{"; braces inside quoted strings
        # (a JSON return body, a regex) are not block braces
        depth, quote, i = 0, "", brace
        while i < len(s):
            c = s[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = ""
            elif _quote_open(s, i):
                quote = c
            elif c in "{}":
                depth += 1 if c == "{" else -1
                if depth == 0:
                    return i
            i += 1
        return len(s)

    # the modifier/spacing are flexible, and the path may be a quoted regex
    # containing braces (location ~ "^/x{2,3}$" {): pinning the pattern to
    # exactly "location ^~ /path {" meant a reformatted, exact-match or
    # quoted-regex realtime route was silently not checked at all
    _LOC = re.compile(
        r"(?<![A-Za-z0-9_-])location\s+(?:(?:\^~|=|~\*|~)\s*)?"
        r"(\"[^\"]*\"|'[^']*'|[^\s{]+)\s*\{")

    def _locations(s):
        spans = _quoted_spans(s)
        out = []
        for m in _LOC.finditer(s):
            # a "location" inside a quoted return body is body text, not a
            # route: counting it let a config with no realtime route at all
            # pass, with the whole contract quoted inside the string
            if _in_spans(m.start(), spans):
                continue
            brace = m.end() - 1        # the "{" the pattern itself matched
            out.append((m.start(), brace, _block_end(s, brace), m.group(1)))
        return out

    def _without_nested(block, drop_if=False):
        # Directives in a nested location belong to that location (checked
        # on its own below), not to this one: counting them here let a
        # realtime parent with no headers of its own pass on its child's
        # header set, which nginx does not apply to the parent's answers.
        cuts = [(a, end + 1) for a, _b, end, _p in _locations(block) if a > 0]
        # likewise an `if` block is conditional: headers set only inside
        # `if (...) { ... }` do not answer every request to this route
        spans = _quoted_spans(block) if drop_if else []
        for m in (re.finditer(r"(?<![A-Za-z0-9_-])if\s*\(", block)
                  if drop_if else ()):
            if m.start() == 0 or _in_spans(m.start(), spans):
                continue
            depth, quote, i = 0, "", block.index("(", m.start())
            while i < len(block):
                c = block[i]
                if quote:
                    if c == "\\":
                        i += 1
                    elif c == quote:
                        quote = ""
                elif _quote_open(block, i):
                    quote = c
                elif c in "()":
                    depth += 1 if c == "(" else -1
                    if depth == 0:
                        break
                i += 1
            j = i + 1
            while j < len(block) and block[j] in " \t\r\n":
                j += 1
            if j < len(block) and block[j] == "{":
                cuts.append((m.start(), _block_end(block, j) + 1))
        if not cuts:
            return block
        cuts.sort()
        out, pos = [], 0
        for a, b in cuts:
            if a < pos:
                continue               # nested inside an earlier cut
            out.append(block[pos:a])
            pos = b
        out.append(block[pos:])
        return "".join(out)

    problems = []
    found = 0
    for start, _brace, end, path in _locations(conf):
        block = conf[start:end]
        # detection sees the whole block minus nested locations (a
        # proxy_pass inside `if` still makes this a realtime route);
        # header presence is judged on this location's own directives
        detect = _statements(_without_nested(block))
        if not any(s.startswith("proxy_pass http://realtime_") for s in detect):
            continue
        stmts = _statements(_without_nested(block, drop_if=True))
        found += 1
        for line in REALTIME_HEADERS:
            if _norm(line).rstrip(";") not in stmts:
                problems.append(f"{path}: missing {line}")
        for line in REQUEST_CONTEXT:
            if _norm(line).rstrip(";") not in stmts:
                problems.append(f"{path}: missing {line}")
        # ALL of HIDDEN_UPSTREAM, in the block itself: nginx inherits
        # proxy_hide_header from the server level only when the location
        # defines none of its own, so the server-level X-Powered-By /
        # X-Backend-Server / X-Runtime lines do NOT cover a realtime
        # location that hides Server/Via locally — those three leaked
        # while this check (Server/Via only) reported the contract fine
        for h in HIDDEN_UPSTREAM:
            if f"proxy_hide_header {h}" not in stmts:
                problems.append(f"{path}: upstream {h} header can leak")
        # presence alone is not the contract: a second, conflicting
        # add_header for the same name sends BOTH values, and a later
        # proxy_set_header silently overrides the required one — either
        # shipped while this check reported the contract fine. Header
        # names are case-insensitive, so the duplicate scan is too.
        for directive, lines in (("add_header", REALTIME_HEADERS),
                                 ("proxy_set_header", REQUEST_CONTEXT)):
            for line in lines:
                name = line.split()[1].lower()
                got = [s for s in stmts
                       if len(s.split(None, 2)) > 1
                       and s.split(None, 2)[0] == directive
                       and s.split(None, 2)[1].lower() == name]
                if len(got) > 1 and (directive == "add_header"
                                     or len(set(got)) > 1):
                    problems.append(
                        f"{path}: conflicting duplicate {directive} {name}")
    if not found:
        # a config with no realtime route at all used to pass vacuously
        problems.append("no realtime location found")
    return problems

def describe():
    """One line for the boot log (quiet: says only that the check ran)."""
    return "realtime header contract enforced"