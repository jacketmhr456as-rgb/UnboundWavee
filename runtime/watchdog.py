# 🩺 WAVE Doctor: support bot that watches every part of the panel and repairs it automatically
#   nginx down          -> restarts nginx
#   Xray inbound down   -> ports checked every 15s + a REAL WebSocket handshake to each config path every 60s;
#                          if any config stops answering, Xray core is restarted through the panel API
#   panel frozen (3x)   -> kills the frozen panel, the container restarts cleanly (restartPolicy ALWAYS)
#   sub page broken     -> subscription template checked every 15s; missing / edited / Jinja error -> restored from golden copy
#   daily backup        -> consistent copy of the panel database (users, admins) + agency data, last 7 kept
#   RAM almost full     -> gentle core restart BEFORE the server runs out of memory (otherwise Railway kills everything)
#   Xray restart refused by the panel API -> the stuck xray process is stopped, the panel starts a fresh core by itself
#   /wave-status          -> live status of every part (nginx, panel, each config, RAM, last fix), no secrets in it
# Optional Telegram alerts: set DOCTOR_TG_TOKEN + DOCTOR_TG_CHAT
import os, re, signal, socket, subprocess, sys, time, json, urllib.request, urllib.parse

API = "http://127.0.0.1:8000"
# normalise to /name/ : a value without the leading slash ("dashboard") built
# the URL http://127.0.0.1:8000dashboard/, so the panel looked frozen forever
# and the watchdog kill-looped a healthy panel
_dash = (os.environ.get("DASHBOARD_PATH") or "/dashboard/").strip().strip("/")
DASH = f"/{_dash}/" if _dash else "/dashboard/"
TG_TOKEN, TG_CHAT = os.environ.get("DOCTOR_TG_TOKEN"), os.environ.get("DOCTOR_TG_CHAT")
PORTS = {"nginx": 8080, "panel": 8000}
# inbound ports live in their own map: an inbound tag that happens to be
# "nginx"/"panel" must not overwrite the service ports the loop checks
IN_PORTS = {}
WS_PATHS, HTTP_ONLY = {}, set()
# watch exactly the inbounds that runtime_build.py wrote (WS handshake test for WS, port test for the rest)
try:
    for ib in json.load(open("/var/lib/marzban/runtime.json"))["inbounds"]:
        if not isinstance(ib, dict):
            continue
        tag, port = ib.get("tag"), ib.get("port")
        if not isinstance(tag, str) or not tag or tag in IN_PORTS:
            continue
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            continue
        ss = ib.get("streamSettings") if isinstance(ib.get("streamSettings"), dict) else {}
        net = ss.get("network")
        _set = ss.get("wsSettings") or ss.get("httpupgradeSettings") or ss.get("xhttpSettings") or ss.get("splithttpSettings") or {}
        path = _set.get("path") if isinstance(_set, dict) else None
        # only a clean path may go into the handshake request line; anything
        # else (spaces/CRLF from a malformed config) degrades to a port test
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9/_-]{1,200}", path):
            path = ""
        IN_PORTS[tag] = port; WS_PATHS[tag] = path
        if net in ("xhttp", "splithttp", "httpupgrade") or not path:
            # HTTPUpgrade/XHTTP are not WebSocket: a WS handshake probe can
            # fail on a healthy inbound and restart the core in a loop.
            # Port test only. (This used to sit in the pathless branch
            # below, where it could never fire: these inbounds have paths,
            # so they were WS-probed every deep cycle.) Pathless inbounds
            # (Reality) are port-only too, else a dead Reality port is
            # invisible and never repaired.
            HTTP_ONLY.add(tag)
    if not IN_PORTS:
        # a parseable config with no usable inbounds watched NOTHING and
        # reported ok forever; the fallback ports at least get checked
        raise ValueError("xray config has no usable inbounds")
except Exception as e:
    print(f"[doctor] could not read xray config: {e}", flush=True)
    IN_PORTS.update({"wave-inbound": 2004, "vless": 2001, "vmess": 2002, "trojan": 2003})
    try:
        _seg = open("/var/lib/marzban/wave_path").read().strip()
    except Exception:
        _seg = "wave"   # an unreadable fallback file must not kill the doctor (or --backup-now)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", _seg):
        _seg = "wave"
    _b = "/cdn/" + _seg
    WS_PATHS.update({"wave-inbound": _b, "vless": _b + "/v", "vmess": _b + "/m", "trojan": _b + "/t"})

