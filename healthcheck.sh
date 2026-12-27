#!/bin/sh
# Health probe used by the image's HEALTHCHECK.
#
# It answers "is the platform actually serving?" — not just "is a port open".
# A standby nginx in front of a dead panel would pass a port check and fail the
# user, so the probe asks the panel for its console and the account service for
# its own health, then the public site last.
set -e

PUB="${WAVE_INNER_PORT:-8080}"
PANEL="${WAVE_PANEL_PATH:-}"
if [ -z "$PANEL" ] && [ -s /var/lib/marzban/wave_panel.txt ]; then
  # wave_panel.txt holds the full console URL; keep only its path
  PANEL="$(sed -E 's#^[a-z]+://[^/]+##' /var/lib/marzban/wave_panel.txt | tr -d '\n')"
fi

fail() { echo "unhealthy: $1"; exit 1; }

# 1) account service answers on its own port (it also is the nginx healthz backend)
curl -fsS --max-time 5 "http://127.0.0.1:8090/wave-api/health" >/dev/null 2>&1 \
  || fail "account service"

# 2) the public listener really serves the console path (proves nginx -> panel chain)
if [ -n "$PANEL" ]; then
  curl -fsS --max-time 8 -o /dev/null "http://127.0.0.1:${PUB}${PANEL}/" \
    || fail "console path ${PANEL} not served"
fi

# 3) the website answers with the site's own 404 page (the stack is intact end to end)
curl -fsS --max-time 8 -o /dev/null "http://127.0.0.1:${PUB}/__wave_404.html" 2>/dev/null \
  || curl -fsS --max-time 8 -o /dev/null "http://127.0.0.1:${PUB}/" \
  || fail "website"

echo "healthy"
exit 0