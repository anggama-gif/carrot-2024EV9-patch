#!/usr/bin/env bash
# KIA 2024 EV9 (Comma 4 / mici) — Independent Userspace Tailscale VPN Installer
# Modeled after KovaPilot's userspace-networking design (tailscaled + state kept OUTSIDE /data/openpilot).
# Safe across CarrotPilot `git pull`, branch changes, and `패치 pull`.
set -euo pipefail

TS_DIR="${TS_DIR:-/data/tailscale}"
TS_BIN="$TS_DIR/bin"
TS_STATE="$TS_DIR/tailscaled.state"
TS_SOCK="$TS_DIR/tailscaled.sock"
TS_LOG="$TS_DIR/tailscaled.log"
TS_OFF="$TS_DIR/vpn_off"
SVC="$TS_DIR/tailscale_service.sh"

mkdir -p "$TS_BIN"

ARCH="$(uname -m)"
case "$ARCH" in
  aarch64|arm64) TS_ARCH="arm64" ;;
  x86_64|amd64)  TS_ARCH="amd64" ;;
  *) echo "[ERROR] unsupported arch: $ARCH" >&2; exit 1 ;;
esac

if [ ! -x "$TS_BIN/tailscaled" ] || [ ! -x "$TS_BIN/tailscale" ]; then
  echo "[1/4] Fetching latest Tailscale stable ($TS_ARCH)..."
  LATEST_TGZ="$(curl -fsSL "https://pkgs.tailscale.com/stable/?mode=json" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("Tarballs",{}).get("'"$TS_ARCH"'",""))')"
  if [ -z "$LATEST_TGZ" ]; then
    echo "[ERROR] could not resolve Tailscale tarball for $TS_ARCH" >&2
    exit 1
  fi
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  curl -fL --retry 3 "https://pkgs.tailscale.com/stable/$LATEST_TGZ" -o "$TMP_DIR/ts.tgz"
  tar -xzf "$TMP_DIR/ts.tgz" -C "$TMP_DIR"
  cp -f "$TMP_DIR"/tailscale_*/tailscale "$TS_BIN/tailscale"
  cp -f "$TMP_DIR"/tailscale_*/tailscaled "$TS_BIN/tailscaled"
  chmod +x "$TS_BIN/tailscale" "$TS_BIN/tailscaled"
  echo "  -> installed $("$TS_BIN/tailscale" version | head -n 1)"
else
  echo "[1/4] Tailscale binary already installed ($("$TS_BIN/tailscale" version | head -n 1))"
fi

echo "[2/4] Writing $SVC ..."
cat > "$SVC" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail

TS_DIR="${TS_DIR:-/data/tailscale}"
TS_BIN="$TS_DIR/bin"
TS_STATE="$TS_DIR/tailscaled.state"
TS_SOCK="$TS_DIR/tailscaled.sock"
TS_LOG="$TS_DIR/tailscaled.log"
TS_OFF="$TS_DIR/vpn_off"
CMD="${1:-status}"

is_running() {
  pgrep -f "$TS_BIN/tailscaled" >/dev/null 2>&1
}

start_daemon() {
  if [ -f "$TS_OFF" ]; then
    echo "[tailscale] vpn_off flag present; skipping auto-start."
    return 0
  fi
  if is_running; then
    echo "[tailscale] already running."
  else
    TS_NO_LOGS_NO_SUPPORT=true nohup "$TS_BIN/tailscaled" \
      --tun=userspace-networking \
      --state="$TS_STATE" \
      --socket="$TS_SOCK" >> "$TS_LOG" 2>&1 &
    for _ in $(seq 1 20); do
      [ -S "$TS_SOCK" ] && break
      sleep 0.5
    done
    echo "[tailscale] daemon started (userspace-networking)."
  fi
}

case "$CMD" in
  start)
    start_daemon
    ;;
  login)
    rm -f "$TS_OFF"
    start_daemon
    "$TS_BIN/tailscale" --socket="$TS_SOCK" up \
      --accept-dns=false --accept-routes=false --timeout=180s
    ;;
  stop)
    touch "$TS_OFF"
    if [ -S "$TS_SOCK" ]; then
      "$TS_BIN/tailscale" --socket="$TS_SOCK" down || true
    fi
    pkill -f "$TS_BIN/tailscaled" || true
    echo "[tailscale] stopped (vpn_off set; will stay OFF across reboot)."
    ;;
  status)
    if ! is_running || [ ! -S "$TS_SOCK" ]; then
      echo "state=OFF (vpn_off=$([ -f "$TS_OFF" ] && echo yes || echo no))"
      exit 0
    fi
    "$TS_BIN/tailscale" --socket="$TS_SOCK" status --json | python3 -c '
import ipaddress, json, sys
d = json.load(sys.stdin)
bs = d.get("BackendState", "Unknown")
s = d.get("Self") or {}
ips = [ip for ip in (s.get("TailscaleIPs") or []) if ipaddress.ip_address(ip).version == 4]
dns = (s.get("DNSName") or "").rstrip(".")
print(f"state={bs} ipv4={ips[0] if ips else \"-\"} host={dns or \"-\"}")
'
    ;;
  *)
    echo "Usage: $0 {start|login|stop|status}" >&2
    exit 1
    ;;
esac
EOF
chmod +x "$SVC"

echo "[3/4] Configuring reboot auto-start (outside /data/openpilot)..."
CRON_LINE="@reboot sleep 10 && $SVC start"
if command -v crontab >/dev/null 2>&1; then
  (crontab -l 2>/dev/null | grep -Fv "$SVC" || true; echo "$CRON_LINE") | crontab -
  echo "  -> crontab @reboot registered."
else
  echo "  -> [WARN] crontab not found; you can call '$SVC start' from your startup hook."
fi

echo "[4/4] Starting daemon..."
"$SVC" start || true
"$SVC" status || true

echo ""
echo "설치 완료! 최초 1회 로그인하려면 아래 명령어를 실행하세요:"
echo "  $SVC login"
echo "상태 확인: $SVC status | 끄기(재부팅 후 유지): $SVC stop"
echo "당근웹 VPN 접속 주소: http://<표시된-100.x.x.x-IP>:7000"
