"""UnboundWavee account service — thin HTTP layer.

Internal service on 127.0.0.1:8090, reached through nginx at /wave-api/.
It owns four things:
    account    safely change the admin's username / password
    qr         QR codes for the subscription page (rendered locally)
    resellers  the reseller panels (پنل‌های نمایندگی) with their limits
    gate       the limit gate in front of a few panel API calls

The logic lives in wave/api/account.py and wave/api/resellers.py; this file is
only the HTTP plumbing (handler, dispatch, jitter, startup).
"""
import json
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# make the wave package importable both in the container (/opt/wave/...) and in the repo
_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(os.path.dirname(_HERE))
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from wave.api.account import (DON_FILES, DONCFG_FILES, DON_FALLBACK, PANEL, DASH,  # noqa: E402
                              change_account, client_ip, qr_svg)
from wave.api.resellers import (StoreBroken, Unknown, agency_lock, burn_before, burn_commit,  # noqa: E402
                                gate_check, login_failed, normalize_path, login_keys, login_left,
                                login_ok, login_wait, rs_charge, rs_create, rs_delete,
                                rs_history, rs_list, rs_me, rs_update, rs_watch, who,
                                LOGIN_MAX, LOGIN_WINDOW)

HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding",
       "upgrade", "te", "trailer", "proxy-authorization", "proxy-authenticate"}


