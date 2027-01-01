#!/bin/bash
set -e
# 🤫 quiet log (default): the platform / docker log shows only an ordinary web server starting.
#    Everything real (panel, xray, helpers) goes to a private file in the Volume: /var/lib/marzban/logs/app.log
#    WAVE_QUIET=0 brings the full log back to the platform (for debugging a failing deploy).
LOGF=/var/lib/marzban/logs/app.log
if [ "${WAVE_QUIET:-1}" != "0" ] && mkdir -p /var/lib/marzban/logs 2>/dev/null && touch "$LOGF" 2>/dev/null; then
  chmod 700 /var/lib/marzban/logs 2>/dev/null || true; chmod 600 "$LOGF" 2>/dev/null || true
  exec 3>&1
  exec >>"$LOGF" 2>&1
  pub() { echo "$(date -u '+%Y-%m-%d %H:%M:%S') [web] $*" >&3; }
  # keep the private log small (10 MB max, last 2 MB kept)
  ( set +e; umask 077; while sleep 300; do [ "$(stat -c %s "$LOGF" 2>/dev/null || echo 0)" -gt 10485760 ] && { tail -c 2097152 "$LOGF" > "$LOGF.1"; chmod 600 "$LOGF.1" 2>/dev/null; : > "$LOGF"; }; done ) &
else
  pub() { echo "[web] $*"; }
fi
trap 'pub "stopped"' EXIT
pub "starting"
echo "=== WAVE | $(date -u) ==="
# more open connections for nginx + Xray (many users / many tabs at once), never fatal
ulimit -n 65535 2>/dev/null || ulimit -n "$(ulimit -Hn)" 2>/dev/null || true

# quiet process names: the core runs as a generic web worker, not as itself
# quiet process name: the core runs as a generic web worker, not as itself.
# On a read-only rootfs /usr/local/bin cannot be written, so the copy is made into
# /run (tmpfs) instead, and if even that fails the real binary is used: exporting a
# path that does not exist stops Xray from ever starting.
# a stale platform variable pointing at a binary that is not there must not
# stop Xray from ever starting either: only an executable path is honoured
if [ -n "${XRAY_EXECUTABLE_PATH:-}" ] && [ ! -x "$XRAY_EXECUTABLE_PATH" ]; then
  echo "[start] WARNING: XRAY_EXECUTABLE_PATH='$XRAY_EXECUTABLE_PATH' is not executable -> using the bundled core"
  XRAY_EXECUTABLE_PATH=""
fi
if [ -z "${XRAY_EXECUTABLE_PATH:-}" ]; then
  for _dst in /run/xray/telemetry-worker /run/telemetry-worker; do
    mkdir -p "$(dirname "$_dst")" 2>/dev/null || true
    if cp /usr/local/bin/xray "$_dst" 2>/dev/null && chmod +x "$_dst" 2>/dev/null; then
      XRAY_EXECUTABLE_PATH="$_dst"; break
    fi
  done
  XRAY_EXECUTABLE_PATH="${XRAY_EXECUTABLE_PATH:-/usr/local/bin/xray}"
fi
export XRAY_EXECUTABLE_PATH

# No hard-coded env login: the admin lives in the database, so a password changed in the panel really works.
_SU_USER="${SUDO_USERNAME:-}"; _SU_PASS="${SUDO_PASSWORD:-}"
unset SUDO_USERNAME SUDO_PASSWORD
# internal wiring is forced, so a wrong platform variable can never break the panel
export UVICORN_HOST=127.0.0.1
export UVICORN_PORT=8000
export XRAY_JSON=/var/lib/marzban/runtime.json
export SQLALCHEMY_DATABASE_URL=sqlite:////var/lib/marzban/db.sqlite3
# One container owns one SQLite file. Two replicas would open the same file and
# silently corrupt it, so the image says so out loud instead of failing later:
# scale this service to exactly one instance.
_REPLICAS="$(printf '%s' "${RAILWAY_REPLICA_COUNT:-}" | tr -cd '0-9' | sed 's/^0*//')"
if [ -n "$_REPLICAS" ] && { [ "${#_REPLICAS}" -gt 6 ] || [ "$_REPLICAS" -gt 1 ]; }; then
  echo "[start] FATAL: ${RAILWAY_REPLICA_COUNT} replicas share one SQLite volume; run a single replica"
  exit 1
fi
case "${RAILWAY_REPLICA_COUNT:-}" in
  ''|*[!0-9]*)
    [ -n "${RAILWAY_REPLICA_COUNT:-}" ] && \
      echo "[start] WARNING: RAILWAY_REPLICA_COUNT='${RAILWAY_REPLICA_COUNT}' is not a number; single-replica check skipped" ;;
esac
# The console keeps its token in localStorage (the panel's own admin UI does), so a
# stolen token is a stolen session. Seven days was too generous: one day is enough
# for a working session and cheap to replace. Override only if you really need more.
JWT_ACCESS_TOKEN_EXPIRE_MINUTES="${JWT_ACCESS_TOKEN_EXPIRE_MINUTES:-1440}"
case "$JWT_ACCESS_TOKEN_EXPIRE_MINUTES" in ''|*[!0-9]*) JWT_ACCESS_TOKEN_EXPIRE_MINUTES=1440;; esac
JWT_ACCESS_TOKEN_EXPIRE_MINUTES="$(printf '%s' "$JWT_ACCESS_TOKEN_EXPIRE_MINUTES" | sed 's/^0*//')"
[ -n "$JWT_ACCESS_TOKEN_EXPIRE_MINUTES" ] || JWT_ACCESS_TOKEN_EXPIRE_MINUTES=0
# a token in localStorage is a stolen session waiting to happen: cap the
# lifetime at one day even when the environment asks for more (revocation on
# password change/rename already happens via password_reset_at)
[ "${#JWT_ACCESS_TOKEN_EXPIRE_MINUTES}" -gt 4 ] && JWT_ACCESS_TOKEN_EXPIRE_MINUTES=1440
[ "$JWT_ACCESS_TOKEN_EXPIRE_MINUTES" -gt 1440 ] 2>/dev/null && JWT_ACCESS_TOKEN_EXPIRE_MINUTES=1440
[ "$JWT_ACCESS_TOKEN_EXPIRE_MINUTES" -lt 5 ] && JWT_ACCESS_TOKEN_EXPIRE_MINUTES=5
export JWT_ACCESS_TOKEN_EXPIRE_MINUTES
export DOCS=False
export CUSTOM_TEMPLATES_DIRECTORY=/opt/unboundwave/templates/
export SUBSCRIPTION_PAGE_TEMPLATE=subscription/index.html
export WAVE_REPO="${WAVE_REPO:-https://github.com/jacketmhr456as-rgb/UnboundWavee}"
export SUB_SUPPORT_URL="${WAVE_SUPPORT_URL:-${WAVE_CHANNEL:-}}"
SUB_UPDATE_INTERVAL="${SUB_UPDATE_INTERVAL:-6}"
case "$SUB_UPDATE_INTERVAL" in ''|*[!0-9]*) SUB_UPDATE_INTERVAL=6;; esac
SUB_UPDATE_INTERVAL="$(printf '%s' "$SUB_UPDATE_INTERVAL" | sed 's/^0*//')"
# 0 / absurd values make apps hammer the subscription endpoint or never refresh
if [ -z "$SUB_UPDATE_INTERVAL" ] || [ "${#SUB_UPDATE_INTERVAL}" -gt 3 ] || [ "$SUB_UPDATE_INTERVAL" -gt 168 ]; then SUB_UPDATE_INTERVAL=6; fi
export SUB_UPDATE_INTERVAL

# every app gets plain share links: the app builds its own config, so no panel JSON template can break a connection
export USE_CUSTOM_JSON_FOR_V2RAYNG="${USE_CUSTOM_JSON_FOR_V2RAYNG:-False}"
export USE_CUSTOM_JSON_FOR_V2RAYN="${USE_CUSTOM_JSON_FOR_V2RAYN:-False}"
export USE_CUSTOM_JSON_FOR_STREISAND="${USE_CUSTOM_JSON_FOR_STREISAND:-False}"
export USE_CUSTOM_JSON_FOR_HAPP="${USE_CUSTOM_JSON_FOR_HAPP:-False}"

mkdir -p /var/lib/marzban /run/wave /opt/unboundwave/site
# the runtime bundle is hydrated into this directory by start.sh (a tmpfs, because
# the image root is read-only). Anything below that reads a generated module uses it.
RT="${WAVE_RUNTIME_DIR:-/opt/wave/_gen}"
export WAVE_RUNTIME_DIR="$RT"
mkdir -p "$RT"
[ -f "$RT/runtime_build.py" ] || RT=/opt     # not hydrated (an image without a bundle)
export RT
chmod 700 /run/wave 2>/dev/null || true

# 🔐 per-install identity: config paths, secret panel path + cookie key, subscription path, persona
_IDENT_OUT="$(python /opt/wave/identity.py)" || { echo "[wave] FATAL: could not create the install identity"; exit 1; }
eval "$_IDENT_OUT" || { echo "[wave] FATAL: install identity exports are invalid"; exit 1; }
[ -n "${WAVE_PANEL:-}" ] && [ -n "${WAVE_KEY:-}" ] && [ -n "${WAVE_SUB:-}" ] \
  && [ -n "${WAVE_P_CORE:-}" ] && [ -n "${WAVE_P_V:-}" ] && [ -n "${WAVE_P_M:-}" ] \
  && [ -n "${WAVE_P_T:-}" ] && [ -n "${WAVE_P_U:-}" ] && [ -n "${WAVE_P_X:-}" ] \
  && [ -n "${WAVE_P_S:-}" ] || { echo "[wave] FATAL: install identity is incomplete"; exit 1; }
export DASHBOARD_PATH="${WAVE_PANEL}/"
export XRAY_SUBSCRIPTION_PATH="$WAVE_SUB"
export WAVE_WS_BASE="$WAVE_P_CORE"          # kept for older helper code
[ "$WAVE_LEGACY" = "1" ] && echo "[wave] existing data found: config paths, subscription links and users are kept"
# the brand of this install matches the website persona it shows (wave/personas.py)
export WAVE_BRAND="${WAVE_BRAND:-${WAVE_SITE_NAME:-Unbound Wave}}"
export WAVE_BRAND_FA="${WAVE_BRAND_FA:-}"
# The brand reaches the <title> of the panel, the subscription page and every
# config name. Strip anything that could break out of an HTML attribute or a JSON
# string before it is used (the renderer escapes again; this is the first line).
WAVE_BRAND="$(printf '%s' "$WAVE_BRAND" | python3 -c 'import sys; print("".join(c for c in sys.stdin.read() if c.isalnum() or c in " ._-")[:32], end="")')"
[ -n "$WAVE_BRAND" ] || WAVE_BRAND="Unbound Wave"
export WAVE_BRAND
WAVE_BRAND_FA="$(printf '%s' "$WAVE_BRAND_FA" | python3 -c 'import sys; print("".join(c for c in sys.stdin.read() if c not in "<>\"\x27\\")[:32], end="")')"
export WAVE_BRAND_FA
# the container's clock and locale come from the environment; a value that is not a
# known zone would make every timestamp nonsense, so only a sane pattern is passed on
case "${TZ:-}" in
  '') ;;
  *[!A-Za-z0-9/_+-]*|/*|*//*|*/) unset TZ ;;
  *) export TZ ;;
