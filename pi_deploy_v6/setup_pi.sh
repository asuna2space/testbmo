#!/bin/bash
# BMO v6 Raspberry Pi 4 (2GB) Setup Script - Review before running!
set -euo pipefail

if [ "${1:-}" = "--check" ]; then
  echo "Checking system..."
  free -h
  command -v python3 && python3 --version
  command -v aplay && echo "aplay: OK" || echo "aplay: MISSING"
  command -v arecord && echo "arecord: OK" || echo "arecord: MISSING"
  exit 0
fi

read -p "Proceed with BMO v6 Pi setup? [y/N] " ans
[[ "$ans" =~ ^[Yy]$ ]] || exit 0

sudo apt-get update
sudo apt-get install -y zram-tools python3-requests curl alsa-utils python3-gpiozero python3-lgpio

echo -e "ALGO=zstd\nPERCENT=50" | sudo tee /etc/default/zramswap
sudo systemctl restart zramswap
swapon --show | grep -q zram && {
  sudo dphys-swapfile swapoff || true
  sudo systemctl disable dphys-swapfile || true
}

read -p "Add user $USER to audio and gpio groups? [y/N] " grp
if [[ "$grp" =~ ^[Yy]$ ]]; then
  sudo usermod -aG audio,gpio "$USER"
fi

# MAX98357A I2S Amplifier (/boot/firmware/config.txt) - Reference:
# https://learn.adafruit.com/adafruit-max98357-i2s-class-d-mono-amp/raspberry-pi-usage
# UNVERIFIED on hardware here; uncomment in /boot/firmware/config.txt manually:
# dtoverlay=hifiberry-dac
# dtoverlay=i2s-mmap
