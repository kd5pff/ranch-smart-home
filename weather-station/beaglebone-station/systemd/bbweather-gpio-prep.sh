#!/bin/sh
# Prepare ADC overlay and rain/wind GPIO so bbweather can run as debian.
set -e
SLOTS=/sys/devices/platform/bone_capemgr/slots
if [ -w "$SLOTS" ] || [ -w /sys/devices/platform/bone_capemgr/slots ]; then
  if ! grep -q BB-ADC /sys/devices/platform/bone_capemgr/slots 2>/dev/null; then
    echo BB-ADC > /sys/devices/platform/bone_capemgr/slots || true
    sleep 1
  fi
fi
config-pin P9_15 gpio_pu 2>/dev/null || config-pin P9_15 gpio 2>/dev/null || true
config-pin P9_23 gpio_pu 2>/dev/null || config-pin P9_23 gpio 2>/dev/null || true
for n in 48 49; do
  if [ ! -d /sys/class/gpio/gpio$n ]; then
    echo $n > /sys/class/gpio/export 2>/dev/null || true
  fi
  if [ -d /sys/class/gpio/gpio$n ]; then
    echo in > /sys/class/gpio/gpio$n/direction 2>/dev/null || true
    echo falling > /sys/class/gpio/gpio$n/edge 2>/dev/null || true
    chown debian:debian /sys/class/gpio/gpio$n/value /sys/class/gpio/gpio$n/edge /sys/class/gpio/gpio$n/direction 2>/dev/null || true
    chmod 664 /sys/class/gpio/gpio$n/value /sys/class/gpio/gpio$n/edge /sys/class/gpio/gpio$n/direction 2>/dev/null || true
  fi
done
exit 0