_tg_sent = {}          # message -> last sent time (dedupe)
_tg_times = []         # recent send times (rate limit)
TG_DEDUPE, TG_MAX, TG_WINDOW = 600, 20, 3600


def _tg_allowed(msg, now=None):
    """One alert per distinct message per 10 minutes, at most 20 an hour.

    A flapping part used to send a Telegram message every check cycle, which
    buries the one alert that matters and can get the bot rate-limited."""
    now = time.time() if now is None else now
    if now - _tg_sent.get(msg, 0) < TG_DEDUPE:
        return False
    _tg_times[:] = [t for t in _tg_times if now - t < TG_WINDOW]
    if len(_tg_times) >= TG_MAX:
        return False
    _tg_sent[msg] = now
    _tg_times.append(now)
    if len(_tg_sent) > 500:
        for k in [k for k, v in _tg_sent.items() if now - v >= TG_DEDUPE]:
            _tg_sent.pop(k, None)
    return True


def log(msg):
    print(f"[doctor] {msg}", flush=True)
    if TG_TOKEN and TG_CHAT and _tg_allowed(msg):
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                urllib.parse.urlencode({"chat_id": TG_CHAT, "text": "⚡ " + (os.environ.get("WAVE_BRAND") or "WAVE") + "\n" + msg}).encode(), timeout=8)
        except Exception:
            pass

