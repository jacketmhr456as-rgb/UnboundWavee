"""Reseller panels (پنل‌های نمایندگی) and the limit gate in front of the panel API.

A reseller is a normal (non-sudo) admin: same panel, same login page, sees ONLY
its own users. Limits are enforced here, in front of the panel API (nginx sends
the few write calls through the account service):
    max_users  - how many users it may have            (0 = unlimited)
    quota      - total data it may sell, in bytes       (0 = unlimited)
                 charge = sum(max(limit, used)) of its users + traffic of
                 deleted/reset users ("burned")
    expire     - unix time the reseller panel stops     (0 = never)
    enabled    - off = cannot log in, sessions are closed at once
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from wave.config import wave_env

RS_FILE = wave_env("DATA_DIR", "/var/lib/marzban") + "/wave_resellers.json"
rs_lock = threading.RLock()
GB = 1073741824
PANEL = "http://127.0.0.1:8000"
SYSTEM = "wave-system"
MIN_CAPACITY = 10


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


# loopback panel: never through an env proxy (the bearer token would transit
# it) and never follow a redirect away from the panel (urllib would re-send
# the Authorization header to whatever host Location names). who() used the
# default opener, unlike every other panel caller in this service.
_PANEL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class StoreBroken(Exception):
    pass


def _db():
    import sys
    sys.path.insert(0, "/code")
    from app.db import GetDB
    from app.db.models import Admin, User
    return GetDB, Admin, User


def rs_load():
    """agency data; a corrupt file is NEVER treated as empty (that would erase
    every agency on the next save). Main file first, backup copy as fallback."""
    for path in (RS_FILE, RS_FILE + ".bak"):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except FileNotFoundError:
            continue
        except Exception:
            print(f"[reseller] {path} is unreadable, trying the backup copy", flush=True)
            continue
        if isinstance(d, dict) and all(isinstance(v, dict) for v in d.values()):
            if path != RS_FILE:
                print("[reseller] restored agency data from the backup copy", flush=True)
            return d
    if os.path.exists(RS_FILE) or os.path.exists(RS_FILE + ".bak"):
        raise StoreBroken("agency data unreadable")
    return {}


def rs_save(d):
    """atomic write of the data file AND of an identical backup copy.

    The backup is written FIRST and the main file last: the main file is the
    commit point. Writing main first meant a failure on the backup raised
    after the change was already committed, so a caller retrying (the gate
    retries a burn commit) applied the same charge/burn a second time."""
    body = json.dumps(d, ensure_ascii=False, indent=1)
    # write_private: random O_EXCL tmp at 0600 from the first byte. The old
    # predictable "<path>.tmp.<pid>.<tid>" name with O_TRUNC followed a
    # pre-planted symlink in the data dir and wrote through it.
    from wave.crypto import write_private
    for path in (RS_FILE + ".bak", RS_FILE):
        write_private(path, body, 0o600)
    try:                                    # make the renames themselves durable
        dfd = os.open(os.path.dirname(RS_FILE) or ".", os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def rs_meta(d, name):
    m = d.get(name) or {}
    if not isinstance(m, dict):
        raise StoreBroken("agency record is not an object")

    def num(k):
        v = m.get(k)
        if v is None:
            return 0
        # a corrupt limit must fail CLOSED: int("abc") used to raise a bare
        # ValueError (500s), a negative burned quietly refunded quota, and
        # enabled=0/"false" read as enabled because it "is not False"
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")) or v < 0 \
                or (isinstance(v, float) and not v.is_integer()):
            # a fractional limit truncating to 0 read as "unlimited"/"never"
            raise StoreBroken(f"agency field {k} is corrupt")
        return int(v)

    enabled = m.get("enabled", True)
    if not isinstance(enabled, bool):
        raise StoreBroken("agency field enabled is corrupt")
    return {"title": str(m.get("title") or "")[:40], "max_users": num("max_users"),
            "quota": num("quota"), "expire": num("expire"),
            "enabled": enabled, "note": str(m.get("note") or "")[:200],
            "burned": num("burned"), "created": num("created"),
            # only a literal True counts: a corrupt "false" string used to read
            # as killed, so the watcher disabled the users but never killed
            # the sessions of a disabled/expired reseller
            "killed": m.get("killed") is True, "domain": str(m.get("domain") or "")[:253]}


def rs_state(m, now=None):
    now = now or time.time()
    if not m["enabled"]:
        return "disabled"
    if m["expire"] and m["expire"] <= now:
        return "expired"
    return "active"


def login_block_state(name):
    """The state blocking this name's login ("disabled"/"expired"), else None.

    An orphan record for an admin since promoted to sudo (the watcher prunes
    it within 30s) must not lock the owner out. Raises StoreBroken when the
    register cannot be read: a login check must fail closed, never wave a
    disabled reseller through because the file hiccuped."""
    d = rs_load()
    if name not in d:
        return None
    st = rs_state(rs_meta(d, name))
    if st == "active":
        return None
    try:
        GetDB, Admin, User = _db()
        with GetDB() as db:
            a = db.query(Admin).filter(Admin.username == name).first()
        if a is not None and a.is_sudo:
            return None
    except Exception:
        pass        # cannot tell: the register block stands
    return st


def now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _created_ts(a):
    """Admin.created_at as a unix time. The panel stores naive UTC, so
    .timestamp() on it read the value as server-local time and shifted the
    displayed creation time by the container's UTC offset."""
    dt = getattr(a, "created_at", None)
    if not isinstance(dt, datetime):
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


_who_cache = {}
_who_gen = [0]
_who_lock = threading.Lock()


class Unknown(Exception):
    """the caller's identity could not be established (panel down, timeout, junk token).

    This is deliberately different from "not an admin": a gate must fail CLOSED on
    an unknown caller, otherwise a panel hiccup would wave every write through.
    """


def who_cache_clear():
    with _who_lock:    # gen bump + clear + the set in who() are one atomic step,
        _who_gen[0] += 1   # else an in-flight lookup could repopulate after a clear
        _who_cache.clear()


def who(auth):
    """Admin behind a dashboard token, asked from the panel itself (cached 20s).

    Returns the admin dict, None when the panel says the token is not an admin,
    and raises Unknown when the answer cannot be obtained at all."""
    if not auth or not auth.lower().startswith("bearer "):
        return None
    with _who_lock:
        gen = _who_gen[0]
        hit = _who_cache.get(auth)
    if hit and time.time() - hit[0] < 20:
        if hit[1] is None and hit[2]:      # cached "unknown" answer
            raise Unknown("admin lookup unavailable (cached)")
        return hit[1]
    try:
        with _PANEL_OPENER.open(urllib.request.Request(PANEL + "/api/admin", headers={"Authorization": auth}), timeout=8) as r:
            a = json.loads(r.read(65536))
        res = {"username": a.get("username"), "is_sudo": bool(a.get("is_sudo"))} \
            if isinstance(a, dict) and a.get("username") else None
        unknown = False
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        if code in (401, 403):
            res, unknown = None, False          # the panel answered: this token is not an admin
        else:
            res, unknown = None, True           # 5xx: the panel is in trouble, we do not know
    except Exception:
        res, unknown = None, True               # timeout / connection refused / bad JSON
    with _who_lock:
        if len(_who_cache) > 500:
            _who_cache.clear()
        # sudo positives are never cached: management routes trust this answer
        # directly, so a demoted/revoked sudo token must die at once, not in 20s
        if gen == _who_gen[0] and not (res and res.get("is_sudo")):
            _who_cache[auth] = (time.time(), res, unknown)
    if unknown:
        raise Unknown("admin lookup unavailable")
    return res


