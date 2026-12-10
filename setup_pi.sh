#!/usr/bin/env bash
# BMO on Raspberry Pi 4 (2GB) -- setup script.  READ IT BEFORE RUNNING.
#
#   ./setup_pi.sh            apply the safe defaults (asks for confirmation)
#   ./setup_pi.sh --check    only print memory / swap / temperature / throttling
#
# Optional extras (off by default), enable with environment variables:
#   DISABLE_BT=1       stop+disable Bluetooth (saves a little RAM; breaks BT audio)
#   PERF_GOVERNOR=1    force the "performance" CPU governor (more heat! needs a heatsink/fan)
#
# NOTE: the llama-server in the Windows test folder (bin\*.exe) does NOT run on the Pi.
#       You need a Linux arm64 build of llama.cpp (see PI_NOTES.md).
set -euo pipefail

BMO_USER="${SUDO_USER:-${USER:-$(id -un)}}"
BMO_HOME="$(getent passwd "$BMO_USER" | cut -d: -f6)"

decode_throttled() {
  command -v vcgencmd >/dev/null || { echo "vcgencmd not found"; return; }
  local raw val; raw="$(vcgencmd get_throttled | cut -d= -f2)"; val=$((raw))
  echo "get_throttled = $raw"
  (( val == 0 )) && { echo "  OK: no under-voltage / throttling since boot"; return; }
  (( val & 0x1 ))     && echo "  NOW:   under-voltage (weak power supply / cable)"
  (( val & 0x2 ))     && echo "  NOW:   ARM frequency capped"
  (( val & 0x4 ))     && echo "  NOW:   throttled"
  (( val & 0x8 ))     && echo "  NOW:   soft temperature limit active"
  (( val & 0x10000 )) && echo "  SINCE BOOT: under-voltage occurred"
  (( val & 0x20000 )) && echo "  SINCE BOOT: frequency cap occurred"
  (( val & 0x40000 )) && echo "  SINCE BOOT: throttling occurred"
  (( val & 0x80000 )) && echo "  SINCE BOOT: soft temperature limit occurred"
  return 0
}

check() {
  echo "== memory =="; free -h
  echo "== swap ==";   swapon --show || true
  command -v zramctl >/dev/null && zramctl || true
  echo "== temperature =="; command -v vcgencmd >/dev/null && vcgencmd measure_temp || echo "n/a"
  echo "== power/throttling =="; decode_throttled
  echo "== services =="; systemctl --no-pager --lines=0 status bmo-llama 2>/dev/null | head -3 || true
}

if [[ "${1:-}" == "--check" ]]; then check; exit 0; fi

if [[ "$EUID" -eq 0 && -z "${SUDO_USER:-}" ]]; then
  echo "Run as your normal user (the script uses sudo where needed), not as root."; exit 1
fi

cat <<EOF
This will, on user '$BMO_USER' (home: $BMO_HOME):
  1. apt install: zram-tools python3-requests curl
  2. configure zram (compressed RAM swap, 50% of RAM, zstd)
  3. ONLY if zram is active: turn off the SD-card swapfile (protects the card)
  4. install bmo-llama.service (localhost-only llama-server) - not started automatically
  5. optional extras only if you set DISABLE_BT / PERF_GOVERNOR
Nothing touches /boot/firmware/config.txt (gpu_mem / overclock are NOT changed).
EOF
read -r -p "Continue? [y/N] " ans
[[ "$ans" == "y" || "$ans" == "Y" ]] || { echo "Aborted."; exit 0; }

# 1+2) zram first, so there is never a moment without swap
sudo apt-get update
sudo apt-get install -y zram-tools python3-requests curl
printf 'ALGO=zstd\nPERCENT=50\n' | sudo tee /etc/default/zramswap >/dev/null
sudo systemctl enable zramswap.service
sudo systemctl restart zramswap.service

# 3) drop the SD-card swapfile only when zram really is active
if [[ "$(swapon --show=NAME --noheadings)" == *zram* ]]; then
  if systemctl cat dphys-swapfile.service >/dev/null 2>&1; then
    sudo dphys-swapfile swapoff || true
    sudo systemctl disable dphys-swapfile.service || true
  fi
else
  echo "WARNING: zram is not active - keeping the SD-card swapfile as a safety net."
fi

# 4) service file (paths + user adjusted automatically, CRLF stripped)
HERE="$(cd "$(dirname "$0")" && pwd)"
for unit in bmo-llama.service; do
  sed -e 's/\r$//' -e "s#/home/pi#${BMO_HOME}#g" -e "s#^User=pi#User=${BMO_USER}#" "$HERE/$unit" \
    | sudo tee "/etc/systemd/system/$unit" >/dev/null
done
sudo systemctl daemon-reload
echo "Installed bmo-llama.service. Start it AFTER you put llama-server + the model in ${BMO_HOME}/bmo:"
echo "  sudo systemctl enable --now bmo-llama"
echo "(bmo-agent.service is NOT installed: the agent is still an interactive CLI.)"

# 5) optional extras
if [[ "${DISABLE_BT:-0}" == "1" ]]; then
  for s in bluetooth.service hciuart.service; do
    if systemctl cat "$s" >/dev/null 2>&1; then sudo systemctl disable --now "$s" || true; fi
  done
fi
if [[ "${PERF_GOVERNOR:-0}" == "1" ]]; then
  sudo tee /etc/systemd/system/cpu-performance.service >/dev/null <<'UNIT'
[Unit]
Description=Set CPU governor to performance
After=sysinit.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > "$f"; done'

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  sudo systemctl enable --now cpu-performance.service
  echo "performance governor ON - watch the temperature (./setup_pi.sh --check)."
fi

echo; check
# Overclock (NOT applied): only with a heatsink+fan, in /boot/firmware/config.txt:
#   arm_freq=2000
#   over_voltage=6
# Undo = delete both lines and reboot.