esac
# what apps see when they fetch the subscription: title, support link, auto-update every 6h
export SUB_PROFILE_TITLE="$WAVE_BRAND"

# 🖥 where this runs
#   edge (default): a platform gives HTTPS in front of port 8080 (Railway and similar HTTPS edges)
#   vps           : a bare server with ONE open port. This container does everything on that port itself:
#                   TLS (real certificate when the port is 443, else self-signed), Reality, configs and the panel.
WAVE_MODE="$(printf '%s' "${WAVE_MODE:-edge}" | tr 'A-Z' 'a-z' | tr -d ' \t')"
case "$WAVE_MODE" in edge|vps) ;; *) echo "[start] WARNING: WAVE_MODE '$WAVE_MODE' is not edge/vps -> edge"; WAVE_MODE=edge;; esac
export WAVE_MODE
[ "$WAVE_MODE" = "edge" ] && export WAVE_TLS_SELF=0
if [ "$WAVE_MODE" = "vps" ]; then
  PUB_PORT="${WAVE_PUBLIC_PORT:-443}"
  case "$PUB_PORT" in ''|*[!0-9]*) PUB_PORT=443;; esac
  PUB_PORT="$(printf '%s' "$PUB_PORT" | sed 's/^0*//')"; [ -n "$PUB_PORT" ] || PUB_PORT=0
  if [ "${#PUB_PORT}" -gt 5 ] || [ "$PUB_PORT" -lt 1 ] || [ "$PUB_PORT" -gt 65535 ]; then
    echo "[vps] WARNING: WAVE_PUBLIC_PORT '$PUB_PORT' is out of range -> 443"; PUB_PORT=443
  fi
  case "$PUB_PORT" in 8000|8080|8081|8088|8090|7443|200[0-9]|2010)
    echo "[vps] FATAL: port $PUB_PORT is used inside the container, pick another (443 is best)"; exit 1;; esac
  export WAVE_PUBLIC_PORT="$PUB_PORT"
  _valid_ipv4() {
    case "$1" in *[!0-9.]*|.*|*.|*..*) return 1;; *.*.*.*.*) return 1;; *.*.*.*) ;; *) return 1;; esac
    _o1="${1%%.*}"; _rest="${1#*.}"; _o2="${_rest%%.*}"; _rest="${_rest#*.}"
    _o3="${_rest%%.*}"; _o4="${_rest#*.}"
    case "$_o4" in *.*) return 1;; esac
    for _o in "$_o1" "$_o2" "$_o3" "$_o4"; do
      [ -n "$_o" ] && [ "${#_o}" -le 3 ] && [ "$_o" -le 255 ] 2>/dev/null || return 1
    done
  }
  if [ -n "${WAVE_PUBLIC_IP:-}" ] && ! _valid_ipv4 "$WAVE_PUBLIC_IP"; then
    echo "[vps] WARNING: WAVE_PUBLIC_IP '$WAVE_PUBLIC_IP' is not an IPv4 address -> ignored"
    WAVE_PUBLIC_IP=""
  fi
  if [ -z "${WAVE_PUBLIC_IP:-}" ]; then
    for u in https://api.ipify.org https://ipv4.icanhazip.com https://ifconfig.me/ip https://checkip.amazonaws.com; do
      WAVE_PUBLIC_IP="$(curl -4 -fsS --max-time 6 "$u" 2>/dev/null | tr -cd '0-9.')" && _valid_ipv4 "$WAVE_PUBLIC_IP" && break
      WAVE_PUBLIC_IP=""
    done
  fi
  export WAVE_PUBLIC_IP
  [ -n "$WAVE_PUBLIC_IP" ] || echo "[vps] WARNING: could not find this server's public IP (set WAVE_PUBLIC_IP)"
  if [ -z "${PANEL_DOMAIN:-}" ] && [ -n "$WAVE_PUBLIC_IP" ]; then
    export PANEL_DOMAIN="$(echo "$WAVE_PUBLIC_IP" | tr . -).sslip.io"     # free name that points to this IP
    echo "[vps] no domain given -> using $PANEL_DOMAIN"
  fi
  if [ "$PUB_PORT" != "443" ] || [ "${WAVE_TLS_SELF:-0}" = "1" ]; then
    export WAVE_TLS_SELF=1
    echo "[vps] port $PUB_PORT: no public certificate possible (that needs port 443) -> Reality configs only;"
    echo "[vps]   the panel uses a self-signed certificate, the subscription link is plain http on the same port"
  else
    export WAVE_TLS_SELF=0
  fi
  echo "[vps] one public port: $PUB_PORT (TLS configs + Reality + panel)"
fi

# Reality SNI normalised ONCE here so runtime_build (serverNames), the stream
# map below and route_sync (share links) all inherit the same value
WAVE_REALITY_SNI="$(printf '%s' "${WAVE_REALITY_SNI:-www.speedtest.net}" | tr 'A-Z' 'a-z' | tr -cd 'a-z0-9.-')"
case "$WAVE_REALITY_SNI" in ''|.*|*.|*..*|*[!a-z0-9.-]*) WAVE_REALITY_SNI="www.speedtest.net";; esac
printf '%s' "$WAVE_REALITY_SNI" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' || WAVE_REALITY_SNI="www.speedtest.net"
export WAVE_REALITY_SNI
if ! python "$RT/runtime_build.py"; then
  # safety net: never a dead deploy because of the config builder -> last good config, else the plain repo config
  echo "[lock] WARNING: config builder failed -> using the last good config"
  # non-empty is not "good": the builder backs a corrupt config up but leaves
  # the corrupt file in place until its final write, so a builder crash kept
  # the corrupt file and Xray never started. Only a parseable config is kept.
  if ! python3 -c 'import json; json.load(open("/var/lib/marzban/runtime.json"))' 2>/dev/null; then
    # plain repo copy has default paths and no locked inbound: nginx would
    # proxy the identity's secret paths to inbounds that reject them.
    # Patch paths/tag from the identity and prepend the anchor inbound.
    RT="$RT" python3 - <<'PYF' || cp "$RT/runtime.json" /var/lib/marzban/runtime.json
import json, os
rt = os.environ["RT"]
cfg = json.load(open(rt + "/runtime.json"))
paths = {"VLESS WS": os.environ.get("WAVE_P_V"), "VMESS WS": os.environ.get("WAVE_P_M"),
         "TROJAN WS": os.environ.get("WAVE_P_T")}   # runtime.json tags, not protocol names
for ib in cfg.get("inbounds", []):
    p = paths.get(ib.get("tag"))
    ss = ib.get("streamSettings") or {}
    if p and isinstance(ss.get("wsSettings"), dict):
        ss["wsSettings"]["path"] = p
try:
    anchor = json.load(open(rt + "/anchor.json"))
    anchor["tag"] = os.environ.get("WAVE_TAG") or anchor.get("tag")
    if os.environ.get("WAVE_P_CORE"):
        anchor["streamSettings"]["wsSettings"]["path"] = os.environ["WAVE_P_CORE"]
    cfg["inbounds"] = [anchor] + [i for i in cfg.get("inbounds", []) if i.get("port") != anchor.get("port")]
except Exception:
    pass
json.dump(cfg, open("/var/lib/marzban/runtime.json", "w"))
PYF
  fi
fi
# runtime.json carries the Reality private key: owner-only, whichever path wrote it
chmod 600 /var/lib/marzban/runtime.json 2>/dev/null || true

_clean_dom() { printf '%s' "$1" | sed -E 's#^[a-zA-Z]+://##; s#/.*$##; s#:[0-9]+$##; s#\.$##' | tr 'A-Z' 'a-z'; }
PUBLIC_DOMAIN="$(_clean_dom "${PANEL_DOMAIN:-}")"
[ -n "$PUBLIC_DOMAIN" ] || PUBLIC_DOMAIN="$(_clean_dom "${RAILWAY_PUBLIC_DOMAIN:-}")"
# A host name is nearly always typed by a person (or copied from a platform panel),
# but it lands, unquoted, inside a Caddy site block, an nginx server_name and every
# share link. One stray space or brace and the generated config is broken or worse,
# so anything that is not a plain DNS name is refused instead of used.
case "$PUBLIC_DOMAIN" in
  '') ;;
  *)
    if printf '%s' "$PUBLIC_DOMAIN" | grep -Eqv '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$' \
       || [ "${#PUBLIC_DOMAIN}" -gt 253 ]; then
      echo "[start] WARNING: PANEL_DOMAIN '$PUBLIC_DOMAIN' is not a valid host name -> ignored"
      PUBLIC_DOMAIN="$(_clean_dom "${RAILWAY_PUBLIC_DOMAIN:-}")"
      printf '%s' "$PUBLIC_DOMAIN" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$' || PUBLIC_DOMAIN=""
    fi ;;
esac
export PANEL_DOMAIN="$PUBLIC_DOMAIN"
if [ "$WAVE_MODE" = "vps" ] && [ "$WAVE_TLS_SELF" != "1" ]; then
  case "$PUBLIC_DOMAIN" in
    ''|*[!a-z0-9.-]*)
      export WAVE_TLS_SELF=1
      echo "[vps] no public domain -> self-signed certificate (set PANEL_DOMAIN for a real one)" ;;
    *.*)
      case "$PUBLIC_DOMAIN" in *[!0-9.]*) ;; *)
        export WAVE_TLS_SELF=1
        echo "[vps] PANEL_DOMAIN is an IP address -> self-signed certificate (set a domain for a real one)" ;; esac ;;
    *)
      export WAVE_TLS_SELF=1
      echo "[vps] PANEL_DOMAIN '$PUBLIC_DOMAIN' is not a public name -> self-signed certificate" ;;
  esac
fi
PUBLIC_ORIGIN="https://$PUBLIC_DOMAIN"
[ "$WAVE_MODE" = "vps" ] && [ "$WAVE_PUBLIC_PORT" != "443" ] && PUBLIC_ORIGIN="https://$PUBLIC_DOMAIN:$WAVE_PUBLIC_PORT"
SUB_ORIGIN="$PUBLIC_ORIGIN"
# no trusted certificate and no CDN: apps could not fetch an https subscription, so it is served as plain http on the same port
[ "$WAVE_MODE" = "vps" ] && [ "$WAVE_TLS_SELF" = "1" ] && SUB_ORIGIN="http://${WAVE_PUBLIC_IP:-$PUBLIC_DOMAIN}:$WAVE_PUBLIC_PORT"
if [ -z "$XRAY_SUBSCRIPTION_URL_PREFIX" ] && [ -n "$PUBLIC_DOMAIN" ]; then
  export XRAY_SUBSCRIPTION_URL_PREFIX="$SUB_ORIGIN"