def usage_of(db, admin):
    """users, charge (bytes), used (bytes) of one admin, straight from the database"""
    GetDB, Admin, User = _db()
    rows = db.query(User).filter(User.admin_id == admin.id).all()
    used = sum(int(getattr(u, "used_traffic", 0) or 0) for u in rows)
    charge = sum(max(int(u.data_limit or 0), int(getattr(u, "used_traffic", 0) or 0)) for u in rows)
    unlimited = sum(1 for u in rows if not u.data_limit)
    return {"users": len(rows), "used": used, "charge": charge, "unlimited": unlimited}


def kill_sessions(db, admin, strict=False):
    """close every open session of this admin.
    strict (disable / expire): one second ahead, so even a token from this very
    second dies (login is blocked anyway).
    normal (new password / rename): the current whole second, so the login made
    right after works at once."""
    if hasattr(admin, "password_reset_at"):
        admin.password_reset_at = now_naive() + (timedelta(seconds=1) if strict else timedelta(0))


def _disable_users(db, admin):
    """stop this reseller's users serving traffic (disable / expire).
    Returns how many were newly disabled."""
    GetDB, Admin, User = _db()
    n = 0
    for u in db.query(User).filter(User.admin_id == admin.id).all():
        if str(getattr(u, "status", "")) not in ("disabled", "UserStatus.disabled"):
            u.status = "disabled"
            n += 1
    return n


def rs_list(caller):
    GetDB, Admin, User = _db()
    out = []
    with rs_lock, GetDB() as db:
        d = rs_load()
        dirty = False
        for a in db.query(Admin).filter(Admin.is_sudo == False).all():  # noqa: E712
            if a.username == SYSTEM:
                continue
            if a.username not in d:
                # an admin the register does not know (created by a panel route before the
                # gate covered it, or a restored older file): give it the default limits
                # now, so no listing ever shows — or leaves — an unbounded account
                d[a.username] = {"enabled": True, "burned": 0,
                                 "created": _created_ts(a) or int(time.time()),
                                 "by": caller.get("username"), "killed": False, "adopted": True,
                                 "max_users": DEFAULT_MAX_USERS, "quota": DEFAULT_QUOTA_GB * GB}
                rs_log(d, a.username, caller.get("username") or "system", "adopt-unmetered")
                dirty = True
                print(f"[reseller] adopted unregistered admin '{a.username}' with default limits", flush=True)
            m = rs_meta(d, a.username)
            u = usage_of(db, a)
            out.append({"username": a.username, "title": str((d.get(a.username) or {}).get("title") or ""),
                        "state": rs_state(m), "max_users": m["max_users"], "quota": m["quota"],
                        "expire": m["expire"], "note": m["note"], "domain": m["domain"], "users": u["users"],
                        "used": u["used"], "charge": u["charge"] + m["burned"],
                        "created": m["created"] or _created_ts(a)})
        if dirty:
            rs_save(d)
    out.sort(key=lambda x: x["username"].lower())
    from wave.api.account import panel_domains
    return 200, {"ok": True, "resellers": out, "now": int(time.time()), "domains": panel_domains()}


def rs_clean(body, creating):
    def num(k, lo=0, hi=10 ** 15):
        if isinstance(body.get(k), bool):
            raise ValueError("bad_number")
        try:
            v = float(body.get(k) or 0)
        except Exception:
            raise ValueError("bad_number")
        if v != v or v < lo or v > hi:          # NaN / range
            raise ValueError("bad_number")
        return v
    has = lambda k: creating or k in body        # an edit only changes the fields it really sent
    f = {}
    if has("max_users"):
        mu = num("max_users", 0, 100000)
        if mu % 1:
            raise ValueError("bad_number")
        if 0 < mu < MIN_CAPACITY:
            raise ValueError("min_capacity")
        f["max_users"] = int(mu)
    if has("quota_gb"):
        qgb = num("quota_gb", 0, 10 ** 6)
        if 0 < qgb < 1 / 1024:                  # anything from 1 MB up; tiny values never silently become "unlimited"
            raise ValueError("min_quota")
        f["quota"] = int(round(qgb * GB))
    if has("note"):
        f["note"] = str(body.get("note") or "").strip()[:200]
    if has("title"):
        f["title"] = str(body.get("title") or "").strip()[:40]
    if has("expire"):
        exp = body.get("expire")
        if exp in (None, ""):
            f["expire"] = 0
        else:
            ev = num("expire", 0, 4102444800)
            if ev % 1:
                # int() truncating 0.5 to 0 read as "never expires": a
                # fractional expiry must be refused, like max_users/add_days
                raise ValueError("bad_number")
            f["expire"] = int(ev)
    if has("domain"):
        from wave.api.account import clean_domain
        f["domain"] = clean_domain(body.get("domain"))
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise ValueError("bad_enabled")   # bool("false") is True: a string must not re-enable a panel
        f["enabled"] = body["enabled"]
    return f


def rs_log(d, name, actor, text):
    """per-agency activity history (newest 80 kept, shown in the panel)"""
    if name in d:
        lg = d[name].get("log")
        if not isinstance(lg, list):      # a corrupt log field must not wedge every later save
            lg = d[name]["log"] = []
        lg.append({"t": int(time.time()), "by": actor, "x": str(text)[:160]})
        del lg[:-80]


def rs_create(caller, body):
    from passlib.context import CryptContext
    pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
    GetDB, Admin, User = _db()
    if not isinstance(body.get("username", ""), str) or not isinstance(body.get("password", ""), str):
        return 400, "bad_request"
    nu = str(body.get("username", "")).strip()
    np = str(body.get("password", ""))
    from wave.api.account import USER_RE, password_problem
    if not USER_RE.match(nu):
        return 400, "bad_username"
    if nu == SYSTEM:
        return 403, "reserved"
    _pw = password_problem(np)
    if _pw:
        return 400, _pw
    try:
        f = rs_clean(body, True)
    except ValueError as e:
        return 400, str(e)
    hashed = pwd.hash(np)          # bcrypt outside the lock: it must not stall the gate
    with rs_lock, GetDB() as db:
        if db.query(Admin).filter(Admin.username == nu).first() is not None:
            return 409, "username_taken"
        d = rs_load()
        f.update(enabled=f.get("enabled", True), burned=0, created=int(time.time()), by=caller["username"])
        f["killed"] = rs_state(rs_meta({nu: f}, nu)) != "active"
        d[nu] = f
        rs_log(d, nu, caller["username"], "create")
        rs_save(d)
        try:
            # password_reset_at one second ahead: a token issued to a deleted
            # admin of the same name must not come back to life on the
            # recreated row. Plain "now" left the same-second case alive —
            # JWT iat has one-second granularity, so a token minted in the
            # creation second compared equal, not older. The new reseller's
            # own first login simply has to land after that second.
            extra = {"password_reset_at": now_naive() + timedelta(seconds=1)} if hasattr(Admin, "password_reset_at") else {}
            db.add(Admin(username=nu, hashed_password=hashed, is_sudo=False, **extra))
            db.commit()
        except Exception:
            db.rollback()
            d.pop(nu, None)
            rs_save(d)
            raise
    print(f"[reseller] '{caller['username']}' created reseller '{nu}'", flush=True)
    return 200, {"ok": True, "username": nu}


