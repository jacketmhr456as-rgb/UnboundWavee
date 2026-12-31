#!/bin/sh
# Health probe used by the image's HEALTHCHECK.
#
# It answers "is the platform actually serving?" — not just "is a port open".
# A standby nginx in front of a dead panel would pass a port check and fail the
# user, so the probe asks the account service for its own health, then the public
# listener.
#
# Every call carries a hard deadline, and both together must fit inside the
# docker HEALTHCHECK timeout (12s today): the old sequence could wait 5+8+8 = 21s,
# so a container that was merely slow was reported dead and restarted.
set -e

# nginx always listens on 8080 inside the container (VPS mode puts Caddy/TLS
# in front on the public port); probing WAVE_INNER_PORT probed the TLS port
# with plain HTTP in VPS mode and reported a healthy stack dead.
PUB="${WAVE_HEALTH_PORT:-8080}"
ACC="${WAVE_ACCOUNT_PORT:-8090}"
T1=3; T2=3

fail() { echo "unhealthy: $1"; exit 1; }

case "$PUB" in ''|*[!0-9]*) fail "WAVE_HEALTH_PORT is not a port: $PUB";; esac
case "$ACC" in ''|*[!0-9]*) fail "WAVE_ACCOUNT_PORT is not a port: $ACC";; esac
# range too, length first so the arithmetic never sees a wrapping integer:
# 99999 used to reach curl and fail as a generic probe error, which reads
# like a dead panel instead of a misconfigured probe
[ "${#PUB}" -le 5 ] && [ "$PUB" -ge 1 ] && [ "$PUB" -le 65535 ] \
  || fail "WAVE_HEALTH_PORT is out of range: $PUB"
[ "${#ACC}" -le 5 ] && [ "$ACC" -ge 1 ] && [ "$ACC" -le 65535 ] \
  || fail "WAVE_ACCOUNT_PORT is out of range: $ACC"

# exactly 200, nothing else: `curl -f` also succeeds on a 301, so a listener
# that redirects the health line (wrong vhost, http->https) used to pass.
# --noproxy: a proxy in the container environment must not route (or answer)
# a loopback probe.
probe() {
  code="$(curl -sS --noproxy '*' --max-time "$2" -o /dev/null -w '%{http_code}' "$1" 2>/dev/null)" || return 1
  [ "$code" = "200" ]
}

# 1) the account service AND the panel behind it: /wave-api/healthz is the
# account service asking the panel's dashboard, so a dead panel fails here
# (the plain /health line only proved the account service itself was up)
probe "http://127.0.0.1:${ACC}/wave-api/healthz" "$T1" \
  || fail "panel/account service"

# 2) the public listener answers the health line through nginx (200 only
#    when the panel answers). The old /__wave_404.html probe was an internal
#    location: it 404'd with a matching Host and 301'd (curl -f success!)
#    with a wrong one, proving nothing either way.
probe "http://127.0.0.1:${PUB}/healthz" "$T2" \
  || fail "website"

echo "healthy"
exit 0