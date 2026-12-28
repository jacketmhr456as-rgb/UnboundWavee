#!/bin/bash
# UnboundWavee boot entry: restore the runtime bundle, then hand over to the main boot script.
#
# The container runs with a read-only root filesystem: only the volume and a few
# tmpfs mounts are writable. Everything below therefore has to write into one of:
#   /var/lib/marzban   (the volume)         - data, generated config, identity
#   /run                (tmpfs)             - runtime copies, identity for helpers
#   /etc/nginx/runtime.d / /etc/nginx/conf.d (tmpfs) - generated includes
#   /opt/unboundwave/site, /opt/wave/_gen   (tmpfs) - the built site and hydrated code
# Writing anywhere else fails with "Read-only file system", and with `set -e` that
# kills the boot — which is exactly what a crash-loop looks like from the outside.
set -e

# ---- /etc/nginx is mounted as a tmpfs, so the files the image ships there have to
#      be copied back in before anything reads them. Without this the very first
#      `nginx -t` fails on a missing mime.types.
if [ -d /etc/nginx.base ] && [ -d /etc/nginx ]; then
  # `cp -a` is idempotent; -n keeps a file the current boot already replaced
  cp -an /etc/nginx.base/. /etc/nginx/ 2>/dev/null || true
fi
# /opt/unboundwave is a tmpfs (the site is built there at every start), so the
# shipped web assets are copied back before anything reads them. -n keeps a file
# the current boot has already rewritten.
if [ -d /opt/unboundwave.base ] && [ -d /opt/unboundwave ]; then
  cp -an /opt/unboundwave.base/. /opt/unboundwave/ 2>/dev/null || true
fi
mkdir -p /etc/nginx/conf.d /etc/nginx/runtime.d /run/wave /run/site \
         /opt/unboundwave/site /opt/unboundwave/templates /var/lib/marzban \
         /var/log/nginx /var/cache/nginx

# ---- the runtime bundle is restored into a writable directory, never into the
#      read-only image layers under /opt
if [ -f /opt/bundle.dat ]; then
  BUNDLE_OUT="${BUNDLE_OUT:-/opt/wave/_gen}" \
    python3 /opt/hydrate.py || { echo "[core] FATAL: could not restore runtime"; exit 1; }
fi
# boot.sh reads its generated modules from here
export WAVE_RUNTIME_DIR="${WAVE_RUNTIME_DIR:-/opt/wave/_gen}"
# boot.sh itself is part of the bundle, so it lives in the hydrated directory too —
# the image only ships bundle.dat and hydrate.py. `exec bash /opt/boot.sh` pointed at
# a file that does not exist and every start exited 127.
BOOT="${WAVE_RUNTIME_DIR}/boot.sh"
if [ ! -s "$BOOT" ]; then
  echo "[core] FATAL: boot script missing at $BOOT (bundle not restored?)"
  exit 1
fi

# per-boot jitter: a small random pause so the startup moment is not perfectly deterministic
# (real web apps do not boot at the exact same instant every restart)
sleep "0.$(( (RANDOM % 5) + 2 ))"   # 0.2s – 0.6s
exec bash "$BOOT" "$@"