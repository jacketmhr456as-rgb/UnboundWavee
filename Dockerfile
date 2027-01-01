# UnboundWavee | web gateway + realtime API behind a production website.
# Pinned base image (tag + digest): a new upstream release can never break a deploy.
ARG BASE_IMAGE=gozargah/marzban:v0.8.4@sha256:8e422c21997e5d2e3fa231eeff73c0a19193c20fc02fa4958e9368abb9623b8d

# ---- build stage: fold runtime/ into the encrypted bundle (no committed artifact
#      to drift — the bundle is always built from the sources in this repo) ----
FROM ${BASE_IMAGE} AS builder
ARG BUNDLE_KEY=""   # ARG reaches RUN as env; an ENV would persist the key in the builder image config
COPY runtime/ /src/runtime/
COPY wave/ /src/wave/
COPY tools/bundle.py /src/tools/bundle.py
# strip CRLF before bundling: a Windows checkout would otherwise ship a
# boot.sh with \r line endings inside the bundle, and bash would fail on it
# at container start (the final stage only fixes the files it copies loose).
# Regular files only: a runtime/__pycache__ directory from a local test run
# is not excluded by the root-level __pycache__/ dockerignore pattern, and
# `sed -i` on a directory fails the whole build. The same nested
# __pycache__ under wave/ (wave/__pycache__, wave/api/__pycache__) is
# deleted after the COPYs in both stages, so stale local bytecode from a
# test run never ships in the image or shadows the sources it was built from.
RUN find /src/runtime /src/wave -type d -name __pycache__ -prune -exec rm -rf {} + \
 && find /src/runtime /src/wave -type f \( -name '*.py' -o -name '*.sh' -o -name '*.json' -o -name '*.tpl' \) -exec sed -i 's/\r$//' {} + \
 && python3 /src/tools/bundle.py /src/runtime /src/out

# ---- final stage ----
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="UnboundWavee" \
      org.opencontainers.image.description="A self-hosted web platform in one container: a website, a realtime API, and a private admin console." \
      org.opencontainers.image.source="https://github.com/jacketmhr456as-rgb/UnboundWavee" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx libnginx-mod-stream curl ca-certificates procps \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default
