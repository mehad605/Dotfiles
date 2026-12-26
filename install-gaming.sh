#!/usr/bin/env bash
# =============================================================================
# Optional Modular Gamer Setup for CachyOS / Arch (Hybrid NVIDIA + Wayland)
# Installs:
#   - cachyos-gaming-meta (Proton-CachyOS, Wine-CachyOS, umu-launcher, winetricks,
#     protontricks, and all 32/64-bit Vulkan/audio gaming dependencies)
#   - Launchers: steam, heroic-games-launcher (Epic/GOG/Amazon), faugus-launcher (standalone .exe)
#   - Tooling: gamescope (FSR + Wayland fix), mangohud + lib32-mangohud, protonup-qt, ludusavi-bin
# Configures:
#   - /etc/sysctl.d/99-gaming.conf (vm.max_map_count = 2147483642, SteamOS standard)
#   - Ludusavi dark theme, zstd compressed backups (3 snapshots), auto-detected game roots
#
# Usage:
#   ./install-gaming.sh                 # Install missing gaming packages & configure
#   ./install-gaming.sh --check-missing # Print missing gaming packages only (read-only)
#   ./install-gaming.sh --only p1 p2    # Install only specific missing packages
# =============================================================================

set -euo pipefail

DOT="${DOT:-$HOME/my-rig}"
CHECK_MISSING=0
ONLY_PKGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --check-missing) CHECK_MISSING=1; shift ;;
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

GAMING_REPO_PKGS=(
  cachyos-gaming-meta
  steam
  heroic-games-launcher
  faugus-launcher
  gamescope
  mangohud
  lib32-mangohud
  protonup-qt
)

GAMING_AUR_PKGS=(
  ludusavi-bin
)

declare -A INSTALLED=()
while IFS= read -r p; do
  [ -n "$p" ] && INSTALLED["$p"]=1
done < <(pacman -Qq 2>/dev/null || true)

if [ ${#ONLY_PKGS[@]} -gt 0 ]; then
  DESIRED=("${ONLY_PKGS[@]}")
else
  DESIRED=("${GAMING_REPO_PKGS[@]}" "${GAMING_AUR_PKGS[@]}")
fi

NEEDED=()
for pkg in "${DESIRED[@]}"; do
  [ -z "${INSTALLED[$pkg]:-}" ] && NEEDED+=("$pkg")
done

if [ "$CHECK_MISSING" -eq 1 ]; then
  for pkg in "${NEEDED[@]}"; do
    printf '%s\n' "$pkg"
  done
  exit 0
fi

if [ ${#NEEDED[@]} -gt 0 ]; then
  # Guard against active pacman/paru lock
  if [ -e /var/lib/pacman/db.lck ]; then
    echo "ERROR: /var/lib/pacman/db.lck exists (another pacman/paru process is running). Wait for it to finish and retry." >&2
    exit 1
  fi

  VALID_REPO=()
  VALID_AUR=()
  for pkg in "${NEEDED[@]}"; do
    if pacman -Si "$pkg" >/dev/null 2>&1; then
      VALID_REPO+=("$pkg")
    else
      VALID_AUR+=("$pkg")
    fi
  done

  if [ ${#VALID_REPO[@]} -gt 0 ]; then
    echo "==> Installing ${#VALID_REPO[@]} gaming repo packages (${VALID_REPO[*]})..."
    sudo pacman -S --needed --noconfirm "${VALID_REPO[@]}"
  fi

  if [ ${#VALID_AUR[@]} -gt 0 ]; then
    echo "==> Installing ${#VALID_AUR[@]} gaming AUR packages (${VALID_AUR[*]})..."
    paru -S --needed --noconfirm "${VALID_AUR[@]}"
  fi
else
  echo "  All gaming packages are already installed."
fi

# Install SteamOS-standard vm.max_map_count sysctl for modern games
if [ -f "$DOT/system-gaming/etc/sysctl.d/99-gaming.conf" ]; then
  if ! cmp -s "$DOT/system-gaming/etc/sysctl.d/99-gaming.conf" /etc/sysctl.d/99-gaming.conf 2>/dev/null; then
    echo "==> Applying gaming sysctl (/etc/sysctl.d/99-gaming.conf)..."
    sudo install -D -m 644 "$DOT/system-gaming/etc/sysctl.d/99-gaming.conf" /etc/sysctl.d/99-gaming.conf
    sudo sysctl --system >/dev/null 2>&1 || true
  fi
fi

# Configure Ludusavi cleanly (username-agnostic)
if [ -x "$HOME/.local/bin/ludusavi-configure" ]; then
  "$HOME/.local/bin/ludusavi-configure"
elif [ -x "$DOT/.local/bin/ludusavi-configure" ]; then
  "$DOT/.local/bin/ludusavi-configure"
fi

echo "==> Gamer Setup complete!"
