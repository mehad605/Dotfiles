#!/usr/bin/env bash
# =============================================================================
# Portable CachyOS + COSMIC Full System Bootstrap
# Restores:
#   1. All packages (WallPicker, Matugen, awww, Papirus, Powertop, Thermald,
#      EnvyControl, asusctl, GNU Stow, eza, ddcutil, etc.)
#   2. MoreWaita icon theme + Real-ESRGAN Vulkan 4K/GIF upscaler
#   3. User dotfiles via GNU Stow (cd ~/Dotfiles && stow -t ~ .)
#   4. System /etc/ power, GPU, mouse, RAPL, DDC, Turbo & ASUS battery configs
#   5. System & user services (powertop, thermald, nvidia sleep, cosmic-auto-refresh,
#      cosmic-auto-turbo, awww-daemon)
# =============================================================================

set -euo pipefail

DOT="${DOT:-$HOME/Dotfiles}"

echo "==> 1. Installing required Arch/CachyOS packages..."
sudo pacman -S --needed --noconfirm \
  stow \
  awww \
  matugen \
  papirus-icon-theme \
  python-pyqt6 \
  python-pillow \
  qt6-wayland \
  powertop \
  thermald \
  networkmanager \
  upower \
  eza \
  ddcutil \
  git \
  curl \
  unzip

# Optional ASUS / NVIDIA laptop helpers (install if present in repos)
for opt in asusctl envycontrol; do
  if pacman -Si "$opt" >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm "$opt"
  fi
done

echo "==> 2. Installing MoreWaita icon theme..."
if [ ! -d "$HOME/.local/share/icons/MoreWaita" ]; then
  mkdir -p "$HOME/.local/share/icons"
  git clone --depth 1 https://github.com/somepaulo/MoreWaita.git "$HOME/.local/share/icons/MoreWaita"
  rm -rf "$HOME/.local/share/icons/MoreWaita/.git"
  gtk-update-icon-cache -f -q "$HOME/.local/share/icons/MoreWaita" || true
fi

echo "==> 3. Installing Real-ESRGAN Vulkan (4K & GIF upscaler)..."
ESRGAN_DIR="$DOT/.local/share/cosmic-wallpicker/realesrgan"
if [ ! -x "$ESRGAN_DIR/realesrgan-ncnn-vulkan" ]; then
  mkdir -p "$ESRGAN_DIR"
  tmp_zip="$(mktemp)"
  curl -fsSL -o "$tmp_zip" "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
  unzip -o "$tmp_zip" -d "$ESRGAN_DIR" >/dev/null
  rm -f "$tmp_zip" "$ESRGAN_DIR/input.jpg" "$ESRGAN_DIR/input2.jpg" "$ESRGAN_DIR/onepiece_demo.mp4"
  chmod +x "$ESRGAN_DIR/realesrgan-ncnn-vulkan"
fi

echo "==> 4. Stowing user dotfiles into $HOME via GNU Stow..."
chmod +x \
  "$DOT/.local/bin/cosmic-wallpicker" \
  "$DOT/.local/bin/cosmic-auto-refresh" \
  "$DOT/.local/bin/cosmic-auto-turbo" \
  "$DOT/.local/bin/add-wifi" \
  "$DOT/.local/bin/add-wifi-cpu" \
  "$DOT/.local/bin/game-auto-gpu" \
  "$DOT/.local/share/cosmic-wallpicker/wallpicker.py" \
  "$DOT/.local/share/cosmic-wallpicker/theme_sync.py" 2>/dev/null || true

(cd "$DOT" && stow --restow -t "$HOME" .)

echo "==> 5. Installing system /etc/ power, mouse, turbo, RAPL, DDC & ASUS configs..."
if [ -d "$DOT/system/etc" ]; then
  sudo cp -r "$DOT/system/etc/." /etc/
fi
sudo usermod -aG i2c "$USER" 2>/dev/null || true
sudo systemd-tmpfiles --create /etc/tmpfiles.d/intel-turbo.conf 2>/dev/null || true
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb
sudo systemctl daemon-reload

echo "==> 6. Enabling system power & thermal services..."
sudo systemctl enable --now powertop.service thermald.service 2>/dev/null || true
if systemctl list-unit-files | grep -q '^asusd.service'; then
  sudo systemctl enable --now asusd.service 2>/dev/null || true
  asusctl battery limit 80 2>/dev/null || true
fi

# Configure hybrid RTD3 NVIDIA sleep if NVIDIA GPU + envycontrol are present
if command -v envycontrol >/dev/null 2>&1 && lspci | grep -qi nvidia; then
  sudo systemctl disable --now nvidia-persistenced.service nvidia-powerd.service 2>/dev/null || true
  sudo systemctl enable nvidia-suspend.service nvidia-resume.service nvidia-hibernate.service 2>/dev/null || true
fi

echo "==> 7. Enabling user services (AC/Wi-Fi refresh & Turbo switchers)..."
systemctl --user daemon-reload
systemctl --user enable --now cosmic-auto-refresh.service cosmic-auto-turbo.service || true

if [ -n "${WAYLAND_DISPLAY:-}" ] && ! awww query >/dev/null 2>&1; then
  nohup awww-daemon >/dev/null 2>&1 &
fi

echo ""
echo "==> Done! Your CachyOS + COSMIC setup is restored."
echo "    - Press Alt+L for COSMIC WallPicker (Material You + ripple + 4K upscale)"
echo "    - Run 'add-wifi' on home Wi-Fi for 60 Hz"
echo "    - Run 'add-wifi-cpu' on home Wi-Fi for CPU Turbo OFF"
echo "    - Run 'hybrid' / 'integrated' / 'gpu-status' for GPU power modes"