# brotli (optional): modern compression next to gzip. Its own apt-get update, because
# the RUN above already cleaned the package lists — without it this would silently fail.
# The build never fails on an optional piece, but the summary below reports what landed.
RUN ( apt-get update \
      && apt-get install -y --no-install-recommends libnginx-mod-brotli \
      && rm -rf /var/lib/apt/lists/* ) || echo "brotli module unavailable, gzip only"
# nginx defaults allow only 768 connections per worker: every config uses 2 (phone + core).
# Raised to 16384 per worker with a matching file limit; server version hidden everywhere.
# Stealth tuning: behave like a real production web app —
#   * worker_processes 2        -> fixed small pool. 'auto' spawns one worker per CPU, and containers
#                                  often report the HOST's core count (40+ on some nodes) -> memory blow-up.
#                                  2 workers is plenty for this workload and keeps RSS tiny.
# The greps are anchored to the uncommented, exact values: the old unanchored
# grep also matched the commented defaults, so a base-image format change
# would have silently shipped untuned nginx while the build stayed green.
# worker_connections/worker_processes are verified the same way at the end:
# their seds succeed even when they only rewrote a commented-out default.
RUN ( sed -i 's/worker_connections [0-9]*;/worker_connections 16384;/; s/# *multi_accept on;/multi_accept on;/; s/# *server_tokens off;/server_tokens off;/' /etc/nginx/nginx.conf \
      && sed -i '/^worker_processes/d' /etc/nginx/nginx.conf \
      && sed -i '1i worker_rlimit_nofile 65535;\nworker_processes 2;' /etc/nginx/nginx.conf \
      && (grep -q '^worker_rlimit_nofile' /etc/nginx/nginx.conf || sed -i '1i worker_rlimit_nofile 65535;' /etc/nginx/nginx.conf) \
      && sed -i 's/^\(.*\)keepalive_timeout .*;/\1keepalive_timeout 65s;/' /etc/nginx/nginx.conf \
      && (grep -Eq '^[[:space:]]*multi_accept on;' /etc/nginx/nginx.conf || sed -i 's/^events {/events {\n\tmulti_accept on;/' /etc/nginx/nginx.conf) \
      && (grep -Eq '^[[:space:]]*server_tokens off;' /etc/nginx/nginx.conf || sed -i 's/^http {/http {\n\tserver_tokens off;/' /etc/nginx/nginx.conf) \
      && (grep -q 'keepalive_timeout 65s;' /etc/nginx/nginx.conf || sed -i 's/^http {/http {\n\tkeepalive_timeout 65s;/' /etc/nginx/nginx.conf) \
      && grep -Eq '^[[:space:]]*worker_connections 16384;' /etc/nginx/nginx.conf \
      && grep -Eq '^worker_processes 2;' /etc/nginx/nginx.conf )
# gzip like a real website (HTML/CSS/JS/JSON/SVG) — makes response sizes look like an ordinary web app
RUN ( grep -Eq '^[[:space:]]*gzip on;' /etc/nginx/nginx.conf || sed -i '/http {/a \    gzip on;\n    gzip_types text/plain text/css application/json application/javascript text/xml application/xml image/svg+xml;\n    gzip_min_length 256;\n    gzip_vary on;' /etc/nginx/nginx.conf ) \
 && grep -Eq '^[[:space:]]*gzip on;' /etc/nginx/nginx.conf
# The generated server block lives in conf.d/marzban.conf; if the base image's
# nginx.conf does not include conf.d, nginx starts happily with no server at
# all and nothing listens (CI boot probe: processes up, port dead). Ensure it.
RUN ( grep -q 'conf\.d/\*\.conf' /etc/nginx/nginx.conf || sed -i '/http {/a \    include /etc/nginx/conf.d/*.conf;' /etc/nginx/nginx.conf ) \
 && grep -n 'conf\.d' /etc/nginx/nginx.conf
# Link payload: the stock builder writes the "extra" object with spaces, which the link encodes as '+' and
# several apps read literally -> the JSON breaks and the config can import broken and never ping.
# Compact JSON has no spaces, so the link carries clean JSON every app understands.
RUN sed -i 's/json\.dumps(extra)/json.dumps(extra, separators=(",", ":"))/g' /code/app/subscription/v2ray.py \
 && grep -c 'separators=(",", ":")' /code/app/subscription/v2ray.py
# one-port VPS mode: nginx stream (SNI routing) is loaded from the main config; empty in edge mode
# conf.d and the generated includes live on a tmpfs at run time (docker-compose
# read_only), so the image only creates the directories: an empty file baked
# into the image would be shadowed by the mount anyway.
RUN echo 'include /etc/nginx/runtime.d/edge-stream.conf;' >> /etc/nginx/nginx.conf \
 && mkdir -p /etc/nginx/conf.d /etc/nginx/runtime.d \
 && touch /etc/nginx/runtime.d/edge-stream.conf /etc/nginx/runtime.d/client-ip.inc \
      /etc/nginx/conf.d/forward.inc /etc/nginx/conf.d/legacy-routes.inc /etc/nginx/conf.d/listen-extra.inc \
 && touch /etc/nginx/conf.d/site.inc
# Caddy: automatic HTTPS for VPS mode (real certificate on port 443, self-signed on any other port).
# Version-pinned download from the GitHub release, verified against a pinned SHA-256
# before it is used; the binary must run or the stage fails loudly.
# A pinned checksum is not optional: a mismatch (or a platform with no pinned
# sum, e.g. armhf, unless WAVE_CADDY_UNVERIFIED=1 explicitly accepts an
# unverified binary) fails the build instead of shipping without Caddy.
ARG WAVE_VPS_CADDY=1
ARG WAVE_CADDY_UNVERIFIED=0
# No comments inside the RUN below: Docker joins continuations into one line,
# so an inline # would comment out the rest of the script.
RUN ( CADDY_VERSION="2.11.9"; ARCH="$(dpkg --print-architecture)"; \
      case "$ARCH" in \
        amd64) CARCH="amd64"; WANT="5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb";; \
        arm64) CARCH="arm64"; WANT="5e377cff994fc9362a6fcf695c53f226cfca3a3ef85bd3a3687cf252d6310165";; \
        armhf) CARCH="armv7"; WANT="";; \
        *) CARCH=""; WANT="";; \
      esac; \
      URL="https://github.com/caddyserver/caddy/releases/download/v${CADDY_VERSION}/caddy_${CADDY_VERSION}_linux_${CARCH}.tar.gz"; \
      case "${WAVE_VPS_CADDY:-1}" in 0|1) ;; *) echo "WAVE_VPS_CADDY must be 0 or 1, got '${WAVE_VPS_CADDY}'"; exit 1;; esac; \
      case "${WAVE_CADDY_UNVERIFIED:-0}" in 0|1) ;; *) echo "WAVE_CADDY_UNVERIFIED must be 0 or 1, got '${WAVE_CADDY_UNVERIFIED}'"; exit 1;; esac; \
      if [ "${WAVE_VPS_CADDY:-1}" = "0" ]; then \
        echo "caddy skipped on purpose (WAVE_VPS_CADDY=0, edge mode only)"; exit 0; \
      fi; \
      if [ -z "$CARCH" ]; then \
        echo "unsupported architecture for the pinned caddy build: ${ARCH} (build with WAVE_VPS_CADDY=0 for edge-only)"; exit 1; \
      fi; \
      if [ -n "$CARCH" ]; then \
        curl -fsSL --retry 3 --retry-delay 2 -o /tmp/caddy.tar.gz "$URL"; \
        if [ -n "$WANT" ]; then \
          echo "${WANT}  /tmp/caddy.tar.gz" | sha256sum -c - || { echo "caddy checksum MISMATCH -> refusing to build"; rm -f /tmp/caddy.tar.gz; exit 1; }; \
        elif [ "${WAVE_CADDY_UNVERIFIED:-0}" != "1" ]; then \
          echo "no pinned caddy checksum for ${CARCH}: set WAVE_CADDY_UNVERIFIED=1 to accept an unverified binary, or build with WAVE_VPS_CADDY=0"; rm -f /tmp/caddy.tar.gz; exit 1; \
        else \
          echo "caddy downloaded UNVERIFIED for ${CARCH} (WAVE_CADDY_UNVERIFIED=1)"; \
        fi; \
        tar -xzf /tmp/caddy.tar.gz -C /usr/local/bin caddy; \
      fi \
      && rm -f /tmp/caddy.tar.gz && chmod +x /usr/local/bin/caddy && caddy version ) \
    || ( rm -f /usr/local/bin/caddy /tmp/caddy.tar.gz; echo "FATAL: caddy download/verify failed: VPS mode would ship without TLS. Build with WAVE_VPS_CADDY=0 only if you really want edge-only."; exit 1 )

# nginx site includes
COPY nginx/upgrade.inc nginx/transport.inc nginx/api-forward.inc /etc/nginx/

# runtime: the encrypted bundle (built from runtime/ in the builder stage) + the loader
COPY --from=builder /src/out/bundle.dat /opt/bundle.dat
COPY tools/hydrate.py /opt/hydrate.py
# python package: personas, crypto, config, identity, site, admin, api/
COPY wave/ /opt/wave/
# web assets
COPY web/ /opt/unboundwave/
RUN mkdir -p /opt/unboundwave/templates/subscription \
 && cp /opt/unboundwave/sub.tpl.html /opt/unboundwave/templates/subscription/index.html \
 && cp /opt/unboundwave/donate.html /opt/unboundwave/donate.golden.html \
 && cp /opt/unboundwave/donate-config.js /opt/unboundwave/donate-config.golden.js

# QR codes for the subscription page are made on our own server (no external site). Never fails the build.
RUN pip install --no-cache-dir segno==1.6.6 || echo "segno install skipped, QR button will hide itself"

# Persian font bundled inside the image (works even when Google Fonts is blocked).
# Pinned release with a pinned SHA-256; a mismatch leaves the system font in place.
# The mkdir is NOT part of the optional piece: its failure used to be reported
# as "font download skipped" and the build shipped without the directories.
RUN mkdir -p /opt/unboundwave/fonts /opt/unboundwave/site || exit 1; \
    ( curl -fsSL -o /tmp/vz.zip https://github.com/rastikerdar/vazirmatn/releases/download/v33.003/vazirmatn-v33.003.zip \
      && echo "0a9afd41967e6f57096a56a181a23f81a2b999b62f1f2a4e4b26736580854fdb  /tmp/vz.zip" | sha256sum -c - \
      && mkdir -p /tmp/vz && cd /tmp/vz && python3 -c "import zipfile; zipfile.ZipFile('/tmp/vz.zip').extractall('.')" \
      && for w in Regular Medium Bold; do f=$(find /tmp/vz -name "Vazirmatn-$w.woff2" | head -1); [ -n "$f" ] && cp "$f" /opt/unboundwave/fonts/ || exit 1; done ); \
    _rc=$?; rm -rf /tmp/vz /tmp/vz.zip; \
    [ "$_rc" -eq 0 ] || echo "font download skipped or checksum mismatch, using system font"
COPY start.sh /start.sh
COPY healthcheck.sh /healthcheck.sh

# fix Windows line endings, just in case; drop any nested __pycache__ the
# COPY wave/ above carried in (see the builder stage note)
RUN find /opt/wave -type d -name __pycache__ -prune -exec rm -rf {} + \
 && sed -i 's/\r$//' /start.sh /healthcheck.sh /opt/*.py /opt/wave/*.py /opt/wave/*/*.py /opt/unboundwave/wave.css /opt/unboundwave/wave.js /opt/unboundwave/donate.html /opt/unboundwave/donate-config.js /opt/unboundwave/sub.tpl.html /opt/unboundwave/templates/subscription/index.html /opt/unboundwave/donate.golden.html /opt/unboundwave/donate-config.golden.js /etc/nginx/upgrade.inc /etc/nginx/transport.inc /etc/nginx/api-forward.inc \
 && rm -f /etc/nginx/conf.d/default.conf \
 && chmod +x /start.sh /healthcheck.sh && chmod -R a+rX /opt/unboundwave

# The container runs with a read-only rootfs, so /etc/nginx is a tmpfs at run time.
# start.sh restores this pristine copy into that tmpfs before nginx reads anything.
# It is taken HERE, after every edit above (CRLF strip, default.conf removal), or
# each boot would undo those fixes.
# /opt/unboundwave is a tmpfs at run time (the site is built there), so the shipped
# web assets need the same pristine copy trick as nginx.
RUN mkdir -p /opt/unboundwave.base && cp -a /opt/unboundwave/. /opt/unboundwave.base/

RUN mkdir -p /etc/nginx.base && cp -a /etc/nginx/. /etc/nginx.base/

ENV PORT=8080 \
    UVICORN_HOST=127.0.0.1 \
    UVICORN_PORT=8000 \
    XRAY_JSON=/var/lib/marzban/runtime.json \
    SQLALCHEMY_DATABASE_URL=sqlite:////var/lib/marzban/db.sqlite3 \
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES=1440 \
    CUSTOM_TEMPLATES_DIRECTORY=/opt/unboundwave/templates/ \
    SUBSCRIPTION_PAGE_TEMPLATE=subscription/index.html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=12s --start-period=120s --retries=3 CMD /healthcheck.sh
ENTRYPOINT ["/start.sh"]
CMD []

# Build summary: optional pieces never fail the build, but the log never hides a
# missing one either — every component reports what actually landed.
RUN echo "== UnboundWavee build summary ==" \
 && (caddy version >/dev/null 2>&1 && echo "  caddy:   $(caddy version)" || echo "  caddy:   MISSING (VPS mode falls back to the built-in transport)") \
 && (python3 -c "import segno" >/dev/null 2>&1 && echo "  segno:   ok (QR codes)" || echo "  segno:   MISSING (QR button hides itself)") \
 && (ls /usr/lib/nginx/modules/ngx_http_brotli_filter_module.so >/dev/null 2>&1 && echo "  brotli:  ok" || echo "  brotli:  missing (gzip only)") \
 && (test -s /opt/unboundwave/fonts/Vazirmatn-Regular.woff2 && test -s /opt/unboundwave/fonts/Vazirmatn-Medium.woff2 && test -s /opt/unboundwave/fonts/Vazirmatn-Bold.woff2 && echo "  fonts:   ok (Vazirmatn bundled)" || echo "  fonts:   MISSING or incomplete (system font)") \
 && (test -s /opt/bundle.dat && echo "  bundle:  ok ($(stat -c%s /opt/bundle.dat) bytes, ENC2)" || echo "  bundle:  MISSING") \
 && (test -s /opt/wave/personas.py && echo "  wave:    ok (python package)" || echo "  wave:    MISSING") \
 && (test -x /healthcheck.sh && echo "  health:  ok (/healthcheck.sh)" || echo "  health:  MISSING") \
 && (test -s /opt/bundle.dat && test -s /opt/wave/personas.py && test -x /start.sh && echo "  REQUIRED: all present" \
     || { echo "  REQUIRED: missing — build failed on purpose (optional pieces never do)"; exit 1; })