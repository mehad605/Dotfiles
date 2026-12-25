#!/usr/bin/env bash
# =============================================================================
# Latest-Version Software Installer for CachyOS + COSMIC
# Installs curated repo packages via pacman and AUR packages via paru
# with full dependency resolution.
#
# Usage:
#   ./install-apps.sh            # Full install (everything you use)
#   ./install-apps.sh --minimal  # Core desktop + dev only (skips heavy apps)
# =============================================================================

set -euo pipefail

MINIMAL=0
for arg in "$@"; do
  case "$arg" in
    --minimal) MINIMAL=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

# 1. Core CLI, Shell & System Utilities (official/CachyOS repos)
CORE_PKGS=(
  stow git github-cli curl wget rsync rclone unzip unrar
  zsh zsh-completions eza bat fzf ripgrep zoxide
  btop nvtop duf ncdu fastfetch micro nano
  pacman-contrib btrfs-assistant snapper duperemove ufw
  networkmanager upower powertop thermald cpupower
  python python-pyqt6 python-pillow qt6-wayland uv
)

# 2. COSMIC Desktop Enhancements, Theming & Wayland UX
DESKTOP_PKGS=(
  awww matugen papirus-icon-theme
  kitty nautilus rofi cliphist wl-clipboard wl-clip-persist ydotool
  gtk-layer-shell python-gobject python-cairo
  flameshot grim slurp pwvucontrol qpwgraph
  zathura zathura-pdf-mupdf zathura-cb loupe imv meld fsearch
  localsend syncthing kdeconnect
  ttf-meslo-nerd noto-fonts noto-fonts-cjk noto-fonts-emoji
)

# 3. Daily Apps, Browsers & Media
APP_PKGS=(
  brave-bin zen-browser-bin
  obsidian keepassxc anki
  vlc vlc-plugins-all mpv yt-dlp
  qbittorrent proton-vpn-gtk-app protonup-qt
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
)

# 6. Optional ASUS Laptop Tools (only if present in repos)
OPT_REPO_PKGS=(
  asusctl
  shelly
)

# 7. Core AUR Packages (installed via paru)
AUR_CORE_PKGS=(
  envycontrol
  nautilus-open-any-terminal
  visual-studio-code-bin
  t3code-nightly-bin
  motrix-bin
  ludusavi-bin
  cachyos-downgrade-git
)

# 8. Heavy Optional AUR Packages (skipped with --minimal)
AUR_HEAVY_PKGS=(
  android-studio
  flutter-bin
  lmstudio-bin
)

echo "==> Syncing package databases & upgrading system..."
sudo pacman -Syu --noconfirm

REPO_LIST=("${CORE_PKGS[@]}" "${DESKTOP_PKGS[@]}" "${APP_PKGS[@]}" "${DEV_PKGS[@]}")
if [ "$MINIMAL" -eq 0 ]; then
  REPO_LIST+=("${HEAVY_REPO_PKGS[@]}")
fi

# Filter to packages actually available in enabled repos (safe across CachyOS/Arch)
VALID_REPO=()
MISSING_REPO=()
for pkg in "${REPO_LIST[@]}" "${OPT_REPO_PKGS[@]}"; do
  if pacman -Si "$pkg" >/dev/null 2>&1; then
    VALID_REPO+=("$pkg")
  else
    MISSING_REPO+=("$pkg")
  fi
done

echo "==> Installing ${#VALID_REPO[@]} repo packages (latest versions + dependencies)..."
sudo pacman -S --needed --noconfirm "${VALID_REPO[@]}"

# Ensure paru is available for AUR packages
if ! command -v paru >/dev/null 2>&1; then
  if pacman -Si paru >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm paru
  else
    echo "paru not found in repos; install paru first to install AUR packages." >&2
    exit 1
  fi
fi

AUR_LIST=("${AUR_CORE_PKGS[@]}" "${MISSING_REPO[@]}")
if [ "$MINIMAL" -eq 0 ]; then
  AUR_LIST+=("${AUR_HEAVY_PKGS[@]}")
fi

if [ ${#AUR_LIST[@]} -gt 0 ]; then
  echo "==> Installing ${#AUR_LIST[@]} AUR packages via paru..."
  paru -S --needed --noconfirm "${AUR_LIST[@]}"
fi

echo "==> All software installed (latest versions)!"
