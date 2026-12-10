#!/bin/bash
# BMO Raspberry Pi 4 (2GB) Setup Script - Review before running!

# 1. Install zram-tools for compressed RAM swap (50% of RAM, zstd/lz4)
sudo apt-get update && sudo apt-get install -y zram-tools
echo -e "ALGO=zstd\nPERCENT=50" | sudo tee /etc/default/zramswap
sudo systemctl restart zramswap

# 2. Disable SD card swap to protect SD card and avoid slow I/O
sudo dphys-swapfile swapoff || true
sudo dphys-swapfile uninstall || true
sudo systemctl disable dphys-swapfile || true

# 3. Disable unused services (bluetooth, modemmanager, triggerhappy) if not needed
sudo systemctl disable --now bluetooth.service || true
sudo systemctl disable --now ModemManager.service || true
sudo systemctl disable --now triggerhappy.service || true

# 4. (Optional) Reduce GPU memory split to 16MB in /boot/firmware/config.txt
# echo "gpu_mem=16" | sudo tee -a /boot/firmware/config.txt

# 5. Set CPU governor to performance via a small systemd service
cat << 'EOF' | sudo tee /etc/systemd/system/cpu-performance.service
[Unit]
Description=Set CPU governor to performance
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > "$f"; done'

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl enable --now cpu-performance.service

# 6. (Optional) Overclocking - WARNING: Requires active cooling / heatsink!
# Add to /boot/firmware/config.txt:
# arm_freq=2000
# over_voltage=6

# 7. Thermal & throttling check helper
# vcgencmd measure_temp     # Should stay below 80C (ideally < 70C)
# vcgencmd get_throttled    # 0x0 = OK; bit 0 (0x1) = under-voltage; bit 1 (0x2) = freq capped; bit 2 (0x4) = throttled
