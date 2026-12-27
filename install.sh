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
BRANCH="${WAVE_BRANCH:-v1.2.0}"
DIR="${WAVE_DIR:-/opt/unboundwave}"
LEGACY_DIR="/opt/aizen-panel"
MODE="vps"; PORT=""; DOMAIN=""; BRAND=""; CHANNEL=""; REALITY_SNI=""; PANEL_PATH=""; ADMIN_USER=""; ADMIN_PASS=""; HTTP3=""; CMD="install"

say()  { printf '\033[1;35m[unboundwave]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[unboundwave] %s\033[0m\n' "$*" >&2; exit 1; }
SUDO=""; [ "$(id -u)" -eq 0 ] || { command -v sudo >/dev/null && SUDO="sudo" || die "run as root (or install sudo)"; }

while [ $# -gt 0 ]; do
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
    install|info|logs|update|restart|uninstall|backup|restore) CMD="$1"; shift;;
    -h|--help) sed -n '2,12p' "$0"; exit 0;;
    *) die "unknown option: $1";;
  esac
done
case "$MODE" in vps|edge) ;; *) die "--mode must be vps or edge";; esac
[ -n "$PORT" ] || { [ "$MODE" = "vps" ] && PORT=443 || PORT=8080; }
case "$PORT" in ''|*[!0-9]*) die "--port must be a number";; esac
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port out of range"
[ "$MODE" = "edge" ] && [ -z "$DOMAIN" ] && die "edge mode needs --domain (the address the platform gives you)"
if [ -n "$PANEL_PATH" ]; then
  PANEL_PATH="/${PANEL_PATH#/}"; PANEL_PATH="${PANEL_PATH%/}"
  printf '%s' "$PANEL_PATH" | grep -Eq '^/[A-Za-z0-9/_-]{12,120}$' || die "--panel-path: 12+ characters, only letters, digits, / _ - (example: /team/7f3k9q2m8x)"