def up(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return True
    except OSError:
        return False

def http_ok(url):
    try:
        return urllib.request.urlopen(url, timeout=8).status == 200
    except Exception:
        return False

def ws_ok(path):
    """Real end-to-end test: WebSocket handshake through nginx -> Xray. 101 = config path is alive."""
    try:
        s = socket.create_connection(("127.0.0.1", 8080), timeout=10)
        try:
            s.sendall((f"GET {path} HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            line = b""
            _deadline = time.monotonic() + 10
            while b"\r\n" not in line and len(line) < 256:   # one recv may split the status line
                # overall deadline, not per-recv: a slow drip (1 byte every
                # 9s) otherwise blocked the whole watchdog for ~40 minutes
                s.settimeout(max(0.1, _deadline - time.monotonic()))
                chunk = s.recv(256)
                if not chunk:
                    break
                line += chunk
            return b" 101 " in line.split(b"\r\n", 1)[0]
        finally:
            s.close()
    except OSError:
        return False


def _replace_file(dst, data, mode=0o644):
    """atomic replace that never writes through a pre-planted .tmp symlink"""
    tmp = dst + ".tmp"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode())
        os.replace(tmp, dst)
    except BaseException:
        try: os.remove(tmp)
        except OSError: pass
        raise

SUB_T, SUB_G = "/opt/unboundwave/templates/subscription/index.html", "/opt/unboundwave/sub.golden.html"

def sub_ok():
    try:
        t = open(SUB_T, encoding="utf-8").read()
        if 'id="wave-data"' not in t or "</html>" not in t:
            return False
        try:
            import jinja2
            jinja2.Environment().parse(t)
        except ImportError:
            pass
        return True
    except Exception:
        return False

_heal_warned = set()
def _heal_warn_once(key, msg):
    # a broken golden copy would otherwise re-log (and re-write) every 15s
    if key not in _heal_warned:
        _heal_warned.add(key)
        log(msg)

def sub_heal():
    try:
        g = open(SUB_G, encoding="utf-8").read()
        if 'id="wave-data"' not in g or "</html>" not in g:
            _heal_warn_once("sub-golden", "subscription golden copy is itself broken -> not restoring from it")
            return
        _heal_warned.difference_update({"sub-golden", "sub-fail"})
        os.makedirs(os.path.dirname(SUB_T), exist_ok=True)
        _replace_file(SUB_T, g)
        log("subscription page was broken -> restored")
    except Exception as e:
        _heal_warn_once("sub-fail", f"subscription page restore failed: {e}")

DON_T, DON_G = "/opt/unboundwave/donate.html", "/opt/unboundwave/donate.golden.html"

def don_heal():
    """donation page missing or cut -> restored from its golden copy (the config file is never touched: it holds your addresses)"""
    try:
        t = open(DON_T, "rb").read()
        if b"</html>" in t and b"/donate/config.js" in t:
            return
    except Exception:
        pass
    try:
        g = open(DON_G, "rb").read()
        if b"</html>" not in g or b"/donate/config.js" not in g:
            _heal_warn_once("don-golden", "donation golden copy is itself broken -> not restoring from it")
            return
        _heal_warned.difference_update({"don-golden", "don-fail"})
        _replace_file(DON_T, g)
        log("donation page was broken -> restored")
    except Exception as e:
        _heal_warn_once("don-fail", f"donation page restore failed: {e}")

BK_DIR = "/var/lib/marzban/wave_backups"
# everything a full restore needs: users and admins, the reseller register, the
# install identity (secret paths + persona) and the Reality key pair
BK_FILES = ("wave_identity.json", "wave_resellers.json", "wave_reality.json", "wave_admin.txt")


def _env_int(name, default, lo, hi):
    """read a per-deploy healing value from the environment (wave_identity.json
    exports it), clamped to a sane range so a bad value never breaks the loop"""
    try:
        v = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        v = int(default)
    return max(lo, min(hi, v))


BK_KEEP = _env_int("WAVE_BK_KEEP", 7, 3, 30)
BK_EVERY = _env_int("WAVE_BK_EVERY", 86400, 3600, 604800)


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def daily_backup():
    """online sqlite backup (safe while the panel runs) + every state file, in one
    timestamped set with a SHA-256 manifest, so a restore can be VERIFIED.

    Kept in the volume: it survives a container or a bad upgrade. It does NOT
    survive losing the volume, which is why install.sh offers `backup` / `restore`
    for pulling the set off the server and putting it back."""
    import sqlite3, shutil, json as _json
    db = "/var/lib/marzban/db.sqlite3"
    if not os.path.exists(db):
        # False, not a silent success: --backup-now exited 0 and install.sh
        # pulled a stale set believing a fresh one had just been written
        print("[doctor] backup: panel database missing -> no set written", flush=True)
        return False
    os.makedirs(BK_DIR, mode=0o700, exist_ok=True)
    try:
        os.chmod(BK_DIR, 0o700)          # the set holds the admin file and the Reality key
    except Exception:
        pass
    stamp = time.strftime("%Y%m%d-%H%M%S")
    setdir = os.path.join(BK_DIR, f"set-{stamp}")
    _n = 1
    while os.path.lexists(setdir):   # same-second run: never merge into/overwrite a set
        _n += 1
        setdir = os.path.join(BK_DIR, f"set-{stamp}-{_n}")
    try:
        os.makedirs(setdir, mode=0o700)
        manifest = {"created": stamp, "files": {}}
        tmp = os.path.join(setdir, "db.sqlite3.tmp")
        src = sqlite3.connect(db, timeout=30)
        try:
            dst = sqlite3.connect(tmp)
        except BaseException:
            src.close()
            raise
        ok = False
        try:
            src.backup(dst)
            row = dst.execute("PRAGMA integrity_check").fetchone()
            ok = bool(row) and str(row[0]).lower() == "ok"
        finally:
            dst.close()
            src.close()
        if not ok:
            # a set with a broken database must never take the place of a healthy one
            import shutil as _sh
            _sh.rmtree(setdir, ignore_errors=True)
            raise RuntimeError("sqlite integrity_check did not return ok -> no set written")
        os.replace(tmp, os.path.join(setdir, "db.sqlite3"))
        for f in BK_FILES:
            p = os.path.join("/var/lib/marzban", f)
            if os.path.islink(p):
                print(f"[doctor] backup: {f} is a symlink -> skipped (never copy through a link)", flush=True)
                continue
            if os.path.exists(p):
                shutil.copy2(p, os.path.join(setdir, f))
        for name in sorted(os.listdir(setdir)):
            fp = os.path.join(setdir, name)
            if os.path.isfile(fp) and name != "manifest.json":
                manifest["files"][name] = _sha(fp)
        os.chmod(os.path.join(setdir, "db.sqlite3"), 0o600) if os.path.exists(os.path.join(setdir, "db.sqlite3")) else None
        for f in manifest["files"]:
            try:
                os.chmod(os.path.join(setdir, f), 0o600)
            except Exception:
                pass
        mf = os.path.join(setdir, "manifest.json")
        fd = os.open(mf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            _json.dump(manifest, fh, indent=1)
        # Keep the newest BK_KEEP VERIFIED sets. A set that is still being written, or
        # one whose manifest is missing, is not counted as a good one; only complete
        # sets (db + manifest) are rotated, oldest first, so a broken run can never
        # push a healthy set out of the window.
        complete = []
        for n in sorted(os.listdir(BK_DIR)):
            if not n.startswith("set-"):
                continue
            d = os.path.join(BK_DIR, n)
            # verified means the manifest parses and every file it lists is
            # really there: a set with a corrupt manifest must not count as
            # good and push a healthy set out of the rotation window
            try:
                with open(os.path.join(d, "manifest.json"), encoding="utf-8") as fh:
                    _mf = _json.load(fh)
                _files = _mf.get("files") if isinstance(_mf, dict) else None
                # existence is not verification: a set whose db was truncated
                # or corrupted after the manifest was written must not count
                # as good and push a healthy set out of the rotation window
                if isinstance(_files, dict) and "db.sqlite3" in _files and all(
                        isinstance(k, str) and "/" not in k and os.path.isfile(os.path.join(d, k))
                        and not os.path.islink(os.path.join(d, k))
                        and _sha(os.path.join(d, k)) == v for k, v in _files.items()):
                    complete.append(n)
            except Exception:
                pass
        for n in complete[:-BK_KEEP]:
            shutil.rmtree(os.path.join(BK_DIR, n), ignore_errors=True)
        # incomplete sets (no manifest/db) older than a day are debris, not backups
        for n in sorted(os.listdir(BK_DIR)):
            d = os.path.join(BK_DIR, n)
            if n.startswith("set-") and n not in complete:
                try:
                    if time.time() - os.path.getmtime(d) > 86400:
                        shutil.rmtree(d, ignore_errors=True)
                except Exception:
                    pass
    except BaseException:
        # a failed run (disk full, copy error, ...) must not leave a partial
        # set behind: retries would pile debris onto the same full volume
        shutil.rmtree(setdir, ignore_errors=True)
        raise
    print(f"[doctor] backup set {stamp}: {len(manifest['files'])} files, verified", flush=True)
    return True


def token():
    data = urllib.parse.urlencode(json.load(open("/run/wave/system.json"))).encode()
    with urllib.request.urlopen(urllib.request.Request(API + "/api/admin/token", data=data), timeout=8) as r:
        return json.loads(r.read())["access_token"]

def restart_xray():
    req = urllib.request.Request(API + "/api/core/restart", method="POST",
                                 headers={"Authorization": "Bearer " + token()})
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()

def memory():
    """(used, limit) bytes of this container: real app memory (anon), not the file cache that is freed by itself"""
    used = limit = 0
    for stat, lim, key in (("/sys/fs/cgroup/memory.stat", "/sys/fs/cgroup/memory.max", "anon"),
                           ("/sys/fs/cgroup/memory/memory.stat", "/sys/fs/cgroup/memory/memory.limit_in_bytes", "total_rss")):
        try:
            for line in open(stat):
                k, v = line.split()
                if k == key:
                    used = int(v); break
            raw = open(lim).read().strip()
            limit = 0 if raw == "max" else int(raw)
            break
        except Exception:
            continue
    try:
        total = int(next(l for l in open("/proc/meminfo") if l.startswith("MemTotal")).split()[1]) * 1024
        if not limit or limit > total:
            limit = total
    except Exception:
        pass
    return used, limit

def xray_pids():
    """the core runs with a neutral process name (boot.sh copies it to
    telemetry-worker), so match every name the binary can carry"""
    names = {"xray", "telemetry-worker"}
    _exe = os.path.basename(os.environ.get("XRAY_EXECUTABLE_PATH") or "")
    # only an xray-like name may join the kill list: a mis-set path ending in
    # e.g. "python3"/"nginx" would SIGKILL the panel/watchdog/nginx instead
    if "xray" in _exe.lower() or _exe == "telemetry-worker":
        names.add(_exe)
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                cmd = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")[0].decode(errors="ignore")
                if os.path.basename(cmd) in names:
                    out.append(int(d))
            except Exception:
                pass
    return out

last_xray_fix = 0.0
def fix_xray(why):
    """restart Xray through the panel; if the panel refuses, stop the stuck process (the panel restarts the core itself).
    Returns True only when a restart was actually attempted: callers must not
    stamp their own rate-limit / reset their failure counters for a fix the
    cooldown suppressed, or the retry is delayed by a whole extra cycle."""
    global last_xray_fix
    now = time.time()
    if now - last_xray_fix < XRAY_FIX_COOLDOWN:
        return False                 # recently restarted: give it time, do not storm
    last_xray_fix = now
    log(f"{why} -> restarting xray core")
    STATUS["fixes"] += 1; STATUS["last_fix"] = f"{time.strftime('%H:%M:%S')} {why}"
    try:
        restart_xray(); return True
    except Exception as e:
        log(f"xray restart through the panel failed ({e}) -> stopping the stuck xray process")
    for p in xray_pids():
        try:
            os.kill(p, signal.SIGKILL)
        except Exception:
            pass
    return True

STATUS = {"fixes": 0, "last_fix": "", "parts": {}}
BOOTED = time.time()      # process start, used for the uptime counter in metrics.json
def write_status(parts):
    used, limit = memory()
    STATUS["parts"] = parts
    st = {"ok": all(parts.values()), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "parts": parts,
          "ram": {"used_mb": used // 2**20, "limit_mb": limit // 2**20, "percent": round(used * 100 / limit, 1) if limit else 0},
          "auto_fixes": STATUS["fixes"], "last_fix": STATUS["last_fix"]}
    try:
        os.makedirs("/run/wave", exist_ok=True)
        # _replace_file, not open(tmp, "w"): a pre-planted status.json.tmp
        # symlink would be written through (same hardening as the templates)
        _replace_file("/run/wave/status.json", json.dumps(st, ensure_ascii=False, indent=1))
        os.chmod("/run/wave/status.json", 0o644)
    except Exception:
        pass
    # 📊 the operator metrics file, written with the same cadence. Deliberately
    # shaped like an ordinary admin dashboard's counters: uptime, how many parts
    # answer, memory, restart count. No protocol, no brand, no path.
    try:
        up = time.time() - BOOTED
        m = {"uptime_seconds": int(up),
             "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BOOTED)),
             "healthy_parts": sum(1 for v in parts.values() if v),
             "total_parts": len(parts),
             "memory_mb": used // 2**20,
             "memory_limit_mb": limit // 2**20,
             "restarts": STATUS["fixes"],
             "connections_tested": len(WS_PATHS),
             "last_check": st["time"]}
        _replace_file("/run/wave/metrics.json", json.dumps(m, ensure_ascii=False, indent=1))
        os.chmod("/run/wave/metrics.json", 0o644)
    except Exception:
        pass

RAM_LIMIT = _env_int("WAVE_RAM_LIMIT", 97, 80, 99)   # % of the container memory; a restart drops every user, so only when memory is almost gone
last_ram_fix = 0
XRAY_FIX_COOLDOWN = _env_int("WAVE_XRAY_COOLDOWN", 120, 30, 600)   # seconds between automatic core restarts
DEEP_EVERY = _env_int("WAVE_DEEP_EVERY", 4, 2, 8)    # every Nth loop = a full WebSocket handshake
NGINX_BACKOFF = _env_int("WAVE_NGINX_BACKOFF", 30, 10, 120)        # seconds of backoff after a failed nginx restart
PANEL_FAIL_LIMIT = _env_int("WAVE_PANEL_FAIL_LIMIT", 3, 2, 5)      # panel failures before the container is killed
RAM_FIX_MIN_GAP = _env_int("WAVE_RAM_FIX_MIN_GAP", 900, 300, 3600)  # min seconds between RAM fixes


def watch():
    """the long-running loop. It is a function, not module-level code, because
    `--backup-now` has to be reachable: with the sleep and the while at module
    level, the one-shot call below could never run (the process slept for a minute
    and then looped forever) and `install.sh backup` hung, then started a SECOND
    watchdog."""
    global last_ram_fix
    time.sleep(60)  # let everything boot first
    log(f"online, watching nginx / panel / {len(WS_PATHS)} inbounds: {', '.join(WS_PATHS)}")
    panel_fail = xray_fail = deep_fail = 0
    loop = 0
    last_backup = 0
    while True:
        # daily backup (first one 10 minutes after start)
        if time.time() - last_backup > BK_EVERY and loop >= 40:
            try:
                if not daily_backup():
                    raise RuntimeError("no backup set written (database missing)")
                last_backup = time.time()
            except Exception as e:
                log(f"backup failed: {e}")
                last_backup = time.time() - BK_EVERY + min(3600, BK_EVERY // 2) if BK_EVERY <= 7200 else time.time() - BK_EVERY + 3600   # retry in ~1h, not ~23h
        # nginx
        if not up(PORTS["nginx"]):
            log("nginx down -> restarting nginx")
            try:
                subprocess.call(["nginx", "-s", "stop"], stderr=subprocess.DEVNULL, timeout=10)
            except Exception:
                pass
            time.sleep(1)
            try:
                if subprocess.call(["nginx"], timeout=15) != 0:
                    raise RuntimeError("nginx exited non-zero")
            except Exception as e:
                log(f"nginx restart failed: {e}; backing off")
                time.sleep(NGINX_BACKOFF)   # broken config must not spin the watchdog
        # subscription page
        if os.path.exists(SUB_G) and not sub_ok():
            sub_heal()
        if os.path.exists(DON_G):
            don_heal()
        # panel. panel_ok is this loop's truth; panel_fail is only the
        # counter, and resetting it after a kill attempt used to read as
        # "panel healthy" below (status showed panel up, and the xray fix
        # ran against a panel that had just been killed)
        panel_ok = http_ok(API + DASH)
        if panel_ok:
            panel_fail = 0
        else:
            panel_fail += 1
            log(f"panel not responding ({panel_fail}/{PANEL_FAIL_LIMIT})")
            if panel_fail >= PANEL_FAIL_LIMIT:
                log("panel frozen -> restarting container")
                try:
                    _pid = int(open("/run/wave/marzban.pid").read().strip())
                    _cmd = open(f"/proc/{_pid}/cmdline", "rb").read().split(b"\0")
                    # exact argv element only: a stale pid pointing at e.g.
                    # `tail -f marzban.log` must not be killed as "the panel"
                    if not any(c == b"main.py" or c.endswith(b"/main.py") for c in _cmd):
                        raise RuntimeError(f"pid {_pid} is not the panel (stale pid file) -> not killing it")
                    os.kill(_pid, signal.SIGKILL)
                except Exception as e:
                    log(f"could not stop panel: {e}")
                panel_fail = 0
        # xray inbounds: port check every 15s, real WebSocket handshake every 60s (keeps Xray logs clean)
        loop += 1
        deep = loop % DEEP_EVERY == 1
        port_down = [n for n in WS_PATHS if not up(IN_PORTS[n])]
        # handshakes go THROUGH nginx: when nginx itself is down every one
        # fails, and counting that against Xray restarted a healthy core
        # (repeatedly, while nginx was still being repaired above)
        hs_down = [n for n in WS_PATHS if n not in HTTP_ONLY and WS_PATHS[n] and not ws_ok(WS_PATHS[n])] \
            if deep and up(PORTS["nginx"]) else []
        down = sorted(set(port_down) | set(hs_down))
        # separate counters: port checks run every loop, handshakes every
        # DEEP_EVERY loops -- one shared counter was reset by the port-only
        # loops between deep checks, so a handshake-only failure NEVER
        # reached the restart threshold
        if deep:
            deep_fail = deep_fail + 1 if hs_down else 0
        xray_fail = xray_fail + 1 if port_down else 0
        if panel_ok and (xray_fail >= 2 or deep_fail >= 2):
            if fix_xray(f"xray inbounds down {down}"):
                xray_fail = deep_fail = 0
        # RAM: restart Xray gently before memory runs out (at most once every 15 min)
        try:
            used, limit = memory()
            if limit and used * 100 / limit >= RAM_LIMIT and time.time() - last_ram_fix > RAM_FIX_MIN_GAP:
                if fix_xray(f"memory {round(used * 100 / limit)}% full"):
                    last_ram_fix = time.time()
        except Exception as e:
            log(f"ram check failed: {e}")
        # live status for /wave-status
        parts = {"nginx": up(PORTS["nginx"]), "panel": panel_ok, "subscription page": sub_ok() if os.path.exists(SUB_G) else True}
        for n in WS_PATHS:
            # an inbound tag colliding with a service name gets its own key,
            # it must not overwrite the nginx/panel status above
            parts[n if n not in parts else f"inbound {n}"] = n not in down
        write_status(parts)
        time.sleep(15)


if __name__ == "__main__":
    _args = sys.argv[1:]
    if _args == ["--backup-now"]:
        # one-shot: `install.sh backup` asks for a fresh set before pulling it
        raise SystemExit(0 if daily_backup() else 1)
    if _args:
        # an unknown argument used to fall through into the watch loop, so a
        # typo'd one-shot silently started a SECOND watchdog
        print(f"usage: watchdog.py [--backup-now]  (unknown argument: {' '.join(_args)})",
              file=sys.stderr)
        raise SystemExit(2)
    watch()
