"""Account service — the parts that change an account or enforce limits.

Split out of the old single-file service so each concern can be read alone:
    account()   rename / re-password the admin in ONE transaction
    reseller_*  the reseller panels (پنل‌های نمایندگی) and their limits
    qr_svg      QR codes for the subscription page (no external service)
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from wave.config import panel_domain, wave_env

PANEL = "http://127.0.0.1:8000"
# boot.sh exports DASHBOARD_PATH itself (the secret panel path); wave_env()
# would look for WAVE_DASHBOARD_PATH and never see it, so healthz asked the
# panel for /dashboard/ and got 404 forever.
DASH = (os.environ.get("DASHBOARD_PATH") or wave_env("DASHBOARD_PATH") or "/dashboard/").rstrip("/") + "/"
SYSTEM = "wave-system"
USER_RE = re.compile(r"^[A-Za-z0-9_.@-]{3,32}$")
MIN_PASSWORD = 8          # one policy for the whole service: admin, reseller and account changes
MAX_PASSWORD_BYTES = 72   # bcrypt's limit


def password_problem(pw):
    """None when the password is acceptable, else the error code shown to the user.

    One rule for every entry point (first admin, reseller create/edit, account
    change): at least MIN_PASSWORD characters, no more than bcrypt accepts, and
    not just whitespace. Keeping it in one place means no path can lag behind.
    """
    pw = str(pw or "")
    if not pw:
        return "password_required"
    if len(pw.strip()) < MIN_PASSWORD or len(pw) < MIN_PASSWORD:
        return "password_too_short"
    if len(pw.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return "password_too_long"
    if pw.strip() != pw:
        return "password_no_spaces"     # leading/trailing spaces get lost when typed on a phone
    return None
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

# Donation page backup (used only if nginx can't read the file itself)
DON_FILES = ("/opt/unboundwave/donate.html", "/opt/unboundwave/donate.golden.html")
DONCFG_FILES = ("/opt/unboundwave/donate-config.js", "/opt/unboundwave/donate-config.golden.js")
DON_FALLBACK = ('<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>حمایت مالی</title><body style="font-family:Tahoma,sans-serif;background:#1a202c;color:#e2e8f0;text-align:center;padding:40px 16px">'
                '<h2>💎 حمایت مالی</h2><p>صفحه در حال بازسازی است، چند ثانیه دیگر دوباره باز کنید.</p>'
                '<p><a style="color:#9f7aea" href="/donate/">دوباره</a> · <a style="color:#9f7aea" href="javascript:history.back()">بازگشت</a></p></body></html>').encode()

try:
    import segno  # QR codes for the subscription page
except Exception:
    segno = None


def clean_domain(v):
    """'https://Panel.Example.com/agent/' -> 'panel.example.com' ('' = this panel's own address)"""
    v = str(v or "").strip().lower()
    v = re.sub(r"^[a-z]+://", "", v).split("/")[0].split("?")[0].split("#")[0].strip().rstrip(".")
    if v.count(":") == 1:                       # host:443 -> host (a port is never needed on a web edge)
        h, _, pt = v.partition(":")
        if pt.isdigit():
            v = h
    if v and not DOMAIN_RE.match(v):
        raise ValueError("bad_domain")
    return v


def panel_domains():
    """every address this service answers on (platform domain, custom domain, extra mirrors)"""
    out = [panel_domain(), os.environ.get("RAILWAY_PUBLIC_DOMAIN", "")]
    out += [x for x in re.split(r"[\s,]+", wave_env("EXTRA_DOMAINS", "")) if x]
    res = []
    for d in out:
        try:
            d = clean_domain(d)
        except ValueError:
            continue
        if d and d not in res:
            res.append(d)
    return res


class PanelDown(Exception):
    pass


def panel_login(username, password):
    data = urllib.parse.urlencode({"username": username, "password": password, "grant_type": "password"}).encode()
    try:
        r = urllib.request.urlopen(urllib.request.Request(PANEL + "/api/admin/token", data=data), timeout=10)
        return json.loads(r.read()).get("access_token")
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403, 422):
            return None
        raise PanelDown()          # 5xx = panel trouble, never counted as a wrong password
    except Exception:
        raise PanelDown()


def client_ip(headers, peer):
    """The real visitor address.

    nginx rebuilds it (see /etc/nginx/client-ip.inc): X-Wave-Remote carries the
    address resolved from the trusted edge ranges, or the peer that really
    connected when no edge is in front. Inbound X-Forwarded-For / X-Real-IP are
    never read here — a visitor must not be able to fake an identity and dodge
    the per-IP login lock. The old header names are honoured only when the
    rebuilt value is absent (an install upgraded in the middle of a request).
    """
    remote = (headers.get("X-Wave-Remote") or headers.get("X-Aizen-Remote") or "").strip()
    return remote or (peer or "?").strip() or "?"


# --- brute-force protection for the account endpoint ---
_fails, _lock = {}, threading.Lock()


def blocked(key):
    with _lock:
        f = [t for t in _fails.get(key, []) if time.time() - t < 300]
        _fails[key] = f
        return len(f) >= (50 if key.startswith("global:") else 5)


def failed(key):
    with _lock:
        now = time.time()
        if len(_fails) > 5000:      # never grows without limit
            for k in [k for k, v in _fails.items() if not v or now - v[-1] >= 300]:
                _fails.pop(k, None)
        _fails.setdefault(key, []).append(now)