fi
echo "[start] domain: ${PUBLIC_DOMAIN:-NOT SET (set PANEL_DOMAIN)}"
[ -d /var/lib/marzban ] && touch /var/lib/marzban/.write-test && rm -f /var/lib/marzban/.write-test \
  || echo "[start] WARNING: /var/lib/marzban not writable"
mountpoint -q /var/lib/marzban 2>/dev/null || echo "[start] WARNING: /var/lib/marzban is not a mounted volume, data resets on redeploy"

# 🌐 the public website (what a visitor sees)
python /opt/wave/site.py /opt/unboundwave/site "$WAVE_SITE" "$PUBLIC_DOMAIN" || {
  echo "[site] WARNING: website builder failed -> minimal page"
  printf '<!doctype html><meta charset="utf-8"><title>Welcome</title><h1>Welcome</h1>\n' > /opt/unboundwave/site/index.html
  printf '<!doctype html><meta charset="utf-8"><title>Not found</title><h1>404</h1>\n' > /opt/unboundwave/site/__wave_404.html
}
# chmod changes modes only: the deterministic mtimes the site builder set stay
# intact, so ETag/Last-Modified are identical across restarts
chmod -R a+rX /opt/unboundwave/site
SITE_SRC="${WAVE_SITE_SOURCE:-${WAVE_SITE_MIRROR:-}}"
if [ -n "$SITE_SRC" ]; then
  UP="$(printf '%s' "$SITE_SRC" | sed -E 's#^[a-zA-Z]+://##; s#/.*$##' | tr 'A-Z' 'a-z')"
  _UP_PORT="${UP##*:}"; [ "$_UP_PORT" = "$UP" ] && _UP_PORT=443
  if ! printf '%s' "$UP" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*(:[0-9]{1,5})?$' \
     || [ "$_UP_PORT" -lt 1 ] 2>/dev/null || [ "$_UP_PORT" -gt 65535 ] 2>/dev/null; then
    echo "[site] WARNING: WAVE_SITE_SOURCE host '$UP' is not valid -> static site kept"
    UP=""
  fi
  if [ -n "$UP" ]; then
  UP_HOST="${UP%%:*}"
  # resolve the mirror at request time, like the relay below: a literal
  # proxy_pass host is resolved while nginx loads its config, so one DNS
  # hiccup (or a typo'd mirror host) made nginx refuse the WHOLE config and
  # dropped the install into the emergency panel-only mode, configs down.
  _MRES="$(awk '/^nameserver/ { print $2; exit }' /etc/resolv.conf 2>/dev/null)"
  case "$_MRES" in *[!0-9a-fA-F.:]*) _MRES="";; *:*) _MRES="[$_MRES]";; esac
  if [ -z "$_MRES" ] && ! printf '%s' "$UP_HOST" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "[site] WARNING: no nameserver in /etc/resolv.conf to resolve $UP_HOST -> static site kept"
    UP=""
  else
  _MRES_LINE="# mirror host is an IP literal: no resolver needed"
  [ -n "$_MRES" ] && _MRES_LINE="resolver ${_MRES} valid=60s ipv6=off; resolver_timeout 5s;"
  cat > /etc/nginx/conf.d/site.inc <<NGX
location / {
  ${_MRES_LINE}
  set \$wave_mirror https://${UP};
  proxy_pass \$wave_mirror;
  proxy_ssl_server_name on;
  proxy_ssl_name ${UP_HOST};
  proxy_set_header Host ${UP};
  proxy_set_header Accept-Encoding "";
  proxy_set_header X-Forwarded-For "";
  # the gate cookie is this install's console key: it must never be sent to
  # the mirrored upstream, which is somebody else's server
  proxy_set_header Cookie "";
  proxy_set_header Authorization "";
  proxy_set_header X-Wave-Key "";
  proxy_set_header X-Real-IP "";
  # the Referer of a same-origin navigation from the subscription page is the
  # subscription link itself (token included): never hand it to the mirror
  proxy_set_header Referer "";
  proxy_redirect https://${UP}/ /;
  proxy_cookie_domain ${UP_HOST} \$host;
  proxy_hide_header Strict-Transport-Security;
  sub_filter_once off;
  sub_filter_types text/css application/javascript;
  sub_filter "https://${UP}" "https://\$host";
}
NGX
  echo "[site] public site = mirror of ${UP}"
  fi
  fi
  [ -n "$UP" ] || SITE_SRC=""
fi
if [ -z "$SITE_SRC" ]; then
  # security headers come from the install's own profile (wave/webprofile.py,
  # stored in wave_identity.json as "web"): HSTS max-age, CSP directives,
  # X-Frame-Options and the Permissions-Policy feature list differ per deploy,
  # so two installs never answer a probe with the same header block.
  # cache/ETag shape (wave/cacheshape.py): each value is validated here, because
  # a bad one would land inside an nginx directive
  _ac="${WAVE_ASSET_CACHE:-public, max-age=2592000, immutable}"
  if ! printf '%s' "$_ac" | grep -Eq '^public, max-age=[0-9]{1,9}(, immutable)?$'; then
    _ac="public, max-age=2592000, immutable"
  fi
  WAVE_ASSET_CACHE_VAL="$_ac"
  _ft="${WAVE_FEED_TTL:-86400}"
  case "$_ft" in ''|*[!0-9]*) _ft=86400 ;; esac
  [ "$_ft" -ge 60 ] && [ "$_ft" -le 2592000 ] || _ft=86400
  WAVE_FEED_TTL_VAL="$_ft"
  _et="${WAVE_ETAG:-on}"; [ "$_et" = "off" ] && _et="off" || _et="on"
  WAVE_ETAG_VAL="$_et"
  # "off" must really mean off: an empty value here would otherwise fall back to
  # the default in the heredoc (:$-) expands on empty as well as unset)
  if [ "${WAVE_LAST_MODIFIED:-on}" = "off" ]; then
    # an empty expansion left a blank line, which is valid but reads as a
    # mistake; a comment keeps the "off" state explicit and harmless
    WAVE_LM_LINE="# Last-Modified not advertised on this deploy"
  else
    WAVE_LM_LINE="add_header Last-Modified \$date_gmt always;"
  fi
  case "${WAVE_ACCEPT_RANGES:-bytes}" in
    bytes) WAVE_RANGES_LINE="add_header Accept-Ranges bytes always;" ;;
    *)     WAVE_RANGES_LINE="# Accept-Ranges not advertised on this deploy" ;;
  esac
  _HSTS="${WAVE_HSTS:-max-age=31536000; includeSubDomains}"
  _CSP="${WAVE_CSP:-default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'self'}"
  _XFO="${WAVE_XFO:-SAMEORIGIN}"
  _PERMS="${WAVE_PERMISSIONS:-camera=(), microphone=(), geolocation=()}"
  case "$_HSTS" in *[!A-Za-z0-9' ;=-']*) _HSTS="max-age=31536000; includeSubDomains";; esac
  case "$_CSP" in *'"'*|*'\'*|*'$'*|*'{'*|*'}'*|*'
'*) _CSP="default-src 'self'; frame-ancestors 'self'";; esac
  case "$_PERMS" in *'"'*|*'\'*|*'$'*|*'{'*|*'}'*|*'
'*) _PERMS="camera=(), microphone=(), geolocation=()";; esac
  case "$_XFO" in SAMEORIGIN|DENY) ;; *) _XFO="SAMEORIGIN";; esac
  cat > /etc/nginx/conf.d/site.inc <<NGX
location / {
  root /opt/unboundwave/site;
  index index.html;
  try_files \$uri \$uri/index.html =404;
  # Weak ETags derived from the file's timestamp and size: nginx's default tag
  # also includes the inode, which changes whenever the image is rebuilt, so the
  # same content would answer with a new tag after every deploy — the opposite of
  # what a real origin does. The site builder gives every asset a deterministic
  # mtime, so this tag is stable for the life of the install.
  etag ${WAVE_ETAG_VAL};
  ${WAVE_LM_LINE}
  add_header X-Content-Type-Options nosniff always;
  add_header Referrer-Policy strict-origin-when-cross-origin always;
  add_header Strict-Transport-Security "${_HSTS}" always;
  add_header X-Frame-Options ${_XFO} always;
  add_header Permissions-Policy "${_PERMS}" always;
  add_header Content-Security-Policy "${_CSP}" always;
  add_header X-Request-Id \$request_id always;
  gzip on; gzip_vary on; gzip_types text/css application/javascript image/svg+xml application/manifest+json text/plain application/xml;
  # static assets: the caching an ordinary site ships (hashed-ish assets, long TTL,
  # conditional revalidation) — checked by any crawler or monitoring tool
  location ~* \.(css|js|svg|ico|webmanifest|woff2)$ {
    root /opt/unboundwave/site;
    add_header Cache-Control "${WAVE_ASSET_CACHE_VAL}" always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    add_header Strict-Transport-Security "${_HSTS}" always;
    add_header X-Frame-Options ${_XFO} always;
    ${WAVE_RANGES_LINE}
    add_header Vary "Accept-Encoding" always;
    add_header X-Request-Id \$request_id always;
    gzip on;
    gzip_types text/css application/javascript image/svg+xml;
  }
  location ~* \.(xml|txt)$ { root /opt/unboundwave/site; add_header Cache-Control "public, max-age=${WAVE_FEED_TTL_VAL}" always; add_header X-Content-Type-Options nosniff always; add_header Referrer-Policy strict-origin-when-cross-origin always; add_header Strict-Transport-Security "${_HSTS}" always; add_header X-Request-Id \$request_id always; }
  location ~* \.(html?)$ {                                       # pages revalidate, like a CMS
    root /opt/unboundwave/site;
    add_header Cache-Control \$wave_page_cache always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    add_header Strict-Transport-Security "${_HSTS}" always;
    add_header X-Frame-Options ${_XFO} always;
    add_header Permissions-Policy "${_PERMS}" always;
    add_header Content-Security-Policy "${_CSP}" always;
    add_header X-Request-Id \$request_id always;
  }
}
location = /index.html { return 301 /; }
NGX
fi

# subscription page: brand / channel filled in (the golden copy too, so the doctor restores the same page)
python - <<'PY' || echo "[start] WARNING: subscription page branding skipped"
import os, json
def js(v):
    return json.dumps(str(v).replace("{", "").replace("}", "").replace("%", ""))[1:-1]
ch = (os.environ.get("WAVE_CHANNEL") or "").strip()
if ch and not ch.startswith("https://"):
    ch = ""
