#!/usr/bin/env bash
# UnboundWavee one-command installer for any Linux server with Docker (or where Docker can be installed).
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/jacketmhr456as-rgb/UnboundWavee/main/install.sh)
#   bash install.sh --port 443                    # VPS mode, one open port (default)
#   bash install.sh --port 2096 --domain my.site  # another port / your own domain
#   bash install.sh --mode edge --port 8080 --domain x.example.com   # a platform already gives HTTPS in front of the port
#   bash install.sh ... --panel-path /my/long/secret/path --admin-user me --admin-pass 'strong pass'   # fixed, permanent login
#   bash install.sh --http3                       # also advertise HTTP/3 (QUIC) in VPS mode
#   bash install.sh info | logs | update | restart | uninstall
#   bash install.sh backup  [file.tgz]            # pull the newest verified set off the server
#   bash install.sh restore <file.tgz>            # put a set back (asks first, keeps a safety copy)
set -euo pipefail

REPO="${WAVE_REPO:-https://github.com/jacketmhr456as-rgb/UnboundWavee}"
# Default to the latest RELEASE tag, not the moving branch: an install is reproducible
# and an update is a deliberate act. `--branch main` opts into tracking the branch.
# The tag is pinned by version and, when the release shipped a signed annotated tag,
# by its object — see NOTES in CHANGELOG. Bump this line with every release.
BRANCH="${WAVE_BRANCH:-v1.6.9}"
DIR="${WAVE_DIR:-/opt/unboundwave}"
MODE="vps"; PORT=""; DOMAIN=""; BRAND=""; CHANNEL=""; REALITY_SNI=""; PANEL_PATH=""; ADMIN_USER="${WAVE_ADMIN_USER:-}"; ADMIN_PASS="${WAVE_ADMIN_PASS:-}"; HTTP3=""; CMD="install"; ARG=""
# --admin-user/--admin-pass still work, but WAVE_ADMIN_USER/WAVE_ADMIN_PASS in
# the environment keep the password out of the process list (argv is readable
# by every user on the host while the installer runs)

say()  { printf '\033[1;35m[unboundwave]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[unboundwave] %s\033[0m\n' "$*" >&2; exit 1; }
SUDO=""; [ "$(id -u)" -eq 0 ] || { command -v sudo >/dev/null && SUDO="sudo" || die "run as root (or install sudo)"; }

# accept --opt=value as well as --opt value
_args=()
for _a in "$@"; do
  case "$_a" in
    --port=*|--domain=*|--mode=*|--brand=*|--channel=*|--reality-sni=*|--panel-path=*|--admin-user=*|--admin-pass=*|--dir=*|--branch=*)
      _args+=("${_a%%=*}" "${_a#*=}") ;;
    *) _args+=("$_a") ;;
  esac
done
set -- "${_args[@]}"
while [ $# -gt 0 ]; do
  case "$1" in
    --port|--domain|--mode|--brand|--channel|--reality-sni|--panel-path|--admin-user|--admin-pass|--dir|--branch)
      [ $# -ge 2 ] || die "$1 needs a value" ;;
  esac
  case "$1" in
    --port) PORT="$2"; shift 2;;
    --domain) DOMAIN="$2"; shift 2;;
    --mode) MODE="$2"; shift 2;;
    --brand) BRAND="$2"; shift 2;;
    --channel) CHANNEL="$2"; shift 2;;
    --reality-sni) REALITY_SNI="$2"; shift 2;;
    --panel-path) PANEL_PATH="$2"; shift 2;;
    --admin-user) ADMIN_USER="$2"; shift 2;;
    --admin-pass) ADMIN_PASS="$2"; shift 2;;
    --http3) HTTP3="1"; shift;;
    --dir) DIR="$2"; shift 2;;
    --branch) BRANCH="$2"; shift 2;;
    install|info|logs|update|restart|uninstall|benchmark)
      # one command only: `install.sh info uninstall` used to run the LAST
      # word, so a stray second command could turn a look into a deletion
      [ -z "${_cmd_seen:-}" ] || die "give one command only (already have: $CMD)"
      _cmd_seen=1; CMD="$1"; shift;;
    backup|restore)
      [ -z "${_cmd_seen:-}" ] || die "give one command only (already have: $CMD)"
      _cmd_seen=1
      # these two take an optional positional argument (the archive path).
      # It was read as "$2" after `shift`, which is empty by construction —
      # the documented `install.sh restore file.tgz` never actually ran.
      CMD="$1"; shift
      if [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; then ARG="$1"; shift; fi;;
    -h|--help)
      # embedded, not re-read from $0: under the documented
      # `bash <(curl ...)` form $0 is /dev/fd/63, already consumed by the
      # time this runs, so `sed -n ... "$0"` printed nothing (or errored)
      cat <<'EOF'
UnboundWavee one-command installer for any Linux server with Docker (or where Docker can be installed).

  bash <(curl -fsSL https://raw.githubusercontent.com/jacketmhr456as-rgb/UnboundWavee/main/install.sh)
  bash install.sh --port 443                    # VPS mode, one open port (default)
  bash install.sh --port 2096 --domain my.site  # another port / your own domain
  bash install.sh --mode edge --port 8080 --domain x.example.com   # a platform already gives HTTPS in front of the port
  bash install.sh ... --panel-path /my/long/secret/path --admin-user me --admin-pass 'strong pass'   # fixed, permanent login
  bash install.sh --http3                       # also advertise HTTP/3 (QUIC) in VPS mode
  bash install.sh info | logs | update | restart | uninstall
  bash install.sh backup  [file.tgz]            # pull the newest verified set off the server
  bash install.sh restore <file.tgz>            # put a set back (asks first, keeps a safety copy)
EOF
      exit 0;;
    *) die "unknown option: $1";;
  esac
done
# a relative --dir works from this shell and then breaks every later command
# run from another directory (and uninstall refuses relative paths outright):
# pin it to an absolute path now, and strip trailing slashes so the uninstall
# guard sees /opt, not /opt//, for a top-level directory
case "$DIR" in /*) ;; *) DIR="$PWD/$DIR";; esac
while case "$DIR" in */) true;; *) false;; esac; do DIR="${DIR%/}"; done
[ -n "$DIR" ] || DIR="/"
case "$MODE" in vps|edge) ;; *) die "--mode must be vps or edge";; esac
# grep is line-based: a value like "good.com\nWAVE_ADMIN_PASS=x" passes a
# ^...$ pattern on its first line and then injects a second .env setting.
# No .env-bound value may contain a newline, whatever its own pattern says.
for _v in "$PANEL_PATH" "$ADMIN_USER" "$CHANNEL" "$REALITY_SNI" "$DOMAIN" "$BRAND"; do
  case "$_v" in *$'\n'*|*$'\r'*) die "values must not contain newlines";; esac