def rs_update(caller, name, body):
    from passlib.context import CryptContext
    pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
    GetDB, Admin, User = _db()
    try:
        f = rs_clean(body, False)
    except ValueError as e:
        return 400, str(e)
    if not isinstance(body.get("password") or "", str) or not isinstance(body.get("new_username") or "", str):
        return 400, "bad_request"
    np = str(body.get("password") or "")
    if np:
        from wave.api.account import password_problem
        _pw = password_problem(np)
        if _pw:
            return 400, _pw
    nn = str(body.get("new_username") or "").strip() or name
    if nn != name:
        from wave.api.account import USER_RE
        if not USER_RE.match(nn):
            return 400, "bad_username"
        if nn == SYSTEM:
            return 403, "reserved"
    hashed = pwd.hash(np) if np else None   # bcrypt outside the locks
    # agency lock before rs_lock (the gate's order): a write already past the
    # gate check must finish (and burn) under the old name/limits first
    with agency_lock(name), rs_lock, GetDB() as db:
        a = db.query(Admin).filter(Admin.username == name).first()
        if a is None or a.is_sudo or name == SYSTEM:
            return 404, "not_found"
        d = rs_load()
        if name not in d:
            # No register record: editing (above all renaming) must not invent
            # limits. rs_meta() defaults are "unlimited", and saving them under
            # the new name would hand an unregistered admin an unbounded panel.
            # Fail closed; listing the resellers adopts it with defaults first.
            return 409, "register_missing"
        if nn != name and db.query(Admin).filter(Admin.username == nn).first() is not None:
            return 409, "username_taken"
        m = rs_meta(d, name)
        old = dict(m)
        m.update(f)
        notes = []
        if np:
            a.hashed_password = hashed
            kill_sessions(db, a)
            notes.append("password")
        if nn != name:
            a.username = nn
            kill_sessions(db, a)
            notes.append("rename:" + name + ">" + nn)
        if rs_state(m) != "active":
            kill_sessions(db, a, strict=True)
            _disable_users(db, a)   # killed=True used to pre-empt rs_watch, so the users kept serving
            m["killed"] = True
        else:
            m["killed"] = False
        for k in ("max_users", "quota", "expire", "enabled", "title", "note", "domain"):
            if old.get(k) != m.get(k):
                notes.append(k)
        before = json.loads(json.dumps(d))
        rec = dict(d.pop(name, None) or {}, **m)
        d[nn] = rec
        rs_log(d, nn, caller["username"], "update:" + ",".join(notes) if notes else "update")
        rs_save(d)
        try:
            db.commit()
        except Exception:
            db.rollback()
            rs_save(before)
            raise
    who_cache_clear()   # generation bump: an in-flight lookup must not repopulate a revoked token
    print(f"[reseller] '{caller['username']}' updated reseller '{name}'" + (f" -> '{nn}'" if nn != name else ""), flush=True)
    return 200, {"ok": True, "username": nn}


def rs_charge(caller, name, body):
    """quick charge / renew: add (or remove) data, days and users in one atomic step"""
    GetDB, Admin, User = _db()

    def num(k, lo, hi):
        if isinstance(body.get(k), bool):
            raise ValueError("bad_number")
        try:
            v = float(body.get(k) or 0)
        except Exception:
            raise ValueError("bad_number")
        if v != v or v < lo or v > hi:
            raise ValueError("bad_number")
        return v
    try:
        ag, ad, au = num("add_gb", -10 ** 6, 10 ** 6), num("add_days", -36500, 36500), num("add_users", -100000, 100000)
    except ValueError as e:
        return 400, str(e)
    if ad % 1 or au % 1:
        return 400, "bad_number"
    with agency_lock(name), rs_lock, GetDB() as db:
        a = db.query(Admin).filter(Admin.username == name).first()
        if a is None or a.is_sudo or name == SYSTEM:
            return 404, "not_found"
        d = rs_load()
        if name not in d:
            return 409, "register_missing"   # defaults are "unlimited": never charge against them
        m = rs_meta(d, name)
        t = int(time.time())
        notes = []
        if ag:
            if not m["quota"]:
                return 400, "unlimited_quota"
            q = m["quota"] + int(round(ag * GB))
            if q < GB // 1024:                           # at least 1 MB left (0 would mean "unlimited")
                return 400, "min_quota"
            m["quota"] = q
            notes.append(("+" if ag > 0 else "-") + size_txt(abs(int(round(ag * GB)))).replace(" ", ""))
        if ad:
            if not m["expire"]:
                return 400, "unlimited_time"
            base = max(m["expire"], t) if ad > 0 else m["expire"]      # an expired panel is renewed from today
            e = base + int(ad) * 86400
            if e <= t:
                return 400, "bad_number"
            m["expire"] = e
            notes.append(("+" if ad > 0 else "") + "%dd" % ad)
        if au:
            if not m["max_users"]:
                return 400, "unlimited_users"
            mu = m["max_users"] + int(au)
            if mu < MIN_CAPACITY:
                return 400, "min_capacity"
            m["max_users"] = mu
            notes.append(("+" if au > 0 else "") + "%du" % au)
        if not notes:
            return 400, "nothing"
        m["killed"] = rs_state(m) != "active"
        if m["killed"]:
            kill_sessions(db, a, strict=True)
            _disable_users(db, a)
        before = json.loads(json.dumps(d))
        d[name] = dict(d.get(name) or {}, **m)
        if isinstance(d[name].get("alerts"), dict):
            d[name]["alerts"].clear()                     # fresh alerts after a charge
        rs_log(d, name, caller["username"], "charge:" + " ".join(notes))
        rs_save(d)          # register first, like update/delete: a failed save changes nothing
        try:
            db.commit()
        except Exception:
            db.rollback()
            rs_save(before)
            raise
    who_cache_clear()   # generation bump: an in-flight lookup must not repopulate a revoked token
    print(f"[reseller] '{caller['username']}' charged '{name}': {' '.join(notes)}", flush=True)
    return 200, {"ok": True}


def rs_history(name):
    d = rs_load()
    if name not in d:
        return 404, "not_found"
    lg = d[name].get("log")
    return 200, {"ok": True, "log": list(reversed(lg[-80:])) if isinstance(lg, list) else []}


def rs_delete(caller, name):
    GetDB, Admin, User = _db()
    with agency_lock(name), rs_lock, GetDB() as db:
        a = db.query(Admin).filter(Admin.username == name).first()
        if a is None or a.is_sudo or name == SYSTEM:
            return 404, "not_found"
        me = db.query(Admin).filter(Admin.username == caller["username"]).first()
        if me is None:
            return 503, "caller_missing"   # never orphan users to admin_id=None
        moved = 0
        for u in db.query(User).filter(User.admin_id == a.id).all():   # users are kept: moved to you
            u.admin_id = me.id
            moved += 1
        d = rs_load()
        saved = d.pop(name, None)
        rs_save(d)          # register first: a failure here changes nothing
        try:
            db.delete(a)
            db.commit()
        except Exception:
            db.rollback()   # the user moves above are part of the same transaction
            if saved is not None:
                d[name] = saved
                rs_save(d)
            raise
    who_cache_clear()   # generation bump: an in-flight lookup must not repopulate a revoked token
    print(f"[reseller] '{caller['username']}' deleted reseller '{name}', {moved} users moved", flush=True)
    return 200, {"ok": True, "moved": moved}


def rs_me(caller):
    GetDB, Admin, User = _db()
    with rs_lock, GetDB() as db:
        a = db.query(Admin).filter(Admin.username == caller["username"]).first()
        if a is None:
            return 404, "not_found"
        d = rs_load()
        if not a.is_sudo and a.username != SYSTEM and a.username not in d:
            adopt(a.username, by=caller["username"])   # same defaults the gate would apply
            d = rs_load()
        # an orphan record for a now-sudo admin must not report the owner as
        # a disabled/limited reseller (login and account change ignore it too)
        m = rs_meta({}, a.username) if a.is_sudo else rs_meta(d, a.username)
        u = usage_of(db, a)
    return 200, {"ok": True, "username": a.username, "sudo": bool(a.is_sudo),
                 "reseller": (not a.is_sudo) and a.username in d,
                 "state": rs_state(m), "max_users": m["max_users"], "quota": m["quota"], "expire": m["expire"],
                 "domain": m["domain"], "users": u["users"], "used": u["used"], "charge": u["charge"] + m["burned"]}


TG_TOKEN, TG_CHAT = os.environ.get("DOCTOR_TG_TOKEN"), os.environ.get("DOCTOR_TG_CHAT")


_notify_lock = threading.Lock()
_notify_times = []