handle = (os.environ.get("WAVE_CHANNEL_HANDLE") or ("@" + ch.rstrip("/").rsplit("/", 1)[-1] if "t.me/" in ch else "")).strip()
rep = {"__WAVE_BRAND__": js(os.environ.get("WAVE_BRAND", "WAVE")), "__WAVE_BRAND_FA__": js(os.environ.get("WAVE_BRAND_FA", "")),
       "__WAVE_CHANNEL__": js(ch), "__WAVE_CHANNEL_HANDLE__": js(handle)}
src = open("/opt/unboundwave/sub.tpl.html", encoding="utf-8").read()
import re as _re
src = _re.sub("|".join(_re.escape(k) for k in rep),
              lambda m: rep[m.group(0)].replace("<", "\\u003c"), src)
for dst in ("/opt/unboundwave/templates/subscription/index.html", "/opt/unboundwave/sub.golden.html"):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"; open(tmp, "w", encoding="utf-8").write(src); os.replace(tmp, dst)
print("[start] subscription page ready")
PY

# nginx config rendered from the template (every start, so it always matches Xray and the identity)
# (in an if: under `set -e` a bare failing python exited the boot before the emergency config below)
if python - <<'PY'
import os, re, sys
sys.path.insert(0, "/opt")
try:
    from wave.personas import PERSONAS
except Exception:
    PERSONAS = None
t = open(os.environ.get("RT", "/opt") + "/nginx.tpl", encoding="utf-8").read()
brand = re.sub(r"[^A-Za-z0-9 ._-]", "", os.environ.get("WAVE_BRAND", "Unbound Wave"))[:32] or "Unbound Wave"
repo = os.environ.get("WAVE_REPO", "")
if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?", repo):
    repo = "https://github.com/jacketmhr456as-rgb/UnboundWavee"
rep = {"__PANEL__": os.environ["WAVE_PANEL"], "__KEY__": os.environ["WAVE_KEY"], "__SUB__": os.environ["WAVE_SUB"],
       "__BRAND__": brand, "__REPO__": repo}
for k in ("CORE", "V", "M", "T", "U", "X", "S"):
    rep[f"__P_{k}__"] = os.environ["WAVE_P_" + k]
# persona-driven web behaviour: connection ceiling + keepalive come from the install's persona
try:
    _t = PERSONAS[int(os.environ.get("WAVE_SITE", "0")) % len(PERSONAS)]["traffic"]
except Exception:
    _t = {}
def _num(name, pval, fb, lo=1, hi=100000):
    try:
        v = int(os.environ.get(name) or pval or fb)
    except (TypeError, ValueError):
        return int(fb)
    return max(lo, min(hi, v))   # a bad env value must not break nginx config