done
[ -n "$PORT" ] || { [ "$MODE" = "vps" ] && PORT=443 || PORT=8080; }
case "$PORT" in ''|*[!0-9]*) die "--port must be a number";; esac
# strip leading zeros and cap the length BEFORE arithmetic: bash integers
# wrap modulo 2^64, so --port 18446744073709551659 used to become port 43
# and pass the range check below
PORT="$(printf '%s' "$PORT" | sed 's/^0*//')"; [ -n "$PORT" ] || PORT=0
[ "${#PORT}" -le 5 ] || die "--port out of range"
PORT=$((10#$PORT))   # 0443 is port 443, not a different port for ss/compose/ufw to disagree on
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port out of range"
# edge without --domain is checked after platform-domain auto-detection below
if [ -n "$PANEL_PATH" ]; then
  PANEL_PATH="/${PANEL_PATH#/}"; PANEL_PATH="${PANEL_PATH%/}"
  printf '%s' "$PANEL_PATH" | grep -Eq '^/[A-Za-z0-9/_-]{12,120}$' || die "--panel-path: 12+ characters, only letters, digits, / _ - (example: /team/7f3k9q2m8x)"
  # identity.py ignores a configured path with '//' or one of its reserved
  # routes (RESERVED_PANEL there) and mints a random one instead: refuse
  # here, where the operator can still fix the value they typed
  case "$PANEL_PATH" in
    *//*) die "--panel-path: no empty segment (//)";;
    /api/v1/status|/api/v1/version|/wave-metrics|/api/admin/token|/api/core/config|/api/users/expired)
      die "--panel-path: $PANEL_PATH is a reserved route, pick another path";;
  esac
fi
if [ -n "$ADMIN_USER$ADMIN_PASS" ]; then
  [ -n "$ADMIN_USER" ] && [ -n "$ADMIN_PASS" ] || die "give both --admin-user and --admin-pass"
  printf '%s' "$ADMIN_USER" | grep -Eq '^[A-Za-z0-9_.@-]{3,32}$' || die "--admin-user: 3-32 letters, digits, _ . @ -"
  # wave-system is the hidden internal admin (wave/admin.py): configuring it
  # as the operator login is not enforced there, so the fixed login the
  # operator asked for silently never existed
  [ "$ADMIN_USER" != "wave-system" ] || die "--admin-user: wave-system is reserved, pick another name"
  printf '%s' "$ADMIN_PASS" | grep -Eq '.{8,}' || die "--admin-pass: at least 8 characters"
  # bcrypt takes at most 72 BYTES; a longer password passes here and is then
  # replaced by a random one at boot (wave/admin.py), so refuse it now
  [ "$(printf '%s' "$ADMIN_PASS" | wc -c)" -le 72 ] || die "--admin-pass: at most 72 bytes (bcrypt limit)"
  case "$ADMIN_PASS" in *[[:space:]\'\"\$\`\\]*) die "--admin-pass: no spaces, quotes, \$, \` or backslash";; esac
fi
# Everything below is written into .env, one KEY=value per line, and .env is
# later read by compose AND by shells. A newline (or a quote/$/backtick) in a
# value would inject extra settings or shell code, so each value is held to
# the alphabet its meaning needs instead of being written verbatim.
if [ -n "$BRAND" ]; then
  # a brand may be Persian text; what it may not contain is anything that
  # breaks out of a .env line or a shell word
  if printf '%s' "$BRAND" | grep -q '["'"'"'$`\\#]' || [ "$(printf '%s' "$BRAND" | wc -l)" -gt 0 ]; then die "--brand: no quotes, dollar, backtick, backslash, # or newline"; fi
  [ "${#BRAND}" -le 64 ] || die "--brand: at most 64 characters"
fi
if [ -n "$CHANNEL" ]; then
  printf '%s' "$CHANNEL" | grep -Eq '^https://[A-Za-z0-9._~:/?#@!&()*+,;=%-]+$' \
    || die "--channel: an https:// URL without spaces or quotes"
fi
if [ -n "$REALITY_SNI" ]; then
  # upper case is fine: boot.sh lower-cases the SNI before using it, and a
  # host name copied from a panel often arrives capitalised
  printf '%s' "$REALITY_SNI" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$' \
    || die "--reality-sni: a plain host name (example: www.example.com)"
fi
if [ -n "$DOMAIN" ]; then
  case "$DOMAIN" in *[!A-Za-z0-9.-]*) die "--domain is not a plain host name: '$DOMAIN'";; esac
fi
# BRANCH and REPO reach git as arguments: a value starting with '-' would be
# read as a git option (clone --upload-pack=<cmd> runs a command), so both
# are held to the shape a ref / a repository URL actually has
printf '%s' "$BRANCH" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._/-]*$' \
  && case "$BRANCH" in *..*|*/|*.) false;; *) true;; esac \
  || die "--branch: a plain branch or tag name (example: v1.6.9, main)"
case "$REPO" in -*|*[[:space:]]*) die "WAVE_REPO: not a plain repository URL: '$REPO'";; esac

dc() { $SUDO docker compose --project-directory "$DIR" -f "$DIR/docker-compose.yml" "$@"; }

# the container of this install
cn() { $SUDO docker ps -a --format '{{.Names}}' 2>/dev/null | grep -Ex 'unboundwave' | head -1 || true; }   # no container / daemon down: empty, not a silent pipefail death

show_info() {
  local url c; c="$(cn)"
  # no container (or a stopped one) used to print "not ready yet" plus a login
  # hint and exit 0, which reads like a slow boot instead of no install at all
  [ -n "$c" ] || die "no unboundwave container found (not installed, or Docker is not running)"
  [ "$($SUDO docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = "true" ] \
    || die "the unboundwave container is stopped; see: bash install.sh logs"
  url="$($SUDO docker exec "${c:-unboundwave}" cat /var/lib/marzban/wave_panel.txt 2>/dev/null || true)"
  [ -n "$url" ] || url="$($SUDO docker logs "${c:-unboundwave}" 2>&1 | grep -o 'panel:  https\?://[^ ]*' | tail -1 | sed 's/panel:  //' || true)"   # no panel line yet: grep exits 1 and pipefail killed info silently
  echo
  say "panel:    ${url:-not ready yet, wait a minute and run: bash install.sh info}"
  if $SUDO docker exec "${c:-unboundwave}" test -f /var/lib/marzban/wave_admin.txt 2>/dev/null; then
    $SUDO docker exec "${c:-unboundwave}" cat /var/lib/marzban/wave_admin.txt | sed 's/^/[unboundwave] /'
  else
    say "login:    the one you set in the panel (forgot it? add RESET_ADMIN_PASSWORD=1 to $DIR/.env and run: bash install.sh restart)"
  fi
  $SUDO docker exec "${c:-unboundwave}" grep -q 'self-signed' /var/lib/marzban/logs/app.log 2>/dev/null && say "self-signed certificate: the browser warns once on the panel; configs use the built-in transport, the subscription link is plain http"
  say "(nothing of this is printed in the server log; only this command shows it)"
  # which transport families the subscription advertises (every inbound keeps
  # running; this only controls what a client is offered)
  _fam="$($SUDO docker exec "${c:-unboundwave}" sh -c 'echo ${WAVE_SUB_FAMILIES:-ws,xhttp}' 2>/dev/null || true)"
  say "subscription families: ${_fam:-ws,xhttp}  (WAVE_SUB_FAMILIES)"
  echo
}

case "$CMD" in
  info) show_info; exit 0;;
  benchmark)   # which transports answer fastest from HERE, for the subscription order
    c="$(cn)"; [ -n "$c" ] || die "no container running"
    say "probing the configured transports from this server"
    # every config path answers a GET; the ones the model allows answer fast, a
    # blocked or dead one times out. This is the same order the subscription
    # advertises, measured rather than assumed.
    $SUDO docker exec "$c" sh -c '
      set -e
      ident=/run/wave/identity.json
      [ -s "$ident" ] || { echo "no identity yet: start the stack once"; exit 1; }
      python3 - "$ident" <<PY
