#!/bin/bash
# Print the serial device of the bench board, and refuse the Zigbee coordinator.
# ttyUSB numbers change when the machine restarts or adapters are re-plugged, so the bench is found by its physical
# USB port (/dev/serial/by-path, port 1) and never by ttyUSBn; the coordinator is recognised by the by-id name
# Zigbee2MQTT uses. Override with TTY=...; the coordinator is refused even then.
TTY=${TTY:-/dev/serial/by-path/pci-0000:00:14.0-usb-0:1:1.0-port0}
real=$(readlink -f "$TTY")
coord=$(readlink -f /dev/serial/by-id/usb-1a86_USB_Serial-if00-port0 2>/dev/null)
[ -e "$real" ] || { echo "rig port: $TTY does not exist (bench board not plugged in?)" >&2; exit 1; }
if [ -n "$coord" ] && [ "$real" = "$coord" ]; then echo "rig port: $TTY is the Zigbee coordinator: refusing" >&2; exit 1; fi
echo "$real"