rep["__MAXCONN__"] = str(_num("WAVE_MAXCONN", _t.get("max_conn"), 96))
rep["__KEEPALIVE__"] = str(_num("WAVE_CONN_KEEPALIVE", _t.get("keepalive"), 180, 30, 3600))
# HTTP/2 and connection shape (wave/h2shape.py): the values a probe reads from
# the session itself, drawn per deploy. Each is range-checked so a bad value
# falls back instead of producing a config nginx refuses.
# connection lifecycle (wave/lifecycle.py): slow-client deadlines, the reset
# policy, the warm-pool idle and the realtime read deadline. Every value is
# range-checked, so a bad one falls back rather than breaking the config.
rep["__CBT__"] = str(_num("WAVE_CLIENT_BODY_TIMEOUT", None, 60, 5, 600))
rep["__CHT__"] = str(_num("WAVE_CLIENT_HEADER_TIMEOUT", None, 30, 5, 600))
rep["__ST__"] = str(_num("WAVE_SEND_TIMEOUT", None, 60, 5, 600))
rep["__RESET__"] = "on" if (os.environ.get("WAVE_RESET_TIMEDOUT") or "on") == "on" else "off"
rep["__UPSTREAM_IDLE__"] = str(_num("WAVE_UPSTREAM_IDLE", None, 600, 60, 3600))
rep["__PROXY_READ__"] = str(_num("WAVE_PROXY_READ_TIMEOUT", None, 7200, 60, 86400))
rep["__H2_STREAMS__"] = str(_num("WAVE_H2_STREAMS", None, 128, 16, 1024))
rep["__CONN_REQUESTS__"] = str(_num("WAVE_CONN_REQUESTS", None, 100000, 1000, 1000000))
_hb = (os.environ.get("WAVE_HEADER_BUFFERS") or "").strip()
rep["__HEADER_BUFFERS__"] = _hb if re.fullmatch(r"[1248] (8k|16k|32k)", _hb) else "4 16k"
_upk = _num("WAVE_UPSTREAM_KEEPALIVE", None, 128, 8, 512)
rep["__UP_KEEPALIVE__"] = str(_upk)
rep["__UP_KEEPALIVE_HALF__"] = str(max(8, _upk // 2))
# admin/console shape from the install's identity (wave/adminshape.py): cookie
# name, SameSite, max-age and the login rate limit differ per deploy
_ck = os.environ.get("WAVE_COOKIE_NAME") or "wave_k"
_bp = (os.environ.get("WAVE_BEACON_PATH") or "/api/v1/events").strip()
rep["__CKNAME__"] = _ck if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", _ck) else "wave_k"
rep["__COOKIE_MAP__"] = "cookie_" + rep["__CKNAME__"]
# a beacon path that collides with an existing exact location (or sits under
# a ^~ prefix location) makes nginx refuse the whole config -> emergency
# config, configs down. An operator-set WAVE_BEACON_PATH is only honoured
# when it cannot collide; the fallbacks are checked the same way.
_reserved = {"/healthz", "/api/v1/status", "/api/v1/version", "/wave.css", "/wave.js",
             "/wave-status", "/wave-metrics", "/openapi.json", "/docs", "/redoc",
             "/assets/ping", "/assets/qr", "/api/admin/token", "/api/user",
             "/api/users/expired", "/api/core/config", "/wave-api/config.js",
             os.environ.get("WAVE_PANEL", ""), os.environ.get("WAVE_PANEL", "") + "/agent/",
             os.environ.get("WAVE_PANEL", "") + "/donate", os.environ.get("WAVE_PANEL", "") + "/donate/",
             os.environ.get("WAVE_PANEL", "") + "/donate/config.js"}
_reserved |= {os.environ.get("WAVE_P_" + k, "") for k in ("CORE", "V", "M", "T", "U", "X", "S")}
_prefixes = tuple(x for x in (os.environ.get("WAVE_PANEL", "") + "/",
                              "/" + (os.environ.get("WAVE_SUB") or "").strip("/") + "/",
                              "/statics/", "/assets/fonts/", "/wave-api/",
                              os.environ.get("WAVE_P_X", ""), os.environ.get("WAVE_P_S", "")) if len(x) > 1)
def _beacon_ok(p):
    return bool(re.fullmatch(r"/[A-Za-z0-9/_-]{3,120}", p)) and p not in _reserved \
        and not p.startswith(_prefixes)
rep["__BEACON__"] = next((p for p in (_bp, "/api/v1/events", "/api/v1/beacon") if _beacon_ok(p)), "/api/v1/events")
# client-class shape (wave/uashape.py): the UA map body and the three cache hints
try:
    from wave import uashape as _ua
    rep["__UA_MAP__"] = _ua.nginx_map()
except Exception:
    rep["__UA_MAP__"] = '    "~*(Googlebot|bingbot)" crawler;\n    "~*(Android|iPhone|Mobile)" mobile;\n    "~*(Windows NT|Macintosh)" desktop;\n    default other;'
def _hdr(name, fb):
    v = (os.environ.get(name) or "").strip()
    # a header value may not contain a quote or a newline: it lands inside a
    # quoted nginx directive, so a bad value falls back rather than breaking
    # the config. A backslash escapes the closing quote and a $ starts an
    # nginx variable inside the map value, so those fall back too.
    return v if v and not re.search(r'["\\${}\r\n]', v) else fb
rep["__UA_PAGE_CACHE__"] = _hdr("WAVE_UA_PAGE_CACHE", "public, max-age=0, must-revalidate")
rep["__UA_MOBILE_CACHE__"] = _hdr("WAVE_UA_MOBILE_CACHE", "public, max-age=0, must-revalidate")
rep["__UA_CRAWLER_CACHE__"] = _hdr("WAVE_UA_CRAWLER_CACHE", "public, max-age=3600")
_ss = os.environ.get("WAVE_COOKIE_SAME_SITE") or "Strict"
rep["__CKSS__"] = _ss if _ss in ("Strict", "Lax", "None") else "Strict"
rep["__CKAGE__"] = str(_num("WAVE_COOKIE_MAX_AGE", None, 43200, 3600, 604800))
rep["__LGRATE__"] = str(_num("WAVE_LOGIN_RATE", None, 12, 4, 60))
# brotli only when the module is really loaded (Debian package), gzip stays otherwise
import glob
_brotli = ""
if glob.glob("/etc/nginx/modules/*brotli_filter*.so") or glob.glob("/usr/lib/nginx/modules/*brotli_filter*.so"):
    _brotli = ("brotli on;\n  brotli_comp_level 5;\n"
               "  brotli_types text/css application/javascript application/json image/svg+xml text/plain application/xml;")
rep["__BROTLI__"] = _brotli
# wrong-Host redirect: only when this install really knows its own name. With no
# domain (an edge that did not tell us one) the block stays empty and the first
# server keeps serving, exactly as a server with no configured vhost does.
_dom = (os.environ.get("PANEL_DOMAIN") or "").strip().lower()
_sub_path = (os.environ.get("WAVE_SUB") or "").strip("/")
_panel_path = (os.environ.get("WAVE_PANEL") or "").strip("/")
# every config path, as an alternation of literals.
# Paths are already restricted to [A-Za-z0-9/_-] by the identity validator, so no
# regex escaping is needed — and re.escape would put a `|` between every character,
# which is exactly the bug this line had (it made "/" match, so nothing redirected).
_cfg_prefixes = "|".join(os.environ.get("WAVE_P_" + k, "")
                         for k in ("CORE", "V", "M", "T", "U", "X", "S")
                         if re.fullmatch(r"/[A-Za-z0-9/_-]+", os.environ.get("WAVE_P_" + k, "")))
# an empty alternation would contribute a bare "|" to the regex, and a trailing "|"
# matches everything — the redirect would then never fire. Only add the group when
# it actually has entries.
# Only paths that must answer on another Host stay exempt: the health probe,
# the subscription helpers and link (token-protected, an app may resolve the
# name differently) and the config paths below. The panel, its API and its
# assets are NOT exempt: with a domain configured they must not be served on
# an arbitrary Host — a scanner cycling Host values got the full console.
_keep = ["/healthz", "/assets/", "/" + _sub_path + "/"]
if _cfg_prefixes:
    _keep.append(_cfg_prefixes)
# the old v12 config paths are config paths too: when they are open (the same
# default the legacy-routes block below uses), an old client arriving with
# its configured Host must not be 301'd away from them either
_old_paths = os.environ.get("WAVE_OLD_PATHS")
if _old_paths == "1" or (_old_paths is None and os.environ.get("WAVE_LEGACY") == "1"):
    _keep.append("/panel-ws|/vless|/vmess|/trojan|/vhu")
_keep_re = "|".join(x for x in _keep if x and x != "//")
# The redirect must never get in the way of the things that legitimately arrive
# with another Host:
#   * the platform health probe (Railway asks 127.0.0.1:PORT with no or an IP Host)
#   * the subscription link and its helpers (token-protected)
#   * the config paths themselves, whose clients (Xray WebSocket / XHTTP) send
#     whatever Host the app chose; a 301 there would break every existing config
# Everything else — panel, API, assets — answers on the configured name only.
if re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+", _dom):
    rep["__HOST_REDIRECT__"] = (
        "set $wave_bad_host 0;\n"
        "  if ($host != \"" + _dom + "\") { set $wave_bad_host 1; }\n"
        # No IP-literal exemption: with a domain configured, the panel and API
        # answer on that name only, so a bare-IP Host redirects like any other
        # wrong name. (The health probe and config paths stay exempt by path
        # below, which is what legitimately arrives with an IP Host.)
        "  if ($host = \"\") { set $wave_bad_host 0; }\n"
        "  set $wave_keep 0;\n"
        # Paths a client reaches with the Host it was configured with, not with the
        # site's own name: the health probe, the subscription link and helpers, and
        # every config path. A 301 there would break existing clients. The panel
        # and its API are deliberately not in this list.
        # The site root itself is public on any Host (it is the cover page, and
        # a bare-IP visit or a CI probe asks for / with an IP Host); only the
        # exact root, never a prefix — everything under it still redirects.
        "  if ($uri ~* \"^(/($|\\?)|(" + _keep_re + "))\") { set $wave_keep 1; }\n"   # $uri is normalised: /assets/../<panel> must not ride the keep-list
        "  if ($wave_keep = 1) { set $wave_bad_host 0; }\n"
        "  if ($wave_bad_host = 1) {\n"
        "    return 301 https://" + _dom + ((":" + os.environ.get("WAVE_PUBLIC_PORT", "443")) if os.environ.get("WAVE_MODE") == "vps" and os.environ.get("WAVE_PUBLIC_PORT", "443") != "443" else "") + "$request_uri;\n"
        "  }")
else:
    rep["__HOST_REDIRECT__"] = ""
# unknown placeholders are judged on the template itself, BEFORE values are
# spliced in: a value that merely looks like __FOO__ (a brand, a path segment)
# is data, not a placeholder, and must not fail the render into the emergency
# config (tests/render_nginx.py already judged it this way; boot did not)
left = [x for x in re.findall(r"__[A-Z0-9_]+__", t) if x not in rep]
if left:
    raise SystemExit(f"[start] nginx template has unknown placeholders: {left}")
# single pass: a substituted value that itself contains a placeholder name
# (brand "__KEY__", a panel path with "__P_V__" in it) must stay literal,
# not be expanded by a later replace() into the gate key / a config path
t = re.sub("|".join(re.escape(k) for k in rep), lambda m: rep[m.group(0)], t)
# the realtime header contract (wave/httpnorm.py): every XHTTP route must answer
# with the browser-fetch header set and must not let an upstream identity header
# through. A route added later without those lines would otherwise ship silently.
try:
    from wave import httpnorm
    _p = httpnorm.check(t)
    if _p:
        print("[start] WARNING: realtime header contract broken: " + "; ".join(_p[:4]), flush=True)
    else:
        print("[start] " + httpnorm.describe(), flush=True)
except Exception as e:
    print(f"[start] note: header contract check skipped ({e})", flush=True)
open("/etc/nginx/conf.d/marzban.conf", "w", encoding="utf-8").write(t)
PY
then _RENDER_RC=0; else _RENDER_RC=$?; fi
if [ "$_RENDER_RC" != "0" ]; then
  echo "[start] WARNING: nginx render failed (rc=$_RENDER_RC) -> emergency config will be used"
  printf 'wave_render_failed;\n' > /etc/nginx/conf.d/marzban.conf   # invalid on purpose: forces emergency config below
fi
# old WAVE v12 paths: only open on an upgraded legacy install (WAVE_OLD_PATHS=0 closes them)
OLD_DEFAULT=0; [ "$WAVE_LEGACY" = "1" ] && OLD_DEFAULT=1
if [ "${WAVE_OLD_PATHS:-$OLD_DEFAULT}" = "1" ]; then
  cat > /etc/nginx/conf.d/legacy-routes.inc <<NGX
location = /panel-ws { rewrite ^ ${WAVE_P_CORE} break; proxy_pass http://127.0.0.1:2004; include /etc/nginx/upgrade.inc; }
location = /vless    { rewrite ^ ${WAVE_P_V} break; proxy_pass http://127.0.0.1:2001; include /etc/nginx/upgrade.inc; }
location = /vmess    { rewrite ^ ${WAVE_P_M} break; proxy_pass http://127.0.0.1:2002; include /etc/nginx/upgrade.inc; }
location = /trojan   { rewrite ^ ${WAVE_P_T} break; proxy_pass http://127.0.0.1:2003; include /etc/nginx/upgrade.inc; }
location = /vhu      { rewrite ^ ${WAVE_P_U} break; proxy_pass http://127.0.0.1:2005; include /etc/nginx/upgrade.inc; }
NGX
  echo "[start] old v12 config paths open (WAVE_OLD_PATHS=0 closes them)"
else
  : > /etc/nginx/conf.d/legacy-routes.inc
fi
# 🛰 relay (idea from avaco-railway): forward one XHTTP path of this website to ANOTHER Xray server.
#    Put WAVE on a web edge (boxd, a CDN, a PaaS) and keep the real Xray on your own VPS:
#      WAVE_RELAY_TARGET=https://backend.example.com     the other server (https or http, optional :port)
#      WAVE_RELAY_PATH=/cdn/assets                       public path on THIS domain (clients use it)
#      WAVE_RELAY_UPSTREAM_PATH=/xhttp-path              XHTTP path on the other server (default: same as public)
#      WAVE_RELAY_KEY=...                                optional: only requests with header X-Relay-Key pass (16+ chars)
#    Only GET / POST pass (XHTTP packet-up); client IP and every X-Forwarded-* header are stripped before the backend.
: > /etc/nginx/conf.d/forward.inc
if [ -n "${WAVE_RELAY_TARGET:-}" ]; then
  RELAY_T="${WAVE_RELAY_TARGET%/}"
  RP="/${WAVE_RELAY_PATH#/}"; RP="${RP%/}"
  RU="${WAVE_RELAY_UPSTREAM_PATH:-$RP}"; RU="/${RU#/}"; RU="${RU%/}"
  RH="$(printf '%s' "$RELAY_T" | sed -E 's#^https?://##; s#[:/].*$##')"
  RK="${WAVE_RELAY_KEY:-}"
  _RT_PORT="${RELAY_T##*:}"; case "$_RT_PORT" in *[!0-9]*|'') _RT_PORT=443;; esac
  # a relay path that overlaps the panel / API / subscription / a config path
  # would shadow it (location ^~ wins) or duplicate it (nginx refuses to start)
  _RELAY_BAD=""
  # the exact locations of nginx.tpl/site.inc too: a relay path equal to one
  # of them duplicates its `location = ...` (the relay writes one for the
  # bare path), nginx refuses the whole config, and a typo'd relay path
  # dropped the install into emergency mode instead of just turning relay off
  for _r in "$WAVE_PANEL" "/$WAVE_SUB" "$WAVE_P_CORE" "$WAVE_P_V" "$WAVE_P_M" "$WAVE_P_T" \
            "$WAVE_P_U" "$WAVE_P_X" "$WAVE_P_S" /api /wave-api /statics /assets /healthz \
            /index.html /__wave_404.html /__wave_429.html /__wave_50x.html \
            /wave.css /wave.js /wave-status /wave-metrics /openapi.json /docs /redoc \
            "${WAVE_BEACON_PATH:-/api/v1/events}"; do
    case "$RP" in "$_r"|"$_r"/*) _RELAY_BAD=1;; esac
    case "$_r" in "$RP"/*) _RELAY_BAD=1;; esac
  done
  case "$RP" in *//*|*/./*|*/../*|*/.|*/..) _RELAY_BAD=1;; esac
  case "$RU" in *//*|*/./*|*/../*|*/.|*/..) _RELAY_BAD=1;; esac
  if ! printf '%s' "$RELAY_T" | grep -Eq '^https?://[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*(:[0-9]{1,5})?$' \
     || [ "$_RT_PORT" -lt 1 ] 2>/dev/null || [ "$_RT_PORT" -gt 65535 ] 2>/dev/null; then
    echo "[relay] WARNING: WAVE_RELAY_TARGET must look like https://host or https://host:port -> relay off"
  elif ! printf '%s' "$RP" | grep -Eq '^/[A-Za-z0-9/_.-]{3,120}$' || ! printf '%s' "$RU" | grep -Eq '^/[A-Za-z0-9/_.-]{1,120}$'; then
    echo "[relay] WARNING: WAVE_RELAY_PATH / WAVE_RELAY_UPSTREAM_PATH must be like /some/path (letters, digits, / _ - .) -> relay off"
  elif [ -n "$_RELAY_BAD" ]; then
    echo "[relay] WARNING: WAVE_RELAY_PATH overlaps the panel/API/subscription/config paths (or has dot segments) -> relay off"
  elif [ -n "$RK" ] && ! printf '%s' "$RK" | grep -Eq '^[A-Za-z0-9_-]{16,128}$'; then
    echo "[relay] WARNING: WAVE_RELAY_KEY must be 16-128 letters/digits/_/- -> relay off"
  elif ! awk '/^nameserver/ { print $2; exit }' /etc/resolv.conf 2>/dev/null | grep -Eq '^[0-9a-fA-F.:]+$' \
       && ! printf '%s' "$RH" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
    # proxy_pass with a variable needs a resolver at request time: with no
    # nameserver in resolv.conf every relayed request would 502
    # ("no resolver defined") while boot reported the relay as on
    echo "[relay] WARNING: no nameserver in /etc/resolv.conf to resolve $RH -> relay off"
  else
    RES="$(awk '/^nameserver/ { print $2; exit }' /etc/resolv.conf 2>/dev/null)"
    case "$RES" in *[!0-9a-fA-F.:]*) RES="";; *:*) RES="[$RES]";; esac
    # Host carries the port when the target named one (name-based vhosts on a
    # custom port route on it); the TLS SNI stays the bare host name
    case "$RELAY_T" in *:[0-9]*) RH_HDR="${RH}:${_RT_PORT}";; *) RH_HDR="$RH";; esac
    RELAY_LIMIT=""
    _RMC="$(printf '%s' "${WAVE_RELAY_MAX_CONN:-}" | sed 's/^0*//')"
    case "$_RMC" in ''|*[!0-9]*) ;; *)
      [ "${#_RMC}" -gt 6 ] && _RMC=100000
      [ "$_RMC" -gt 100000 ] && _RMC=100000
      RELAY_LIMIT="  limit_conn wave_relay_conn ${_RMC}; limit_conn_status 503;