import json, os, socket, sys, time
cfg = json.load(open(sys.argv[1]))
try:
    port = int(os.environ.get("WAVE_BENCH_PORT") or 8080)
except ValueError:
    raise SystemExit("WAVE_BENCH_PORT is not a number")
if not 1 <= port <= 65535:
    raise SystemExit("WAVE_BENCH_PORT is out of range")
# WebSocket/HTTPUpgrade paths answer a real upgrade handshake with 101; the
# XHTTP paths answer an ordinary HTTP request. Probing both with a bare
# urllib GET (no Sec-WebSocket-Key/Version) measured how fast nginx said
# 404, then ranked that as the "fastest transport".
WS = ("core", "v", "m", "t", "u")
rows = []
for name in WS + ("x", "s"):
    path = cfg.get(name)
    if not path:
        continue
    if name in WS:
        req = (f"GET {path} HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n")
        want = " 101 "
    else:
        req = f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        want = None
    t0 = time.time()
    ok = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=4) as s:
            s.sendall(req.encode())
            # one recv() may return a partial status line ("HTTP/1.1 " with the
            # 101 in the next segment); read until the line ends or it times out
            buf = b""
            try:
                while b"\n" not in buf and len(buf) < 256:
                    chunk = s.recv(128)
                    if not chunk:
                        break
                    buf += chunk
            except OSError:
                if not buf:
                    raise
            line = buf.decode(errors="ignore")
        ok = (want in line) if want else (" 404 " not in line and " 502 " not in line
                                           and " 503 " not in line and line.startswith("HTTP/"))
    except (OSError, OverflowError):
        ok = False
    rows.append((name, ok, (time.time() - t0) * 1000))
rows.sort(key=lambda r: (not r[1], r[2]))
# The path itself is NOT printed: it is the secret part of the config. Anyone who
# can read this output (a support paste, a CI log, a chat) would otherwise get the
# exact URLs a scanner is looking for. The transport name is enough to pick one.
print("  %-6s %-7s %s" % ("state", "ms", "transport"))
for name, ok, ms in rows:
    print("  %-6s %-7.0f %s" % ("ok" if ok else "no", ms, name))
PY
    ' || say "benchmark needs the container files; is it running?"
    exit 0;;
  logs) # the real log is private (inside the Volume); the docker log only shows a plain web server
    c="$(cn)"
    if $SUDO docker exec "${c:-unboundwave}" test -f /var/lib/marzban/logs/app.log 2>/dev/null; then
      exec $SUDO docker exec "${c:-unboundwave}" tail -n 200 -F /var/lib/marzban/logs/app.log
    else exec $SUDO docker logs -f --tail 200 "${c:-unboundwave}"; fi;;
  restart) dc up -d --force-recreate; sleep 20; show_info; exit 0;;
  uninstall)
    # the directory comes from the environment (WAVE_DIR), so it is checked before
    # anything is deleted: an empty, "/" or "~" value would remove the wrong tree
    # Guard rails that still allow a real install: refine WAVE_DIR must be absolute,
    # must not contain "..", must be deeper than a top-level directory, and must
    # actually contain this project. Any prefix under which a person legitimately
    # installed (or cloned the repo into) is accepted, not only /opt.
    case "$DIR" in
      ""|"/"|"."|"~"|"~/") die "refusing to remove a suspicious directory: '$DIR'" ;;
    esac
    case "$DIR" in /*) ;; *) die "WAVE_DIR must be an absolute path: '$DIR'" ;; esac
    case "$DIR" in *..*) die "refusing to remove a path containing '..': '$DIR'" ;; esac
    # refuse system roots and any single-component path (/opt, /etc, ...), but
    # allow a real install one level down: the default /opt/unboundwave has
    # exactly two slashes and the old slash-count guard refused it
    case "${DIR%/}" in
      /|/bin|/boot|/dev|/etc|/home|/lib|/lib64|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/var)
        die "refusing to remove a top-level directory: '$DIR'" ;;
      /*/*) ;;
      *) die "refusing to remove a top-level directory: '$DIR'" ;;
    esac
    [ -d "$DIR" ] && [ -f "$DIR/docker-compose.yml" ] \
      || die "refusing to remove '$DIR': it does not look like an UnboundWavee install (no docker-compose.yml)"
    read -r -p "Remove UnboundWavee and ALL its data (users, configs)? type YES: " a || true
    [ "$a" = "YES" ] || die "cancelled"
    # if compose cannot stop/remove the stack (daemon down, broken .env), the
    # container and volume survive: deleting the install directory anyway would
    # orphan them and the next install would collide with the old data
    dc down -v || die "could not stop/remove the stack; nothing was deleted (is Docker running?)"
    $SUDO rm -rf -- "$DIR"; say "removed"; exit 0;;
  backup)   # pull the newest verified backup set OFF the server (volume loss is then survivable)
    c="$(cn)"; [ -n "$c" ] || die "no container running"
    out="${ARG:-./unboundwave-backup-$(date -u +%Y%m%d-%H%M%S).tar.gz}"
    # an existing directory as the target: `mv tmp dir` drops the archive
    # INSIDE it under its temp name, the chmod below then locks the
    # directory to 600, and the command still reported success
    [ ! -d "$out" ] || die "backup target is a directory, give a file path: $out"
    [ -d "$(dirname "$out")" ] || die "output directory does not exist: $(dirname "$out")"
    # stream into a temp file in the same directory and rename at the end:
    # writing straight to "$out" truncated a pre-existing backup at that path,
    # and the failure path then deleted it — a failed backup destroyed the
    # previous good one
    _btmp="$(mktemp "$(dirname "$out")/.unboundwave-backup.XXXXXX")" || die "could not create a temp file next to $out"
    # a set covers the database, the install identity, the reseller register, the
    # Reality key and the admin file — everything a full restore needs
    $SUDO docker exec "$c" sh -c '
      set -e
      # the runtime modules live in WAVE_RUNTIME_DIR (a tmpfs), not /opt: the old
      # hard-coded /opt/watchdog.py did not exist, the error was swallowed by ||true,
      # and this command returned the newest OLD set without ever taking a fresh one.
      rt="${WAVE_RUNTIME_DIR:-/opt/wave/_gen}"
      [ -f "$rt/watchdog.py" ] || rt=/opt
      if [ ! -f "$rt/watchdog.py" ]; then echo "no watchdog module found" >&2; exit 4; fi
      # take a fresh set now, and FAIL if it could not be taken. Only a set
      # created by THIS run may be returned: picking the newest pre-existing
      # set would hand back a stale backup labelled as fresh.
      before=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null || true)
      # stdout here IS the tar.gz archive streamed to the output file, so
      # the success line from the backup routine must go to stderr, not into the archive
      python3 "$rt/watchdog.py" --backup-now >&2
      d=""
      for s in /var/lib/marzban/wave_backups/set-*; do
        [ -d "$s" ] || continue
        case "