def notify(msg):
    """alert to the admin's Telegram (same bot as the doctor); never blocks or breaks the service"""
    print(f"[alert] {msg}", flush=True)
    if not (TG_TOKEN and TG_CHAT):
        return
    with _notify_lock:      # a flapping condition must not spawn a thread per alert
        now = time.time()
        _notify_times[:] = [t for t in _notify_times if now - t < 3600]
        if len(_notify_times) >= 20:
            return
        _notify_times.append(now)
    def go():
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                urllib.parse.urlencode({"chat_id": TG_CHAT, "text": "🤝 Unbound Wave | نمایندگی\n" + msg}).encode(), timeout=10)
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def rs_alerts():
    """capacity alerts for every agency, each sent once until the situation changes"""
    GetDB, Admin, User = _db()
    with rs_lock, GetDB() as db:
        d = rs_load()
        dirty = False
        for name in list(d):
          try:
            a = db.query(Admin).filter(Admin.username == name).first()
            if a is None or a.is_sudo:
                continue
            m = rs_meta(d, name)
            u = usage_of(db, a)
            charge = u["charge"] + m["burned"]
            sent = d[name].get("alerts")
            if not isinstance(sent, dict):
                sent = d[name]["alerts"] = {}
                dirty = True
            cond = {
                "expired": rs_state(m) == "expired",
                "expire_soon": rs_state(m) == "active" and m["expire"] and 0 < m["expire"] - time.time() < 3 * 86400,
                "quota_full": bool(m["quota"]) and charge >= m["quota"],
                "quota_low": bool(m["quota"]) and m["quota"] * 0.9 <= charge < m["quota"],
                "users_full": bool(m["max_users"]) and u["users"] >= m["max_users"],
            }
            text = {
                "expired": f"⛔ اعتبار پنل نمایندگی «{name}» تمام شد و نماینده از پنل خارج شد.",
                "expire_soon": f"⏳ اعتبار پنل نمایندگی «{name}» کمتر از 3 روز دیگر تمام می‌شود.",
                "quota_full": f"📦 حجم پنل نمایندگی «{name}» تمام شد ({size_txt(charge)} از {size_txt(m['quota'])}). ساخت کاربر جدید بسته شد.",
                "quota_low": f"📦 بیش از 90% حجم پنل نمایندگی «{name}» مصرف شده ({size_txt(charge)} از {size_txt(m['quota'])}).",
                "users_full": f"👥 سقف کاربران پنل نمایندگی «{name}» پر شد ({u['users']} از {m['max_users']}).",
            }
            for k, on in cond.items():
                if on and not sent.get(k):
                    notify(text[k])
                    sent[k] = int(time.time())
                    dirty = True
                elif not on and sent.get(k):
                    sent.pop(k, None)
                    dirty = True
          except Exception as e:  # one corrupt record must not stop alerts for all
            print(f"[reseller] alert record '{name}' skipped: {e}", flush=True)
        if dirty:
            rs_save(d)


def rs_watch():
    """every 30s: an expired reseller is logged out everywhere (once)"""
    while True:
        time.sleep(30)
        try:
            if int(time.time()) % 300 < 30:          # capacity alerts every ~5 minutes
                rs_alerts()
        except Exception as e:
            print(f"[reseller] alert error: {e}", flush=True)
        try:
            with rs_lock:
                names = list(rs_load())
            for name in names:
              # agency lock first, then the register lock (the gate's order):
              # holding only rs_lock let a gate write that had already passed
              # its state check create a live user after this loop disabled
              # the reseller and stopped its users, and let an account change
              # overwrite the strict session kill with a plain one
              try:
                with agency_lock(name), rs_lock:
                    d = rs_load()
                    if name not in d:
                        continue
                    dirty = False
                    # orphan record for a now-sudo admin blocks that sudo's
                    # login forever with no API cleanup: prune it
                    GetDB, Admin, User = _db()
                    with GetDB() as db:
                        _a = db.query(Admin).filter(Admin.username == name).first()
                    if _a is not None and _a.is_sudo:
                        d.pop(name, None); dirty = True
                        print(f"[reseller] pruned orphan register record for sudo '{name}'", flush=True)
                    else:
                        m = rs_meta(d, name)
                        if rs_state(m) == "active" and m["killed"]:
                            # a stale killed flag on an active panel (record
                            # edited/renewed outside update/charge) would
                            # pre-empt the session kill at the NEXT expiry:
                            # the loop below only kills when killed is unset
                            d[name]["killed"] = False
                            dirty = True
                        if rs_state(m) != "active":
                            # check the users even when killed is already set: an
                            # update/charge that disabled the panel used to set
                            # killed=True without stopping its users, and this loop
                            # then skipped it forever
                            stopped = 0
                            with GetDB() as db:
                                a = db.query(Admin).filter(Admin.username == name).first()
                                if a is not None and not a.is_sudo:
                                    if not m["killed"]:
                                        kill_sessions(db, a, strict=True)
                                    stopped = _disable_users(db, a)
                                    db.commit()
                            if not m["killed"] or stopped:
                                d[name]["killed"] = True
                                dirty = True
                                print(f"[reseller] '{name}' is {rs_state(m)} -> logged out, {stopped} users stopped", flush=True)
                    if dirty:
                        rs_save(d)
              except Exception as e:  # one corrupt record must not stop enforcement for all
                print(f"[reseller] watch record '{name}' skipped: {e}", flush=True)
        except Exception as e:
            print(f"[reseller] watch error: {e}", flush=True)
        finally:
            who_cache_clear()


# ---------- gate: the few panel API calls that need the reseller limits ----------
MSG = {"disabled": "پنل نمایندگی شما غیرفعال است. با مدیر تماس بگیرید.",
       "expired": "اعتبار پنل نمایندگی شما به پایان رسیده است. برای تمدید با مدیر تماس بگیرید.",
       "max_users": "سقف تعداد کاربران پنل نمایندگی شما پر شده است ({n} کاربر).",
       "unlimited": "در پنل نمایندگی، ساخت کاربر با حجم نامحدود مجاز نیست. حجم کاربر را مشخص کنید.",
       "next_needs_quota": "«پلن بعدی» حجم مصرفی را از سهمیه پنل شما کم می‌کند و سهمیه کافی نمانده است. سهمیه پلن بعدی را کوچک‌تر کنید یا از مدیر اصلی سهمیه بیشتری بخواهید.",
       "quota": "حجم باقی‌مانده‌ی پنل نمایندگی شما کافی نیست. باقی‌مانده: {left}",
       "bulk": "در پنل نمایندگی، کاربران منقضی را یکی‌یکی حذف کنید.",
       "gated": "این عملیات در پنل نمایندگی مجاز نیست. از مسیرهای عادی پنل استفاده کنید.",
       "unknown": "در حال حاضر امکان بررسی دسترسی وجود ندارد. چند لحظه دیگر دوباره امتحان کنید.",
       "next_plan": "در پنل نمایندگی با سقف حجم، «پلن بعدی» مجاز نیست. بعد از اتمام، کاربر را ویرایش یا شارژ کنید.",
       "reset_strategy": "در پنل نمایندگی با سقف حجم، ریست خودکار حجم مجاز نیست. حجم کاربر را مشخص کنید و بعد از اتمام، آن را ویرایش یا شارژ کنید.",
       "expire_cap": "تاریخ انقضای کاربر نمی‌تواند از اعتبار پنل نمایندگی ({t}) جلوتر باشد."}


def gb(b):
    v = b / GB
    return ("%.2f" % v).rstrip("0").rstrip(".") if v < 100 else "%d" % v


def size_txt(b):
    """traffic as people read it: 300 MB, 1.5 GB, 2 TB"""
    b = max(0, int(b or 0))
    if b < GB:
        return "%d MB" % round(b / 1048576)
    if b >= 1024 * GB:
        return gb(b / 1024) + " TB"
    return gb(b) + " GB"


