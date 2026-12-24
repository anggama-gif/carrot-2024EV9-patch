#!/usr/bin/env bash
# AGNOS on Comma 4 uses raw kernel devtmpfs (no udev/mdev).
# ev9_mcan_bridge.py v0.5.0.1+ automatically sets 0660 permissions on the verified
# ad50:60c4 device via `sudo -n chown/chmod` when PermissionError occurs.
set -euo pipefail
echo "[EV9 M-CAN] AGNOS has no udev/mdev; v0.5.0.1+ handles ad50:60c4 permissions automatically."
ls -l /dev/ttyACM* 2>/dev/null || echo "  (No CANable2 plugged in right now.)"