$before
" in *"
$s
"*) ;; *) d="$s" ;; esac
      done
      [ -n "$d" ] || { echo "no fresh backup set was produced" >&2; exit 3; }
      tar -C "$d" -czf - .
    ' > "$_btmp" \
      || { rm -f "$_btmp"; die "could not produce a fresh backup set (is the volume mounted and writable?)"; }
    # the archive holds the database and the Reality key: owner-only, always
    chmod 600 "$_btmp" || { rm -f "$_btmp"; die "could not restrict permissions on $out"; }
    mv -f -- "$_btmp" "$out" || { rm -f "$_btmp"; die "could not move the backup into place at $out"; }
    chmod 600 "$out" || die "could not restrict permissions on $out"
    say "backup saved to $out ($(wc -c < "$out") bytes)"
    say "keep it off this server: scp it somewhere else, or copy it to your laptop"
    exit 0;;
  restore)  # put a backup set back into the volume (stops the stack, restores, starts it)
    src="${ARG:-}"; [ -n "$src" ] && [ -f "$src" ] || die "usage: bash install.sh restore /path/to/backup.tar.gz"
    c="$(cn)"; [ -n "$c" ] || die "no container running"
    read -r -p "Restore $src over the current data? type YES: " a || true
    [ "$a" = "YES" ] || die "cancelled"

    # ---- the archive is UNTRUSTED. Validate it before anything touches the volume:
    #   * only regular files and directories, no absolute paths, no "..",
    #     no symlinks/hardlinks/devices (a crafted archive could otherwise write
    #     outside /data or replace a file the container later executes)
    #   * a manifest.json must be present and every listed file must be there
    #     with its recorded SHA-256 — that is the same manifest the daily backup
    #     writes, so a truncated or edited set is refused instead of restored
    sh="$(mktemp -d "${TMPDIR:-/tmp}/unboundwave-restore.XXXXXX")" || die "could not create scratch dir"
    mkdir -p "$sh/set"
    # INT/TERM must EXIT, not just clean up: a trap handler without exit lets
    # bash carry on with the next command after SIGTERM, so an interrupted
    # restore deleted its scratch dir and then restored from the empty path
    # docker recreated — wiping the optional state files and reporting success
    trap 'rm -rf "$sh"' EXIT
    trap 'rm -rf "$sh"; exit 130' INT TERM
    if ! tar -tzf "$src" > "$sh/list.txt" 2>"$sh/list.err"; then
      die "not a readable tar.gz: $(head -1 "$sh/list.err")"
    fi
    if grep -Eq '(^/|(^|/)\.\.(/|$))' "$sh/list.txt"; then
      die "archive contains an absolute path or '..' — refusing"
    fi
    # grep exits 1 when nothing is bad; under `set -o pipefail` that killed
    # every restore of a clean archive, silently, at this line.
    # Plain relative names are accepted next to the ./-prefixed ones our own
    # backup writes: a set the operator unpacked and re-packed by hand has
    # no ./ prefix, and every real check (no absolute, no .., no links,
    # manifest hashes, no unlisted files) still applies to it.
    bad="$(grep -Ev '(^\./$|^\./[A-Za-z0-9._/-]+$|^[A-Za-z0-9._][A-Za-z0-9._/-]*$)' "$sh/list.txt" | head -3 || true)"
    [ -z "$bad" ] || die "archive contains unsupported entries: $bad"

    # Reject links and devices from the ARCHIVE LIST, before a single byte is
    # written. The previous order extracted first and checked after, so a symlink
    # in the archive could already have redirected a later member outside the
    # scratch directory (`tar -x` refuses to follow a symlink on the same path it
    # just created, but the check-then-extract race is exactly what a crafted set
    # is built to win). `tar -tvzf` prints one line per member, with the type in
    # the first character: 'l' link, 'h'/'b'/'c'/'p'/'s' device or fifo.
    tar -tvzf "$src" > "$sh/verbose.txt" 2>/dev/null \
      || die "archive could not be listed"
    if awk '{ t = substr($1, 1, 1); if (t == "l" || t == "h" || t == "b" || t == "c" || t == "p" || t == "s") { print; found = 1 } } END { exit found ? 0 : 1 }' "$sh/verbose.txt" > "$sh/links.txt"; then
      die "archive contains links or device files — refusing: $(head -2 "$sh/links.txt" | tr '\n' ' ')"
    fi
    # total extracted size cap, from the listing, before a byte is written:
    # a small .tar.gz must not expand without bound into the scratch space
    _max="${WAVE_RESTORE_MAX_BYTES:-2147483648}"
    case "$_max" in ''|*[!0-9]*) die "WAVE_RESTORE_MAX_BYTES must be a number" ;; esac
    _total="$(awk '{ s += $3 } END { printf "%d", s }' "$sh/verbose.txt")"
    [ "$_total" -le "$_max" ] || die "archive expands to $_total bytes, over the $_max byte restore cap — refusing"
    # extract into a scratch directory; --no-same-owner/--no-same-permissions keep the
    # container's own uid/gid mapping, and --no-overwrite-dir makes a repeated run safe
    tar -xzf "$src" -C "$sh/set" --no-same-owner --no-same-permissions --no-overwrite-dir 2>/dev/null \
      || { rm -rf "$sh/set"; mkdir -p "$sh/set"; die "archive could not be extracted"; }
    # defence in depth: even if tar's listing lied, nothing in the tree may be a link
    if find "$sh/set" -type l | head -1 | grep -q .; then
      die "archive produced a symbolic link — refusing"
    fi
    [ -f "$sh/set/manifest.json" ] || die "archive has no manifest.json — refusing (not a verified backup set)"
    python3 - "$sh/set" <<'PY' || die "backup set failed verification (manifest mismatch) — nothing was changed"