class H(BaseHTTPRequestHandler):
    timeout = 30          # a client that stalls mid-request is dropped, not held
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def static_page(self, files, ctype, fallback):
        """first readable file wins; never an error page"""
        b = None
        for f in files:
            try:
                d = open(f, "rb").read()
                if d and (not ctype.startswith("text/html") or b"</html>" in d):
                    b = d
                    break
            except Exception:
                pass
        b = b or fallback
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    # Response timing as a real service would show it: a small, slightly skewed pause
    # per answer. The distribution is log-normal (mostly fast, occasionally slower),
    # which is what a spreadsheet of real API latencies looks like — not a flat
    # uniform delay that a statistical check catches at once.
    JITTER_MEDIAN = float(os.environ.get("WAVE_API_JITTER_MS") or 55) / 1000.0
    JITTER_SIGMA = 0.45
    _bursty = int(os.environ.get("WAVE_API_BURSTY") or 6)   # every N-th answer gets a browser-like pause

    def _jitter(self):
        m = max(0.0, self.JITTER_MEDIAN)
        if m == 0:
            return
        d = min(0.6, m * math.exp(random.gauss(0, self.JITTER_SIGMA)))
        if random.random() < 0.04:                    # the occasional slow tail
            d += random.uniform(0.08, 0.22)
        # a real page load is a burst of quick answers followed by a pause while the
        # reader looks at the page. A perfectly even answer rate is the one pattern
        # a latency histogram never shows for a live site.
        if self._bursty > 0 and random.random() < 1.0 / self._bursty:
            d += random.uniform(0.35, 2.4)
        time.sleep(d)

    def _send_now(self, code, obj):
        """same response shape as send(), without the timing jitter"""
        b = json.dumps(obj if isinstance(obj, dict) else {"ok": False, "error": obj}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def send(self, code, obj):
        self._jitter()
        b = json.dumps(obj if isinstance(obj, dict) else {"ok": False, "error": obj}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self, limit=1048576):
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() not in ("", "identity"):
            # a chunked body would be read as empty here and forwarded empty:
            # the gate would check one request and the panel receive another.
            # nginx in front de-chunks, so this only fires on a direct hit.
            raise ValueError("chunked")
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > limit:
            raise ValueError("too_big")
        return self.rfile.read(n) if n else b""

    # ---------- transparent gate in front of a few panel API calls ----------
    def gate(self, method):
        path = normalize_path(self.path.partition("?")[0])
        # duplicate Authorization: headers.get() reads the first, the forwarded
        # dict would keep the last — gate and panel must never see different
        # credentials for the same request
        if len(self.headers.get_all("Authorization") or []) > 1:
            return self.send(400, {"detail": "bad request"})
        try:
            raw = self.body()
        except ValueError as e:
            if str(e) == "chunked":
                return self.send(411, {"detail": "content-length required"})
            return self.send(413, {"detail": "request too large"})
        auth = self.headers.get("Authorization") or ""
        is_login = path == "/api/admin/token" and method == "POST"
        lk = None
        if is_login:
            lk = login_keys(raw, self.client_ip())
            wait = login_wait(lk)
            if wait:
                return self.send_locked(wait)
        guard = None
        if method in ("POST", "PUT", "DELETE") and not is_login:
            try:
                r0 = reseller_gate_target(auth)
                if r0:
                    guard = agency_lock(r0[0])
                    guard.acquire()   # one write at a time per agency: no race past the limits
            except StoreBroken:
                return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
            except Exception as e:
                print(f"[gate] lock error: {e}", flush=True)
                return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        try:
            return self._gate(method, path, raw, auth, is_login, lk)
        finally:
            if guard:
                guard.release()

    def _gate(self, method, path, raw, auth, is_login, lk):
        want_ws = "websocket" in (self.headers.get("Upgrade") or "").lower()
        try:
            deny = gate_check(method, path, auth, raw, want_ws=want_ws)
        except StoreBroken:
            # fail closed for login too: a broken register must not wave a
            # disabled/expired reseller (or anyone) straight through to the panel
            deny = (503, "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید.")
        except Exception as e:
            print(f"[gate] check error: {e}", flush=True)
            deny = (503, "در حال حاضر امکان بررسی دسترسی وجود ندارد. چند لحظه دیگر دوباره امتحان کنید.")
        if deny:
            return self.send(deny[0], {"detail": deny[1]})
        burn = None
        try:
            burn = burn_before(method, path, auth)
        except Exception as e:
            print(f"[gate] burn error: {e}", flush=True)
            if not is_login and method in ("DELETE", "POST") and re.match(r"^/api/user/[^/]+(/reset|/active-next)?$", path):
                return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        hdr = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "accept-encoding"}   # plain body, never a gzip mismatch
        req = urllib.request.Request(PANEL + self.path, data=raw if raw else None, headers=hdr, method=method)
        try:
            r = urllib.request.urlopen(req, timeout=60)
            code, rh, rb = r.status, r.headers, r.read(33_554_433)
        except urllib.error.HTTPError as he:
            code, rh, rb = he.code, he.headers, he.read(33_554_433)
        except Exception as e:
            print(f"[gate] panel unreachable: {e}", flush=True)
            return self.send(502, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        if len(rb) > 33_554_432:      # unbounded read = a panel bug OOMs the gate
            return self.send(502, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        extra = {}
        if is_login and code == 401:
            login_failed(lk, self.client_ip())
            wait = login_wait(lk)
            if wait:
                return self.send_locked(wait)
            extra["X-Wave-Attempts-Left"] = str(login_left(lk))
        elif is_login and 200 <= code < 300:
            login_ok(lk)
        if 200 <= code < 300 and not is_login and method in ("POST", "PUT", "DELETE"):
            try:
                r1 = reseller_gate_target(auth)
                if r1:
                    m_ = re.match(r"^/api/user(?:/([^/]+))?(/reset|/revoke_sub)?$", path)
                    if m_:
                        uname = m_.group(1)
                        if not uname and method == "POST":
                            try:
                                uname = json.loads(raw.decode("utf-8") or "{}").get("username")
                            except Exception:
                                uname = "?"
                        act = {"POST": "user+", "PUT": "user~", "DELETE": "user-"}[method] if not m_.group(2) else "user" + m_.group(2).replace("/", ":")
                        from wave.api.resellers import rs_lock, rs_load, rs_log, rs_save
                        with rs_lock:
                            d_ = rs_load()
                            rs_log(d_, r1[0], r1[0], f"{act}{uname}")
                            rs_save(d_)
            except Exception as e:
                print(f"[gate] activity log error: {e}", flush=True)
        if 200 <= code < 300 and burn:
            for _try in range(3):
                try:
                    burn_commit(burn)
                    break
                except Exception as e:
                    print(f"[gate] burn commit error: {e}", flush=True)
                    time.sleep(0.3)
            else:
                return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        self.send_response(code)
        for k, v in rh.items():
            if k.lower() not in HOP and k.lower() not in ("date", "server"):
                self.send_header(k, v)
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(rb)))
        self.end_headers()
        self.wfile.write(rb)

    def send_locked(self, wait):
        """429 with the exact time left; the dashboard shows its lock screen from this"""
        b = json.dumps({"detail": f"به دلیل {LOGIN_MAX} تلاش ناموفق، ورود موقتاً قفل شد. {wait} ثانیه دیگر دوباره امتحان کنید.",
                        "locked": True, "retry_after": wait, "locked_until": int(time.time()) + wait, "max": LOGIN_MAX,
                        "window": LOGIN_WINDOW}, ensure_ascii=False).encode()
        self.send_response(429)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Retry-After", str(wait))
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def client_ip(self):
        return client_ip(self.headers, self.client_address[0])

    # ---------- reseller management (sudo only) + /me ----------
    def caller(self, sudo=True):
        try:
            w = who(self.headers.get("Authorization") or "")
        except Unknown:
            self.send(503, "access_check_unavailable")
            return None
        if not w:
            self.send(401, "login_required")
            return None
        if sudo and not w["is_sudo"]:
            self.send(403, "sudo_only")
            return None
        return w

    def resellers(self, method, path):
        tail = path.split("/resellers", 1)[1].strip("/")
        c = self.caller(True)
        if not c:
            return
        body = {}
        if method in ("POST", "PUT"):
            try:
                body = json.loads(self.body(65536).decode("utf-8") or "{}")
            except ValueError:
                return self.send(400, "bad_request")
            if not isinstance(body, dict):
                return self.send(400, "bad_request")
        if method == "GET" and not tail:
            return self.send(*rs_list(c))
        if method == "POST" and not tail:
            return self.send(*rs_create(c, body))
        parts = [urllib.parse.unquote(x) for x in tail.split("/")] if tail else []
        if len(parts) == 2 and parts[1] == "charge" and method == "POST":
            return self.send(*rs_charge(c, parts[0], body))
        if len(parts) == 2 and parts[1] == "history" and method == "GET":
            return self.send(*rs_history(parts[0]))
        if len(parts) != 1 and tail:
            return self.send(404, "not_found")
        if method == "PUT" and tail:
            return self.send(*rs_update(c, parts[0], body))
        if method == "DELETE" and tail:
            return self.send(*rs_delete(c, parts[0]))
        return self.send(404, "not_found")

    def dispatch(self, method):
        path, _, query = self.path.partition("?")
        try:
            if path.startswith("/api/"):
                return self.gate(method)
            p = path.rstrip("/")
            if method == "GET" and p.endswith("/donate-page"):
                return self.static_page(DON_FILES, "text/html; charset=utf-8", DON_FALLBACK)
            if method == "GET" and p.endswith("/donate-config.js"):
                return self.static_page(DONCFG_FILES, "application/javascript; charset=utf-8", b"/* donate config missing */")
            if method == "GET" and p.endswith("/healthz"):
                # deploy healthcheck: 200 only when the real panel answers (never
                # shows what the panel is). No artificial delay here: the probe has
                # a hard deadline and a slow health line reads as a dead container.
                try:
                    ok = urllib.request.urlopen(PANEL + DASH, timeout=2).status == 200
                except Exception:
                    ok = False
                self._send_now(200 if ok else 503, {"status": "ok" if ok else "starting"})
                return
            if method == "GET" and p.endswith("/health"):
                return self.send(200, {"ok": True})
            if method == "GET" and p.endswith("/qr"):
                # A QR is drawn for exactly the string it is asked for; it reveals
                # nothing the caller did not already have (the subscription link it
                # was handed). Requiring the panel cookie made the button silently
                # fail for every ordinary visitor, so the only real protection is
                # upstream: nginx forwards this path from the subscription page alone.
                d = urllib.parse.parse_qs(query).get("d", [""])[0]
                if not d or len(d) > 4096:
                    return self.send(204, {})
                return self.qr(d)
            if method == "POST" and p.endswith("/account"):
                return self.account()
            if method == "GET" and p.endswith("/lock-status"):
                # Only ever about the caller's own address. Asking about an arbitrary
                # username let an unauthenticated visitor map which accounts were
                # locked (and therefore which names existed) from the outside.
                keys = ["ip:" + self.client_ip()]
                w = login_wait(keys)
                return self.send(200, {"ok": True, "locked": w > 0, "retry_after": w,
                                       "locked_until": int(time.time()) + w if w else 0,
                                       "left": login_left(keys), "max": LOGIN_MAX, "window": LOGIN_WINDOW})
            if method == "GET" and (p.endswith("/operator-status") or p.endswith("/operator-metrics")):
                # operator counters (parts, RAM, restarts) are sudo-only: the
                # gate cookie alone is handed to every reseller, so serving the
                # file behind it told every agency how the box is doing
                c = self.caller(True)
                if not c:
                    return
                f = "/run/wave/status.json" if p.endswith("/operator-status") else "/run/wave/metrics.json"
                try:
                    data = json.load(open(f))
                except Exception:
                    return self.send(503, {"detail": "status unavailable"})
                return self.send(200, data)
            if method == "GET" and p.endswith("/me"):
                c = self.caller(False)
                return c and self.send(*rs_me(c))
            if "/resellers" in p:
                return self.resellers(method, p)
            return self.send(404, "not_found")
        except Exception as e:
            print(f"[wave-api] error: {e}", flush=True)
            try:
                self.send(500, "server_error")
            except Exception:
                pass

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_OPTIONS(self):
        self._send_now(404, {"detail": "not found"})

    def do_TRACE(self):
        self._send_now(404, {"detail": "not found"})

    def qr(self, data):
        b = qr_svg(data)
        if b is None:
            return self.send(404, "qr_unavailable")
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def account(self):
        ip = self.client_ip()
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send(400, "bad_request")
        if n <= 0 or n > 4096:
            return self.send(400, "bad_request")
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return self.send(400, "bad_request")
        if not isinstance(body, dict):
            return self.send(400, "bad_request")
        code, res = change_account(body, self.client_ip())
        self.send(code, res)


def reseller_gate_target(auth):
    """(name, meta) of the calling reseller, or None (kept local: the gate only
    needs the agency name for its per-agency write lock)."""
    from wave.api.resellers import reseller_of
    return reseller_of(auth)


class BoundedServer(ThreadingHTTPServer):
    """A fixed-size pool instead of a thread per request: the account service only
    ever talks to one panel, so a burst of requests must queue, not multiply."""
    daemon_threads = True
    request_queue_size = 128
    max_workers = int(os.environ.get("WAVE_API_WORKERS") or 16)
    allow_reuse_address = True

    def __init__(self, *a, **kw):
        self._pool = threading.BoundedSemaphore(self.max_workers)
        super().__init__(*a, **kw)

    def process_request(self, request, client_address):
        self._pool.acquire()
        try:
            super().process_request(request, client_address)
        except Exception:
            self._pool.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._pool.release()


def main():
    print("[account] service ready on 127.0.0.1:8090 "
          f"({BoundedServer.max_workers} workers, account, qr, resellers, gate)", flush=True)
    threading.Thread(target=rs_watch, daemon=True).start()
    BoundedServer(("127.0.0.1", 8090), H).serve_forever()


if __name__ == "__main__":
    main()