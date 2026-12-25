#!/usr/bin/env bash
# =============================================================================
# Portable Linux Bootstrap (CachyOS / Arch / Fedora / Ubuntu + ANY DE/WM)
#
# Modes:
#   ./bootstrap.sh              # Auto-detects distro & DE (COSMIC full, or Universal on KDE/GNOME/Hyprland/Niri)
#   ./bootstrap.sh --universal  # DE-agnostic universal optimizations ONLY (skips COSMIC configs & WallPicker)
#   ./bootstrap.sh --minimal    # Skip heavy apps (Android Studio, Flutter, LM Studio, LibreOffice, OBS)
#
# Universal optimizations installed on EVERY Linux distro & DE/WM:
#   - Shell (.zshrc, .aliases, Kitty, btop, micro, audio-dual-on/off)
#   - Power & Battery: powertop + ALL USB HID mouse lag fix, thermald, asusd 80% cap,
#     NVIDIA Hybrid RTD3, independent AC+Wi-Fi refresh switcher (COSMIC/KDE/Hyprland/Niri/Sway/X11)
#     & independent AC+Wi-Fi Intel Turbo switcher (always OFF on battery)
#   - Storage & Runtime Sharing: weekly safe cache cleaner, paccache (Arch), AC-only Btrfs dedup,
#     journald 150M cap, Gradle single-JDK, uv system-Python preference, runtime-audit, system-explain
#   - Brave Browser: 18 Web Store extensions policy + 5 local GitHub extensions auto-loader
# =============================================================================

set -euo pipefail

DOT="${DOT:-$HOME/my-rig}"
UNIVERSAL_ONLY=0
APP_ARGS=()

for arg in "$@"; do
  case "$arg" in
    --universal) UNIVERSAL_ONLY=1 ;;
    --minimal) APP_ARGS+=("--minimal") ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

DE_LOWER="$(echo "${XDG_CURRENT_DESKTOP:-}" | tr '[:upper:]' '[:lower:]')"
IS_COSMIC=0
if [ "$UNIVERSAL_ONLY" -eq 0 ] && [[ "$DE_LOWER" == *cosmic* ]]; then
  IS_COSMIC=1
fi

echo "==> Detected Desktop: ${XDG_CURRENT_DESKTOP:-unknown} | Mode: $([ "$IS_COSMIC" -eq 1 ] && echo 'COSMIC + Universal' || echo 'Universal (DE-agnostic)')"

echo "==> 1. Installing packages for this distro..."
if command -v pacman >/dev/null 2>&1; then
  "$DOT/install-apps.sh" "${APP_ARGS[@]}"
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y stow git curl unzip powertop thermald NetworkManager upower python3 duperemove kitty zsh btop || true
elif command -v apt >/dev/null 2>&1; then
  sudo apt update && sudo apt install -y stow git curl unzip powertop thermald network-manager upower python3 duperemove kitty zsh btop || true
else
  echo "  [info] Unsupported package manager; skipping automatic package install."
fi

if [ "$IS_COSMIC" -eq 1 ]; then
  echo "==> 2. Installing COSMIC extras (MoreWaita icons + Real-ESRGAN Vulkan)..."
  if [ ! -d "$HOME/.local/share/icons/MoreWaita" ]; then
    mkdir -p "$HOME/.local/share/icons"
    git clone --depth 1 https://github.com/somepaulo/MoreWaita.git "$HOME/.local/share/icons/MoreWaita"
    rm -rf "$HOME/.local/share/icons/MoreWaita/.git"
    gtk-update-icon-cache -f -q "$HOME/.local/share/icons/MoreWaita" || true
  fi
  ESRGAN_DIR="$DOT/.local/share/cosmic-wallpicker/realesrgan"
  if [ ! -x "$ESRGAN_DIR/realesrgan-ncnn-vulkan" ]; then
    mkdir -p "$ESRGAN_DIR"
    tmp_zip="$(mktemp)"
    curl -fsSL -o "$tmp_zip" "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
    unzip -o "$tmp_zip" -d "$ESRGAN_DIR" >/dev/null
    rm -f "$tmp_zip" "$ESRGAN_DIR/input.jpg" "$ESRGAN_DIR/input2.jpg" "$ESRGAN_DIR/onepiece_demo.mp4"
    chmod +x "$ESRGAN_DIR/realesrgan-ncnn-vulkan"
  fi
fi