fi
if [ -n "$ADMIN_USER$ADMIN_PASS" ]; then
  [ -n "$ADMIN_USER" ] && [ -n "$ADMIN_PASS" ] || die "give both --admin-user and --admin-pass"
  printf '%s' "$ADMIN_USER" | grep -Eq '^[A-Za-z0-9_.@-]{3,32}$' || die "--admin-user: 3-32 letters, digits, _ . @ -"
  printf '%s' "$ADMIN_PASS" | grep -Eq '.{8,}' || die "--admin-pass: at least 8 characters"
  case "$ADMIN_PASS" in *[[:space:]\'\"\$\`\\]*) die "--admin-pass: no spaces, quotes, \$, \` or backslash";; esac
fi

dc() { $SUDO docker compose --project-directory "$DIR" -f "$DIR/docker-compose.yml" "$@"; }

# the container of this install (new name first, the old one for installs upgraded in place)
cn() { $SUDO docker ps -a --format '{{.Names}}' | grep -Ex 'unboundwave|aizen' | head -1; }

# one-time volume migration for installs upgraded in place: the data volume was
# renamed with the project, so carry the old data over before the new container starts
migrate_volume() {
  local old new
  new="unboundwave_unboundwave-data"
  $SUDO docker volume ls --format '{{.Name}}' | grep -qx "$new" && return 0
  for old in aizen-panel_aizen-data aizen_aizen-data; do
    $SUDO docker volume ls --format '{{.Name}}' | grep -qx "$old" || continue
    say "migrating volume $old -> $new (one time)"
    $SUDO docker volume create "$new" >/dev/null || { say "WARNING: could not create $new"; return 0; }
    if ! $SUDO docker run --rm -v "$old:/old" -v "$new:/new" busybox cp -a /old/. /new/ 2>/dev/null; then
      say "WARNING: volume copy failed; your old data stays in $old"
    fi
    return 0
  done
}

show_info() {
  local url c; c="$(cn)"
  url="$($SUDO docker exec "${c:-unboundwave}" cat /var/lib/marzban/wave_panel.txt 2>/dev/null \
        || $SUDO docker exec "${c:-unboundwave}" cat /var/lib/marzban/aizen_panel.txt 2>/dev/null || true)"
  [ -n "$url" ] || url="$($SUDO docker logs "${c:-unboundwave}" 2>&1 | grep -o 'panel:  https\?://[^ ]*' | tail -1 | sed 's/panel:  //')"
  echo
  say "panel:    ${url:-not ready yet, wait a minute and run: bash install.sh info}"
  if $SUDO docker exec "${c:-unboundwave}" test -f /var/lib/marzban/wave_admin.txt 2>/dev/null \
     || $SUDO docker exec "${c:-unboundwave}" test -f /var/lib/marzban/aizen_admin.txt 2>/dev/null; then
    $SUDO docker exec "${c:-unboundwave}" sh -c 'cat /var/lib/marzban/wave_admin.txt 2>/dev/null || cat /var/lib/marzban/aizen_admin.txt' | sed 's/^/[unboundwave] /'
  else
    say "login:    the one you set in the panel (forgot it? add RESET_ADMIN_PASSWORD=1 to $DIR/.env and run: bash install.sh restart)"
  fi
  $SUDO docker exec "${c:-unboundwave}" grep -q 'self-signed' /var/lib/marzban/logs/app.log 2>/dev/null && say "self-signed certificate: the browser warns once on the panel; configs use the built-in transport, the subscription link is plain http"
  say "(nothing of this is printed in the server log; only this command shows it)"
  echo
}

case "$CMD" in
  info) show_info; exit 0;;
  logs) # the real log is private (inside the Volume); the docker log only shows a plain web server
    c="$(cn)"
    if $SUDO docker exec "${c:-unboundwave}" test -f /var/lib/marzban/logs/app.log 2>/dev/null; then
      exec $SUDO docker exec "${c:-unboundwave}" tail -n 200 -F /var/lib/marzban/logs/app.log
    else exec $SUDO docker logs -f --tail 200 "${c:-unboundwave}"; fi;;
  restart) migrate_volume; dc up -d --force-recreate; sleep 20; show_info; exit 0;;
  uninstall)
    read -r -p "Remove UnboundWavee and ALL its data (users, configs)? type YES: " a
    [ "$a" = "YES" ] || die "cancelled"
    dc down -v || true; $SUDO rm -rf "$DIR"; say "removed"; exit 0;;
  backup)   # pull the newest verified backup set OFF the server (volume loss is then survivable)
    c="$(cn)"; [ -n "$c" ] || die "no container running"
    out="${2:-./unboundwave-backup-$(date -u +%Y%m%d-%H%M%S).tar.gz}"
    $SUDO docker exec "$c" sh -c 'd=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null | sort | tail -1); [ -n "$d" ] || { mkdir -p /var/lib/marzban/wave_backups; python3 /opt/watchdog.py --backup-now 2>/dev/null || true; d=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null | sort | tail -1); }; [ -n "$d" ] || exit 3; tar -C "$d" -czf - .' > "$out" \
      || die "could not read a backup set (is the volume mounted?)"
    say "backup saved to $out ($(wc -c < "$out") bytes)"
    say "keep it off this server: scp it somewhere else, or copy it to your laptop"
    exit 0;;
  restore)  # put a backup set back into the volume (stops the stack, restores, starts it)
    src="${2:-}"; [ -n "$src" ] && [ -f "$src" ] || die "usage: bash install.sh restore /path/to/backup.tar.gz"
    c="$(cn)"; [ -n "$c" ] || die "no container running"
    read -r -p "Restore $src over the current data? type YES: " a
    [ "$a" = "YES" ] || die "cancelled"
    say "taking a safety copy of the current state first"
    $SUDO docker exec "$c" sh -c 'd=$(ls -d /var/lib/marzban/wave_backups/set-* 2>/dev/null | sort | tail -1); [ -n "$d" ] && tar -C "$d" -czf /tmp/pre-restore.tgz . && cat /tmp/pre-restore.tgz' > "${src}.pre-restore.tar.gz" || true
    dc stop >/dev/null 2>&1 || true
    $SUDO docker run --rm -i -v unboundwave_unboundwave-data:/data alpine sh -c 'mkdir -p /data && tar -C /data -xzf -' < "$src" \
      || die "restore failed; the previous data is untouched"
    dc up -d >/dev/null
    say "restored; run: bash install.sh info"
    exit 0;;
  update)
    [ -d "$DIR/.git" ] || [ -d "$LEGACY_DIR/.git" ] || die "not installed in $DIR"
    [ -d "$DIR/.git" ] || DIR="$LEGACY_DIR"     # an install made before the rename keeps its directory
    $SUDO git -C "$DIR" pull --ff-only
    migrate_volume
    dc up -d --build; sleep 20; show_info; exit 0;;
