#!/bin/sh
set -eu
umask 077
mkdir -p /data/videos /data/sessions /data/inbox /data/ready
if [ "${#VNC_PASSWORD}" -lt 8 ] || [ "$VNC_PASSWORD" = replace8 ]; then
  echo 'Set a VNC password (8+ characters) in .env' >&2; exit 1
fi
Xvfb :99 -screen 0 1280x900x24 -nolisten tcp &
for i in 1 2 3 4 5; do [ -S /tmp/.X11-unix/X99 ] && break; sleep 1; done
fluxbox >/tmp/fluxbox.log 2>&1 &
x11vnc -display :99 -listen 0.0.0.0 -rfbport 5900 -forever -shared -passwd "$VNC_PASSWORD" >/tmp/vnc.log 2>&1 &
exec "$@"