import hashlib, json, os, sys
root = sys.argv[1]
man = json.load(open(os.path.join(root, "manifest.json")))
files = man.get("files") or {}
if not files:
    raise SystemExit("manifest lists no files")
for required in ("db.sqlite3", "wave_identity.json"):
    if required not in files:
        raise SystemExit(f"incomplete backup set: {required} missing — refusing partial restore")
for name, want in files.items():
    if "/" in name or name.startswith("."):
        raise SystemExit(f"manifest names an odd path: {name}")
    p = os.path.join(root, name)
    if not os.path.isfile(p):
        raise SystemExit(f"missing from archive: {name}")
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != want:
        raise SystemExit(f"hash mismatch: {name}")
# every file actually in the archive must be listed (and therefore hashed)
# above: an allowlisted file missing from the manifest used to be copied into
# the volume completely unverified
for dirpath, _dirs, names in os.walk(root):
    for fn in names:
        rel = os.path.relpath(os.path.join(dirpath, fn), root)
        if rel != "manifest.json" and rel not in files:
            raise SystemExit(f"file in archive but not in manifest: {rel}")
print(f"manifest verified: {len(files)} files")
PY

    say "taking a safety copy of the current state first"
    # fresh set first: the newest pre-existing set can be a day old, and
    # restoring over it would lose everything since. The old shape swallowed
    # a failed --backup-now and then tarred the newest OLD set as the safety
    # copy without a word. Now only a set created by this run counts as fresh;
    # falling back to an old set is announced, and the copy lands via a temp
    # file so a failed tar cannot truncate the previous safety copy.
    _stmp="$(mktemp "$(dirname "$src")/.unboundwave-pre-restore.XXXXXX" 2>/dev/null || true)"
    _fresh=""
    if [ -n "$_stmp" ] && $SUDO docker exec "$c" sh -c '
      set -e
      rt="${WAVE_RUNTIME_DIR:-/opt/wave/_gen}"; [ -f "$rt/watchdog.py" ] || rt=/opt
      before=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null || true)
      python3 "$rt/watchdog.py" --backup-now >/dev/null 2>&1
      d=""
      for s in /var/lib/marzban/wave_backups/set-*; do
        [ -d "$s" ] || continue
        case "
$before
" in *"
$s
"*) ;; *) d="$s" ;; esac
      done
      [ -n "$d" ] || exit 3
      tar -C "$d" -czf - .
    ' > "$_stmp" 2>/dev/null && [ -s "$_stmp" ]; then
      _fresh=1
    elif [ -n "$_stmp" ] && $SUDO docker exec "$c" sh -c 'd=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null | sort | tail -1); [ -n "$d" ] && tar -C "$d" -czf - .' > "$_stmp" 2>/dev/null && [ -s "$_stmp" ]; then
      say "WARNING: could not take a fresh safety copy; ${src}.pre-restore.tar.gz holds the newest EXISTING set, which may be old"
    else
      say "WARNING: no safety copy was produced (the volume may have no backup set yet)"
      [ -n "$_stmp" ] && rm -f "$_stmp"; _stmp=""
    fi
    if [ -n "$_stmp" ]; then
      if [ -d "${src}.pre-restore.tar.gz" ]; then
        # mv into a directory would hide the safety copy inside it under
        # its temp name while the message below claimed it was in place
        rm -f "$_stmp"
        say "WARNING: ${src}.pre-restore.tar.gz is a directory; no safety copy was kept"
      else
        [ -n "$_fresh" ] && say "safety copy: ${src}.pre-restore.tar.gz (fresh set)"
        chmod 600 "$_stmp" 2>/dev/null || true
        mv -f -- "$_stmp" "${src}.pre-restore.tar.gz" 2>/dev/null \
          || { rm -f "$_stmp"; say "WARNING: safety copy could not be moved next to $src"; }
      fi
    fi

    dc stop >/dev/null 2>&1 || true
    if [ "$($SUDO docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = "true" ]; then
      die "container is still running (wrong --dir?) — refusing to restore under a live panel"
    fi
    # the verified set is copied in through a scratch directory, then swapped into
    # place file by file: the live database is never half-written by a tar stream
    vol="$($SUDO docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/marzban"}}{{.Name}}{{end}}{{end}}' "$c" 2>/dev/null)"
    [ -n "$vol" ] || die "could not find this install's data volume — refusing to guess"
    $SUDO docker run --rm -v "$vol:/data" \
        -v "$sh/set:/staged:ro" "${WAVE_HELPER_IMAGE_ALPINE:-alpine:3.20}" sh -c '
          set -e
          # two phases: stage EVERY file first, then swap. The old single
          # loop swapped file by file, so a failure halfway (disk full)
          # left a mixed old/new state while claiming nothing had changed.
          trap "rm -f /data/.*.restore" EXIT
          for f in db.sqlite3 wave_identity.json wave_identity.json.bak wave_resellers.json \
                   wave_reality.json wave_admin.txt manifest.json; do
            [ -f "/staged/$f" ] || continue
            cp "/staged/$f" "/data/.$f.restore"
            chmod 600 "/data/.$f.restore" 2>/dev/null || true
          done
          for f in db.sqlite3 wave_identity.json wave_identity.json.bak wave_resellers.json \
                   wave_reality.json wave_admin.txt manifest.json; do
            if [ ! -f "/staged/$f" ]; then
              # true restore: state created after the backup must not mix
              # into the restored old database
              case "$f" in db.sqlite3|wave_identity.json|manifest.json) ;; *) rm -f "/data/$f" ;; esac
              continue
            fi
            mv -f "/data/.$f.restore" "/data/$f"
          done
          # a leftover WAL/journal from the REPLACED database would be
          # replayed into the restored one on next open, resurrecting (or
          # corrupting) transactions the restore was meant to undo
          rm -f /data/db.sqlite3-wal /data/db.sqlite3-shm /data/db.sqlite3-journal
        ' || { dc up -d >/dev/null 2>&1 || true; die "restore failed while writing the volume (check the safety copy before starting the stack)"; }
    dc up -d >/dev/null
    say "restored and verified; run: bash install.sh info"
    exit 0;;
  update)
    [ -d "$DIR/.git" ] || die "not installed in $DIR"
    # an install on a tag is a detached HEAD: `pull --ff-only` refuses it. Move to
    # the pinned tag explicitly instead, and only from an origin that is reachable.
    if [ -n "$($SUDO git -C "$DIR" status --porcelain 2>/dev/null)" ]; then
      say "WARNING: local changes in $DIR will be discarded by the update"
    fi
    cur="$($SUDO git -C "$DIR" describe --tags --exact-match 2>/dev/null || true)"
    say "updating ${cur:-current checkout} to $BRANCH"
    $SUDO git -C "$DIR" fetch -q --tags origin || die "could not reach the git remote"
    # always fetch+checkout the TARGET: pull only updated the current branch
    # (update --branch X never switched), and after a tag->branch switch the
    # detached HEAD made the next pull fail outright
    $SUDO git -C "$DIR" fetch -q origin "$BRANCH" || die "could not fetch $BRANCH"
    $SUDO git -C "$DIR" checkout -q -f FETCH_HEAD
    dc up -d --build; sleep 20; show_info; exit 0;;