esac

# ---------------------------------------------------------------- install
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
    case "$_dv" in *.*) DOMAIN="$_dv"; say "domain: $_dv (from $_pv)"; break ;; esac
  done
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
  _dk="$(mktemp)"; _dksum="$(mktemp)"
  curl -fsSL -o "$_dk" https://get.docker.com || die "could not download the Docker install script"
  if command -v sha256sum >/dev/null 2>&1; then
    _sum="$(sha256sum "$_dk" | cut -d' ' -f1)"
    echo "$_sum  get.docker.com" >> "$_dksum"
    say "docker script sha256: $_sum"
    if [ -n "${WAVE_DOCKER_SHA256:-}" ]; then
      echo "${WAVE_DOCKER_SHA256}  $_dk" | sha256sum -c - >/dev/null 2>&1 \
        || die "Docker install script does not match WAVE_DOCKER_SHA256 -> refusing to run it"
      say "docker script matches WAVE_DOCKER_SHA256"
    else
      say "tip: pass WAVE_DOCKER_SHA256=$_sum on the next run to pin it"
    fi
  fi
  $SUDO sh "$_dk" || die "Docker install failed; install Docker yourself and re-run"
  rm -f "$_dk" "$_dksum"
fi
$SUDO docker compose version >/dev/null 2>&1 || die "docker compose plugin is missing (install docker-compose-plugin)"
command -v git >/dev/null 2>&1 || { say "installing git"; ($SUDO apt-get update -qq && $SUDO apt-get install -y -qq git) || ($SUDO dnf install -y git) || ($SUDO yum install -y git) || die "install git first"; }

# the port must be free (an older UnboundWavee on it is fine)
if command -v ss >/dev/null 2>&1 && $SUDO ss -ltnH "sport = :$PORT" | grep -q . && ! $SUDO docker ps --format '{{.Names}}' | grep -Eq '^(unboundwave|aizen)$'; then
  die "port $PORT is already used on this server: $($SUDO ss -ltnpH "sport = :$PORT" | head -1)"
fi

if [ -d "$DIR/.git" ]; then
  say "updating $DIR"; $SUDO git -C "$DIR" fetch -q origin "$BRANCH" && $SUDO git -C "$DIR" checkout -q "$BRANCH" && $SUDO git -C "$DIR" pull -q --ff-only
else
  say "downloading UnboundWavee to $DIR"; $SUDO git clone -q --depth 1 -b "$BRANCH" "$REPO" "$DIR"
fi

