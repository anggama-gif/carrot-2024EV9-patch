#!/usr/bin/env python3
"""KIA EV9 (2024, MV, ccNC) M-CAN HS Read-Only SLCAN Bridge (v0.5).

Safety invariants (Fail-Closed Hardware Listen-Only):
  - Detects MKS CANable V2.0 Pro by USB VID:PID (ad50:60c4) + cdc_acm driver.
  - Verifies firmware version (`V\\r`) contains `carrot-b1-slcan-2`.
  - Opens strictly in Listen-Only mode (`C\\r -> S6\\r -> M1\\r -> O\\r -> Q\\r`).
  - Verifies hardware status (`Q\\r`) starts with `QL` (Listen-Only); NEVER falls
    back to Normal mode and contains ZERO CAN TX commands.
  - Periodic `Q\\r` health check verifies `QL` and `ECR == 0`; any mismatch or
    exit sends `C\\r -> Q\\r` (`QC` closed verification) and marks IPC offline.
  - Completely isolated from pandad / can / sendcan / carstate safety layers.
  - Publishes validated TBT snapshots atomically to /dev/shm/ev9_mcan_tbt.json.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import fcntl
import gzip
import shutil
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import termios
import time
import tty

BRIDGE_VERSION = "v0.5.2.6"
ALLOWED_USB_IDS = (("ad50", "60c4"),)
REQUIRED_FW_SUBSTR = b"carrot-b1-slcan-2"
IPC_PATH = Path("/dev/shm/ev9_mcan_tbt.json")
PAUSE_FILES = (Path("/data/ev9_mcan_pause"), Path("/tmp/ev9_mcan_pause"))


def active_pause_file() -> Path | None:
  for p in PAUSE_FILES:
    if p.exists():
      return p
  return None


def is_paused() -> bool:
  return active_pause_file() is not None
PUBLISH_INTERVAL_S = 0.2
HEALTH_CHECK_INTERVAL_S = 5.0
FRAME_STALE_S = 1.0
SYNC_GLITCH_HOLD_S = 0.35  # v0.5.1.0: hold 0.2s distance-step sync=0 glitch (clear on icon/0x02/0x03/gate=0)
MAX_RX_BUFFER = 131072

# 0x4CC (TBT_CORE) verified EV9 icon -> carrot_serv vehicleNaviTurnInfo mapping
# 1=left, 2=right, 4=right fork, 8=destination, 9=straight continue (no ATC turn)
ICON_TO_TURN_INFO = {
  0x46: 1,  # Left turn
  0x48: 7,  # U-turn (v0.5.0.12: 2026-12-29 PM 2/2 verified, gate=1, sync=1, az=0.0)
  0x43: 2,  # Right turn (3 o'clock)
  0x42: 4,  # Right fork (1 o'clock, verified Run 3/4/5/7)
  0x11: 4,  # Highway right IC exit ramp (v0.5.0.10: strict gate-exempt guard: az=90.0, sync=1, <=1500m)
  0x70: 8,  # Destination
  0x71: 8,  # Destination (verified Run 7 underground ramp entrance)
  0x72: 8,  # Destination (verified Run 4/6)
  0x41: 9,  # 12 o'clock straight continue (verified Run 7)
  0x47: 9,  # Long-distance arterial guidance -> straight continue (blocks false left/fork)
}
INACTIVE_ICONS = frozenset((0x00, 0x02, 0x03, 0x08, 0x09))
# Strict Fail-Closed gate-exempt icons (round-trip highway IC exit verified: Jeong-an & Nampungse)
GATE_EXEMPT_HIGHWAY_EXIT_ICONS = frozenset((0x11,))
HIGHWAY_EXIT_MAX_DIST_M = 1500.0

# Diagnostic-only labels (Run 4-7 + 2026-12-28 round-trip verified; zero control impact)
ICON_NAMES = {
  0x00: "none",
  0x02: "reroute_search",
  0x03: "end",
  0x08: "idle",
  0x09: "transition",
  0x0D: "ramp_merge_near",          # Post-toll / IC merge ramp (az=0/22.5, sync=0)
  0x11: "highway_ic_exit_right",    # Highway right IC exit ramp (az=90.0, gate=0, sync=1, 1.2km->10m)
  0x2C: "overpass_branch_near",     # Overpass near branch (az=270 left/entry, 90 right side)
  0x2E: "underpass_branch_near",    # Underpass near branch (gate=0, az=270 left/entry, 90 right side)
  0x30: "tollgate",                 # Highway entry/exit tollgate (gate=1, sync=1)
  0x41: "straight_12h",             # Run 7 verified
  0x42: "right_fork_1h",            # Run 3/4/5/7 verified
  0x43: "right_turn_3h",            # Run 2-7 verified
  0x46: "left_turn",                # Run 2-7 verified
  0x47: "arterial_straight",        # Run 3/4 verified
  0x48: "u_turn",                   # Verified 2026-12-29 PM 2/2 (17:38/17:47, gate=1, sync=1, az=0.0)
  0x51: "overpass_right_far",       # Overpass right side far preview (12/28 11ev: 800->400m -> 0x2C 400->60m az=90)
  0x54: "underpass_right_preview",  # Underpass right side preview (1.8km->110m -> 0x2E az=90)
  0x58: "overpass_left_preview",    # Overpass left/entry preview (-> 0x2C az=270)
  0x5B: "underpass_left_preview",   # Underpass left/entry preview (-> 0x2E az=270)
  0x70: "destination",
  0x71: "destination",              # Run 7 verified (20m)
  0x72: "destination",              # Run 4/6 verified (90->20m)
  0xA1: "highway_entry_fork",       # Highway entry branch (gate=1 -> 0x30)
  0xA4: "highway_exit_preview",     # Highway mainline long exit preview (14.4km->1.2km -> 0x11)
  0xB2: "tollgate_long_preview",    # Highway/arterial long tollgate preview (15.2km->1.1km -> 0x30)
}

CAM_TYPE_NAMES = {
  0x00: "none",
  0x10: "fixed_cam",                # 600/400m -> 10~20m
  0x20: "mobile_cam",               # 65535 fixed
  0x30: "fixed_cam_countdown",      # Run 4(80)/6(60)/7(30->0x60)
  0x40: "accident_risk",            # Run 6 verified (65535 fixed)
  0x50: "zone_edge",                # Run 4/6/7 school/speed zone transition
  0x60: "school_or_signal_cam",     # Run 4/6/7 lim=30
  0x90: "cam_pass_10m_candidate",   # Run 7 observed (0x10->0x90->0x00)
  0xB0: "speed_bump",               # Run 4 verified 10/10 (65535 fixed)
}


def dist_to_meters(dist_raw: int, scale: int, dec: int) -> float | None:
  """Convert v2.2.2 EV9 distance fields to meters (scale 0=m, 1=km+0.1km)."""
  if dist_raw == 0xFFFF:
    return None
  if scale == 0:
    return float(dist_raw)
  if scale == 1:
    return float(dist_raw * 1000 + dec * 100)
  return None


def map_icon_to_turn_info(icon: int) -> int:
  """Map 0x4CC Byte 0 icon to carrot_serv turn_info (-1 = inactive/unmapped)."""
  if icon in INACTIVE_ICONS:
    return -1
  return ICON_TO_TURN_INFO.get(icon, -1)


def parse_slcan_std_frame(line: bytes) -> tuple[int, bytes] | None:
  """Parse 11-bit standard 8-byte SLCAN frame (`tIII8DDDDDDDDDDDDDDDD`)."""
  if len(line) != 21 or line[0:1] != b"t" or line[4:5] != b"8":
    return None
  try:
    can_id = int(line[1:4], 16)
    data = bytes.fromhex(line[5:21].decode("ascii"))
    return can_id, data
  except ValueError:
    return None


def parse_q_status(line: bytes) -> dict | None:
  """Parse 31-byte carrot-b1-slcan-2 `Q` response (`QL00000...`)."""
  if len(line) != 31 or not line.startswith(b"Q"):
    return None
  mode = line[1:2].decode("ascii", errors="replace")
  if mode not in ("C", "L", "T", "E"):
    return None
  try:
    state = int(line[2:3].decode("ascii"))
    seq = int(line[3:7].decode("ascii"), 16)
    psr = int(line[7:15].decode("ascii"), 16)
    ir = int(line[15:23].decode("ascii"), 16)
    ecr = int(line[23:31].decode("ascii"), 16)
  except ValueError:
    return None
  return {
    "raw": line.decode("ascii", errors="replace"),
    "mode": mode,
    "is_listen_only": mode == "L",
    "is_closed": mode == "C",
    "state": state,
    "seq": seq,
    "psr": psr,
    "psr_err": psr & 0xE0,  # EP[5] | EW[6] | BO[7]
    "ir": ir,
    "ecr": ecr,
    "tec": ecr & 0xFF,
    "rec": (ecr >> 8) & 0x7F,
    "rp": (ecr >> 15) & 1,
    "cel": (ecr >> 16) & 0xFF,
  }


def verify_usb_identity(port: str) -> tuple[str, str, str]:
  """Verify port is a cdc_acm ttyACM device matching ALLOWED_USB_IDS (ad50:60c4)."""
  path = Path(port).resolve(strict=True)
  if path.parent != Path("/dev") or not path.name.startswith("ttyACM") or not path.name[6:].isdigit():
    raise ValueError(f"Unsupported tty device: {path}")
  device = (Path("/sys/class/tty") / path.name / "device").resolve(strict=True)
  driver_link = device / "driver"
  if not driver_link.exists() or driver_link.resolve().name != "cdc_acm":
    raise ValueError(f"Expected cdc_acm driver for {path}")
  for parent in device.parents:
    vid_file = parent / "idVendor"
    pid_file = parent / "idProduct"
    if vid_file.is_file() and pid_file.is_file():
      vid = vid_file.read_text(encoding="ascii").strip().lower()
      pid = pid_file.read_text(encoding="ascii").strip().lower()
      if (vid, pid) in ALLOWED_USB_IDS:
        serial_file = parent / "serial"
        ser = serial_file.read_text(encoding="ascii").strip() if serial_file.is_file() else ""
        return str(path), f"{vid}:{pid}", ser
      break
  raise ValueError(f"USB VID:PID mismatch on {path} (expected ad50:60c4)")


def discover_canable_port() -> tuple[str, str, str] | None:
  """Scan /sys/class/tty/ttyACM* for a matching ad50:60c4 CANable2 adapter."""
  tty_root = Path("/sys/class/tty")
  if not tty_root.is_dir():
    return None
  for entry in sorted(tty_root.glob("ttyACM*")):
    dev_path = f"/dev/{entry.name}"
    if not os.path.exists(dev_path):
      continue
    try:
      return verify_usb_identity(dev_path)
    except (OSError, ValueError):
      continue
  return None


class MCanDecoder:
  """Stateful v2.2.2 EV9 M-CAN HS frame decoder (100% pure Python, read-only)."""

  def __init__(self) -> None:
    self.raw_total_frames = 0
    self._raw_fps_frames = 0
    self.raw_fps = 0.0
    self.total_frames = 0
    self._fps_frames = 0
    self._fps_t0 = time.monotonic()
    self.fps = 0.0

    # 0x642 dual gate
    self.gate_active = False
    self.gate_ts = 0.0
    self.gate_on_ts = 0.0

    # 0x4CC TBT_CORE
    self.icon = 0
    self.b12_valid = False
    self.azimuth_raw = 0
    self.azimuth_deg = 0.0
    self.tbt_4cc_scale = 15
    self.tbt_4cc_dec = 0
    self.tbt_4cc_dist_raw = 0xFFFF
    self.tbt_4cc_dist_m: float | None = None
    self.tbt_4cc_ts = 0.0

    # 0x63E TBT_DIST
    self.tbt_63e_scale = 15
    self.tbt_63e_dec = 0
    self.tbt_63e_dist1_raw = 0xFFFF
    self.tbt_63e_dist2_raw = 0xFFFF
    self.tbt_63e_dist_m: float | None = None
    self.tbt_63e_ts = 0.0

    # Auxiliary frames (0x4E7, 0x641, 0x4E8, 0x640)
    self.cam_type = 0
    self.spd_limit = 0
    self.spd_ts = 0.0
    self.cam_dist_m: int | None = None
    self.cam_dist_ts = 0.0
    self.dest_dist_m: float | None = None
    self.eta_h = 0
    self.eta_m = 0
    self.dest_ts = 0.0
    self.lane_dist_m: int | None = None
    self.lane_ts = 0.0

    # v0.5.1.0: fail-closed 0.35s sync=0 distance-step glitch hold state
    self._hold_icon = 0
    self._hold_turn_info = -1
    self._hold_turn_dist_m = 0.0
    self._hold_display_type = 0
    self._hold_ts = 0.0
    self._sync_held_active = False
    self.sync_held_count = 0

  def _clear_sync_hold(self) -> None:
    self._hold_icon = 0
    self._hold_turn_info = -1
    self._hold_turn_dist_m = 0.0
    self._hold_display_type = 0
    self._hold_ts = 0.0

  def note_raw_line(self, now: float | None = None) -> None:
    if now is None:
      now = time.monotonic()
    self.raw_total_frames += 1
    self._raw_fps_frames += 1
    dt = now - self._fps_t0
    if dt >= 1.0:
      self.raw_fps = round(self._raw_fps_frames / dt, 1)
      self.fps = round(self._fps_frames / dt, 1)
      self._raw_fps_frames = 0
      self._fps_frames = 0
      self._fps_t0 = now

  def feed(self, can_id: int, data: bytes, now: float | None = None) -> None:
    if now is None:
      now = time.monotonic()
    self.total_frames += 1
    self._fps_frames += 1
    dt = now - self._fps_t0
    if dt >= 1.0:
      self.raw_fps = round(self._raw_fps_frames / dt, 1)
      self.fps = round(self._fps_frames / dt, 1)
      self._raw_fps_frames = 0
      self._fps_frames = 0
      self._fps_t0 = now

    if len(data) != 8:
      return

    if can_id == 0x642:
      # v2.4 Dual Active Gate: Byte 0..1 == 0x0000 AND Byte 2..5 == 0xFFFFFFFF
      new_gate = (data[0:2] == b"\x00\x00" and data[2:6] == b"\xff\xff\xff\xff")
      if new_gate and not self.gate_active:
        # OFF -> ON rising edge: require fresh post-gate 0x63E (+129.6~207.3ms guard)
        self.gate_on_ts = now
        self.tbt_63e_ts = 0.0
        self.tbt_63e_dist_m = None
      elif not new_gate and self.gate_active:
        # ON -> OFF falling edge: immediately purge stale 0x4CC / 0x63E and sync hold
        self.tbt_63e_ts = 0.0
        self.tbt_63e_dist_m = None
        self.tbt_4cc_ts = 0.0
        self.tbt_4cc_dist_m = None
        self._clear_sync_hold()
      self.gate_active = new_gate
      self.gate_ts = now
    elif can_id == 0x4CC:
      self.icon = data[0]
      self.b12_valid = (data[1:3] == b"\x00\x00")
      self.azimuth_raw = data[3]
      self.azimuth_deg = round(data[3] * 7.5, 1)
      self.tbt_4cc_dist_raw = int.from_bytes(data[4:6], "little")
      self.tbt_4cc_scale = data[6] & 0x0F
      self.tbt_4cc_dec = (data[7] >> 4) & 0x0F
      self.tbt_4cc_dist_m = dist_to_meters(self.tbt_4cc_dist_raw, self.tbt_4cc_scale, self.tbt_4cc_dec)
      self.tbt_4cc_ts = now
      # v2.4: 0x02 (reroute/search, 0m) or inactive icons or b[1..2]!=0000 immediately invalidate prior 0x63E
      if self.icon in INACTIVE_ICONS or not self.b12_valid:
        self.tbt_63e_ts = 0.0
        self.tbt_63e_dist_m = None
        self._clear_sync_hold()
      elif self._hold_icon and self.icon != self._hold_icon:
        self._clear_sync_hold()
    elif can_id == 0x63E:
      self.tbt_63e_scale = data[0] & 0x0F
      self.tbt_63e_dec = (data[0] >> 4) & 0x0F
      self.tbt_63e_dist1_raw = int.from_bytes(data[2:4], "little")
      self.tbt_63e_dist2_raw = int.from_bytes(data[4:6], "little")
      self.tbt_63e_dist_m = dist_to_meters(self.tbt_63e_dist1_raw, self.tbt_63e_scale, self.tbt_63e_dec)
      self.tbt_63e_ts = now
    elif can_id == 0x4E7:
      self.cam_type = data[0]
      self.spd_limit = data[7]
      self.spd_ts = now
    elif can_id == 0x641:
      raw = int.from_bytes(data[0:2], "little")
      self.cam_dist_m = None if raw == 0xFFFF else raw
      self.cam_dist_ts = now
    elif can_id == 0x4E8:
      scale = data[0] & 0x0F
      dec = (data[0] >> 4) & 0x0F
      self.eta_h = data[1]
      self.eta_m = data[2]
      dest_raw = int.from_bytes(data[4:6], "little")
      self.dest_dist_m = dist_to_meters(dest_raw, scale, dec)
      self.dest_ts = now
    elif can_id == 0x640:
      raw = int.from_bytes(data[0:2], "little")
      self.lane_dist_m = None if raw == 0xFFFF else raw
      self.lane_ts = now

  def check_sync(self, now: float | None = None) -> bool:
    """v2.4 unit-corrected 0x4CC <-> 0x63E sync guard + post-gate recovery hold."""
    if now is None:
      now = time.monotonic()
    if self.icon in INACTIVE_ICONS or not self.b12_valid:
      return False
    if (now - self.tbt_4cc_ts) > FRAME_STALE_S or (now - self.tbt_63e_ts) > FRAME_STALE_S:
      return False
    # v2.4 reroute recovery guard: 0x63E must arrive AFTER 0x642 OFF->ON (+129.6~207.3ms)
    # and 0x4CC must be from the same recovery wave (0x4CC leads 0x642 ON by +11.8~20.1ms)
    if self.gate_on_ts > 0.0:
      if self.tbt_63e_ts < self.gate_on_ts:
        return False
      if self.tbt_4cc_ts < (self.gate_on_ts - 0.05):
        return False
    if self.tbt_4cc_scale not in (0, 1) or self.tbt_4cc_scale != self.tbt_63e_scale:
      return False
    if self.tbt_4cc_dist_m is None or self.tbt_63e_dist_m is None:
      return False
    tol = 10.0 if self.tbt_4cc_scale == 0 else 100.0
    return abs(self.tbt_4cc_dist_m - self.tbt_63e_dist_m) <= tol

  def snapshot(self, *, now: float | None = None, ql_verified: bool = False) -> dict:
    if now is None:
      now = time.monotonic()
    gate_fresh = (now - self.gate_ts) <= FRAME_STALE_S and self.gate_active
    sync_ok = self.check_sync(now)
    fresh_4cc = (now - self.tbt_4cc_ts) <= FRAME_STALE_S
    mapped_turn = map_icon_to_turn_info(self.icon) if fresh_4cc else -1
    highway_exit_ok = (
      fresh_4cc
      and self.icon in GATE_EXEMPT_HIGHWAY_EXIT_ICONS
      and self.b12_valid
      and abs(self.azimuth_deg - 90.0) < 0.1
      and self.tbt_4cc_dist_m is not None
      and 0.0 <= self.tbt_4cc_dist_m <= HIGHWAY_EXIT_MAX_DIST_M
    )
    gate_ok = gate_fresh or highway_exit_ok

    sync_held = False
    if ql_verified and gate_ok and sync_ok and mapped_turn > 0 and self.tbt_4cc_dist_m is not None:
      turn_info = mapped_turn
      turn_dist_m = round(self.tbt_4cc_dist_m, 1)
      display_type = self.icon
      self._hold_icon = self.icon
      self._hold_turn_info = turn_info
      self._hold_turn_dist_m = turn_dist_m
      self._hold_display_type = display_type
      self._hold_ts = now
    elif (
      ql_verified
      and gate_ok
      and fresh_4cc
      and self.b12_valid
      and self.icon not in INACTIVE_ICONS
      and mapped_turn > 0
      and self._hold_turn_info > 0
      and self.icon == self._hold_icon
      and 0.0 <= (now - self._hold_ts) <= SYNC_GLITCH_HOLD_S
    ):
      # v0.5.1.0: bridge single-frame (0.2s) 0x4CC/0x63E distance-step sync=0 glitch
      turn_info = self._hold_turn_info
      turn_dist_m = self._hold_turn_dist_m
      display_type = self._hold_display_type
      sync_held = True
      if not self._sync_held_active:
        self.sync_held_count += 1
        self._sync_held_active = True
    else:
      self._clear_sync_hold()
      turn_info = -1
      turn_dist_m = 0.0
      display_type = 0

    if not sync_held:
      self._sync_held_active = False

    return {
      "gate_active": gate_fresh,
      "gate_ok": gate_ok,
      "sync_ok": sync_ok or sync_held,
      "sync_raw_ok": sync_ok,
      "sync_held": sync_held,
      "sync_held_count": self.sync_held_count,
      "turn_info": turn_info,
      "turn_dist_m": turn_dist_m,
      "display_type": display_type,
      "raw_icon": f"0x{self.icon:02X}",
      "icon_name": ICON_NAMES.get(self.icon, "unknown"),
      "azimuth_deg": self.azimuth_deg,
      "raw_4cc_scale": self.tbt_4cc_scale,
      "raw_4cc_dist_m": self.tbt_4cc_dist_m,
      "raw_63e_scale": self.tbt_63e_scale,
      "raw_63e_dist_m": self.tbt_63e_dist_m,
      "spd_limit": self.spd_limit if (now - self.spd_ts) <= FRAME_STALE_S else 0,
      "cam_type": f"0x{self.cam_type:02X}" if (now - self.spd_ts) <= FRAME_STALE_S else "0x00",
      "cam_type_name": CAM_TYPE_NAMES.get(self.cam_type, "unknown") if (now - self.spd_ts) <= FRAME_STALE_S else "none",
      "cam_dist_m": self.cam_dist_m if (now - self.cam_dist_ts) <= FRAME_STALE_S else None,
      "dest_dist_m": self.dest_dist_m if (now - self.dest_ts) <= FRAME_STALE_S else None,
      "eta_h": self.eta_h if (now - self.dest_ts) <= FRAME_STALE_S else 0,
      "eta_m": self.eta_m if (now - self.dest_ts) <= FRAME_STALE_S else 0,
      "lane_dist_m": self.lane_dist_m if (now - self.lane_ts) <= FRAME_STALE_S else None,
      "raw_fps": self.raw_fps,
      "raw_total_frames": self.raw_total_frames,
      "std8_fps": self.fps,
      "std8_total_frames": self.total_frames,
      "fps": self.raw_fps if self.raw_total_frames > 0 else self.fps,
      "total_frames": self.raw_total_frames if self.raw_total_frames > 0 else self.total_frames,
    }


def atomic_write_ipc(payload: dict, path: Path = IPC_PATH) -> None:
  tmp = path.with_suffix(".json.tmp")
  tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
  try:
    os.chmod(tmp, 0o644)
  except OSError:
    pass
  os.replace(tmp, path)


KST_TZ = timezone(timedelta(hours=9))
EVENT_LOG_DIR = Path("/data/ev9_mcan_logs")
EVENT_LOG_MAX_FILES = 50
EVENT_LOG_MAX_TOTAL_BYTES = 10 * 1024 * 1024   # 10 MiB total cap across all drive logs
EVENT_LOG_MAX_SINGLE_BYTES = 2 * 1024 * 1024   # 2 MiB hard cap per single drive file
EVENT_LOG_HEARTBEAT_S = 5.0


class MCanEventLogger:
  """Lightweight per-drive JSONL logger for raw 0x4CC / 0x4E7 M-CAN events.

  - Creates one file per CANable2 Listen-Only session:
      /data/ev9_mcan_logs/YYYYMMDD_HHMMSS.jsonl (KST)
  - Logs only on state/code change (+ 5s active heartbeat while guidance/warning active).
  - Strictly fail-safe: all I/O wrapped in try/except; never affects CAN bridge operation.
  - Automatically prunes oldest files to enforce max 50 files and 10 MiB total cap.
  """

  def __init__(
    self,
    log_dir: Path = EVENT_LOG_DIR,
    max_files: int = EVENT_LOG_MAX_FILES,
    max_total_bytes: int = EVENT_LOG_MAX_TOTAL_BYTES,
    max_single_bytes: int = EVENT_LOG_MAX_SINGLE_BYTES,
    heartbeat_s: float = EVENT_LOG_HEARTBEAT_S,
  ) -> None:
    self.log_dir = Path(log_dir)
    self.max_files = max_files
    self.max_total_bytes = max_total_bytes
    self.max_single_bytes = max_single_bytes
    self.heartbeat_s = heartbeat_s
    self.path: Path | None = None
    self._fh = None
    self._bytes_written = 0
    self._last_sig: tuple | None = None
    self._last_hb_mono = 0.0
    self._capped = False

  @staticmethod
  def _kst_str(ts_wall: float) -> str:
    return datetime.fromtimestamp(ts_wall, tz=KST_TZ).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

  def _prune(self) -> None:
    try:
      if not self.log_dir.exists():
        return
      files = sorted(
        (f for f in self.log_dir.glob("*.jsonl") if f.is_file()),
        key=lambda f: f.stat().st_mtime,
      )
      while len(files) >= self.max_files and files:
        victim = files.pop(0)
        try:
          victim.unlink(missing_ok=True)
        except OSError:
          pass
      total = 0
      sizes: list[tuple[Path, int]] = []
      for f in files:
        try:
          sz = f.stat().st_size
          sizes.append((f, sz))
          total += sz
        except OSError:
          pass
      while total > self.max_total_bytes and sizes:
        victim, sz = sizes.pop(0)
        try:
          victim.unlink(missing_ok=True)
          total -= sz
        except OSError:
          break
    except Exception:
      pass

  def _write_line(self, obj: dict) -> None:
    if self._fh is None or self._capped:
      return
    try:
      line = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
      raw = line.encode("utf-8")
      if (self._bytes_written + len(raw)) > self.max_single_bytes:
        self._capped = True
        return
      self._fh.write(raw)
      self._fh.flush()
      self._bytes_written += len(raw)
    except Exception:
      pass

  def start(self, *, port: str, firmware: str, q_raw: str, ts_wall: float | None = None) -> Path | None:
    self.close()
    try:
      now_wall = time.time() if ts_wall is None else ts_wall
      self.log_dir.mkdir(parents=True, exist_ok=True)
      self._prune()
      stamp = datetime.fromtimestamp(now_wall, tz=KST_TZ).strftime("%Y%m%d_%H%M%S")
      cand = self.log_dir / f"{stamp}.jsonl"
      suffix = 1
      while cand.exists() and suffix < 100:
        cand = self.log_dir / f"{stamp}_{suffix:02d}.jsonl"
        suffix += 1
      self._fh = open(cand, "ab")
      self.path = cand
      self._bytes_written = 0
      self._last_sig = None
      self._last_hb_mono = time.monotonic()
      self._capped = False
      self._write_line({
        "kst": self._kst_str(now_wall),
        "ts": round(now_wall, 3),
        "evt": "open",
        "ver": BRIDGE_VERSION,
        "port": port,
        "fw": firmware,
        "q": q_raw,
      })
      return self.path
    except Exception:
      self._fh = None
      self.path = None
      return None

  def record(self, payload: dict, now_mono: float | None = None) -> bool:
    if self._fh is None or self._capped:
      return False
    try:
      mono = time.monotonic() if now_mono is None else now_mono
      raw_icon = str(payload.get("raw_icon", "0x00"))
      ti = int(payload.get("turn_info", -1))
      gate = bool(payload.get("gate_active", False))
      sync = bool(payload.get("sync_ok", False))
      disp = int(payload.get("display_type", 0))
      az = round(float(payload.get("azimuth_deg", 0.0)), 1)
      cam = str(payload.get("cam_type", "0x00"))
      lim = int(payload.get("spd_limit", 0))
      paused = bool(payload.get("paused", False))

      sig = (raw_icon, ti, gate, sync, disp, az, cam, lim, paused)
      evt = ""
      if self._last_sig is None:
        evt = "init"
      elif sig != self._last_sig:
        if sig[0] != self._last_sig[0] or sig[1] != self._last_sig[1]:
          evt = "icon"
        elif sig[6] != self._last_sig[6] or sig[7] != self._last_sig[7]:
          evt = "cam"
        elif sig[2] != self._last_sig[2] or sig[3] != self._last_sig[3]:
          evt = "gate"
        else:
          evt = "state"
      else:
        active = gate or raw_icon != "0x00" or cam != "0x00"
        if active and (mono - self._last_hb_mono) >= self.heartbeat_s:
          evt = "hb"

      if not evt:
        return False

      ts_wall = float(payload.get("ts_wall", time.time()))
      self._write_line({
        "kst": self._kst_str(ts_wall),
        "ts": round(ts_wall, 3),
        "evt": evt,
        "icon": raw_icon,
        "icon_name": payload.get("icon_name", "none"),
        "ti": ti,
        "dist_m": payload.get("turn_dist_m", 0.0),
        "raw_4cc_dist_m": payload.get("raw_4cc_dist_m"),
        "raw_63e_dist_m": payload.get("raw_63e_dist_m"),
        "gate": 1 if gate else 0,
        "sync": 1 if sync else 0,
        "sync_held": 1 if payload.get("sync_held") else 0,
        "sync_held_count": int(payload.get("sync_held_count", 0)),
        "disp": disp,
        "az": az,
        "cam": cam,
        "cam_name": payload.get("cam_type_name", "none"),
        "lim": lim,
        "cam_dist": payload.get("cam_dist_m"),
      })
      self._last_sig = sig
      self._last_hb_mono = mono
      return True
    except Exception:
      return False

  def close(self, *, qc: dict | None = None, decoder: MCanDecoder | None = None) -> None:
    if self._fh is None:
      return
    try:
      now_wall = time.time()
      self._write_line({
        "kst": self._kst_str(now_wall),
        "ts": round(now_wall, 3),
        "evt": "close",
        "qc": bool(qc["is_closed"]) if qc else False,
        "q": qc["raw"] if qc else "",
        "tec": qc["tec"] if qc else 0,
        "rec": qc["rec"] if qc else 0,
        "rp": qc["rp"] if qc else 0,
        "cel": qc["cel"] if qc else 0,
        "frames": decoder.total_frames if decoder is not None else 0,
        "raw_frames": decoder.raw_total_frames if decoder is not None else 0,
        "sync_held_count": decoder.sync_held_count if decoder is not None else 0,
      })
    except Exception:
      pass
    finally:
      try:
        self._fh.close()
      except Exception:
        pass
      self._fh = None



RAW_LOG_ROTATE_S = 600.0            # 10-minute chunks (aligns cleanly with rlog review & power-loss safety)
RAW_LOG_FLUSH_S = 10.0              # flush compressed frame every 10s for sudden ignition-off resilience
RAW_LOG_MAX_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MiB rolling cap (~3-5h continuous 500kbps M-CAN raw)
RAW_LOG_MIN_FREE_BYTES = 1024 * 1024 * 1024  # keep >= 1 GiB free on /data
RAW_LOG_BUF_BYTES = 8192


class MCanRawZstdLogger:
  """Always-on unfiltered M-CAN raw SLCAN logger with zstd (or gzip fallback) streaming compression.

  - Zero-filter: records every non-Q SLCAN line verbatim with Unix epoch timestamp.
  - Fail-safe: any disk/compression error disables raw logging without affecting TBT bridge or QL safety.
  - Self-managing: 10-min file rotation, 10s flush for power-loss safety, 250 MiB rolling cap + 1 GiB free-space guard.
  """

  def __init__(
    self,
    log_dir: Path = EVENT_LOG_DIR,
    rotate_s: float = RAW_LOG_ROTATE_S,
    flush_s: float = RAW_LOG_FLUSH_S,
    max_total_bytes: int = RAW_LOG_MAX_TOTAL_BYTES,
    min_free_bytes: int = RAW_LOG_MIN_FREE_BYTES,
  ) -> None:
    self.log_dir = Path(log_dir)
    self.rotate_s = rotate_s
    self.flush_s = flush_s
    self.max_total_bytes = max_total_bytes
    self.min_free_bytes = min_free_bytes
    self._raw_fh = None
    self._stream = None
    self._use_zstd = False
    self._zstd_flush_arg = None
    self._path: Path | None = None
    self._buf = bytearray()
    self._opened_mono = 0.0
    self._last_flush_mono = 0.0
    self.frames_written = 0
    self.disabled = False

  def _prune_old(self) -> None:
    try:
      files = sorted(
        (p for p in self.log_dir.glob("raw_*.log.*") if p.is_file() and p != self._path),
        key=lambda p: p.stat().st_mtime,
      )
      total = sum(p.stat().st_size for p in files)
      if self._path and self._path.is_file():
        total += self._path.stat().st_size
      while len(files) > 1 and total > self.max_total_bytes:
        old = files.pop(0)
        sz = old.stat().st_size
        old.unlink(missing_ok=True)
        total -= sz
      free_b = shutil.disk_usage(self.log_dir).free
      while files and free_b < self.min_free_bytes:
        old = files.pop(0)
        sz = old.stat().st_size
        old.unlink(missing_ok=True)
        free_b += sz
    except Exception:
      pass

  def _open_new(self, now_mono: float) -> Path | None:
    self._close_current()
    try:
      self.log_dir.mkdir(parents=True, exist_ok=True)
      self._prune_old()
      if shutil.disk_usage(self.log_dir).free < self.min_free_bytes:
        self.disabled = True
        return None
      stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
      try:
        import zstandard as zstd
        ext = ".log.zst"
        cand = self.log_dir / f"raw_{stamp}{ext}"
        idx = 1
        while cand.exists():
          cand = self.log_dir / f"raw_{stamp}_{idx:02d}{ext}"
          idx += 1
        fh = open(cand, "wb")
        cctx = zstd.ZstdCompressor(level=3)
        self._raw_fh = fh
        self._stream = cctx.stream_writer(fh, closefd=False)
        self._use_zstd = True
        self._zstd_flush_arg = getattr(zstd, "FLUSH_FRAME", None)
      except Exception:
        ext = ".log.gz"
        cand = self.log_dir / f"raw_{stamp}{ext}"
        idx = 1
        while cand.exists():
          cand = self.log_dir / f"raw_{stamp}_{idx:02d}{ext}"
          idx += 1
        self._raw_fh = None
        self._stream = gzip.open(cand, "wb", compresslevel=5)
        self._use_zstd = False
        self._zstd_flush_arg = None
      self._path = cand
      self._opened_mono = now_mono
      self._last_flush_mono = now_mono
      self._buf.clear()
      return cand
    except Exception:
      self.disabled = True
      self._close_current()
      return None

  def start(self) -> Path | None:
    self.disabled = False
    self.frames_written = 0
    return self._open_new(time.monotonic())

  def _flush_buf(self, force_stream_flush: bool = False) -> None:
    if self._stream is None:
      return
    if self._buf:
      self._stream.write(bytes(self._buf))
      self._buf.clear()
    if force_stream_flush:
      if self._use_zstd and self._zstd_flush_arg is not None:
        self._stream.flush(self._zstd_flush_arg)
      else:
        self._stream.flush()
      if self._raw_fh is not None:
        self._raw_fh.flush()

  def write_line(self, line: bytes) -> None:
    if self.disabled or self._stream is None or not line:
      return
    try:
      self._buf.extend(f"{time.time():.6f} ".encode("ascii"))
      self._buf.extend(line)
      self._buf.append(10)  # LF
      self.frames_written += 1
      now_mono = time.monotonic()
      if len(self._buf) >= RAW_LOG_BUF_BYTES:
        self._flush_buf(force_stream_flush=False)
      if (now_mono - self._last_flush_mono) >= self.flush_s:
        self._flush_buf(force_stream_flush=True)
        self._last_flush_mono = now_mono
      if (now_mono - self._opened_mono) >= self.rotate_s:
        self._open_new(now_mono)
    except Exception:
      self.disabled = True
      self._close_current()

  def _close_current(self) -> None:
    try:
      self._flush_buf(force_stream_flush=True)
    except Exception:
      pass
    if self._stream is not None:
      try:
        self._stream.close()
      except Exception:
        pass
      self._stream = None
    if self._raw_fh is not None:
      try:
        self._raw_fh.close()
      except Exception:
        pass
      self._raw_fh = None
    self._path = None

  def close(self) -> None:
    self._close_current()
    self._prune_old()


class FailClosedSlcanSession:
  """Fail-Closed Listen-Only SLCAN session for carrot-b1-slcan-2 (ZERO TX)."""

  def __init__(self, port: str, usb_id: str, usb_serial: str) -> None:
    self.port = port
    self.usb_id = usb_id
    self.usb_serial = usb_serial
    self.fd: int | None = None
    self.rx_buf = bytearray()
    self.firmware = ""
    self.last_q: dict | None = None
    self.ql_verified = False

  def _configure_serial(self, fd: int) -> None:
    tty.setraw(fd)
    attrs = termios.tcgetattr(fd)
    attrs[4] = termios.B115200  # ispeed
    attrs[5] = termios.B115200  # ospeed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)

  def _write_ctrl(self, cmd: bytes) -> None:
    # Hard guardrail: ONLY allow the 6 verified non-TX control commands
    if cmd not in (b"V\r", b"C\r", b"S6\r", b"M1\r", b"O\r", b"Q\r"):
      raise RuntimeError(f"Blocked non-whitelisted SLCAN command: {cmd!r}")
    if self.fd is None:
      raise OSError("Serial port is not open")
    written = os.write(self.fd, cmd)
    if written != len(cmd):
      raise OSError(f"Incomplete write for {cmd!r}")

  def _read_lines(self, timeout: float) -> list[bytes]:
    if self.fd is None:
      return []
    rlist, _, _ = select.select([self.fd], [], [], max(0.0, timeout))
    if not rlist:
      return []
    try:
      chunk = os.read(self.fd, 4096)
    except BlockingIOError:
      return []
    if not chunk:
      raise OSError("CANable USB disconnected")
    self.rx_buf.extend(chunk)
    if len(self.rx_buf) > MAX_RX_BUFFER:
      self.rx_buf.clear()
      raise ValueError("CANable RX buffer overflow")
    lines: list[bytes] = []
    while b"\r" in self.rx_buf:
      line, _, tail = self.rx_buf.partition(b"\r")
      self.rx_buf = bytearray(tail)
      if line:
        lines.append(bytes(line))
    return lines

  def _wait_for_version(self, timeout: float = 0.5) -> bytes:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
      for line in self._read_lines(min(0.05, deadline - time.monotonic())):
        if REQUIRED_FW_SUBSTR in line or b"canable" in line.lower() or line.startswith(b"V"):
          return line
    raise TimeoutError("Timed out waiting for V\\r firmware version response")

  def _wait_for_q(self, timeout: float = 0.5, decoder: MCanDecoder | None = None) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
      for line in self._read_lines(min(0.05, deadline - time.monotonic())):
        q = parse_q_status(line)
        if q is not None:
          self.last_q = q
          return q
        if decoder is not None:
          decoder.note_raw_line()
          parsed = parse_slcan_std_frame(line)
          if parsed is not None:
            decoder.feed(parsed[0], parsed[1])
    raise TimeoutError("Timed out waiting for Q\\r status response")

  def _ensure_port_access(self) -> None:
    """AGNOS has no udev/mdev; fix root:root 0600 on verified ad50:60c4 via sudo -n."""
    gid = str(os.getgid())
    subprocess.run(["sudo", "-n", "chown", f"0:{gid}", self.port], check=False, timeout=3)
    subprocess.run(["sudo", "-n", "chmod", "0660", self.port], check=False, timeout=3)

  def open_listen_only(self) -> None:
    """Execute exact verified Fail-Closed sequence: V -> C -> S6 -> M1 -> O -> Q (QL)."""
    try:
      fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except PermissionError:
      self._ensure_port_access()
      fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
      fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
      self._configure_serial(fd)
      self.fd = fd

      # Step 1: Close any prior state and verify firmware (`carrot-b1-slcan-2`)
      self._write_ctrl(b"C\r")
      time.sleep(0.03)
      termios.tcflush(fd, termios.TCIFLUSH)
      self.rx_buf.clear()
      self._write_ctrl(b"V\r")
      fw_line = self._wait_for_version(timeout=0.6)
      self.firmware = fw_line.decode("ascii", errors="replace").strip()
      if REQUIRED_FW_SUBSTR not in fw_line:
        self._safe_abort_close()
        raise RuntimeError(f"Firmware mismatch: {self.firmware!r} (required: carrot-b1-slcan-2)")

      # Step 2: C -> S6 (500kbps) -> M1 (Listen-Only) -> O (Open) -> Q (Status)
      for cmd in (b"C\r", b"S6\r", b"M1\r", b"O\r"):
        self._write_ctrl(cmd)
        time.sleep(0.02)
      self._write_ctrl(b"Q\r")
      q = self._wait_for_q(timeout=0.6)

      # Step 3: Strict QL verification (NO Normal mode fallback)
      if not q["is_listen_only"]:
        self._safe_abort_close()
        raise RuntimeError(f"Fail-Closed abort: Q\\r returned {q['raw']!r} (expected QL*)")
      self.ql_verified = True
    except BaseException:
      self.close()
      raise

  def poll_frames(
    self,
    decoder: MCanDecoder,
    timeout: float = 0.05,
    raw_logger: MCanRawZstdLogger | None = None,
  ) -> None:
    for line in self._read_lines(timeout):
      if line.startswith(b"Q"):
        q = parse_q_status(line)
        if q is not None:
          self.last_q = q
          if not q["is_listen_only"]:
            self.ql_verified = False
            raise RuntimeError(f"Hardware left Listen-Only mode: {q['raw']!r}")
        continue
      if raw_logger is not None:
        raw_logger.write_line(line)
      decoder.note_raw_line()
      parsed = parse_slcan_std_frame(line)
      if parsed is not None:
        decoder.feed(parsed[0], parsed[1])

  def health_check(self, decoder: MCanDecoder) -> dict:
    """Query Q\\r while running and enforce QL + ECR == 0."""
    self._write_ctrl(b"Q\r")
    q = self._wait_for_q(timeout=0.5, decoder=decoder)
    if not q["is_listen_only"]:
      self.ql_verified = False
      raise RuntimeError(f"Health check failed: mode={q['raw']!r} (expected QL*)")
    if q["psr_err"] != 0:
      self.ql_verified = False
      raise RuntimeError(f"Health check failed: PSR bus error (PSR=0x{q['psr']:08X})")
    if (q["ecr"] & 0xFFFF) != 0:
      self.ql_verified = False
      raise RuntimeError(
        f"Health check failed: CAN error counter non-zero "
        f"(TEC={q['tec']} REC={q['rec']} RP={q['rp']} ECR=0x{q['ecr']:08X})"
      )
    return q

  def _safe_abort_close(self) -> None:
    if self.fd is None:
      return
    try:
      self._write_ctrl(b"C\r")
    except OSError:
      pass

  def close(self) -> dict | None:
    """Step 4: C\\r -> Q\\r (verify QC closed state) and release fd."""
    qc = None
    self.ql_verified = False
    if self.fd is not None:
      try:
        self._write_ctrl(b"C\r")
        time.sleep(0.02)
        self._write_ctrl(b"Q\r")
        qc = self._wait_for_q(timeout=0.35)
      except Exception:
        pass
      try:
        os.close(self.fd)
      except OSError:
        pass
      self.fd = None
    return qc


def build_ipc_payload(
  *,
  alive: bool,
  ql_verified: bool,
  port: str = "",
  usb_id: str = "",
  firmware: str = "",
  last_q: dict | None = None,
  decoder: MCanDecoder | None = None,
  error: str = "",
) -> dict:
  now_mono = time.monotonic()
  snap = decoder.snapshot(now=now_mono, ql_verified=ql_verified) if decoder is not None else {
    "gate_active": False,
    "gate_ok": False,
    "sync_ok": False,
    "sync_raw_ok": False,
    "sync_held": False,
    "sync_held_count": 0,
    "turn_info": -1,
    "turn_dist_m": 0.0,
    "display_type": 0,
    "raw_icon": "0x00",
    "icon_name": "none",
    "azimuth_deg": 0.0,
    "raw_4cc_scale": 15,
    "raw_4cc_dist_m": None,
    "raw_63e_scale": 15,
    "raw_63e_dist_m": None,
    "spd_limit": 0,
    "cam_type": "0x00",
    "cam_type_name": "none",
    "cam_dist_m": None,
    "dest_dist_m": None,
    "eta_h": 0,
    "eta_m": 0,
    "lane_dist_m": None,
    "raw_fps": 0.0,
    "raw_total_frames": 0,
    "std8_fps": 0.0,
    "std8_total_frames": 0,
    "fps": 0.0,
    "total_frames": 0,
  }
  return {
    "version": BRIDGE_VERSION,
    "alive": alive,
    "paused": is_paused(),
    "ql_verified": ql_verified,
    "ts_mono": round(now_mono, 3),
    "ts_wall": round(time.time(), 3),
    "port": port,
    "usb_id": usb_id,
    "firmware": firmware,
    "q_raw": last_q["raw"] if last_q else "",
    "psr": f"0x{last_q['psr']:08X}" if last_q else "0x00000000",
    "ir": f"0x{last_q['ir']:08X}" if last_q else "0x00000000",
    "ecr": f"0x{last_q['ecr']:08X}" if last_q else "0x00000000",
    "tec": last_q["tec"] if last_q else 0,
    "rec": last_q["rec"] if last_q else 0,
    "rp": last_q["rp"] if last_q else 0,
    "cel": last_q["cel"] if last_q else 0,
    "error": error,
    **snap,
  }


def run_bridge(port_override: str | None = None, once_seconds: float | None = None) -> int:
  stop = False

  def _handle_sig(_signum: int, _frame: object) -> None:
    nonlocal stop
    stop = True

  signal.signal(signal.SIGTERM, _handle_sig)
  signal.signal(signal.SIGINT, _handle_sig)

  t_start = time.monotonic()
  last_err_log = ""

  while not stop:
    if once_seconds is not None and (time.monotonic() - t_start) >= once_seconds:
      break

    pf = active_pause_file()
    if pf is not None:
      if last_err_log != "paused":
        print(f"[ev9_mcan_bridge] PAUSED ({pf}); serial port released", flush=True)
        last_err_log = "paused"
      atomic_write_ipc(build_ipc_payload(alive=False, ql_verified=False, error="paused"))
      time.sleep(0.5)
      continue

    try:
      if port_override:
        found = verify_usb_identity(port_override)
      else:
        found = discover_canable_port()
    except (OSError, ValueError) as exc:
      err = str(exc)
      if err != last_err_log:
        print(f"[ev9_mcan_bridge] {err}", file=sys.stderr, flush=True)
        last_err_log = err
      atomic_write_ipc(build_ipc_payload(alive=False, ql_verified=False, error=err))
      time.sleep(2.0)
      continue

    if found is None:
      err = "CANable2 (ad50:60c4) not detected"
      if err != last_err_log:
        print(f"[ev9_mcan_bridge] {err}; waiting...", file=sys.stderr, flush=True)
        last_err_log = err
      atomic_write_ipc(build_ipc_payload(alive=False, ql_verified=False, error=err))
      time.sleep(2.0)
      continue

    port, usb_id, usb_serial = found
    session = FailClosedSlcanSession(port, usb_id, usb_serial)
    decoder = MCanDecoder()
    event_logger = MCanEventLogger()
    raw_logger = MCanRawZstdLogger()

    try:
      session.open_listen_only()
      last_err_log = ""
      log_path = event_logger.start(
        port=port,
        firmware=session.firmware,
        q_raw=session.last_q["raw"] if session.last_q else "",
      )
      raw_path = raw_logger.start()
      print(
        f"[ev9_mcan_bridge] OPEN PASS port={port} usb={usb_id} fw={session.firmware} "
        f"q={session.last_q['raw'] if session.last_q else ''} "
        f"log={log_path if log_path else 'disabled'} "
        f"raw={raw_path if raw_path else 'disabled'}",
        flush=True,
      )
      last_pub = 0.0
      last_hc = time.monotonic()

      while not stop:
        if is_paused():
          break
        now = time.monotonic()
        if once_seconds is not None and (now - t_start) >= once_seconds:
          stop = True
          break

        session.poll_frames(decoder, timeout=0.05, raw_logger=raw_logger)

        now = time.monotonic()
        if (now - last_hc) >= HEALTH_CHECK_INTERVAL_S:
          session.health_check(decoder)
          last_hc = now

        if (now - last_pub) >= PUBLISH_INTERVAL_S:
          payload = build_ipc_payload(
            alive=True,
            ql_verified=session.ql_verified,
            port=port,
            usb_id=usb_id,
            firmware=session.firmware,
            last_q=session.last_q,
            decoder=decoder,
          )
          atomic_write_ipc(payload)
          event_logger.record(payload, now_mono=now)
          last_pub = now

    except PermissionError as exc:
      err = f"Permission denied on {port} (run setup_mcan_udev.sh): {exc}"
      if err != last_err_log:
        print(f"[ev9_mcan_bridge] {err}", file=sys.stderr, flush=True)
        last_err_log = err
      atomic_write_ipc(build_ipc_payload(alive=False, ql_verified=False, port=port, usb_id=usb_id, error=err))
      time.sleep(3.0)
    except Exception as exc:
      err = str(exc)
      if err != last_err_log:
        print(f"[ev9_mcan_bridge] Session closed/aborted: {err}", file=sys.stderr, flush=True)
        last_err_log = err
      atomic_write_ipc(build_ipc_payload(alive=False, ql_verified=False, port=port, usb_id=usb_id, error=err))
      time.sleep(2.0)
    finally:
      qc = session.close()
      raw_logger.close()
      event_logger.close(qc=qc, decoder=decoder)
      if qc is not None:
        print(
          f"[ev9_mcan_bridge] CLOSED port={port} q={qc['raw']} (QC={qc['is_closed']})",
          flush=True,
        )
      paused_now = is_paused()
      atomic_write_ipc(
        build_ipc_payload(
          alive=False,
          ql_verified=False,
          port="" if paused_now else port,
          usb_id="" if paused_now else usb_id,
          last_q=qc,
          error="paused" if paused_now else "",
        )
      )

  return 0


def main(argv: list[str] | None = None) -> int:
  parser = argparse.ArgumentParser(description="KIA EV9 M-CAN HS Read-Only SLCAN Bridge")
  parser.add_argument("--port", default=None, help="Explicit /dev/ttyACM* path (still checks ad50:60c4)")
  parser.add_argument("--once", type=float, default=None, help="Run for N seconds then exit cleanly (QC check)")
  args, _unknown = parser.parse_known_args(argv)
  return run_bridge(port_override=args.port, once_seconds=args.once)


if __name__ == "__main__":
  raise SystemExit(main())