";; esac
    {
      # the backend name is looked up while running (a backend that is down at boot never breaks this website)
      [ -n "$RES" ] && echo "location ^~ ${RP}/ { resolver ${RES} valid=60s ipv6=off; resolver_timeout 5s; set \$wave_relay ${RELAY_T};" \
                    || echo "location ^~ ${RP}/ { set \$wave_relay ${RELAY_T};"
      echo "  if (\$request_method !~ ^(GET|POST)\$) { return 404; }"
      [ -n "$RK" ] && echo "  if (\$http_x_relay_key != \"${RK}\") { return 404; }"
      cat <<NGX
  rewrite ^${RP}/(.*)\$ ${RU}/\$1 break;
${RELAY_LIMIT}  proxy_pass \$wave_relay;
  proxy_http_version 1.1;
  proxy_set_header Host ${RH_HDR};
  proxy_set_header Connection "";
  proxy_set_header X-Forwarded-For "";
  proxy_set_header X-Forwarded-Host "";
  proxy_set_header X-Forwarded-Proto "";
  proxy_set_header X-Forwarded-Port "";
  proxy_set_header X-Real-IP "";
  proxy_set_header Forwarded "";
  proxy_set_header Via "";
  proxy_set_header X-Relay-Key "";
  proxy_set_header Cookie "";
  proxy_set_header Authorization "";
  proxy_set_header X-Wave-Key "";
  proxy_ssl_server_name on;
  proxy_ssl_name ${RH};
  proxy_buffering off;
  proxy_request_buffering off;
  proxy_socket_keepalive on;
  proxy_hide_header Server;
  proxy_hide_header Via;
  proxy_hide_header X-Powered-By;
  proxy_hide_header X-Backend-Server;
  proxy_hide_header X-Runtime;
  client_max_body_size 0;
  proxy_connect_timeout 10s;
  proxy_read_timeout 1d;
  proxy_send_timeout 1d;
  access_log off;
}
location = ${RP} { return 404; }
NGX
    } > /etc/nginx/conf.d/forward.inc
    echo "[relay] ${RP}/ -> ${RH}${RU}/ (XHTTP packet-up)"
  fi
fi
case "${PORT:-}" in ''|*[!0-9]*) [ -n "${PORT:-}" ] && echo "[start] WARNING: PORT='$PORT' is not a number -> extra listen skipped"; PORT="";; esac
PORT="$(printf '%s' "$PORT" | sed 's/^0*//')"
case "$PORT" in 8000|8081|8088|8090|7443|200[0-9]|2010) echo "[start] WARNING: PORT=$PORT is used inside the container -> extra listen skipped"; PORT="";; esac
if [ "$WAVE_MODE" = "vps" ] && [ -n "$PORT" ] && [ "$PORT" = "$WAVE_PUBLIC_PORT" ]; then
  echo "[start] WARNING: PORT=$PORT is the public VPS port -> extra listen skipped"; PORT=""
fi
if [ -n "$PORT" ] && [ "$PORT" != "8080" ] && [ "${#PORT}" -le 5 ] && [ "$PORT" -ge 1 ] 2>/dev/null && [ "$PORT" -le 65535 ] 2>/dev/null; then
  echo "listen ${PORT};" > /etc/nginx/conf.d/listen-extra.inc
  echo "[start] PORT=$PORT -> nginx listens on 8080 and $PORT"
else
  : > /etc/nginx/conf.d/listen-extra.inc
  [ "$PORT" = "8080" ] || PORT=""
fi
if [ "$WAVE_MODE" = "vps" ]; then
  # plain http on the public port (no TLS): ONLY the subscription, its page helpers and the website. Never the panel.
  cat >> /etc/nginx/conf.d/marzban.conf <<NGX
server {
  listen 127.0.0.1:8081 proxy_protocol;
  server_tokens off;
  set_real_ip_from 127.0.0.1;
  real_ip_header proxy_protocol;
  absolute_redirect off;
  error_page 404 /__wave_404.html;
  location = /__wave_404.html { internal; root /opt/unboundwave/site; }
  error_page 500 502 503 504 /__wave_50x.html;
  location = /__wave_50x.html { internal; root /opt/unboundwave/site; }
  error_page 429 /__wave_429.html;
  location = /__wave_429.html { internal; root /opt/unboundwave/site; add_header Cache-Control "no-store" always; }
  location ^~ /${WAVE_SUB}/ { proxy_pass http://127.0.0.1:8000; proxy_set_header Host \$host; proxy_set_header X-Forwarded-For \$wave_client_ip; proxy_set_header X-Real-IP ""; proxy_hide_header Server; proxy_hide_header Via; proxy_hide_header X-Powered-By; proxy_hide_header X-Backend-Server; proxy_hide_header X-Runtime; proxy_intercept_errors on; add_header Cache-Control "no-store" always; add_header Referrer-Policy same-origin always;  }
  location = /assets/ping { access_log off; limit_req zone=wave_helper burst=20 nodelay; client_max_body_size 1k; proxy_pass http://127.0.0.1:8090/wave-api/health; }
  location = /assets/qr   { access_log off; limit_req zone=wave_helper burst=12 nodelay; client_max_body_size 1k; proxy_pass http://127.0.0.1:8090/wave-api/qr\$is_args\$args; }
  location ^~ /assets/fonts/ { alias /opt/unboundwave/fonts/; }
  location / { root /opt/unboundwave/site; try_files \$uri \$uri/index.html =404; }
}
NGX
  RSNI="$WAVE_REALITY_SNI"
  RMAP=""; [ "${WAVE_REALITY:-1}" != "0" ] && RMAP="    \"~*:${RSNI//./\\.}\$\" 127.0.0.1:2010;"
  _LISTEN6=""; [ -e /proc/net/if_inet6 ] && _LISTEN6="    listen [::]:${WAVE_PUBLIC_PORT};"
  # one public port: TLS is NOT opened here, nginx only reads the name the client asks for (SNI) and passes the bytes on
  cat > /etc/nginx/runtime.d/edge-stream.conf <<NGX
stream {
  # "protocol:name" -> where it goes. No TLS at all (plain http) -> the small subscription-only site.
  map "\$ssl_preread_protocol:\$ssl_preread_server_name" \$wave_up {
    "~^:" 127.0.0.1:8081;
${RMAP}
    default 127.0.0.1:7443;
  }
  server {
    listen ${WAVE_PUBLIC_PORT};
${_LISTEN6}
    ssl_preread on;
    proxy_pass \$wave_up;
    proxy_protocol on;          # the real client address reaches Caddy / Xray
    proxy_connect_timeout 5s;
    proxy_timeout 1h;
  }
}
NGX
  # behind Caddy: trust the address Caddy passes on (only from inside the container)
  printf 'set_real_ip_from 127.0.0.1;\nset_real_ip_from ::1;\nset_real_ip_from unix:;\nreal_ip_header X-Forwarded-For;\nreal_ip_recursive on;\ngeo $wave_realip {\n  default 1;\n}\nmap $wave_realip $wave_client_ip {\n  default $remote_addr;\n  1      $remote_addr;\n}\n' > /etc/nginx/runtime.d/client-ip.inc
  # per-deploy TLS policy (wave/webprofile.py): the certificate key type and the
  # minimum TLS version differ between installs, so a TLS fingerprint (JA3-style
  # probing) does not hit every deployment of this project with the same answer.
  _KEYTYPE="${WAVE_TLS_KEYTYPE:-p256}"
  case "$_KEYTYPE" in p256|p384) ;; *) _KEYTYPE="p256" ;; esac
  # minimum TLS version: a modern origin pins 1.2 or 1.3; the two install types
  # differ, so the handshake a probe sees is not identical across deployments
  _TSELF="${_KEYTYPE}"
  if [ "${WAVE_TLS_MIN:-tls1.2}" = "tls1.3" ]; then _TMIN="tls1.3"; else _TMIN="tls1.2"; fi
  _TMAX="${WAVE_TLS_MAX:-tls1.3}"
  case "$_TMAX" in tls1.2|tls1.3) ;; *) _TMAX="tls1.3";; esac
  [ "$_TMAX" = "tls1.2" ] && [ "$_TMIN" = "tls1.3" ] && _TMIN="tls1.2"
  # per-deploy handshake shape (wave/tlsfp.py): the cipher order, the curves and
  # the session-ticket setting differ between installs. wave/tlsfp.py already
  # emits Go's cipher names (the only ones Caddy accepts); a value that is not
  # exactly one of those names would make Caddy refuse the whole config, so a
  # malformed list is dropped and Caddy's own default stands.
  _CTLS="$(printf '%s' "${WAVE_TLS_CIPHERS:-}" | sed 's/CHACHA20_POLY1305\(:\|$\)/CHACHA20_POLY1305_SHA256\1/g')"
  case "$_CTLS" in
    *[!A-Za-z0-9_:]*|:*|*:|*::*) _CTLS="" ;;          # junk -> Caddy default
    *) ;;
  esac
  if [ -n "$_CTLS" ]; then
    _CTLS_OK=1
    _CTLS_REST="$_CTLS"
    while [ -n "$_CTLS_REST" ]; do
      _C1="${_CTLS_REST%%:*}"
      case "$_CTLS_REST" in *:*) _CTLS_REST="${_CTLS_REST#*:}";; *) _CTLS_REST="";; esac
      case "$_C1" in
        TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256|TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256|\
        TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384|TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384|\
        TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256|TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256|\
        TLS_RSA_WITH_AES_128_GCM_SHA256|TLS_RSA_WITH_AES_256_GCM_SHA384) ;;
        *) _CTLS_OK="" ;;
      esac
    done
    [ -n "$_CTLS_OK" ] || _CTLS=""
  fi
  _CURVES="${WAVE_TLS_CURVES:-X25519:P-256}"
  case "$_CURVES" in *[!A-Za-z0-9:-]*|:*|*:|*::*) _CURVES="X25519:P-256:P-384";; esac
  _CURVES_REST="$_CURVES"
  while [ -n "$_CURVES_REST" ]; do
    _C1="${_CURVES_REST%%:*}"
    case "$_CURVES_REST" in *:*) _CURVES_REST="${_CURVES_REST#*:}";; *) _CURVES_REST="";; esac
    case "$_C1" in X25519|P-256|P-384|x25519|p256|p384) ;; *) _CURVES="X25519:P-256:P-384"; break;; esac
  done
  # Go/Caddy spell the curves in lower case with underscores: X25519 -> x25519,
  # P-256 -> p256, P-384 -> p384
  _CURVES="$(printf '%s' "$_CURVES" | sed 's/X25519/x25519/g; s/P-256/p256/g; s/P-384/p384/g')"
  _TICKETS=""
  [ "${WAVE_TLS_TICKETS:-1}" = "0" ] && _TICKETS="
      session_tickets disabled"
  if [ "$WAVE_TLS_SELF" = "1" ]; then
    TLS_LINE="tls internal {
      key_type ${_KEYTYPE}
      protocols ${_TMIN} ${_TMAX}
      curves ${_CURVES}${_TICKETS}${_CTLS:+
      cipher_suites ${_CTLS}}
    }"
  else
    TLS_LINE="tls {
      issuer acme {
        disable_http_challenge
      }
      key_type ${_KEYTYPE}
      protocols ${_TMIN} ${_TMAX}
      curves ${_CURVES}${_TICKETS}${_CTLS:+
      cipher_suites ${_CTLS}}
    }"
  fi
  # HTTP/3 (QUIC): off by default; WAVE_HTTP3=1 advertises h3 and lets Caddy bind
  # all interfaces so the mapped UDP port reaches it (compose maps 443/udp -> 7443/udp)
  case "${WAVE_TLS_PROTOCOLS:-h1 h2}" in "h1 h2"|"h1 h2 h3"|"h2"|"h1") CADDY_PROTOCOLS="${WAVE_TLS_PROTOCOLS:-h1 h2}";; *) CADDY_PROTOCOLS="h1 h2";; esac
  CADDY_BIND="127.0.0.1"
  if [ "${WAVE_HTTP3:-0}" = "1" ]; then
    case " $CADDY_PROTOCOLS " in *" h3 "*) ;; *) CADDY_PROTOCOLS="${CADDY_PROTOCOLS} h3";; esac
    CADDY_BIND="0.0.0.0"
  fi
  mkdir -p /var/lib/marzban/caddy; chmod 700 /var/lib/marzban/caddy 2>/dev/null || true
  # no domain and no public IP: an empty site address restart-loops Caddy;
  # serve on the bare port instead (self-signed/Reality still work)
  CAD_SITE="${PANEL_DOMAIN:-:7443}"
  [ -n "$PANEL_DOMAIN" ] || echo "[vps] WARNING: no domain/IP known -> Caddy on bare port, set PANEL_DOMAIN or WAVE_PUBLIC_IP"
  cat > /run/wave/Caddyfile <<CAD
{
  admin off
  skip_install_trust
  auto_https disable_redirects
  http_port 8088
  https_port 7443
  storage file_system /var/lib/marzban/caddy
  servers {
    protocols ${CADDY_PROTOCOLS}
    listener_wrappers {
      proxy_protocol {
        allow 127.0.0.1/32
      }
      tls
    }
  }
  log {
    level ERROR
  }
}
${CAD_SITE} {
  bind ${CADDY_BIND}
  ${TLS_LINE}
  encode {
    match {
      header Content-Type text/html*
      header Content-Type text/css*
      header Content-Type application/javascript*
    }
    gzip
  }
  reverse_proxy 127.0.0.1:8080 {
    flush_interval -1
    transport http {
      versions 1.1
      keepalive 5m
      keepalive_idle_conns 256
    }
  }
}
CAD
else
  : > /etc/nginx/runtime.d/edge-stream.conf
  # edge mode: the platform's load balancer sits in front of this container.
  #  WAVE_EDGE_TRUST=1 (default when a platform variable is present): trust the edge
  #    ranges only, rebuild the visitor address from X-Forwarded-For, and use it for
  #    the per-IP limits — a single visitor can no longer trip the whole service.
  #  WAVE_EDGE_TRUST=0: pure direct-exposure mode; every header is ignored and the
  #    peer that really connected drives the limits.
  # Header values from anywhere else are never trusted: real_ip_header is only honoured
  # for set_real_ip_from peers, and the account service receives just the rebuilt value.
  _EDGE_DEFAULT=0
  [ -n "${RAILWAY_ENVIRONMENT:-}${RAILWAY_PROJECT_ID:-}${RAILWAY_PUBLIC_DOMAIN:-}${FLY_APP_NAME:-}${RENDER:-}${HEROKU_APP_NAME:-}" ] && _EDGE_DEFAULT=1
  if [ "${WAVE_EDGE_TRUST:-$_EDGE_DEFAULT}" = "1" ]; then
    _RANGES="127.0.0.1/8 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 ::1/128 fc00::/7 fe80::/10"
    {
      echo "geo \$wave_realip {"
      echo "  default 0;"
      for r in $_RANGES; do echo "  $r 1;"; done
      echo "}"
      echo "set_real_ip_from 127.0.0.1;"
      echo "set_real_ip_from ::1;"
      echo "set_real_ip_from unix:;"
      for r in $_RANGES; do echo "set_real_ip_from $r;"; done
      echo "real_ip_header X-Forwarded-For;"
      echo "real_ip_recursive on;"
      # the rebuilt visitor address when the peer is a trusted edge; otherwise the peer
      echo 'map $wave_realip $wave_client_ip {'
      echo '  default $remote_addr;'
      echo '  1      $remote_addr;'
      echo "}"
    } > /etc/nginx/runtime.d/client-ip.inc
    echo "[start] edge mode: real visitor IP restored from the platform edge (per-IP limits are per visitor)"
  else
    # direct exposure: every inbound header is ignored. The variable still has to
    # exist for the limits and the downstream header, and it is exactly the peer
    # that connected — nothing a visitor can influence.
    printf 'geo $wave_realip {\n  default 0;\n}\nmap $wave_realip $wave_client_ip {\n  default $remote_addr;\n}\n' > /etc/nginx/runtime.d/client-ip.inc
    echo "[start] edge mode without trust: per-IP limits follow the connecting peer"
  fi