def _status_of(cur):
    """User status as a plain word: the ORM may hand back "UserStatus.on_hold"
    instead of "on_hold", and exact compares then missed held rows."""
    return str(getattr(cur, "status", "") or "").rsplit(".", 1)[-1]


def _uname(path):
    """The username segment of a /api/user/... path, decoded exactly as the panel
    decodes it.

    Two bugs lived here. The gate compared the RAW segment with the database, so a
    percent-encoded name matched no row (ownership returned None = allowed) while
    the panel decoded it and edited somebody else's account. Then the suffix rule
    dropped the last segment whenever it was named reset/revoke_sub/active-next —
    even on /api/user/<name>, so a reseller could create a user literally named
    "reset" and then PUT /api/user/reset: the gate looked up "user", found nothing,
    and let the write through with no quota check at all.

    The suffix is only a suffix on a four-segment path, /api/user/<name>/<verb>.
    """
    parts = [p for p in path.split("/") if p]        # api, user, <name>, [<verb>]
    if len(parts) >= 4 and parts[-1] in ("reset", "revoke_sub", "active-next"):
        seg = parts[-2]
    elif len(parts) >= 3:
        seg = parts[-1]
    else:
        seg = ""
    # the path reaching here is already decoded once by normalize_path;
    # decoding again would look up a different user than the panel edits
    return seg


def reseller_of(auth):
    """(admin_name, meta) when the caller is a limited (non-sudo) admin, else None.

    A non-sudo admin is ALWAYS limited: when it is missing from the register (a
    panel route created it while the gate was just being deployed, or a reseller
    file was restored from an older copy) it is treated as a fresh, adopted
    reseller with the default limits instead of an unbounded account. Managing
    that adoption needs the agency lock, so the caller only gets the name here
    when the register has no record yet and the lock is taken by the gate."""
    w = who(auth)                       # raises Unknown -> the gate refuses
    if not w or w["is_sudo"]:
        return None
    d = rs_load()
    if w["username"] not in d:
        return w["username"], None      # not registered: the gate adopts it under the lock
    return w["username"], rs_meta(d, w["username"])


DEFAULT_MAX_USERS = 50
DEFAULT_QUOTA_GB = 200


def adopt(name, by="system"):
    """Register an unregistered non-sudo admin with the default limits (caller
    holds rs_lock). Returns its meta."""
    d = rs_load()
    if name in d:
        return rs_meta(d, name)
    d[name] = {"enabled": True, "burned": 0, "created": int(time.time()), "by": by,
               "killed": False, "adopted": True,
               "max_users": DEFAULT_MAX_USERS, "quota": DEFAULT_QUOTA_GB * GB}
    rs_log(d, name, by, "adopt-unregistered")
    rs_save(d)
    print(f"[reseller] '{name}' was not in the register -> adopted with default limits", flush=True)
    return rs_meta(d, name)


# ---------- login brute-force guard: 10 failed logins in 5 minutes per IP or per username ----------
_lf, _lfl = {}, threading.Lock()
_lf_alerted = {}
LOGIN_MAX, LOGIN_WINDOW = 10, 300
# Service-wide guard: per-IP counters can be sidestepped by rotating addresses (a
# forged header only helps where no edge rebuilt it, but a botnet needs no forgery),
# so the whole service also stops taking login attempts once this many failures
# landed in the window. Legitimate visitors wait a moment; a spray gets nowhere.
GLOBAL_LOGIN_MAX, GLOBAL_LOGIN_WINDOW = 400, 300
# distinct source addresses (not attempts): one actor can never fill the window and
# lock every other visitor out. A distributed spray still does.
_gfail, _gfl = {}, threading.Lock()
SERVICE_KEY = "service:all"


def login_keys(body, ip):
    try:
        name = urllib.parse.parse_qs(body.decode("utf-8", "ignore")).get("username", [""])[0].strip().lower()
    except Exception:
        name = ""
    # The account counter is keyed by (account, address), never by account alone:
    # a bare username key let anyone who knew the owner's name lock the owner out
    # from anywhere with ten bad passwords. Now an attacker only locks their own
    # address out of that account; the per-IP key still stops a spray from one
    # address, and the service-wide ceiling stops a distributed one.
    name = "".join(c for c in name[:64] if c.isprintable())
    return ["ip:" + (ip or "?"), "u:" + name + "@" + (ip or "?")]


def login_wait(keys):
    """seconds until login is open again (0 = open). Locked while 10 failures for a
    key fall inside the last 5 minutes, or while the service-wide ceiling is hit."""
    global _gfail
    with _gfl:
        t = time.time()
        _gfail = {k: v for k, v in _gfail.items() if t - v < GLOBAL_LOGIN_WINDOW}
        gwait = 0
        if len(_gfail) >= GLOBAL_LOGIN_MAX:
            recent = sorted(_gfail.values())
            gwait = recent[-GLOBAL_LOGIN_MAX] + GLOBAL_LOGIN_WINDOW - t
    with _lfl:
        t = time.time()
        wait = gwait
        for k in keys:
            if k not in _lf:
                continue          # checking must not grow the table (rotating names/IPs)
            f = _lf[k] = [x for x in _lf[k] if t - x < LOGIN_WINDOW]
            if not f:
                del _lf[k]
            if len(f) >= LOGIN_MAX:
                wait = max(wait, f[-LOGIN_MAX] + LOGIN_WINDOW - t)
        if len(_lf) > 5000:
            # drop only entries that are NOT locked right now (a spray of random
            # names must never release a real, active lock)
            for k in [x for x, v in _lf.items() if not v or t - v[-1] >= LOGIN_WINDOW]:
                _lf.pop(k, None)
    return int(wait + 0.999)


def login_left(keys):
    with _lfl:
        t = time.time()
        return max(0, LOGIN_MAX - max([len([x for x in _lf.get(k, []) if t - x < LOGIN_WINDOW]) for k in keys] or [0]))


def login_ok(keys):
    with _lfl:
        for k in keys:
            if k.startswith("u:"):
                _lf.pop(k, None)          # a correct password clears that account's counter


def login_failed(keys, ip=None):
    global _gfail
    with _gfl:
        now = time.time()
        # keyed by address: repeated attempts from one place count once, so a
        # single attacker cannot exhaust the service-wide budget
        _gfail[ip or "?"] = now
        if len(_gfail) > 50000:            # never grows without limit
            cutoff = now - GLOBAL_LOGIN_WINDOW
            _gfail = {k: v for k, v in _gfail.items() if v > cutoff}
    with _lfl:
        if len(_lf_alerted) > 5000:        # alert bookkeeping must not grow without limit
            cutoff = time.time() - 1800    # (inside the lock: concurrent failures raced the prune)
            for k in [k for k, v in _lf_alerted.items() if v < cutoff]:
                _lf_alerted.pop(k, None)
        for k in keys:
            lst = _lf.setdefault(k, [])
            lst.append(time.time())
            del lst[:-20]          # the lock reads the last LOGIN_MAX stamps only
            if len(_lf[k]) >= 10 and time.time() - _lf_alerted.get(k, 0) > 1800:
                _lf_alerted[k] = time.time()
                who_ = k.split(":", 1)[1] or "?"
                notify(("🔐 10 رمز اشتباه پشت سر هم برای نام کاربری «%s». ورود 5 دقیقه بسته شد." if k.startswith("u:") else "🔐 10 تلاش ورود ناموفق از IP %s. ورود 5 دقیقه بسته شد.") % who_)