echo "==> 3. Stowing user dotfiles into $HOME via GNU Stow..."
chmod +x \
  "$DOT/.local/bin/cosmic-wallpicker" \
  "$DOT/.local/bin/cosmic-clip" \
  "$DOT/.local/bin/cosmic-screenshot-wrap" \
  "$DOT/.local/bin/cosmic-auto-refresh" \
  "$DOT/.local/bin/cosmic-auto-turbo" \
  "$DOT/.local/bin/cosmic-auto-clean" \
  "$DOT/.local/bin/brave-sync-extensions" \
  "$DOT/.local/bin/brave-apply-config" \
  "$DOT/.local/bin/audio-ctl" \
  "$DOT/.local/bin/runtime-audit" \
  "$DOT/.local/bin/system-explain" \
  "$DOT/.local/bin/add-wifi" \
  "$DOT/.local/bin/add-wifi-cpu" \
  "$DOT/.local/bin/game-auto-gpu" \
  "$DOT/.local/share/cosmic-wallpicker/wallpicker.py" \
  "$DOT/.local/share/cosmic-wallpicker/theme_sync.py" \
  "$DOT/.local/share/cosmic-clip/clip.py" 2>/dev/null || true

if [ "$IS_COSMIC" -eq 1 ]; then
  (cd "$DOT" && stow --restow -t "$HOME" .)
else
  # In --universal / non-COSMIC mode, skip COSMIC-only directories when stowing
  (cd "$DOT" && stow --restow --ignore='^\.config/cosmic($|-wallpicker)' --ignore='^\.local/share/cosmic-wallpicker' --ignore='^\.config/autostart/awww-daemon\.desktop' -t "$HOME" .)
fi

echo "==> 4. Installing universal /etc/ power, mouse, turbo, RAPL, journald, Btrfs & Brave policies..."
if [ -d "$DOT/system/etc" ]; then
  sudo cp -r "$DOT/system/etc/." /etc/
fi
sudo usermod -aG i2c,input "$USER" 2>/dev/null || true
sudo systemd-tmpfiles --create /etc/tmpfiles.d/intel-turbo.conf 2>/dev/null || true
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb
sudo systemctl daemon-reload
sudo systemctl restart systemd-journald 2>/dev/null || true

echo "==> 5. Enabling universal system services & timers..."
sudo systemctl enable --now powertop.service thermald.service 2>/dev/null || true
if command -v paccache >/dev/null 2>&1; then
  sudo systemctl enable --now paccache.timer 2>/dev/null || true
fi
if [ "$(findmnt -no FSTYPE / 2>/dev/null || true)" = "btrfs" ] && command -v duperemove >/dev/null 2>&1; then
  sudo systemctl enable --now btrfs-dedup.timer 2>/dev/null || true
fi
if systemctl list-unit-files | grep -q '^asusd.service'; then
  sudo systemctl enable --now asusd.service 2>/dev/null || true
  asusctl battery limit 80 2>/dev/null || true
fi
if command -v envycontrol >/dev/null 2>&1 && lspci | grep -qi nvidia; then
  sudo systemctl disable --now nvidia-persistenced.service nvidia-powerd.service 2>/dev/null || true
  sudo systemctl enable nvidia-suspend.service nvidia-resume.service nvidia-hibernate.service 2>/dev/null || true
fi

echo "==> 6. Enabling universal user services & timers (AC/Wi-Fi refresh, Turbo, clipboard & cleaner)..."
systemctl --user daemon-reload
systemctl --user enable --now cosmic-auto-refresh.service cosmic-auto-turbo.service cosmic-clean-user.timer wl-clip-persist.service cliphist-text.service cliphist-image.service ydotool.service || true

if [ "$IS_COSMIC" -eq 1 ] && [ -n "${WAYLAND_DISPLAY:-}" ] && command -v awww-daemon >/dev/null 2>&1 && ! awww query >/dev/null 2>&1; then
  nohup awww-daemon >/dev/null 2>&1 &
fi

echo "==> 7. Applying Brave VA-API flags, sanitized UI defaults & syncing personal GitHub extensions..."
"$HOME/.local/bin/brave-apply-config" || true

echo "==> 8. Fetching aesthetic-wallpapers (static images only, skipping GIFs)..."
PIC_DIR="$(xdg-user-dir PICTURES 2>/dev/null || echo "$HOME/Pictures")"
WALL_TARGET="$PIC_DIR/Wallpapers/aesthetic-wallpapers"
if [ ! -d "$WALL_TARGET" ] && [ ! -d "$HOME/Shared_Storage/Pictures/Wallpapers/aesthetic-wallpapers" ]; then
  mkdir -p "$(dirname "$WALL_TARGET")"
  if git clone --depth 1 --filter=blob:none --no-checkout https://github.com/D3Ext/aesthetic-wallpapers.git "$WALL_TARGET"; then
    git -C "$WALL_TARGET" sparse-checkout set --no-cone '/images/*' '!*.gif' '!*.GIF' \
      && git -C "$WALL_TARGET" checkout || true
    find "$WALL_TARGET" -type f -iname '*.gif' -delete 2>/dev/null || true
  fi
else
  echo "  aesthetic-wallpapers already present."
fi

echo ""
echo "==> Done! Run 'system-explain' to verify every active optimization."