fi
if ! nginx -t; then
  # safety net: never a dead deploy because of the web config -> panel on its secret path only, everything else 404
  echo "[start] WARNING: nginx config failed the test -> emergency config (panel only, no configs)"
  pub "warning: web config fallback active: $(nginx -t 2>&1 | tail -2 | tr '\n' ' ')"
  nginx -t 2>&1 | tail -3
  if [ "$WAVE_MODE" = "vps" ]; then
    printf 'stream { server { listen %s; ssl_preread on; proxy_pass 127.0.0.1:7443; proxy_protocol on; proxy_timeout 1h; } }\n' "$WAVE_PUBLIC_PORT" > /etc/nginx/runtime.d/edge-stream.conf
  else
    : > /etc/nginx/runtime.d/edge-stream.conf
  fi
  # the emergency config interpolates these raw: sanitise like the renderer does,
  # or one bad env value breaks the fallback that exists for broken configs
  case "${WAVE_COOKIE_NAME:-}" in ''|*[!A-Za-z0-9_]*|[0-9]*) WAVE_COOKIE_NAME=wave_k;; esac
  [ "${#WAVE_COOKIE_NAME}" -gt 32 ] && WAVE_COOKIE_NAME=wave_k
  case "${WAVE_COOKIE_MAX_AGE:-}" in ''|*[!0-9]*) WAVE_COOKIE_MAX_AGE=43200;; esac
  WAVE_COOKIE_MAX_AGE="$(printf '%s' "$WAVE_COOKIE_MAX_AGE" | sed 's/^0*//')"
  # same clamp as the renderer: 0/short ages made the gate cookie expire on
  # arrival, so the emergency panel could never open its own API
  if [ -z "$WAVE_COOKIE_MAX_AGE" ] || [ "${#WAVE_COOKIE_MAX_AGE}" -gt 6 ]; then WAVE_COOKIE_MAX_AGE=43200
  elif [ "$WAVE_COOKIE_MAX_AGE" -lt 3600 ]; then WAVE_COOKIE_MAX_AGE=3600
  elif [ "$WAVE_COOKIE_MAX_AGE" -gt 604800 ]; then WAVE_COOKIE_MAX_AGE=604800; fi
  case "${WAVE_COOKIE_SAME_SITE:-}" in Strict|Lax|None) ;; *) WAVE_COOKIE_SAME_SITE=Strict;; esac
  _LG_RATE="$(printf '%s' "${WAVE_LOGIN_RATE:-12}" | sed 's/^0*//')"
  case "$_LG_RATE" in ''|*[!0-9]*) _LG_RATE=12;; esac
  if [ "${#_LG_RATE}" -gt 2 ] || [ "$_LG_RATE" -gt 60 ]; then _LG_RATE=60; fi
  [ "$_LG_RATE" -lt 4 ] && _LG_RATE=4
  cat > /etc/nginx/conf.d/marzban.conf <<NGX
map_hash_bucket_size 128;
map_hash_max_size 512;
map \$http_upgrade \$conn_up { default upgrade; '' close; }
map "\$cookie_${WAVE_COOKIE_NAME:-wave_k}" \$wave_auth_c { default 0; "~^${WAVE_KEY}$" 1; }
map \$http_x_wave_key \$wave_auth_h { default 0; "~^${WAVE_KEY}$" 1; }
map "\$wave_auth_c\$wave_auth_h" \$wave_auth { default 0; "~1" 1; }
map \$uri \$wave_log_path {
    default                    \$uri;
    "~^${WAVE_PANEL}"          "/[console]";
    "~^/${WAVE_SUB}/"          "/[subscription]";
    "~^${WAVE_P_CORE}"         "/[realtime]";
    "~^${WAVE_P_V}"            "/[realtime]";
    "~^${WAVE_P_M}"            "/[realtime]";
    "~^${WAVE_P_T}"            "/[realtime]";
    "~^${WAVE_P_U}"            "/[realtime]";
    "~^${WAVE_P_X}"            "/[realtime]";
    "~^${WAVE_P_S}"            "/[realtime]";
    "~^/assets/qr"             "/[qr]";
}
map \$http_referer \$wave_log_referer {
    default                    \$http_referer;
    "~${WAVE_PANEL}"           "/[console]";
    "~/${WAVE_SUB}/"           "/[subscription]";
    "~${WAVE_P_CORE}"          "/[realtime]";
    "~${WAVE_P_V}"             "/[realtime]";
    "~${WAVE_P_M}"             "/[realtime]";
    "~${WAVE_P_T}"             "/[realtime]";
    "~${WAVE_P_U}"             "/[realtime]";
    "~${WAVE_P_X}"             "/[realtime]";
    "~${WAVE_P_S}"             "/[realtime]";
    "~/assets/qr"              "/[qr]";
}
log_format wave_safe '\$remote_addr - \$remote_user [\$time_local] "\$request_method \$wave_log_path \$server_protocol" '
                     '\$status \$body_bytes_sent "\$wave_log_referer" "\$http_user_agent"';