esac

# ---------------------------------------------------------------- install
# HTTP/3 needs a UDP listener, and nothing binds UDP in edge mode (the platform
# in front terminates HTTPS on TCP): honouring --http3 there would write the
# WAVE_HTTP3 env, a QUIC override and a firewall opening for a port nothing
# listens on. Warn and drop the flag before any of those are written; the
# stale-override cleanup below then also removes an earlier QUIC override.
if [ "$MODE" = "edge" ] && [ -n "$HTTP3" ]; then
  say "WARNING: --http3 is ignored in edge mode (nothing binds UDP there; HTTP/3 is a VPS-mode option)"
  HTTP3=""
fi
say "mode: $MODE | port: $PORT | domain: ${DOMAIN:-auto, an sslip.io name from this server IP}"
# A platform that already terminates HTTPS hands us its own name. When the
# operator did not pass --domain, take the one the platform advertises, so
# edge mode never has to be told twice.
if [ -z "$DOMAIN" ]; then
  for _pv in PANEL_DOMAIN RAILWAY_PUBLIC_DOMAIN FLY_APP_NAME RENDER_EXTERNAL_HOSTNAME HEROKU_APP_NAME APP_DOMAIN
  do
    _dv="$(printenv "$_pv" 2>/dev/null || true)"
    [ -n "$_dv" ] || continue
    case "$_pv" in
      FLY_APP_NAME)   _dv="${_dv}.fly.dev" ;;
      HEROKU_APP_NAME) _dv="${_dv}.herokuapp.com" ;;
      RAILWAY_PUBLIC_DOMAIN|RENDER_EXTERNAL_HOSTNAME|APP_DOMAIN|PANEL_DOMAIN) ;;
    esac
    # only a plain DNS name is accepted: a stale or wrong platform variable must
    # never end up in a certificate request or in every share link
    case "$_dv" in
      .*|*..*|*[!A-Za-z0-9.-]*) say "ignoring $_pv='$_dv' (not a plain host name)"; continue ;;
    esac
    case "$_dv" in *.*) DOMAIN="$_dv"; say "domain: $_dv (from $_pv)"; break ;; esac
  done
fi
if [ -n "$DOMAIN" ]; then
  case "$DOMAIN" in
    .*|*..*|*[!A-Za-z0-9.-]*) die "--domain is not a plain host name: '$DOMAIN'" ;;
  esac
  [ "${#DOMAIN}" -le 253 ] || die "--domain is longer than a host name can be"
  printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$' \
    || die "--domain is not a plain host name: '$DOMAIN'"
fi
if [ "$MODE" = "edge" ] && [ -z "$DOMAIN" ]; then
  die "edge mode needs a domain: pass --domain, or set PANEL_DOMAIN in the environment"
fi
if ! command -v docker >/dev/null 2>&1; then
  # Installing Docker means running a script as root. The official convenience script
  # is fetched first, its SHA-256 printed, and the operator may pin it with
  # WAVE_DOCKER_SHA256 to refuse an unexpected download:
  #   WAVE_DOCKER_SHA256=<hash> bash install.sh
  say "installing Docker (official convenience script)"
  _dk="$(mktemp)"
  curl -fsSL -o "$_dk" https://get.docker.com || { rm -f "$_dk"; die "could not download the Docker install script"; }
  # Running a remote script as root is the single most dangerous step of an
  # install, so the hash is checked whenever we can compute one. When sha256sum is
  # missing this used to skip the check entirely and run the script anyway, which
  # is exactly the case an attacker would arrange. Now it refuses instead.
  if ! command -v sha256sum >/dev/null 2>&1; then
    rm -f "$_dk"
    if [ "${WAVE_DOCKER_TRUST:-}" = "1" ]; then
      say "WARNING: sha256sum is unavailable; running the Docker script unverified (WAVE_DOCKER_TRUST=1)"
      curl -fsSL -o "$_dk" https://get.docker.com || { rm -f "$_dk"; die "could not download the Docker install script"; }
    else
      die "sha256sum is missing, so the Docker install script cannot be verified.
  Install coreutils (or busybox with sha256sum) and re-run, or set
  WAVE_DOCKER_TRUST=1 if you have inspected the script yourself."
    fi
  else
    _sum="$(sha256sum "$_dk" | cut -d' ' -f1)"
    say "docker script sha256: $_sum"
    if [ -n "${WAVE_DOCKER_SHA256:-}" ]; then
      echo "${WAVE_DOCKER_SHA256}  $_dk" | sha256sum -c - >/dev/null 2>&1 \
        || { rm -f "$_dk"; die "Docker install script does not match WAVE_DOCKER_SHA256 -> refusing to run it"; }
      say "docker script matches WAVE_DOCKER_SHA256"
    elif [ "${WAVE_DOCKER_TRUST:-}" = "1" ]; then
      say "running the Docker script unverified (WAVE_DOCKER_TRUST=1), sha256=$_sum"
    else
      rm -f "$_dk"
      die "refusing to run an unpinned remote script as root.
  The script's sha256 is $_sum
  Re-run with:  WAVE_DOCKER_SHA256=$_sum bash install.sh ...
  or, if you inspected it yourself:  WAVE_DOCKER_TRUST=1 bash install.sh ..."
    fi
  fi
  $SUDO sh "$_dk" || { rm -f "$_dk"; die "Docker install failed; install Docker yourself and re-run"; }
  rm -f "$_dk"
fi
# every later step drives the stack through `docker compose`; a host with
# Docker but no compose plugin must fail here, clearly, not halfway through
$SUDO docker compose version >/dev/null 2>&1 \
  || die "the Docker Compose plugin is missing: install docker-compose-plugin (or Docker Desktop) and re-run"
command -v git >/dev/null 2>&1 || { say "installing git"; ($SUDO apt-get update -qq && $SUDO apt-get install -y -qq git) || ($SUDO dnf install -y git) || ($SUDO yum install -y git) || die "install git first"; }

