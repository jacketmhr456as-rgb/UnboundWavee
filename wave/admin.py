# WAVE admin manager (runs on every start). It NEVER prints a username or password to any log.
#  - WAVE_ADMIN_USER + WAVE_ADMIN_PASS set: that login is enforced on every start (a fixed, permanent login)
#  - not set, first install: the login is admin with a RANDOM password written only to
#    /var/lib/marzban/wave_admin.txt (0600). There has never been a built-in admin/admin
#    in the shipped code; this comment said so for a long time and was simply wrong.
#  - not set, later starts: your admin is never touched (a login changed from the panel menu stays forever)
#  - forgot it? RESET_ADMIN_PASSWORD=1 + restart -> back to WAVE_ADMIN_USER/PASS (or a fresh random
#    password in wave_admin.txt when those are not set); remove the variable after one start
#  - the current login is kept in /var/lib/marzban/wave_admin.txt (0600, readable only with shell access: install.sh info)
#  - creates a hidden internal admin for the support bots (random password, rotated every start)
import json, os, re, secrets, sys
from datetime import datetime, timezone
sys.path.insert(0, "/code")
PW_FILE = "/var/lib/marzban/wave_admin.txt"
_RAW_U = (os.environ.get("WAVE_ADMIN_USER") or "").strip()
# NOT stripped: the policy below rejects surrounding spaces, and stripping
# first made that check dead code — " pass123 " silently became a different
# password ("pass123") than the operator configured and would type.
ENV_P = os.environ.get("WAVE_ADMIN_PASS") or ""
# one password rule for the whole service (same as wave/api/account.py):
# 8+ characters, no more than bcrypt takes, no surrounding spaces. A weak env
# password is never used silently — it is replaced by a random one and reported,
# because a short password on a public console is exactly the "default login" that
# must not exist.
try:
    _pw_bytes = len(ENV_P.encode("utf-8"))
except UnicodeEncodeError:
    _pw_bytes = 73      # lone surrogates (non-UTF-8 env bytes): reject, don't crash the boot
# CR/LF are rejected too: the login is recorded in wave_admin.txt as
# "password: <pw>" on one line, so a newline in it corrupts that record
# (and cannot be typed into the panel's single-line password field anyway)
_PW_OK = bool(ENV_P) and not (len(ENV_P) < 8 or _pw_bytes > 72 or ENV_P.strip() != ENV_P
                              or "\n" in ENV_P or "\r" in ENV_P or "\x00" in ENV_P)
# (the NUL check matches wave/api/account.py: bcrypt stops at NUL, so the
# rest of such a password would not count — an env value cannot carry one
# today, but the stated "one rule" must not drift if the source changes)
if ENV_P and not _PW_OK:
    print("[admin] WARNING: the configured admin password does not meet the policy "
          "(8-72 characters, no leading/trailing spaces) -> a random one is used instead", flush=True)
    ENV_P = ""
if not ENV_P:
    ENV_P = secrets.token_urlsafe(18)
ENV_U = re.sub(r"[^A-Za-z0-9_.@-]", "", _RAW_U)[:32]          # a space or an emoji never throws the login away
if len(ENV_U) < 3 or ENV_U == "wave-system":
    # "wave-system" is the hidden support-bot admin created below: enforcing
    # it as the operator login renamed an owner onto that row (duplicate
    # username -> commit fails every boot) or, on first install, made the
    # operator and the bot the same account with the bot's rotated password
    ENV_U = "admin"
_USER_OK = bool(_RAW_U) and ENV_U == _RAW_U and len(_RAW_U) >= 3
if _RAW_U and not _USER_OK:
    print("[admin] WARNING: WAVE_ADMIN_USER is not a usable username "
          "(3-32 of A-Za-z0-9_.@-, not the reserved wave-system) -> it is not enforced as a fixed login", flush=True)
ADMIN = ENV_U
DEFAULT_PW = ENV_P
# A fixed login is only enforced when BOTH a usable username and a policy-
# passing password are given. This used to be computed before the weak-
# password replacement, so a weak WAVE_ADMIN_PASS stayed "fixed": every
# restart enforced a freshly-minted random password, overwriting whatever
# the operator had set in the panel and invalidating sessions each boot.
FIXED = _USER_OK and _PW_OK
def new_pw():
    return DEFAULT_PW
def save_pw(user, pw):
    try:
        try:
            from wave.crypto import write_private
        except Exception:
            def write_private(path, data, mode=0o600):
                # random O_EXCL tmp: a predictable "<path>.tmp" follows a
                # pre-planted symlink and writes the secret through it
                import tempfile
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".tmp-")
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data.encode() if isinstance(data, str) else data)
                    os.chmod(tmp, mode); os.replace(tmp, path)
                except BaseException:
                    try: os.unlink(tmp)
                    except OSError: pass
                    raise
        write_private(PW_FILE, f"username: {user}\npassword: {pw}\n", 0o600)
    except Exception as e:
        print(f"[admin] WARNING: could not save the password file: {e}", flush=True)
