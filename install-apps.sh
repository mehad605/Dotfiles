#!/usr/bin/env bash
# =============================================================================
# Latest-Version Software Installer for CachyOS / Arch
# Features:
#   - Fastest mirror auto-selection (cachyos-rate-mirrors / rate-mirrors / reflector)
#   - Enables pacman ParallelDownloads = 10 automatically
#   - Zero-rework fast skip: checks installed packages in 1 pass (~10ms)
#   - Supports drift inspection (--check-missing) and targeted reinstall (--only ...)
#
# Usage:
#   ./install-apps.sh                  # Full install (only missing packages)
#   ./install-apps.sh --minimal        # Core desktop + dev only (skips heavy apps)
#   ./install-apps.sh --check-missing  # Print missing package names and exit (read-only)
#   ./install-apps.sh --only pkg1 ...  # Install only the listed packages
#   ./install-apps.sh --skip-mirrors   # Skip mirror speed ranking
# =============================================================================

set -euo pipefail

MINIMAL=0
CHECK_MISSING=0
SKIP_MIRRORS=0
ONLY_PKGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --minimal)       MINIMAL=1; shift ;;
    --check-missing) CHECK_MISSING=1; shift ;;
    --skip-mirrors)  SKIP_MIRRORS=1; shift ;;
    --only)
      shift
      while [ $# -gt 0 ] && [[ "$1" != --* ]]; do
        ONLY_PKGS+=("$1")
        shift
      done
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

# 1. Core CLI, Shell & System Utilities (official/CachyOS repos)
CORE_PKGS=(
  stow git github-cli curl wget rsync rclone unzip unrar
  zsh zsh-completions eza bat fzf ripgrep zoxide jq imagemagick
  btop duf ncdu fastfetch micro nano
  pacman-contrib rate-mirrors btrfs-assistant snapper duperemove ufw
  networkmanager upower powertop thermald cpupower profile-sync-daemon
  python python-pyqt6 python-pillow qt6-wayland uv
)

# 2. COSMIC Desktop Enhancements, Theming & Wayland UX
DESKTOP_PKGS=(
  awww matugen papirus-icon-theme
  kitty nautilus rofi cliphist wl-clipboard wl-clip-persist ydotool
  gtk-layer-shell python-gobject python-cairo
  flameshot grim slurp satty pwvucontrol qpwgraph
  zathura zathura-pdf-mupdf zathura-cb loupe imv meld fsearch
  localsend syncthing kdeconnect
  ttf-meslo-nerd noto-fonts noto-fonts-cjk noto-fonts-emoji
)

# 3. Daily Apps, Browsers & Media
APP_PKGS=(
  brave-bin zen-browser-bin
  obsidian keepassxc anki
  vlc vlc-plugins-all mpv yt-dlp
  qbittorrent proton-vpn-gtk-app
)

# 4. Core Dev & AI Stack (repo)
DEV_PKGS=(
  base-devel cmake ninja go rustup nvm
  jdk21-openjdk android-tools android-udev scrcpy
  antigravity opencode
)

# 5. Heavy Optional Repo Apps (skipped with --minimal)
HEAVY_REPO_PKGS=(
  libreoffice-still
  obs-studio-browser
  obs-vkcapture
  obs-pipewire-audio-capture
  gpu-screen-recorder
)

# 6. Optional ASUS Laptop Tools (only if present in repos & ASUS hardware)
OPT_REPO_PKGS=()
if grep -qi 'asus' /sys/devices/virtual/dmi/id/sys_vendor 2>/dev/null; then
  OPT_REPO_PKGS+=(asusctl shelly)
fi

# 7. Core AUR Packages (installed via paru)
AUR_CORE_PKGS=(
  envycontrol
  nautilus-open-any-terminal
  visual-studio-code-bin
  t3code-nightly-bin
  motrix-bin
  cachyos-downgrade-git
)

# 8. Heavy Optional AUR Packages (skipped with --minimal)
AUR_HEAVY_PKGS=(
  android-studio
  flutter-bin
  lmstudio-bin
)

# Build fast hash map of currently installed packages (1 single pacman call)
declare -A INSTALLED=()
while IFS= read -r p; do
  [ -n "$p" ] && INSTALLED["$p"]=1
done < <(pacman -Qq 2>/dev/null || true)

REPO_LIST=("${CORE_PKGS[@]}" "${DESKTOP_PKGS[@]}" "${APP_PKGS[@]}" "${DEV_PKGS[@]}" "${OPT_REPO_PKGS[@]}")
AUR_LIST=("${AUR_CORE_PKGS[@]}")
if [ "$MINIMAL" -eq 0 ]; then
  REPO_LIST+=("${HEAVY_REPO_PKGS[@]}")
  AUR_LIST+=("${AUR_HEAVY_PKGS[@]}")
fi

if [ ${#ONLY_PKGS[@]} -gt 0 ]; then
  DESIRED=("${ONLY_PKGS[@]}")
else
  DESIRED=("${REPO_LIST[@]}" "${AUR_LIST[@]}")
fi

NEEDED_ALL=()
for pkg in "${DESIRED[@]}"; do
  if [ -z "${INSTALLED[$pkg]:-}" ]; then
    NEEDED_ALL+=("$pkg")
  fi
done

if [ "$CHECK_MISSING" -eq 1 ]; then
  for pkg in "${NEEDED_ALL[@]}"; do
    printf '%s\n' "$pkg"
  done
  exit 0
fi

if [ ${#NEEDED_ALL[@]} -eq 0 ]; then
  echo "  All curated packages are already installed — nothing to do."
  exit 0
fi

# Optimize pacman ParallelDownloads + fastest mirrors (at most once every 7 days)
optimize_mirrors_and_pacman() {
  if [ -f /etc/pacman.conf ]; then
    if ! grep -Eq '^[[:space:]]*ParallelDownloads[[:space:]]*=[[:space:]]*([1-9][0-9]+)' /etc/pacman.conf; then
      echo "==> Enabling pacman ParallelDownloads = 10..."
      sudo sed -i -E 's/^[#[:space:]]*ParallelDownloads[[:space:]]*=.*/ParallelDownloads = 10/' /etc/pacman.conf || true
    fi
  fi

  [ "$SKIP_MIRRORS" -eq 1 ] && return 0

  local stamp_dir="${XDG_STATE_HOME:-$HOME/.local/state}/my-rig"
  local stamp_file="$stamp_dir/mirrors-ranked-at"
  mkdir -p "$stamp_dir"
  if [ -f "$stamp_file" ]; then
    local age=$(( $(date +%s) - $(cat "$stamp_file" 2>/dev/null || echo 0) ))
    if [ "$age" -lt 604800 ]; then
      echo "==> Mirrors already ranked recently ($(( age / 3600 ))h ago); skipping re-rank."
      return 0
    fi
  fi

  echo "==> Selecting fastest package mirrors..."
  if command -v cachyos-rate-mirrors >/dev/null 2>&1; then
    sudo cachyos-rate-mirrors || true
  elif command -v rate-mirrors >/dev/null 2>&1; then
    rate-mirrors --allow-root --protocol https arch | sudo tee /etc/pacman.d/mirrorlist >/dev/null || true
  elif command -v reflector >/dev/null 2>&1; then
    sudo reflector --latest 15 --protocol https --sort rate --save /etc/pacman.d/mirrorlist || true
  fi
  date +%s > "$stamp_file"
}

optimize_mirrors_and_pacman

echo "==> Syncing package databases..."
sudo pacman -Sy --noconfirm

VALID_REPO=()
VALID_AUR=()
for pkg in "${NEEDED_ALL[@]}"; do
  if pacman -Si "$pkg" >/dev/null 2>&1; then
    VALID_REPO+=("$pkg")
  else
    VALID_AUR+=("$pkg")
  fi
done

if [ ${#VALID_REPO[@]} -gt 0 ]; then
  echo "==> Installing ${#VALID_REPO[@]} missing repo packages (ParallelDownloads=10)..."
  sudo pacman -S --needed --noconfirm "${VALID_REPO[@]}"
fi

if [ ${#VALID_AUR[@]} -gt 0 ]; then
  if ! command -v paru >/dev/null 2>&1; then
    if pacman -Si paru >/dev/null 2>&1; then
      sudo pacman -S --needed --noconfirm paru
    else
      echo "paru not found in repos; install paru first to install AUR packages: ${VALID_AUR[*]}" >&2
      exit 1
    fi
  fi
  echo "==> Installing ${#VALID_AUR[@]} missing AUR packages via paru..."
  paru -S --needed --noconfirm "${VALID_AUR[@]}"
fi

echo "==> Missing software installed cleanly!"