def _next_plan_deny(data, m):
    """A stored "next plan" grants a fresh allowance later, outside this gate.
    With a quota cap it is refused outright (its size cannot be charged here).
    With only an expiry cap it is refused unless the plan itself ends inside
    the cap — an absent/zero plan expiry means "never expires"."""
    np_ = data.get("next_plan") if isinstance(data, dict) else None
    if not (isinstance(np_, dict) and np_):
        return None
    if m["quota"]:
        return 403, MSG["next_plan"]
    if m["expire"]:
        try:
            np_exp = int(float(np_.get("expire") or 0))
        except (TypeError, ValueError, OverflowError):
            np_exp = 0
        if not np_exp or np_exp > int(m["expire"]):
            return 403, MSG["expire_cap"].format(t=time.strftime("%Y-%m-%d", time.localtime(int(m["expire"]))))
    return None


_SENSITIVE_PREFIXES = ("/api/admins", "/api/admin/", "/api/core", "/api/node",
                       "/api/nodes", "/api/system", "/api/inbounds",
                       "/api/hosts", "/api/logs")


def normalize_path(path):
    """Decode percent-encoding ONCE and collapse slashes/dot-segments so the
    gate judges the same path the panel routes. Without this,
    /api/core/%63onfig slipped past the sensitive-read list. Decoding more
    than once judged a DIFFERENT path than the panel: /api/user/a%2520b is
    the user "a%20b" to the panel, but triple-decoding made the gate look up
    "a b", find nobody, and wave the write through with no quota check."""
    p = urllib.parse.unquote(path or "/")
    p = p.replace("\\", "/")
    parts = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/" + "/".join(parts)


def _sensitive_read(path):
    """Panel routes a non-sudo admin must never reach, read or websocket.

    /api/admin (own profile) and /api/admin/token (login) are not in the set:
    the prefix is "/api/admin/" with the slash, and the token route is
    excluded explicitly because it is a write every admin needs."""
    if path == "/api/admin/token":
        return False
    return any(path == p or path.startswith(p + "/") or
               (p.endswith("/") and path.startswith(p))
               for p in _SENSITIVE_PREFIXES)


