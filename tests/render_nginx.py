"""Render runtime/nginx.tpl with placeholder values — the same mapping boot.sh uses.

Usage: python3 tests/render_nginx.py [output.conf]
Also used by the test suite and CI (which then runs `nginx -t` on the output).
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PATHS = ("/api/v2/telemetry/stream/x", "/api/v2/telemetry/socket/x", "/api/v2/telemetry/events/x",
         "/api/v2/telemetry/ingest/x", "/api/v2/telemetry/control/x", "/api/v2/telemetry/batch/x",
         "/api/v2/telemetry/sync/x")


def render(tpl_path=None, **over):
    known = {"panel", "key", "sub", "brand", "beacon", "cbt", "cht", "st",
             "reset", "upstream_idle", "proxy_read", "h2_streams",
             "conn_requests", "header_buffers", "up_keepalive",
             "up_keepalive_half", "ua_map", "ua_page_cache",
             "ua_mobile_cache", "ua_crawler_cache", "cookie", "maxage",
             "samesite", "loginrate", "repo", "maxconn", "keepalive",
             "brotli", "host_redirect"}
    unknown = sorted(set(over) - known)
    if unknown:  # a typo'd override would silently render the default instead
        raise TypeError("unknown render override(s): " + ", ".join(unknown))
    bad_type = sorted(k for k, v in over.items() if not isinstance(v, str))
    if bad_type:  # values are spliced into the config text verbatim
        raise TypeError("render override(s) must be str: " + ", ".join(bad_type))
    # the cookie name is spliced into a $cookie_<name> variable as well as a
    # Set-Cookie header, so anything but a plain token renders invalid nginx
    if not re.fullmatch(r"[A-Za-z0-9_]+", over.get("cookie", "wave_k")):
        raise ValueError("cookie override must be [A-Za-z0-9_]+")
    tpl_path = tpl_path or os.path.join(ROOT, "runtime", "nginx.tpl")
    with open(tpl_path, encoding="utf-8") as fh:
        t = fh.read()
    rep = {"__PANEL__": over.get("panel", "/portal/abc123def456"),
           "__KEY__": over.get("key", "95ffbf29ba4e454ed78f572eec86603c948075b20eb46f27"),
           "__SUB__": over.get("sub", "link/e2338768e3c5"),
           "__BRAND__": over.get("brand", "Unbound Wave"),
           "__BEACON__": over.get("beacon", "/api/v1/events"),
           "__CBT__": over.get("cbt", "60"),
           "__CHT__": over.get("cht", "30"),
           "__ST__": over.get("st", "60"),
           "__RESET__": over.get("reset", "on"),
           "__UPSTREAM_IDLE__": over.get("upstream_idle", "600"),
           "__PROXY_READ__": over.get("proxy_read", "7200"),
           "__H2_STREAMS__": over.get("h2_streams", "128"),
           "__CONN_REQUESTS__": over.get("conn_requests", "100000"),
           "__HEADER_BUFFERS__": over.get("header_buffers", "4 16k"),
           "__UP_KEEPALIVE__": over.get("up_keepalive", "128"),
           "__UP_KEEPALIVE_HALF__": over.get("up_keepalive_half", "64"),
           "__UA_MAP__": over.get("ua_map", '    "~*(Googlebot|bingbot)" crawler;\n'
                                           '    "~*(Android|iPhone|Mobile)" mobile;\n'
                                           '    "~*(Windows NT|Macintosh)" desktop;\n'
                                           '    default other;'),
           "__UA_PAGE_CACHE__": over.get("ua_page_cache", "public, max-age=0, must-revalidate"),
           "__UA_MOBILE_CACHE__": over.get("ua_mobile_cache", "public, max-age=0, must-revalidate"),
           "__UA_CRAWLER_CACHE__": over.get("ua_crawler_cache", "public, max-age=3600"),
           "__CKNAME__": over.get("cookie", "wave_k"),
           "__COOKIE_MAP__": "cookie_" + over.get("cookie", "wave_k"),
           "__CKAGE__": over.get("maxage", "43200"),
           "__CKSS__": over.get("samesite", "Strict"),
           "__LGRATE__": over.get("loginrate", "12"),
           "__REPO__": over.get("repo", "https://github.com/jacketmhr456as-rgb/UnboundWavee"),
           "__MAXCONN__": over.get("maxconn", "96"),
           "__KEEPALIVE__": over.get("keepalive", "180"),
           "__BROTLI__": over.get("brotli", ""),
           "__HOST_REDIRECT__": over.get("host_redirect",
               'set $wave_bad_host 0;\n'
               '  if ($host != "ci.example.com") { set $wave_bad_host 1; }\n'
               '  if ($host = "") { set $wave_bad_host 0; }\n'
               '  set $wave_keep 0;\n'
               '  if ($uri ~* "^(/($|\\?)|(/healthz|/assets/|/' + re.escape(over.get("sub", "link/e2338768e3c5")) + '/))") { set $wave_keep 1; }\n'
               '  if ($wave_keep = 1) { set $wave_bad_host 0; }\n'
               '  if ($wave_bad_host = 1) {\n'
               '    return 301 https://ci.example.com$request_uri;\n'
               '  }')}
    for k, p in zip(("CORE", "V", "M", "T", "U", "X", "S"), PATHS):
        rep[f"__P_{k}__"] = p
    # unknown placeholders are judged on the template itself, before values
    # are spliced in: a value that merely looks like __FOO__ is data, not a
    # placeholder (and a value naming a real placeholder must not re-expand)
    left = [x for x in re.findall(r"__[A-Z0-9_]+__", t) if x not in rep]
    if left:
        raise AssertionError(f"nginx template has unknown placeholders: {left}")
    t = re.sub(r"__[A-Z0-9_]+__", lambda m: rep.get(m.group(0), m.group(0)), t)
    return t


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/marzban.conf"
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(render())
    print("rendered ->", out)