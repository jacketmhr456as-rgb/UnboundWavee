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
if [ -f /etc/nginx.base/nginx.conf ] && [ -d /etc/nginx ]; then
  # Clear first, then copy: `cp -a` alone overwrites same-name files but
  # leaves EXTRA files from the previous boot in place (on a plain
  # `docker run` restart there is no fresh tmpfs), so a generated
  # conf.d/*.conf from an old boot survived into the new one and nginx
  # loaded it. The mount point itself is kept; only its contents go.
  # A failure is NOT swallowed: a half-restored nginx tree means the boot dies
  # later at `nginx -t` with a message that points at the wrong thing. The
  # clear gets the same treatment: under `set -e` a failing find used to
  # kill the boot with no message at all.
  find /etc/nginx -mindepth 1 -delete 2>/dev/null \
    || { echo "[core] FATAL: could not clear /etc/nginx before restoring it (read-only mount?)"; exit 1; }
  cp -a /etc/nginx.base/. /etc/nginx/ \
    || { echo "[core] FATAL: could not restore /etc/nginx from /etc/nginx.base"; exit 1; }
fi
# /opt/unboundwave is a tmpfs (the site is built there at every start), so the
# shipped web assets are copied back before anything reads them. Same
# clear-then-copy: stale branded/generated pages from a previous boot must
# not survive a restart just because this boot does not overwrite them.
if [ -d /opt/unboundwave.base ] && [ -n "$(ls -A /opt/unboundwave.base 2>/dev/null)" ] && [ -d /opt/unboundwave ]; then
  find /opt/unboundwave -mindepth 1 -delete 2>/dev/null \
    || { echo "[core] FATAL: could not clear /opt/unboundwave before restoring it (read-only mount?)"; exit 1; }
  cp -a /opt/unboundwave.base/. /opt/unboundwave/ \
    || { echo "[core] FATAL: could not restore /opt/unboundwave from its pristine copy"; exit 1; }
fi
mkdir -p /etc/nginx/conf.d /etc/nginx/runtime.d /run/wave /run/site \
         /opt/unboundwave/site /opt/unboundwave/templates /var/lib/marzban \
         /var/log/nginx /var/cache/nginx \
  || { echo "[core] FATAL: could not create the runtime directories (read-only rootfs without tmpfs mounts?)"; exit 1; }

# ---- the runtime bundle is restored into a writable directory, never into the
#      read-only image layers under /opt
if [ -f /opt/bundle.dat ]; then
  BUNDLE_OUT="${BUNDLE_OUT:-${WAVE_RUNTIME_DIR:-/opt/wave/_gen}}"   # hydrate target and boot lookup must agree
  # create it here too, so a read-only rootfs (no tmpfs on this path) fails with a
  # message that says what to fix instead of the loader's ENOENT
  mkdir -p "$BUNDLE_OUT" 2>/dev/null || { echo "[core] FATAL: cannot create $BUNDLE_OUT (read-only rootfs without a tmpfs there?)"; exit 1; }
  BUNDLE_OUT="$BUNDLE_OUT" python3 /opt/hydrate.py \
    || { echo "[core] FATAL: could not restore runtime from /opt/bundle.dat"; exit 1; }
  # if BUNDLE_OUT and WAVE_RUNTIME_DIR were both set and disagreed, hydrate
  # wrote to one and the boot lookup below read the other: align them on
  # where the files actually landed
  export WAVE_RUNTIME_DIR="$BUNDLE_OUT"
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