def gate_check(method, path, auth, body, want_ws=False, content_type=None):
    """None = allowed; otherwise (status, detail) shown by the panel as its normal error toast

    want_ws: the caller asked for a websocket upgrade. Only a GET may be an
    upgrade — a write disguised with an Upgrade header is still a write, and it
    is judged exactly like any other write below. (Treating every upgrade as
    read-only let a reseller POST /api/user with an Upgrade header and skip both
    the ownership check and the quota.)"""
    # A non-UTF-8 body (UTF-16 JSON, a BOM, NUL bytes) is refused outright.
    # The gate reads the body as UTF-8; the panel's JSON parser may accept
    # other encodings, so a UTF-16 write used to be forwarded with every
    # quota/expiry check reading an empty dict. Rejecting is the only reading
    # both sides agree on. (Login is a form body, judged the same way.)
    path = normalize_path(path)
    if method != "GET" and body:
        if body.startswith(b"\xef\xbb\xbf") or b"\x00" in body:
            return 400, MSG["gated"]
        try:
            body.decode("utf-8")
        except UnicodeDecodeError:
            return 400, MSG["gated"]
    # Sensitive panel reads are sudo-only, judged before the websocket
    # exemption so an Upgrade header cannot wave a reseller through: the core
    # config carries the Reality private key, and admins/nodes/system/hosts/
    # inbounds/logs expose the whole install (other tenants included). A
    # reseller's own reads stay open (/api/admin, /api/users, /api/user/...),
    # which is all its dashboard needs. An unauthenticated caller falls
    # through and the panel itself answers 401.
    if path == "/api/core/config" and method != "GET":
        return 403, MSG["gated"]          # read-only for everyone, sudo included
    if method in ("GET", "HEAD") and _sensitive_read(path):
        try:
            r = reseller_of(auth)
        except Unknown:
            return 503, MSG["unknown"]
        if r:
            return 403, MSG["gated"]
        return None
    if want_ws and method == "GET":
        # a disabled/expired reseller's token may still be live until the
        # watcher rotates it: the websocket exemption must not wave it through
        try:
            r = reseller_of(auth)
        except Unknown:
            return 503, MSG["unknown"]
        if r and r[1] is not None and rs_state(r[1]) != "active":
            return 403, MSG[rs_state(r[1])]
        return None
    if path == "/api/admin/token" and method == "POST":
        # The panel's OAuth2 form also accepts multipart/form-data, which
        # parse_qs below cannot read: a disabled/expired reseller could log
        # in with a multipart body, mint a token the watcher will not kill
        # (killed is already set), and keep reading its panel. The dashboard
        # always sends urlencoded, so anything else is refused outright.
        if content_type is not None and \
                str(content_type).split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
            return 400, MSG["gated"]
        try:
            _names = urllib.parse.parse_qs(body.decode("utf-8", "ignore")).get("username", [""])
            if len(_names) > 1:
                return 400, MSG["gated"]   # gate and panel must read the same username
            name = _names[0]
        except Exception:
            name = ""
        st = login_block_state(name)
        if st:
            return 403, MSG[st]
        return None
    try:
        r = reseller_of(auth)
    except Unknown:
        # the panel could not confirm who is calling: refuse rather than guess
        return 503, MSG["unknown"]
    if not r:
        return None                     # sudo caller verified by the panel
    name, m = r
    if m is None:
        # an unregistered non-sudo admin: adopt it with the default limits so it can
        # never act unbounded (the adoption is serialised by the same lock the caller holds)
        try:
            with rs_lock:
                m = adopt(name)
        except Exception as e:
            print(f"[gate] adopt failed for '{name}': {e}", flush=True)
            return 503, MSG["unknown"]
    # a disabled or expired reseller cannot write anything, on any current or
    # future route. HEAD is not a dashboard read either: it was waved through
    # like GET, so a still-live token could probe panel routes after disable.
    st = rs_state(m)
    if st != "active" and method != "GET":
        return 403, MSG[st]
    # Bulk and "next plan" shortcuts would hand out capacity without charging it;
    # any user creation or edit that reaches here (not one of the explicitly gated
    # routes above) is judged by the same limits instead of slipping through.
    if method == "DELETE" and path in ("/api/users/expired", "/api/users"):
        return 403, MSG["bulk"]
    if method in ("POST", "PUT") and re.match(r"^/api/(user|users)(/|$)", path) and not \
            re.match(r"^/api/user/[^/]+/(reset|revoke_sub|active-next)$", path):
        # verb routes take no body model: a next_plan field there is ignored
        # by the panel, so judging it only refused resets/revokes outright
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except Exception:
            data = {}
        if isinstance(data, dict):
            deny = _next_plan_deny(data, m)
            if deny:
                return deny
    # every other write outside the modelled user routes is refused: a panel version
    # with new endpoints can never grant capacity without passing this gate.
    # DELETE of one own user IS modelled (its used traffic stays charged via
    # burn_before); bulk and /expired deletes stay refused above.
    if method not in ("GET", "HEAD") and not (path == "/api/user" and method == "POST") and not (
            re.match(r"^/api/user/[^/]+$", path) and method in ("PUT", "DELETE")) and not (
            re.match(r"^/api/user/[^/]+/(reset|revoke_sub|active-next)$", path) and method == "POST"):
        return 403, MSG["gated"]
    if method == "DELETE":
        # the modelled single-user delete (bulk stayed refused above): the
        # panel ignores any body and ownership is its check, so judging body
        # fields here only refused deletes an over-quota reseller must make
        return None
    # active-next is a POST on an existing user and it gives that user a fresh
    # allowance later without passing the create/edit path: it has to be charged
    # like a data-limit change, so it is NOT in the "nothing to check" set below.
    is_active_next = bool(re.match(r"^/api/user/[^/]+/active-next$", path)) and method == "POST"
    # reset hands the user a fresh allowance and reactivates it, so it is
    # charged and expiry-checked like an edit, not waved through
    is_reset = bool(re.match(r"^/api/user/[^/]+/reset$", path)) and method == "POST"
    if not (path == "/api/user" and method == "POST") and not is_active_next and not is_reset and not (
            re.match(r"^/api/user/[^/]+$", path) and method in ("PUT", "DELETE")):
        return None
    is_create_edit = (path == "/api/user" and method == "POST") or \
        bool(re.match(r"^/api/user/[^/]+$", path)) and method == "PUT"
    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except Exception:
        if is_create_edit and body.strip():
            # a form-encoded create/edit is not JSON this gate can judge, and
            # the panel's form parser might read fields the gate never saw
            return 400, MSG["gated"]
        # reset/active-next take no body model and the panel ignores the
        # body: an unparseable body must not skip the quota/expiry checks
        # below (it used to return "allowed" here, unchecked)
        data = {}
    if not isinstance(data, dict):
        if is_create_edit:
            return 400, MSG["gated"]
        data = {}
    # a "next plan" would give a fresh data limit later without passing this gate
    deny = _next_plan_deny(data, m) if is_create_edit else None
    if deny:
        return deny
    # a recurring data-limit reset is the same uncharged fresh allowance
    # (only create/edit can set it; on reset/active-next the field is ignored)
    if is_create_edit and m["quota"] and str(data.get("data_limit_reset_strategy") or "no_reset") != "no_reset":
        return 403, MSG["reset_strategy"]
    # A reseller is a tenant of THIS install with its own expiry: it may not hand
    # out an account that outlives its own panel, and it may not flip a user back
    # into service outside the create/edit path that charges for it.
    #
    # Both checks run AFTER the database look-up below, because they need the row
    # being edited (its current status and its current expiry). The earlier version
    # read `cur` here, four lines before it was assigned: every request that carried
    # a `status` field died with UnboundLocalError and the gate answered 503.
    GetDB, Admin, User = _db()
    with GetDB() as db:
        a = db.query(Admin).filter(Admin.username == name).first()
        if a is None:
            return None
        u = usage_of(db, a)
        cur = None
        if method in ("PUT", "DELETE") or is_active_next or is_reset:
            cur = db.query(User).filter(User.username == _uname(path), User.admin_id == a.id).first()
            if cur is None:
                return None                           # not its user: the panel itself refuses

        # ---- expiry cap: an account may not outlive the reseller's own panel,
        # whether the user is being created, edited, or moved to "on hold" with a
        # later reactivation. "0 / empty / missing" means "no expiry", which is the
        # most permissive value there is, so it is capped too: a reseller with an
        # expiry date may not create an account that never expires.
        if m["expire"] and method != "DELETE":
            cap = int(m["expire"])
            # A DELETE has no expiry to check (the row is going away), so it is left
            # alone: capping it was refusing every delete a capped reseller made.
            # For a create or edit, a missing field keeps the row's own expiry, an
            # explicit "0" (never expires) is the most permissive answer and is
            # refused, and anything past the panel's own end is refused too.
            wanted = _expiry_of(data, current=cur, cap=cap)
            # An account that is ALREADY past the cap (created before the cap, or the
            # panel was renewed shorter) must not be bricked: an edit that leaves the
            # expiry alone is allowed, because it cannot make the situation worse and
            # refusing it would stop the reseller from even disabling the account.
            # A timeout-only edit DOES move the expiry, so it is not "unchanged".
            unchanged = cur is not None and "expire" not in data \
                and "on_hold_expire_duration" not in data and "on_hold_timeout" not in data
            if not unchanged:
                if wanted is None or wanted > cap:
                    return 403, MSG["expire_cap"].format(t=time.strftime("%Y-%m-%d", time.localtime(cap)))
            # Reactivation routes (status flip, reset, active-next) may not
            # resurrect a row that outlives the cap — including expire=0, which
            # is "never expires", not "already fine". active-next applies a
            # stored plan this gate cannot see, so for an expiry-capped panel
            # it stays closed like it already was for a quota-capped one.
            try:
                cur_exp = int(getattr(cur, "expire", 0) or 0) if cur is not None else 0
            except (TypeError, ValueError):
                cur_exp = 0
            past_cap = cur is not None and (not cur_exp or cur_exp > cap)
            if is_active_next:
                return 403, MSG["expire_cap"].format(t=time.strftime("%Y-%m-%d", time.localtime(cap)))
            if past_cap and (is_reset or str(data.get("status") or "") in ("active", "on_hold")):
                return 403, MSG["expire_cap"].format(t=time.strftime("%Y-%m-%d", time.localtime(cap)))

        # ---- status: only a status this account could legitimately hold
        st_ = data.get("status")
        if st_ not in (None, ""):
            cur_status = _status_of(cur) if cur is not None else ""
            allowed = {cur_status, "active", "disabled", "limited", "expired", "on_hold"} - {""}
            if str(st_) not in allowed:
                return 403, MSG["gated"]

    if path == "/api/user" and method == "POST" and m["max_users"] and u["users"] >= m["max_users"]:
        return 403, MSG["max_users"].format(n=m["max_users"])
    status_flip = str(data.get("status") or "") in ("active", "on_hold") and cur is not None and \
        _status_of(cur) != str(data.get("status") or "")
    # moving a held row's timeout also moves its reactivation: charge it too
    if cur is not None and _status_of(cur) == "on_hold" and "on_hold_timeout" in data:
        status_flip = True
    # "on hold for N days" also hands out a fresh allowance later, so it is charged
    on_hold_set = bool(data.get("on_hold_expire_duration"))
    if m["quota"] and cur is not None and (is_reset or status_flip) \
            and str(getattr(cur, "data_limit_reset_strategy", "") or "no_reset") != "no_reset":
        return 403, MSG["reset_strategy"]
    is_revoke = bool(re.match(r"^/api/user/[^/]+/revoke_sub$", path)) and method == "POST"
    if m["quota"] and not is_revoke and (method == "POST" or "data_limit" in data or status_flip or on_hold_set):
        # revoke_sub grants nothing, so it is never quota-checked: an
        # over-quota reseller must still be able to cut a subscription off
        if is_reset and cur is not None:
            # reset ignores any data_limit in the body (the panel endpoint
            # does), keeps the row's limit, zeroes used, and burn_commit adds
            # the used traffic to "burned". The charge afterwards is
            # limit + used, not max(limit, used): checking only the latter
            # let a 100 GB panel reset a 100/90 GB user and end up charged
            # 190 GB. A body data_limit must not shrink the checked figure.
            if not int(cur.data_limit or 0):
                return 403, MSG["unlimited"]
            new = int(cur.data_limit or 0) + int(getattr(cur, "used_traffic", 0) or 0)
            charge = u["charge"] + m["burned"] - max(int(cur.data_limit or 0), int(getattr(cur, "used_traffic", 0) or 0))
            if charge + new > m["quota"]:
                return 403, MSG["quota"].format(left=size_txt(max(0, m["quota"] - charge)))
            return None
        if is_active_next:
            # A "next plan" is charged by the allowance that plan will grant — a
            # number this gate cannot see and cannot verify. Taking a data_limit
            # from the request body would be charged for a figure the panel then
            # ignores (it applies the stored plan), so a reseller could pass a cap
            # check with a tiny number and get a large plan. With no trustworthy
            # number to charge against, the route stays closed for a capped
            # reseller; the main admin can grant the next plan from the panel.
            # This must come BEFORE parsing data_limit below: an unparseable
            # value ("abc", NaN) returned "allowed" there, and the panel —
            # which ignores the body on this route — applied the stored plan
            # with no quota check at all.
            return 403, MSG["next_needs_quota"]
        try:
            new = int(float(data.get("data_limit") or 0))
        except (TypeError, ValueError, OverflowError):
            return None                               # not a number: the panel shows its own validation error
        if new <= 0 and cur is not None and "data_limit" not in data:
            # the edit does not touch the limit (reset / status flip / hold):
            # charge the row's existing limit, which is the fresh allowance
            new = int(cur.data_limit or 0)
        if new <= 0:
            # an explicit "unlimited" or a missing limit is refused, on hold or
            # not: waiving it for on_hold let a capped reseller hand out an
            # uncapped account that merely starts later.
            return 403, MSG["unlimited"]
        charge = u["charge"] + m["burned"]
        if cur is not None:
            charge -= max(int(cur.data_limit or 0), int(getattr(cur, "used_traffic", 0) or 0))
            new = max(new, int(getattr(cur, "used_traffic", 0) or 0))
        # a plain limit edit that does not raise the total charge stays
        # allowed over quota: the panel UI sends data_limit with every edit,
        # so refusing it bricked disabling/reducing an over-quota user.
        # Reactivation (status flip / hold) is a fresh allowance: strict.
        if charge + new > m["quota"] and (status_flip or on_hold_set
                                          or charge + new > u["charge"] + m["burned"]):
            return 403, MSG["quota"].format(left=size_txt(max(0, m["quota"] - charge)))
    return None


