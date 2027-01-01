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
import os
import re
import select
import socket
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
from wave.api.resellers import (MSG, StoreBroken, Unknown, agency_lock, burn_before, burn_commit,  # noqa: E402
                                gate_check, login_block_state, login_failed, normalize_path,
                                login_keys, login_left, login_ok, login_wait, rs_charge,
                                rs_create, rs_delete, rs_history, rs_list, rs_me, rs_update,
                                rs_watch, who, LOGIN_MAX, LOGIN_WINDOW)
from wave import timing as _timing  # noqa: E402

HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding",
       "upgrade", "te", "trailer", "proxy-authorization", "proxy-authenticate"}
# headers that exist only between nginx and this service: the panel must never
# see the gate cookie (it is this install's console key) or the trusted
# client-address headers, and a panel log must never be able to leak them
_INTERNAL_HDRS = {"x-wave-remote", "x-wave-real", "x-wave-xff", "x-wave-key"}
_GATE_COOKIES = {"wave_k", "wave_session", "wave_auth", "wave_gate", "wave_access",
                 os.environ.get("WAVE_COOKIE_NAME") or "wave_k"}


def _env_num(name, default, lo, hi, cast):
    try:
        v = cast(os.environ.get(name) or default)
        if v != v:              # NaN clamped to the ceiling, not the default
            return default
        return max(lo, min(hi, v))
    except (TypeError, ValueError):
        return default          # a typo in the env must not crash-loop the gate


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None             # a proxy returns the panel's redirect, never follows it