# the port must be free (an older UnboundWavee ON THIS PORT is fine: compose
# recreates it. A container merely named unboundwave publishing some other
# port used to wave this check through, and the install then died inside
# `docker compose up` with a raw bind error instead of this message.)
_uw_publishes() {  # $1 = tcp|udp: does the running unboundwave publish $PORT/$1?
  $SUDO docker inspect \
    -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{$p}} {{.HostIp}}:{{.HostPort}}{{"\n"}}{{end}}{{end}}' \
    unboundwave 2>/dev/null | grep -Eq "/$1 [^ ]*:$PORT\$"
}
if command -v ss >/dev/null 2>&1 && $SUDO ss -ltnH "sport = :$PORT" | grep -q . && ! _uw_publishes tcp; then
  die "port $PORT/tcp is already used on this server: $($SUDO ss -ltnpH "sport = :$PORT" | head -1)"
fi
# --http3 also binds $PORT/udp (QUIC, via the compose override written
# below): only the TCP listener was checked, so a UDP occupant surfaced as
# a compose bind failure after .env and the override were already written
if [ -n "$HTTP3" ] && command -v ss >/dev/null 2>&1 && $SUDO ss -lunH "sport = :$PORT" | grep -q . && ! _uw_publishes udp; then
  die "port $PORT/udp is already used on this server (needed for --http3): $($SUDO ss -lunpH "sport = :$PORT" | head -1)"
fi

if [ -d "$DIR/.git" ]; then
  # `fetch && checkout` as a bare statement swallows a fetch failure under
  # `set -e` (a failing non-final command in an && list is exempt), so a
  # network error silently rebuilt the OLD checkout and reported success
  say "updating $DIR"
  $SUDO git -C "$DIR" fetch -q origin "$BRANCH" || die "could not fetch $BRANCH (network?); the existing install was left untouched"
  $SUDO git -C "$DIR" checkout -q -f FETCH_HEAD || die "could not check out $BRANCH in $DIR"
else
  say "downloading UnboundWavee to $DIR"; $SUDO git clone -q --depth 1 -b "$BRANCH" "$REPO" "$DIR" || die "could not clone $REPO ($BRANCH) into $DIR"
fi

# Settings that must survive a later `restart`/`update` run WITHOUT this
# shell's environment. BUNDLE_KEY is the sharp one: the build encrypts the
# bundle with the shell value and the first `up` passes it through, but a
# restart without it left hydrate with only the public key and the stack
# crash-looped. WAVE_BIND is the quiet one: losing it rebinds 0.0.0.0.
# The caddy build flags decide what an update rebuild contains.
# Source order: this shell, else the existing .env (written back verbatim).
_env_get() { $SUDO grep -E "^$1=" "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }
_env_has() { $SUDO grep -qE "^$1=" "$DIR/.env" 2>/dev/null; }
_persist() { _pv="${!1:-}"; [ -n "$_pv" ] || _pv="$(_env_get "$1")"; }
_persist BUNDLE_KEY; _bk="$_pv"
if [ -n "${BUNDLE_KEY:-}" ]; then
  printf '%s' "$BUNDLE_KEY" | grep -Eq '^[A-Za-z0-9._~+/=-]{1,256}$' \
    || die "BUNDLE_KEY: letters, digits and . _ ~ + / = - only (it is written to $DIR/.env so restarts keep it)"
fi
_persist WAVE_BIND; _bind="$_pv"
if [ -n "${WAVE_BIND:-}" ]; then
  printf '%s' "$WAVE_BIND" | grep -Eq '^(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9][A-Za-z0-9.-]*)$' \
    || die "WAVE_BIND: an IP address or host name (bracket an IPv6 address: [::1])"
fi
_persist WAVE_VPS_CADDY; _caddy="$_pv"
case "${WAVE_VPS_CADDY:-}" in ''|0|1) ;; *) die "WAVE_VPS_CADDY must be 0 or 1";; esac
_persist WAVE_CADDY_UNVERIFIED; _caddy_unv="$_pv"
case "${WAVE_CADDY_UNVERIFIED:-}" in ''|0|1) ;; *) die "WAVE_CADDY_UNVERIFIED must be 0 or 1";; esac
# subscription families: set in the install shell it reached the container
# through compose pass-through, then a restart without that shell silently
# re-advertised the default families. Persist it like the values above.
# An explicitly EMPTY shell value (advertise nothing) is a real setting in
# route_sync.py, so it is kept distinct from unset here.
if [ -n "${WAVE_SUB_FAMILIES+x}" ]; then _fams="$WAVE_SUB_FAMILIES"; _fams_set=1
else
  _fams="$(_env_get WAVE_SUB_FAMILIES)"
  # an explicitly empty value in the existing .env (advertise nothing) is a
  # real setting too: _env_get returns "" for both present-empty and absent,
  # so key presence decides whether the empty value survives the reinstall
  if _env_has WAVE_SUB_FAMILIES; then _fams_set=1; else _fams_set=""; fi
fi
if [ -n "${WAVE_SUB_FAMILIES:-}" ]; then
  printf '%s' "$WAVE_SUB_FAMILIES" | grep -Eq '^[A-Za-z]+([, ][A-Za-z]+)*$' \
    || die "WAVE_SUB_FAMILIES: a comma list of family names (example: ws,xhttp)"
fi
# timezone: an explicit WAVE_TZ > the host's own zone > UTC. It lands in .env,
# so it gets the same no-injection treatment as every other .env value: a
# newline in WAVE_TZ used to inject extra settings verbatim.
_tz="${WAVE_TZ:-}"
if [ -z "$_tz" ] && [ -f /etc/timezone ]; then _tz="$(tr -d '[:space:]' < /etc/timezone)"; fi
if [ -z "$_tz" ] && [ -L /etc/localtime ]; then _tz="$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')"; fi
if ! printf '%s' "${_tz:-UTC}" | grep -Eq '^[A-Za-z0-9_][A-Za-z0-9_+,./:-]*$' \
   || case "${_tz:-UTC}" in *..*) true;; *) false;; esac; then
  [ -n "${WAVE_TZ:-}" ] && die "WAVE_TZ is not a plain time zone name: '$WAVE_TZ'"
  say "ignoring unrecognised host time zone '${_tz}'; using UTC"; _tz="UTC"
fi