def _parse_when(v):
    """A unix time from a datetime the panel sent, or None when it cannot be read.

    Marzban's `on_hold_timeout` is a naive datetime serialised by Pydantic, so it
    arrives as "2027-05-01T00:00:00" (sometimes with a "Z" or an offset, sometimes
    as an epoch integer). Guessing wrong here means a hold that outlives the panel.
    """
    if isinstance(v, datetime):             # the row's own stored timeout
        dt = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    if isinstance(v, (int, float)):
        try:
            return int(v)
        except (ValueError, OverflowError):   # NaN / Infinity from a JSON body
            return None
    s = str(v).strip()
    if not s:
        return None
    try:                                     # pure number of seconds
        return int(float(s))
    except (ValueError, OverflowError):
        pass
    try:                                     # ISO datetime, with or without a zone
        txt = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


def _expiry_of(data, current=None, cap=None):
    """The unix expiry an edit asks for, or None when it asks for none.

    `cap` is the reseller panel's own end (or None when the panel never expires).
    When it is set, two things that would otherwise be unbounded are reported as
    unbounded (None), so the cap refuses them: an "on hold" account with no
    timeout (Marzban keeps it waiting until the first connection, which could
    be a year away — modelling that as "ends at the cap" wrote nothing back, so
    the real account still outlived the panel) and one with a timeout we cannot
    read. The reseller must give an explicit timeout inside the cap.

    Rules, and why:
      * `expire` absent from the body -> the edit does not touch the expiry. The
        row's current value stands (None if there is no row yet), so a PUT that
        only changes the volume does not trip the cap, and a DELETE has nothing to
        check at all.
      * `expire` present and 0/empty -> an explicit "never expires". That is the
        most permissive answer, so it is capped (it may exceed the panel's end).
      * `on_hold_expire_duration` present -> the account reactivates at
        now + on_hold_timeout + duration (Marzban restarts it after the hold
        timeout, or on the first connection), and it then lives for `duration`.
        So its real end is that sum, and the sum is what the cap is compared to.
        Taking only now + duration let a long `on_hold_timeout` carry it past the
        panel's own expiry.
    """
    has_expire = "expire" in data
    exp = 0
    if has_expire:
        raw = data.get("expire")
        if raw not in (None, "", 0, "0"):
            try:
                exp = int(float(raw))
            except (TypeError, ValueError, OverflowError):
                exp = 0

    try:
        secs = int(float(data.get("on_hold_expire_duration") or 0))
    except (TypeError, ValueError, OverflowError):
        secs = 0
    if not secs and "on_hold_expire_duration" not in data and current is not None:
        try:
            secs = int(float(getattr(current, "on_hold_expire_duration", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            secs = 0
    raw_to = data.get("on_hold_timeout")
    if "on_hold_timeout" not in data and current is not None:
        # an edit that does not mention the timeout keeps the row's own,
        # like expire/duration above; reading it as "no timeout" refused
        # every edit of a held row that did not resend the field
        raw_to = getattr(current, "on_hold_timeout", None)
    # a null timeout in an ordinary edit is not a hold; it only matters when a
    # duration is being set, a real timeout is being moved, or the row is /
    # becomes on_hold (clearing the timeout of a held row makes it indefinite)
    hold_relevant = secs > 0 or data.get("on_hold_timeout") not in (None, "") \
        or str(data.get("status") or "") == "on_hold" \
        or (current is not None and _status_of(current) == "on_hold"
            and "on_hold_timeout" in data)
    if hold_relevant:
        # Marzban 0.8.4 keeps on_hold_timeout as a DATETIME (an ISO string), not a
        # number of seconds. int(float(...)) on a date string raised, the except set
        # it to 0, and the account's real reactivation was then assumed to be "now"
        # — so a date years in the future sailed past the cap. Both forms are
        # accepted now: a datetime (reactivates at that moment) or a number of
        # seconds from now. A timeout-only edit (no duration in the body) moves
        # the reactivation too, so it is judged here as well.
        if raw_to in (None, ""):
            if cap:
                # no timeout, but a capped panel: the account waits for its first
                # connection, which could be any time at all. That is unbounded,
                # not "ends at the cap" — nothing writes the cap back to the row.
                return None
            reactivates = int(time.time())
        else:
            at = _parse_when(raw_to)
            if at is None:
                # unparseable is not "now": for a capped reseller that would be the
                # most permissive reading of a field we do not understand
                return None if cap else int(time.time()) + 10 ** 10
            # a timeout already past reactivates now, not in the past:
            # past+duration sat inside the cap while the real account
            # lived now+duration, straight past the panel's own end
            reactivates = max(at, int(time.time()))
        on_hold_end = reactivates + secs
        if exp:
            return max(exp, on_hold_end)
        if has_expire:
            return on_hold_end            # explicit "no expire" plus a hold
        return on_hold_end

    if has_expire and exp < 0:
        return None          # a negative expiry is not a date inside the cap
    if has_expire:
        # an explicit 0 means "never expires": the most permissive answer there is,
        # so it is reported as unbounded (None) and the cap refuses it for a reseller
        # whose own panel does expire. A create with expire=0 is exactly the way to
        # hand out an account that outlives the tenant.
        return exp if exp else None
    # the body says nothing about expiry: keep whatever the row has
    if current is not None:
        try:
            cur_exp = int(getattr(current, "expire", 0) or 0)
        except (TypeError, ValueError):
            cur_exp = 0
        return cur_exp if cur_exp else None
    return None


def gate_after(method, path, auth, status):
    """traffic of a deleted or reset user stays charged to its reseller"""
    return


def burn_before(method, path, auth):
    """remember the used traffic of a user that a limited reseller deletes / resets"""
    if not ((method == "DELETE" and re.match(r"^/api/user/[^/]+$", path)) or (method == "POST" and re.match(r"^/api/user/[^/]+/(reset|active-next)$", path))):
        return None
    r = reseller_of(auth)
    if not r or not r[1]:
        return None
    # burn even with no quota cap today: if the owner sets one later, the
    # deleted/reset traffic must already be in "burned", not refunded
    uname = _uname(path)
    GetDB, Admin, User = _db()
    with GetDB() as db:
        a = db.query(Admin).filter(Admin.username == r[0]).first()
        u = db.query(User).filter(User.username == uname, User.admin_id == a.id).first() if a else None
        return (r[0], max(0, int(getattr(u, "used_traffic", 0) or 0))) if u else None


def burn_commit(b):
    if not b or not b[1] or b[1] < 0:
        return
    with rs_lock:
        d = rs_load()
        if b[0] in d:
            d[b[0]]["burned"] = rs_meta(d, b[0])["burned"] + b[1]
            rs_save(d)
        else:
            print(f"[gate] burn for '{b[0]}' dropped: no register record", flush=True)


_alocks, _alocks_l = {}, threading.Lock()


def agency_lock(name):
    with _alocks_l:
        return _alocks.setdefault(name, threading.Lock())