include /etc/nginx/runtime.d/client-ip.inc;
limit_req_zone \$wave_client_ip zone=wave_login:10m rate=${_LG_RATE}r/m;
limit_req_status 429;
server {
  listen 8080 default_server;
  include /etc/nginx/conf.d/listen-extra.inc;
  server_tokens off;
  absolute_redirect off;
  client_max_body_size 50m;
  proxy_hide_header X-Powered-By;
  proxy_hide_header X-Backend-Server;
  proxy_hide_header X-Runtime;
  proxy_hide_header Via;
  error_page 404 /__wave_404.html;
  location = /__wave_404.html { internal; root /opt/unboundwave/site; }
  error_page 429 /__wave_429.html;
  location = /__wave_429.html { internal; root /opt/unboundwave/site; }
  error_page 500 502 503 504 /__wave_50x.html;
  location = /__wave_50x.html { internal; root /opt/unboundwave/site; }
  # the emergency log is redacted like the normal one: a config bug must not also
  # write the console and subscription paths into the access log
  access_log /var/log/nginx/access.log wave_safe;
  # 🌡 the health line reports the truth: it asks the panel, it does not answer "ok"
  # unconditionally. A broken config that still says healthy is worse than a probe
  # that fails, because the platform then keeps a dead stack alive forever.
  location = /healthz { access_log off; default_type text/plain; proxy_pass http://127.0.0.1:8090/wave-api/healthz; proxy_connect_timeout 2s; proxy_read_timeout 5s; }
  location = ${WAVE_PANEL} { return 302 ${WAVE_PANEL}/; }
  location ^~ ${WAVE_PANEL}/ { add_header Set-Cookie "${WAVE_COOKIE_NAME:-wave_k}=${WAVE_KEY}; Path=/; Max-Age=${WAVE_COOKIE_MAX_AGE:-43200}; HttpOnly; Secure; SameSite=${WAVE_COOKIE_SAME_SITE:-Strict}" always; proxy_pass http://127.0.0.1:8000; proxy_set_header Host \$host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Forwarded-For \$wave_client_ip; proxy_set_header X-Real-IP ""; }
  location ^~ /statics/ { if (\$wave_auth = 0) { return 404; } proxy_pass http://127.0.0.1:8000; proxy_set_header X-Forwarded-For \$wave_client_ip; proxy_set_header X-Real-IP ""; }
  # 🔒 the emergency config must not be a way around the gate. /api/ goes through the
  # account service exactly as it does in the normal config: this config exists to
  # keep the console and the subscription reachable, not to hand out an ungated
  # panel. If the account service is down too, /api/ answers 503 rather than falling
  # through.
  # the login brake must survive into the emergency config too, or every failed
  # attempt arrives from 127.0.0.1 (the account service is the only hop) and the
  # per-IP lock becomes a service-wide lock an attacker can trip at will. It
  # brakes the login call only, exactly as in the normal config: on all of
  # /api/ its 12/min ceiling 429'd the dashboard's own polling, so the
  # emergency console could barely load.
  location = /api/admin/token {
    if (\$wave_auth = 0) { return 404; }
    limit_req zone=wave_login burst=10 nodelay;
    proxy_set_header X-Wave-Remote \$wave_client_ip;
    proxy_set_header X-Wave-Real "";
    proxy_set_header X-Wave-XFF "";
    proxy_set_header X-Forwarded-For \$wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_pass http://127.0.0.1:8090;
    proxy_http_version 1.1;
    proxy_set_header Host \$host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_read_timeout 70s;
    error_page 502 504 = @emergency_down; error_page 429 /__wave_429.html;
  }
  location /api/ {
    if (\$wave_auth = 0) { return 404; }
    proxy_set_header X-Wave-Remote \$wave_client_ip;   # real visitor, not the shared Caddy/edge peer
    proxy_set_header X-Wave-Real "";
    proxy_set_header X-Wave-XFF "";
    proxy_set_header X-Forwarded-For \$wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_pass http://127.0.0.1:8090;
    proxy_http_version 1.1;
    proxy_set_header Upgrade \$http_upgrade;
    proxy_set_header Connection \$conn_up;
    proxy_set_header Host \$host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_read_timeout 1h;
    error_page 502 504 = @emergency_down; error_page 429 /__wave_429.html;
  }
  location @emergency_down { default_type application/json; add_header Retry-After 3 always; return 503 '{"detail":"سرویس در حال راه‌اندازی دوباره است."}'; }
  location ^~ /${WAVE_SUB}/ { proxy_pass http://127.0.0.1:8000; proxy_set_header Host \$host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Forwarded-For \$wave_client_ip; proxy_set_header X-Real-IP ""; proxy_intercept_errors on; add_header Cache-Control "no-store" always; }
  location / { return 404; }
}
NGX
  nginx -t
fi
nginx
sleep 1
_NGINX_N="$(pgrep -c nginx 2>/dev/null || true)"   # pgrep -c already prints 0 on no match; `|| echo 0` printed it twice
pub "web server: ${_NGINX_N:-0} processes, config $(nginx -t 2>&1 | tail -1)"

if [ "$WAVE_MODE" = "vps" ]; then
  if command -v caddy >/dev/null 2>&1; then
    caddy fmt --overwrite /run/wave/Caddyfile >/dev/null 2>&1 || true
    ( set +e; while true; do
        caddy run --config /run/wave/Caddyfile --adapter caddyfile 2>&1 | grep -v '"level":"info"' | sed -u 's/^/[tls] /'
        echo "[tls] restarting in 3s"; sleep 3
      done ) &
    [ "$WAVE_TLS_SELF" = "1" ] || echo "[tls] getting a certificate for $PANEL_DOMAIN on port 443 (first time takes ~30s)"
  else
    echo "[tls] FATAL: caddy is missing from this image -> only Reality works"
  fi
fi

cd /code
FRESH=0; [ -s /var/lib/marzban/db.sqlite3 ] || FRESH=1
# database migration: retried (a locked database on a busy volume is usually gone in a few seconds)
ok=0
for i in 1 2 3 4 5; do
  if alembic upgrade head; then ok=1; break; fi
  echo "[start] database migration failed (try $i/5), retrying in 5s"; sleep 5
done
[ "$ok" = "1" ] || { echo "[start] FATAL: database migration keeps failing; the database file is kept untouched"; exit 1; }
export WAVE_ADMIN_USER="${WAVE_ADMIN_USER:-$_SU_USER}"
export WAVE_ADMIN_PASS="${WAVE_ADMIN_PASS:-$_SU_PASS}"
if ! python /opt/wave/admin.py; then
  if [ "$FRESH" = "1" ]; then
    # brand-new install only: a login is ALWAYS created — from WAVE_ADMIN_USER / WAVE_ADMIN_PASS
    # when they are set, otherwise a random password saved to the private file (never admin/admin)
    U0="${WAVE_ADMIN_USER:-admin}"
    # the same policy as everywhere else: a short env password is not used here either
    if [ -n "${WAVE_ADMIN_PASS:-}" ] && [ "${#WAVE_ADMIN_PASS}" -ge 8 ]; then P0="$WAVE_ADMIN_PASS"; else P0="$(head -c 24 /dev/urandom | base64 | tr -d '\n+/=' | head -c 20)"; fi
    # The password never reaches a command line: `ps` and the shell history would
    # both show it. Everything that needs it reads /run/wave/system.json (0600).
    export SUDO_USERNAME="$U0" SUDO_PASSWORD="$P0"
    ( umask 077; printf '{"username": %s, "password": %s}\n' \
        "$(printf '%s' "$U0" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" \
        "$(printf '%s' "$P0" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" \
        > /run/wave/system.json ) || echo "[admin] WARNING: could not write the system credential file"
    chmod 600 /run/wave/system.json 2>/dev/null || true
    ( umask 077; printf 'username: %s\npassword: %s\n' "$U0" "$P0" > /var/lib/marzban/wave_admin.txt ) 2>/dev/null || true
    echo "[admin] WARNING: admin manager failed on a fresh install -> login saved to wave_admin.txt (never printed to the log)"
  else
    echo "[admin] WARNING: admin manager failed; existing admins are unchanged, log in with your own password"
  fi
fi

if [ -n "${WAVE_ADMIN_USER:-}" ] && [ -n "${WAVE_ADMIN_PASS:-}" ]; then pub "account: fixed login"; else pub "account: initial login"; fi
# sing-box / Clash apps: "best latency" test over plain http (one round trip less), built from this image's templates
python - <<'PY' || echo "[start] latency-test templates skipped"
import json, os
T = "http://connectivitycheck.gstatic.com/generate_204"
src, dst = "/code/app/templates/singbox/default.json", "/opt/unboundwave/templates/singbox/default.json"
if os.path.exists(src) and (os.environ.get("SINGBOX_SUBSCRIPTION_TEMPLATE") or "singbox/default.json") == "singbox/default.json":
    c = json.load(open(src, encoding="utf-8"))
    n = 0
    for o in c.get("outbounds") or []:
        if isinstance(o, dict) and o.get("type") == "urltest":
            o["url"] = T; o.setdefault("interval", "3m"); o.setdefault("tolerance", 50); n += 1
    if n:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        json.dump(c, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for name in ("clash/default.yml", "clash/settings.yml"):
    s_, d_ = "/code/app/templates/" + name, "/opt/unboundwave/templates/" + name
    if os.path.exists(s_):
        t = open(s_, encoding="utf-8").read()
        t2 = t.replace("https://www.gstatic.com/generate_204", T).replace("http://www.gstatic.com/generate_204", T)
        if t2 != t:
            os.makedirs(os.path.dirname(d_), exist_ok=True); open(d_, "w", encoding="utf-8").write(t2)
PY

python main.py &
MAIN=$!
echo "$MAIN" > /run/wave/marzban.pid
trap 'kill -TERM $MAIN 2>/dev/null; wait $MAIN; exit 0' TERM INT

# helpers restart themselves if they ever stop; the panel keeps running no matter what
( set +e; while true; do python /opt/wave/api/server.py; echo "[account] restarting in 2s"; sleep 2; done ) &
( set +e; while true; do python "$RT/route_sync.py"; echo "[guard] restarting in 5s"; sleep 5; done ) &
( set +e; while true; do python "$RT/watchdog.py"; echo "[doctor] restarting in 5s"; sleep 5; done ) &

# the console address is kept in a private file (install.sh info reads it); it is never printed to the platform log
( umask 077; echo "${PUBLIC_ORIGIN}${WAVE_PANEL}/" > /var/lib/marzban/wave_panel.txt ) 2>/dev/null || true
echo "[start] =================================================="
echo "[start]  panel:  ${PUBLIC_ORIGIN}${WAVE_PANEL}/"
[ "$WAVE_TLS_SELF" = "1" ] && echo "[start]  (self-signed certificate: the browser warns once; configs are Reality)"
echo "[start]  (everything else on this address is an ordinary website)"
echo "[start] =================================================="

# self-probe so the public log shows what a visitor actually gets on the root
_probe="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8080/ 2>/dev/null || echo 000)"
pub "site probe: $_probe"
pub "listening on :${PORT:-8080}"
set +e
wait "$MAIN"
CODE=$?
echo "[start] panel exited with code $CODE -> container restart"
exit 1
