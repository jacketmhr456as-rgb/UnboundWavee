"""Page-view beacon — the small, ordinary signal a product site actually emits.

Every product site worth the name reports *something* about its visitors. A site
that ships a "how is it doing" dashboard, a stats band and an analytics-looking
footer, but emits no beacon at all, is doing something no real product does.

This module supplies the smallest honest version of that:

  * `POST /api/v1/events` answers 204 and nothing else — it stores no body, no
    address and no identifier (there is nothing to store it in: the route is a
    `return` in nginx, not a proxy to an upstream)
  * `site.js` sends at most one beacon per page view, and only when the browser
    allows it (`navigator.sendBeacon` / `fetch keepalive`)
  * the endpoint answers exactly like an ordinary analytics pixel: no CORS
    preflight, no cookies, `Cache-Control: no-store`, and a 204 body-less reply

Deliberately NOT included: visitor identifiers, cookies, cohorts, a stored
event log, or a third-party destination. A fake beacon that shipped real
telemetry would turn a decoy into a data collector, which is the one thing this
project must not become.
"""
import json
import re
import secrets

# The beacon path is per-deploy like every other path, so the endpoint does not
# become a fixed string a scanner can match across installs.
PREFIXES = ("/api/v1/events", "/api/v1/metrics", "/api/v1/collect", "/api/v2/events",
            "/api/v1/beacon", "/api/v1/signals", "/api/v2/collect")

# size ceiling of an accepted beacon body (a real pixel posts well under this)
MAX_BODY = 2048


def path(seed=None):
    """The per-deploy beacon path (always a plain, ordinary API route)."""
    r = secrets.SystemRandom() if seed is None else None
    if r is not None:
        return r.choice(PREFIXES)
    import hashlib
    i = int(hashlib.sha256(str(seed).encode()).hexdigest()[:8], 16) % len(PREFIXES)
    return PREFIXES[i]


def fresh(seed=None):
    """Stored form: {"beacon": {"path": ..., "max_body": ...}}."""
    return {"path": path(seed), "max_body": MAX_BODY}


def snippet(beacon_path):
    """The JS the generated site carries.

    One call per page view, after `load`, via `sendBeacon` when available and a
    `keepalive` fetch otherwise. It carries a timestamp and the page path — the
    two fields a real analytics pixel sends — and nothing that could identify a
    visitor.
    """
    if not re.fullmatch(r"/api/v[12]/[a-z]{3,12}", str(beacon_path or "")):
        beacon_path = PREFIXES[0]   # never interpolate an unvalidated path into JS
    bp = json.dumps(beacon_path)
    return (
        "(function(){"
        "try{"
        "var S=window.__pw;"
        "if(S){return;}"
        "window.__pw=1;"
        "function go(){"
        "try{"
        "var b=new Blob([JSON.stringify({p:location.pathname,t:Date.now()})],{type:'application/json'});"
        "if(navigator.sendBeacon&&navigator.sendBeacon(" + bp + ",b)){return;}"
        "fetch(" + bp + ",{method:'POST',body:b,keepalive:true,headers:{'Content-Type':'application/json'}}).catch(function(){});"
        "}catch(e){}"
        "}"
        "if(document.readyState==='complete'){setTimeout(go,1);}"
        "else{addEventListener('load',function(){setTimeout(go,1);});}"
        "}catch(e){}"
        "})();"
    )