INNER="$PORT"; [ "$MODE" = "edge" ] && INNER=8080
TMP="$(mktemp)"
{
  echo "WAVE_MODE=$MODE"
  echo "WAVE_PUBLIC_PORT=$PORT"
  echo "WAVE_INNER_PORT=$INNER"
  # the container reports the server's own timezone and locale, so a log line
  # or a Date header never stands out from the machine around it
  echo "WAVE_TZ=${WAVE_TZ:-$(cat /etc/timezone 2>/dev/null || echo UTC)}"
  [ -n "$DOMAIN" ] && echo "PANEL_DOMAIN=$DOMAIN"
  [ -n "$BRAND" ] && echo "WAVE_BRAND=$BRAND"
  [ -n "$CHANNEL" ] && echo "WAVE_CHANNEL=$CHANNEL"
  [ -n "$REALITY_SNI" ] && echo "WAVE_REALITY_SNI=$REALITY_SNI"
  [ -n "$PANEL_PATH" ] && echo "WAVE_PANEL_PATH=$PANEL_PATH"
  [ -n "$ADMIN_USER" ] && echo "WAVE_ADMIN_USER=$ADMIN_USER"
  [ -n "$ADMIN_PASS" ] && echo "WAVE_ADMIN_PASS=$ADMIN_PASS"
  [ -n "$HTTP3" ] && echo "WAVE_HTTP3=$HTTP3"
  # keep any extra settings the user added by hand (old and new names both)
  [ -f "$DIR/.env" ] && grep -vE '^(WAVE_TZ|WAVE_MODE|WAVE_PUBLIC_PORT|WAVE_INNER_PORT|WAVE_BRAND|WAVE_CHANNEL|WAVE_REALITY_SNI|WAVE_PANEL_PATH|WAVE_ADMIN_USER|WAVE_ADMIN_PASS|WAVE_HTTP3|AIZEN_MODE|AIZEN_PUBLIC_PORT|AIZEN_INNER_PORT|AIZEN_BRAND|AIZEN_CHANNEL|AIZEN_REALITY_SNI|AIZEN_PANEL_PATH|AIZEN_ADMIN_USER|AIZEN_ADMIN_PASS' "$DIR/.env" || true
} > "$TMP"
$SUDO install -m 600 "$TMP" "$DIR/.env"; rm -f "$TMP"

# HTTP/3: compose publishes the QUIC/UDP port only when it is actually wanted.
# docker compose merges docker-compose.override.yml automatically.
if [ -n "$HTTP3" ] && [ ! -f "$DIR/docker-compose.override.yml" ]; then
  cat > "$DIR/docker-compose.override.yml" <<'YML'
# HTTP/3 (QUIC): written by install.sh --http3 — docker compose merges this automatically
services:
  unboundwave:
    ports:
      - "${WAVE_BIND:-0.0.0.0}:${WAVE_PUBLIC_PORT:-443}:7443/udp"
YML
  say "http3: QUIC/UDP mapping written to docker-compose.override.yml"
fi

# open the port in the server's own firewall when one is active (cloud firewalls are set in the provider's panel)
if command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  $SUDO ufw allow "$PORT"/tcp >/dev/null && say "ufw: port $PORT opened"
  [ -n "$HTTP3" ] && $SUDO ufw allow "$PORT"/udp >/dev/null && say "ufw: port $PORT/udp opened (HTTP/3)"
fi
if command -v firewall-cmd >/dev/null 2>&1 && $SUDO firewall-cmd -q --state 2>/dev/null; then
  $SUDO firewall-cmd -q --permanent --add-port="$PORT"/tcp && $SUDO firewall-cmd -q --reload && say "firewalld: port $PORT opened"
  [ -n "$HTTP3" ] && $SUDO firewall-cmd -q --permanent --add-port="$PORT"/udp && $SUDO firewall-cmd -q --reload && say "firewalld: port $PORT/udp opened (HTTP/3)"
fi

say "building and starting (first time takes a few minutes)"
migrate_volume
dc up -d --build

say "waiting for the panel"
c=""
for i in $(seq 1 90); do
  c="$(cn)"
  # a fresh install writes the console address to a private file once the panel
  # answers; with quiet logging the docker log never carries it, so check both,
  # plus the deploy healthcheck (200 only when the real panel responds)
  if $SUDO docker exec "${c:-unboundwave}" test -s /var/lib/marzban/wave_panel.txt 2>/dev/null \
     || $SUDO docker logs "${c:-unboundwave}" 2>&1 | grep -q 'panel:  https://'; then break; fi
  if [ "$i" = "15" ] && $SUDO docker exec "${c:-unboundwave}" curl -fsS -o /dev/null http://127.0.0.1:8080/healthz 2>/dev/null; then break; fi
  sleep 4
done
sleep 5
show_info
say "manage: bash $DIR/install.sh info | logs | update | restart | uninstall"