INNER="$PORT"; [ "$MODE" = "edge" ] && INNER=8080
TMP="$(mktemp)"
# the temp file holds the admin password: a failure below (disk full, the
# install step) must not leave it behind in /tmp
trap 'rm -f "$TMP"' EXIT
{
  echo "WAVE_MODE=$MODE"
  echo "WAVE_PUBLIC_PORT=$PORT"
  echo "WAVE_INNER_PORT=$INNER"
  # the container reports the server's own timezone and locale, so a log line
  # or a Date header never stands out from the machine around it
  echo "WAVE_TZ=${_tz:-UTC}"
  [ -n "$_bk" ] && echo "BUNDLE_KEY=$_bk"
  [ -n "$_bind" ] && echo "WAVE_BIND=$_bind"
  [ -n "$_caddy" ] && echo "WAVE_VPS_CADDY=$_caddy"
  [ -n "$_caddy_unv" ] && echo "WAVE_CADDY_UNVERIFIED=$_caddy_unv"
  [ -n "$_fams_set" ] && echo "WAVE_SUB_FAMILIES=$_fams"
  [ -n "$DOMAIN" ] && echo "PANEL_DOMAIN=$DOMAIN"
  [ -n "$BRAND" ] && echo "WAVE_BRAND=$BRAND"
  [ -n "$CHANNEL" ] && echo "WAVE_CHANNEL=$CHANNEL"
  [ -n "$REALITY_SNI" ] && echo "WAVE_REALITY_SNI=$REALITY_SNI"
  [ -n "$PANEL_PATH" ] && echo "WAVE_PANEL_PATH=$PANEL_PATH"
  [ -n "$ADMIN_USER" ] && echo "WAVE_ADMIN_USER=$ADMIN_USER"
  [ -n "$ADMIN_PASS" ] && echo "WAVE_ADMIN_PASS=$ADMIN_PASS"
  [ -n "$HTTP3" ] && echo "WAVE_HTTP3=$HTTP3"
  # keep any extra settings the user added by hand.
  # The pattern needs its closing paren and "=" anchor: without them grep
  # errored, `|| true` swallowed it, and every hand-added setting was lost
  # on reinstall; PANEL_DOMAIN was missing, so it was duplicated instead.
  # read it through $SUDO: .env is root-owned mode 600, so a non-root
  # operator's plain grep failed with permission denied, `|| true` swallowed
  # it, and every hand-added setting was lost on reinstall
  $SUDO test -f "$DIR/.env" && $SUDO grep -vE '^(WAVE_TZ|WAVE_MODE|WAVE_PUBLIC_PORT|WAVE_INNER_PORT|WAVE_BRAND|WAVE_CHANNEL|WAVE_REALITY_SNI|WAVE_PANEL_PATH|WAVE_ADMIN_USER|WAVE_ADMIN_PASS|WAVE_HTTP3|PANEL_DOMAIN|BUNDLE_KEY|WAVE_BIND|WAVE_VPS_CADDY|WAVE_CADDY_UNVERIFIED|WAVE_SUB_FAMILIES)=' "$DIR/.env" || true
} > "$TMP"
$SUDO install -m 600 "$TMP" "$DIR/.env"; rm -f "$TMP"; trap - EXIT

# HTTP/3: compose publishes the QUIC/UDP port only when it is actually wanted.
# docker compose merges docker-compose.override.yml automatically.
if [ -n "$HTTP3" ]; then
  # docker-compose.override.yml is also where an operator keeps their own
  # compose tweaks: never silently overwrite one that is not ours
  if $SUDO test -f "$DIR/docker-compose.override.yml" \
     && ! $SUDO grep -q 'written by install.sh --http3' "$DIR/docker-compose.override.yml" 2>/dev/null; then
    die "$DIR/docker-compose.override.yml exists and was not written by install.sh; merge the QUIC/UDP port mapping into it yourself, or move it aside and re-run"
  fi
  _ovr="$(mktemp)"
  cat > "$_ovr" <<'YML'
# HTTP/3 (QUIC): written by install.sh --http3 — docker compose merges this automatically
services:
  unboundwave:
    ports:
      - "${WAVE_BIND:-0.0.0.0}:${WAVE_PUBLIC_PORT:-443}:7443/udp"
YML
  $SUDO install -m 644 "$_ovr" "$DIR/docker-compose.override.yml" \
    || { rm -f "$_ovr"; die "could not write $DIR/docker-compose.override.yml"; }
  rm -f "$_ovr"
  say "http3: QUIC/UDP mapping written to docker-compose.override.yml"
elif $SUDO test -f "$DIR/docker-compose.override.yml" && $SUDO grep -q 'written by install.sh --http3' "$DIR/docker-compose.override.yml" 2>/dev/null; then
  $SUDO rm -f "$DIR/docker-compose.override.yml"
  say "http3: stale QUIC/UDP override removed (reinstall without --http3)"
fi

# open the port in the server's own firewall when one is active (cloud firewalls are set in the provider's panel)
if command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  if $SUDO ufw allow "$PORT"/tcp >/dev/null; then say "ufw: port $PORT opened"
  else say "WARNING: ufw is active but port $PORT/tcp could not be opened; open it yourself"; fi
  if [ -n "$HTTP3" ]; then
    if $SUDO ufw allow "$PORT"/udp >/dev/null; then say "ufw: port $PORT/udp opened (HTTP/3)"
    else say "WARNING: ufw is active but port $PORT/udp could not be opened; open it yourself"; fi
  fi
fi
if command -v firewall-cmd >/dev/null 2>&1 && $SUDO firewall-cmd -q --state 2>/dev/null; then
  if $SUDO firewall-cmd -q --permanent --add-port="$PORT"/tcp && $SUDO firewall-cmd -q --reload; then say "firewalld: port $PORT opened"
  else say "WARNING: firewalld is active but port $PORT/tcp could not be opened; open it yourself"; fi
  if [ -n "$HTTP3" ]; then
    if $SUDO firewall-cmd -q --permanent --add-port="$PORT"/udp && $SUDO firewall-cmd -q --reload; then say "firewalld: port $PORT/udp opened (HTTP/3)"
    else say "WARNING: firewalld is active but port $PORT/udp could not be opened; open it yourself"; fi
  fi
fi

say "building and starting (first time takes a few minutes)"
dc up -d --build

say "waiting for the panel"
c=""; _ready=""
for i in $(seq 1 90); do
  c="$(cn)"
  # healthz is the proof (200 only when the real panel responds); a stale
  # wave_panel.txt from a previous install must not end the wait early
  # --max-time: without it one hung probe makes the 90-try bound meaningless
  if [ -n "$c" ] && $SUDO docker exec "$c" curl -fsS --noproxy '*' --max-time 3 -o /dev/null http://127.0.0.1:8080/healthz 2>/dev/null; then
    _ready=1; break
  fi
  sleep 4
done
if [ -z "$_ready" ]; then
  say "panel did not come up within ~6 minutes; recent logs:"
  $SUDO docker logs --tail 40 "${c:-unboundwave}" 2>&1 || true
  die "install did not become ready (container ${c:-not found})"
fi
sleep 5
show_info
say "manage: bash $DIR/install.sh info | logs | update | restart | uninstall"