class _RenameAbort(Exception):
    pass


def _restore_register(before):
    """put the reseller register back after a rename that did not commit"""
    if before is None:
        return
    try:
        from wave.api.resellers import rs_lock, rs_save
        with rs_lock:
            rs_save(before)
    except Exception as e:
        print(f"[account] register restore failed: {e}", flush=True)


def change_account(body, ip="?"):
    """Rename / re-password the admin safely:
       1) checks the CURRENT username + password with the panel itself
       2) validates the new values (clear errors, nothing half-done)
       3) renames + re-hashes in ONE database transaction (the admin keeps all its users)
       4) logs in with the new values and returns a fresh token -> the user is never kicked out
       Returns (status, payload-or-error-code)."""
    from passlib.context import CryptContext
    import sys
    sys.path.insert(0, "/code")
    from app.db import GetDB
    from app.db.models import Admin
    pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

    cu = str(body.get("current_username", "")).strip()
    cp = str(body.get("current_password", ""))
    nu = str(body.get("new_username", "")).strip() or cu
    np = str(body.get("new_password", ""))
    if not cu or not cp:
        return 400, "current_required"
    key = cu.lower() + "@" + str(ip)
    if blocked(key) or blocked("global:" + cu.lower()):
        return 429, "too_many"
    if cu == SYSTEM or nu == SYSTEM:
        return 403, "reserved"
    try:
        ok_login = panel_login(cu, cp)
    except PanelDown:
        return 503, "network"
    if not ok_login:
        failed(key)
        failed("global:" + cu.lower())   # distributed guessing hits a ceiling too
        return 401, "wrong_current"
    # A reseller whose panel is disabled or expired must not be able to mint a fresh
    # token by changing its own password: that path skipped the gate entirely. The
    # register is the authority, the same one the gate reads.
    try:
        from wave.api.resellers import rs_load, rs_meta, rs_state
        reg = rs_load()
        if cu in reg:
            st = rs_state(rs_meta(reg, cu))
            if st != "active":
                return 403, "reseller_" + st
    except Exception as e:
        # FAIL CLOSED. A register that cannot be read must not be read as "this
        # caller is the owner": the check exists precisely to stop a disabled or
        # expired reseller from minting a fresh token, and an exception here used to
        # wave the request through.
        print(f"[account] register unreadable, refusing the change: {e}", flush=True)
        return 503, "network"
    if not USER_RE.match(nu):
        return 400, "bad_username"
    _pw = password_problem(np)
    if _pw:
        return 400, _pw
    # A renamed reseller keeps its limits: the register record moves FIRST and
    # a failure there aborts the rename. Moving it after the database commit
    # (and swallowing the error) left the new name unregistered, so the gate
    # adopted it with default limits — a rename quietly reset the quota.
    reg_before = None
    _rename_lock = None
    if nu != cu:
        # hold the register lock across move+commit so the gate cannot adopt
        # the old name with default limits in between
        from wave.api.resellers import rs_lock as _rl
        _rename_lock = _rl
        _rename_lock.acquire()
        try:
            from wave.api.resellers import rs_lock, rs_load, rs_save
            with rs_lock:
                d = rs_load()
                if cu in d:
                    reg_before = json.loads(json.dumps(d))
                    d[nu] = d.pop(cu)
                    rs_save(d)
        except Exception as e:
            print(f"[account] reseller rename refused, register not moved: {e}", flush=True)
            return 503, "network"
    try:
        with GetDB() as db:
            a = db.query(Admin).filter(Admin.username == cu).first()
            if a is None:
                raise _RenameAbort(404, "not_found")
            if nu != cu and db.query(Admin).filter(Admin.username == nu).first() is not None:
                raise _RenameAbort(409, "username_taken")
            try:
                a.username = nu
                a.hashed_password = pwd.hash(np)      # role is NOT touched: a reseller stays a reseller
                if hasattr(a, "password_reset_at"):
                    a.password_reset_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
                db.commit()
            except _RenameAbort:
                raise
            except Exception:
                db.rollback()
                raise
    except _RenameAbort as e:
        _restore_register(reg_before)
        if _rename_lock:
            _rename_lock.release()
        return e.args
    except Exception:
        _restore_register(reg_before)
        if _rename_lock:
            _rename_lock.release()
        raise
    if _rename_lock:
        _rename_lock.release()
    tok = None
    for _ in range(3):
        try:
            tok = panel_login(nu, np)
        except PanelDown:
            tok = None
        if tok:
            break
        time.sleep(0.5)
    try:
        from wave.api.resellers import who_cache_clear
        who_cache_clear()   # old tokens must not stay valid in the gate cache
    except Exception:
        pass
    print(f"[account] admin '{cu}' -> '{nu}' updated", flush=True)
    return 200, {"ok": True, "username": nu, "access_token": tok}


def qr_svg(data):
    """QR code for a subscription link, rendered locally (no external site)."""
    if segno is None or not data or len(data) > 3000:
        return None
    try:
        import io
        buf = io.BytesIO()
        segno.make(data, error="m").save(buf, kind="svg", scale=8, border=2, dark="#111111", light="#ffffff")
        return buf.getvalue()
    except Exception:
        return None