SHOW = []
SYSTEM = "wave-system"
CRED = "/run/wave/system.json"
RESET = os.environ.get("RESET_ADMIN_PASSWORD", "").strip().lower() in ("1", "true", "yes", "on")

from passlib.context import CryptContext
from app.db import GetDB
from app.db.models import Admin
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

def set_pw(a, password):
    a.hashed_password = pwd.hash(password)
    a.is_sudo = True
    if hasattr(a, "password_reset_at"):
        a.password_reset_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)  # whole second: tokens issued right after stay valid

RESELLERS = set()                                   # reseller panels are never promoted / reset
STORE_BROKEN = False                                # reseller file exists but can't be read -> touch no roles at all
_seen = False
for _p in ("/var/lib/marzban/wave_resellers.json", "/var/lib/marzban/wave_resellers.json.bak"):
    if not os.path.exists(_p):
        continue
    _seen = True
    try:
        with open(_p, encoding="utf-8") as _f:
            _d = json.load(_f)
        if not isinstance(_d, dict):
            raise ValueError("bad format")
        RESELLERS = set(_d)
        break
    except Exception:
        continue
else:
    STORE_BROKEN = _seen

with GetDB() as db:
    # sort: query order is unspecified, and RESET/FIXED pick owners[0] when the
    # configured name is absent — that choice must not vary between starts
    panel_admins = sorted((a for a in db.query(Admin).all() if a.username != SYSTEM),
                          key=lambda a: (getattr(a, "id", 0) or 0, a.username or ""))
    owners = [a for a in panel_admins if a.username not in RESELLERS]      # reseller panels are never promoted
    sudo = [a for a in owners if a.is_sudo]
    if STORE_BROKEN and panel_admins:
        # roles are left alone because an owner cannot be told from a
        # reseller — but with NO panel admin at all there is nobody to
        # mis-promote, and blocking first-install creation there locked
        # the operator out entirely (only the hidden bot account existed)
        msg = "[admin] WARNING: reseller data unreadable -> admin roles left exactly as they are this start"
    elif not owners:
        if db.query(Admin).filter(Admin.username == ADMIN).first() is None:
            pw0 = new_pw()
            db.add(Admin(username=ADMIN, hashed_password=pwd.hash(pw0), is_sudo=True))
            SHOW.append((ADMIN, pw0))
            msg = "[admin] first install: admin created"
        else:                                                                  # 'admin' is a reseller's name
            msg = "[admin] WARNING: only reseller admins exist and one is named 'admin'; rename it to recover"
    elif RESET:
        a = next((x for x in owners if x.username == ADMIN), None) or (sudo or owners)[0]
        taken = any(x.username == ADMIN and x is not a for x in panel_admins)   # 'admin' used by a reseller
        if not taken:
            a.username = ADMIN
        pw0 = new_pw()
        set_pw(a, pw0)
        SHOW.append((a.username, pw0))
        msg = "[admin] RESET_ADMIN_PASSWORD -> login reset (remove the variable now)"
    elif FIXED:
        a = next((x for x in owners if x.username == ADMIN), None) or (sudo or owners)[0]
        taken = any(x.username == ADMIN and x is not a for x in panel_admins)
        if taken:
            msg = "[admin] WARNING: WAVE_ADMIN_USER is the name of a reseller panel -> login left as it is"
        else:
            changed = a.username != ADMIN
            a.username = ADMIN
            try:
                same = pwd.verify(ENV_P, a.hashed_password)
            except Exception:
                same = False
            if changed or not same:
                set_pw(a, ENV_P)           # only when it really changed: open panel sessions stay valid otherwise
            a.is_sudo = True
            SHOW.append((ADMIN, ENV_P))
            msg = "[admin] fixed login from WAVE_ADMIN_USER / WAVE_ADMIN_PASS"
    else:
        if not sudo:
            owners[0].is_sudo = True
        msg = "[admin] your admin username/password kept (change them any time from the panel menu)"
    sys_pw = secrets.token_urlsafe(24)
    s = db.query(Admin).filter(Admin.username == SYSTEM).first()
    if s is None:
        db.add(Admin(username=SYSTEM, hashed_password=pwd.hash(sys_pw), is_sudo=True))
    if s is not None:
        set_pw(s, sys_pw)
    db.commit()
    print(msg, flush=True)
for _u, _p in SHOW:
    save_pw(_u, _p)                    # private file only, never the log

try:
    os.makedirs("/run/wave", exist_ok=True)
except OSError as e:
    print(f"[admin] WARNING: could not create /run/wave: {e}", flush=True)
try:
    from wave.crypto import write_private
except Exception:
    def write_private(path, data, mode=0o600):
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data.encode() if isinstance(data, str) else data)
            os.chmod(tmp, mode); os.replace(tmp, path)
        except BaseException:
            try: os.unlink(tmp)
            except OSError: pass
            raise
try:
    write_private(CRED, json.dumps({"username": SYSTEM, "password": sys_pw}), 0o600)
    print("[admin] support bots credentials ready", flush=True)
except Exception as e:
    print(f"[admin] WARNING: could not write support-bot credentials: {e}", flush=True)
