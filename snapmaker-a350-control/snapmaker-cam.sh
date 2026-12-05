#!/bin/sh
# Start ustreamer on the first non-internal V4L2 device (USB webcam), bound to localhost:8741.
for d in /sys/class/video4linux/video*; do
  n=$(cat "$d/name" 2>/dev/null); case "$n" in pispbe*|rpi-hevc*|bcm2835*|rp1-cfe*|"") continue;; esac
  exec /usr/bin/ustreamer --device=/dev/$(basename "$d") --host=127.0.0.1 --port=8741 --resolution=1280x720 --desired-fps=10 --format=MJPEG
done
sleep 30; exit 1