# The panel is on loopback: never through an env proxy (it would see the
# Authorization/Cookie headers), and never follow its redirects (urllib
# would re-send those headers to whatever host Location names).
_PANEL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _strip_gate_cookie(value):
    keep = [c.strip() for c in str(value).split(";")
            if c.strip() and c.strip().split("=", 1)[0].strip() not in _GATE_COOKIES]
    return "; ".join(keep)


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
                with open(f, "rb") as fh:
                    d = fh.read()
                if d and (not ctype.startswith("text/html") or b"</html>" in d):
                    b = d
                    break
            except Exception:
                pass
        b = b or fallback
        self._responded = True
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self._close_hdr()
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(b)

    # Response timing as a real service would show it: a small, slightly skewed pause
    # per answer. The distribution is log-normal (mostly fast, occasionally slower),
    # which is what a spreadsheet of real API latencies looks like — not a flat
    # uniform delay that a statistical check catches at once.
    # Response timing lives in wave/timing.py: a log-normal per-answer pause
    # (mostly fast, a thin slow tail) plus a burst/quiet rhythm — a page load
    # is a handful of quick answers, then the reader looks at the page and the
    # server goes quiet for a few seconds. One shared Timing instance per
    # process keeps the burst counter coherent across threads.
    JITTER_MEDIAN = _env_num("WAVE_API_JITTER_MS", 55, 0, 5000, float) / 1000.0
    JITTER_SIGMA = 0.45
    _bursty = _env_num("WAVE_API_BURSTY", 6, 1, 1000, int)   # every N-th answer gets a browser-like pause

    def _jitter(self):
        _timing.default().sleep()

    def _unread_body(self):
        """a request body nobody consumed: reusing this connection would parse
        the leftover bytes as the next request line and desync the stream"""
        if getattr(self, "_body_read", False):
            return False
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() not in ("", "identity"):
            return True
        try:
            return int(self.headers.get("Content-Length") or 0) > 0
        except (TypeError, ValueError):
            return True

    def _close_hdr(self):
        if self._unread_body():
            self.close_connection = True
        if self.close_connection:
            self.send_header("Connection", "close")

    def _send_now(self, code, obj):
        """same response shape as send(), without the timing jitter"""
        self._responded = True
        b = b"" if code in (204, 304) or getattr(self, "command", "") == "HEAD" else json.dumps(
            obj if isinstance(obj, dict) else {"ok": False, "error": obj}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self._close_hdr()
        self.end_headers()
        if b:
            self.wfile.write(b)

    def send(self, code, obj):
        self._jitter()
        self._responded = True
        b = b"" if code in (204, 304) or getattr(self, "command", "") == "HEAD" else json.dumps(
            obj if isinstance(obj, dict) else {"ok": False, "error": obj}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(b)))
        self._close_hdr()
        self.end_headers()
        if b:
            self.wfile.write(b)

    def body(self, limit=1048576):
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() not in ("", "identity"):
            # a chunked body would be read as empty here and forwarded empty:
            # the gate would check one request and the panel receive another.
            # nginx in front de-chunks, so this only fires on a direct hit.
            raise ValueError("chunked")
        if len(self.headers.get_all("Content-Length") or []) > 1:
            raise ValueError("bad_length")   # gate and panel must agree on the body size
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ValueError("bad_length")
        if n < 0 or n > limit:
            raise ValueError("too_big")
        raw = self.rfile.read(n) if n else b""
        self._body_read = len(raw) == n
        if len(raw) != n:
            raise ValueError("truncated")   # never judge/forward half a request
        return raw

    # ---------- transparent gate in front of a few panel API calls ----------
    def gate(self, method):
        path = normalize_path(self.path.partition("?")[0])
        # duplicate Authorization: headers.get() reads the first, the forwarded
        # dict would keep the last — gate and panel must never see different
        # credentials for the same request
        if len(self.headers.get_all("Authorization") or []) > 1:
            return self.send(400, {"detail": "bad request"})
        if len(self.headers.get_all("Content-Type") or []) > 1:
            # gate reads the first, the forwarded dict would keep the last:
            # the login form check must judge the type the panel will read
            return self.send(400, {"detail": "bad request"})
        try:
            raw = self.body()
        except ValueError as e:
            if str(e) == "chunked":
                return self.send(411, {"detail": "content-length required"})
            if str(e) in ("bad_length", "truncated"):
                return self.send(400, {"detail": "bad request"})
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
        if method in ("POST", "PUT", "DELETE", "PATCH") and not is_login:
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
            deny = gate_check(method, path, auth, raw, want_ws=want_ws,
                              content_type=self.headers.get("Content-Type") or "")
        except StoreBroken:
            # fail closed for login too: a broken register must not wave a
            # disabled/expired reseller (or anyone) straight through to the panel
            deny = (503, "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید.")
        except Exception as e:
            print(f"[gate] check error: {e}", flush=True)
            deny = (503, "در حال حاضر امکان بررسی دسترسی وجود ندارد. چند لحظه دیگر دوباره امتحان کنید.")
        if deny:
            return self.send(deny[0], {"detail": deny[1]})
        if want_ws and method == "GET":
            return self._ws_relay(raw)
        burn = None
        try:
            burn = burn_before(method, path, auth)
        except Exception as e:
            print(f"[gate] burn error: {e}", flush=True)
            if not is_login and method in ("DELETE", "POST") and re.match(r"^/api/user/[^/]+(/reset|/active-next)?$", path):
                return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        hdr = {}
        for k, v in self.headers.items():
            hk = k.lower()   # NOT lk: that is the login-lock keys, shadowing it broke lockout
            if hk in HOP or hk == "accept-encoding" or hk in _INTERNAL_HDRS or hk.startswith("proxy-"):
                continue
            if hk == "cookie":
                v = _strip_gate_cookie(v)
                if not v:
                    continue
            hdr[k] = v
        req = urllib.request.Request(PANEL + self.path, data=raw if raw else None, headers=hdr, method=method)
        try:
            with _PANEL_OPENER.open(req, timeout=60) as r:
                code, rh, rb = r.status, r.headers, r.read(33_554_433)
        except urllib.error.HTTPError as he:
            code, rh, rb = he.code, he.headers, he.read(33_554_433)
            he.close()
        except Exception as e:
            print(f"[gate] panel unreachable: {e}", flush=True)
            return self.send(502, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        if len(rb) > 33_554_432:      # unbounded read = a panel bug OOMs the gate
            return self.send(502, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        if is_login and 200 <= code < 300:
            # The register was checked before forwarding, but the panel takes
            # a bcrypt verify to answer: a disable/expire landing in between
            # set killed=True and a strict session kill one second ahead of
            # THEN — a token minted after that second compared newer and
            # stayed live, and the watcher never re-kills a killed panel.
            # Re-check before handing the token over (account change does the
            # same). A disable landing after this check still kills the
            # token: its strict kill is ahead of the token's issue second.
            try:
                _names = urllib.parse.parse_qs(raw.decode("utf-8", "ignore")).get("username", [""])
                _st = login_block_state(_names[0]) if len(_names) == 1 else "disabled"
            except Exception as e:
                print(f"[gate] login re-check failed, withholding token: {e}", flush=True)
                return self.send(503, {"detail": MSG["unknown"]})
            if _st:
                return self.send(403, {"detail": MSG[_st]})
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
                    m_ = re.match(r"^/api/user(?:/([^/]+))?(/reset|/revoke_sub|/active-next)?$", path)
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
        if code in (204, 304) or method == "HEAD":
            rb = b""          # a body here desyncs the next response on this connection
        self._responded = True
        self.send_response(code)
        for k, v in rh.items():
            if k.lower() not in HOP and k.lower() not in ("date", "server"):
                self.send_header(k, v)
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(rb)))
        self._close_hdr()
        self.end_headers()
        if rb:
            self.wfile.write(rb)

    _ws_sem = threading.BoundedSemaphore(32)

    def _ws_relay(self, raw):
        """Dashboard live-logs websocket, relayed raw to the panel.

        This used to fall through to the urllib forward below: Connection was
        stripped as a hop header, so the upgrade could never complete, and
        each attempt held a pool worker for the full 60s panel timeout. A
        panel refresh opening log sockets could exhaust the 16 workers and
        every other API call (health included) queued behind them — the
        gate looked down and nginx served its fallback page. The relay runs
        in its own capped thread; the pool worker is released at once. The
        panel still authenticates the socket itself (token in the query)."""
        if raw or any(c in self.path for c in " \t\r\n") or any(
                "\r" in k or "\n" in k or "\r" in v or "\n" in v
                for k, v in self.headers.items()):
            # headers are re-serialised raw below: a folded value carrying
            # CRLF must not smuggle extra header lines to the panel
            return self.send(400, {"detail": "bad request"})
        if not self._ws_sem.acquire(blocking=False):
            return self.send(503, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
        upstream = None
        try:
            upstream = socket.create_connection(("127.0.0.1", 8000), timeout=10)
            lines = [f"GET {self.path} HTTP/1.1"]
            for k, v in self.headers.items():
                hk = k.lower()
                if hk in ("content-length", "transfer-encoding", "keep-alive", "te", "trailer",
                          "content-encoding") or hk in _INTERNAL_HDRS or hk.startswith("proxy-"):
                    continue
                if hk == "cookie":
                    v = _strip_gate_cookie(v)
                    if not v:
                        continue
                lines.append(f"{k}: {v}")
            upstream.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace"))
            client = self.connection.dup()
            # ThreadingMixIn.shutdown_request() would shutdown(SHUT_WR) the
            # original socket, FIN-ing the dup too: mark it detached so the
            # server only close()es its fd and the relay keeps the connection
            detached = getattr(self.server, "_detached", None)
            if detached is not None:
                detached[id(self.connection)] = self.connection
            client.settimeout(3600)
            upstream.settimeout(3600)
            self.close_connection = True
            self._responded = True
            threading.Thread(target=_relay_ws, args=(client, upstream, self._ws_sem), daemon=True).start()
        except Exception as e:
            print(f"[gate] websocket relay failed: {e}", flush=True)
            self._ws_sem.release()
            if upstream is not None:
                try:
                    upstream.close()
                except Exception:
                    pass
            return self.send(502, {"detail": "پنل موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})

    def send_locked(self, wait):
        """429 with the exact time left; the dashboard shows its lock screen from this"""
        b = json.dumps({"detail": f"به دلیل {LOGIN_MAX} تلاش ناموفق، ورود موقتاً قفل شد. {wait} ثانیه دیگر دوباره امتحان کنید.",
                        "locked": True, "retry_after": wait, "locked_until": int(time.time()) + wait, "max": LOGIN_MAX,
                        "window": LOGIN_WINDOW}, ensure_ascii=False).encode()
        self._responded = True
        self.send_response(429)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Retry-After", str(wait))
        self.send_header("Content-Length", str(len(b)))
        self._close_hdr()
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
            except (ValueError, RecursionError):   # deeply nested JSON is a 400, not a 500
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
            if method in ("GET", "HEAD") and p.endswith("/healthz"):
                # deploy healthcheck: 200 only when the real panel answers (never
                # shows what the panel is). No artificial delay here: the probe has
                # a hard deadline and a slow health line reads as a dead container.
                try:
                    with _PANEL_OPENER.open(PANEL + DASH, timeout=2) as r:
                        ok = r.status == 200
                except Exception:
                    ok = False
                self.close_connection = True
                self._send_now(200 if ok else 503, {"status": "ok" if ok else "starting"})
                return
            if method in ("GET", "HEAD") and p.endswith("/health"):
                self.close_connection = True
                return self._send_now(200, {"ok": True})   # health line: no jitter, like healthz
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
                    with open(f) as fh:
                        data = json.load(fh)
                except Exception:
                    return self.send(503, {"detail": "status unavailable"})
                return self.send(200, data)
            if method == "GET" and p.endswith("/me"):
                c = self.caller(False)
                if not c:
                    return
                try:
                    return self.send(*rs_me(c))
                except StoreBroken:
                    return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
            if "/resellers" in p:
                try:
                    return self.resellers(method, p)
                except StoreBroken:
                    return self.send(503, {"detail": "اطلاعات نمایندگی موقتاً در دسترس نیست. چند لحظه دیگر دوباره امتحان کنید."})
            return self.send(404, "not_found")
        except Exception as e:
            print(f"[wave-api] error: {e}", flush=True)
            if getattr(self, "_responded", False):
                self.close_connection = True   # a second status line would desync the stream
                return
            try:
                self.send(500, "server_error")
            except Exception:
                pass

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("HEAD")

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
        self._responded = True
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("Content-Length", str(len(b)))
        self._close_hdr()
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(b)

    def account(self):
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() not in ("", "identity"):
            return self.send(411, "bad_request")
        if len(self.headers.get_all("Content-Length") or []) > 1:
            return self.send(400, "bad_request")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send(400, "bad_request")
        if n <= 0 or n > 4096:
            return self.send(400, "bad_request")
        raw = self.rfile.read(n)
        self._body_read = len(raw) == n
        if len(raw) != n:
            return self.send(400, "bad_request")   # never act on half a request
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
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


def _relay_ws(client, upstream, sem):
    """bidirectional pump for one relayed websocket; 1h idle cap matches nginx"""
    try:
        socks = [client, upstream]
        while True:
            ready, _, _ = select.select(socks, [], [], 3600)
            if not ready:
                break
            for src in ready:
                data = src.recv(65536)
                if not data:
                    return
                (upstream if src is client else client).sendall(data)
    except Exception:
        pass
    finally:
        for sk in (client, upstream):
            try:
                sk.close()
            except Exception:
                pass
        sem.release()


def _is_health(request):
    """peek (without consuming) whether this connection is the health line"""
    try:
        # brief wait for the request line: accept() returns as soon as the
        # connection lands, often before the probe's GET does, and a zero
        # timeout then queued the health line behind the saturated pool
        if not select.select([request], [], [], 0.1)[0]:
            return False
        data = request.recv(1024, socket.MSG_PEEK | getattr(socket, "MSG_DONTWAIT", 0))
    except Exception:
        return False
    parts = data.split(b"\r\n", 1)[0].split()
    return len(parts) >= 2 and parts[0] == b"GET" and \
        parts[1].split(b"?")[0].rstrip(b"/") in (b"/wave-api/healthz", b"/wave-api/health", b"/healthz", b"/health")


class BoundedServer(ThreadingHTTPServer):
    """A fixed-size pool instead of a thread per request: the account service only
    ever talks to one panel, so a burst of requests must queue, not multiply.

    The accept loop itself never waits for a worker. It used to block in
    process_request on the pool semaphore, so once 16 slow calls were in
    flight (a panel refresh fires more than that, plus log websockets) even
    the health line could not be accepted: nginx timed it out, the container
    read as dead, and the panel refresh landed on the fallback site. Now
    excess work queues in waiter threads up to a cap and then fails fast
    (nginx answers its gate-down JSON), and health bypasses the pool."""
    daemon_threads = True
    request_queue_size = 128
    max_workers = _env_num("WAVE_API_WORKERS", 16, 1, 64, int)
    allow_reuse_address = True

    def __init__(self, *a, **kw):
        self._pool = threading.BoundedSemaphore(self.max_workers)
        self._slots = threading.BoundedSemaphore(self.max_workers + 64)
        self._health_sem = threading.BoundedSemaphore(8)
        self._bypass = {}          # id(socket) -> socket (held, so the id cannot be reused)
        self._detached = {}        # websocket sockets handed to a relay thread
        super().__init__(*a, **kw)

    def process_request(self, request, client_address):
        if _is_health(request):
            if not self._health_sem.acquire(blocking=False):
                request.close()
                return
            self._bypass[id(request)] = request
            try:
                super().process_request(request, client_address)
            except Exception:
                self._bypass.pop(id(request), None)
                self._health_sem.release()
                raise
            return
        if not self._slots.acquire(blocking=False):
            try:
                request.close()    # fail fast instead of hanging behind the pool
            except Exception:
                pass
            return
        threading.Thread(target=self._queued, args=(request, client_address), daemon=True).start()

    def _queued(self, request, client_address):
        self._pool.acquire()
        try:
            super().process_request(request, client_address)
        except Exception:
            self._pool.release()
            self._slots.release()
            try:
                request.close()
            except Exception:
                pass

    def shutdown_request(self, request):
        if self._detached.pop(id(request), None) is not None:
            request.close()        # no shutdown(): the relay's dup owns the connection now
            return
        super().shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            if self._bypass.pop(id(request), None) is not None:
                self._health_sem.release()
            else:
                self._pool.release()
                self._slots.release()


def main():
    print("[account] service ready on 127.0.0.1:8090 "
          f"({BoundedServer.max_workers} workers, account, qr, resellers, gate)", flush=True)
    threading.Thread(target=rs_watch, daemon=True).start()
    BoundedServer(("127.0.0.1", 8090), H).serve_forever()


if __name__ == "__main__":
    main()