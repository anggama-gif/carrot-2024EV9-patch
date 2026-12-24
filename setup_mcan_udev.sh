#!/usr/bin/env bash
# One-time udev rule installer for MKS CANable V2.0 Pro (ad50:60c4) on Comma 4 (AGNOS).
# Grants non-root `comma` user read/write access to /dev/ttyACM* and creates /dev/ev9_mcan.
set -euo pipefail

RULE_PATH="/etc/udev/rules.d/99-ev9-canable.rules"
RULE_CONTENT='SUBSYSTEM=="tty", ATTRS{idVendor}=="ad50", ATTRS{idProduct}=="60c4", MODE="0660", GROUP="comma", SYMLINK+="ev9_mcan"'

echo "[EV9 M-CAN] Installing udev rule for ad50:60c4 (carrot-b1-slcan-2)..."

REMOUNTED_RW=0
if ! touch /etc/.ev9_rw_test 2>/dev/null; then
  echo "[EV9 M-CAN] Remounting / as read-write..."
  sudo mount -o remount,rw /
  REMOUNTED_RW=1
else
  rm -f /etc/.ev9_rw_test
fi

cleanup() {
  if [ "$REMOUNTED_RW" -eq 1 ]; then
    echo "[EV9 M-CAN] Restoring / as read-only..."
    sudo mount -o remount,ro / || echo "[WARN] Could not remount / ro immediately (will be ro after reboot)."
  fi
}
trap cleanup EXIT

echo "$RULE_CONTENT" | sudo tee "$RULE_PATH" >/dev/null
sudo chmod 644 "$RULE_PATH"

echo "[EV9 M-CAN] Reloading udev rules..."
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=tty --attr-match=idVendor=ad50 --attr-match=idProduct=60c4 || true
sudo udevadm settle --timeout=3 || true

echo "[EV9 M-CAN] Checking device permissions:"
ls -l /dev/ttyACM* /dev/ev9_mcan 2>/dev/null || echo "  (No CANable2 plugged in right now; rule will apply automatically on plug-in.)"
echo "[EV9 M-CAN] Done!"
