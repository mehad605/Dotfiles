#!/usr/bin/env bash
# =============================================================================
# Portable Linux Bootstrap (CachyOS / Arch / Fedora / Ubuntu + ANY DE/WM)
#
# Engineered for:
#   - Pause / Resume safety: checkpoints every step atomically to
#     ~/.local/state/my-rig/bootstrap-state.json so Ctrl+C / crash / shutdown
#     resumes right where it left off without redoing completed steps.
#   - Multi-run Drift Detection: once completed, re-running checks ONLY what
#     changed (uninstalled apps, modified /etc/ configs, broken symlinks,
#     stopped services, missing assets), asks confirmation, and fixes ONLY those.
#     If nothing changed, exits cleanly with "Already up to date".
#   - Fastest servers & safe parallelism: auto-ranks fastest mirrors, sets
#     pacman/dnf parallel downloads, and runs independent git/asset fetches in parallel.
#
# Usage:
#   ./bootstrap.sh              # Full restore / resume / drift check (launches TUI on TTY)
#   ./bootstrap.sh --universal  # DE-agnostic universal optimizations ONLY
#   ./bootstrap.sh --minimal    # Skip heavy apps (Android Studio, Flutter, LM Studio, LibreOffice, OBS)
#   ./bootstrap.sh --gaming     # Include optional Gamer Setup without prompting
#   ./bootstrap.sh --no-gaming  # Skip optional Gamer Setup without prompting
#   ./bootstrap.sh --check      # Read-only drift & status audit (makes zero changes)
#   ./bootstrap.sh --yes        # Auto-confirm drift repairs without prompting
#   ./bootstrap.sh --no-tui     # Plain scrolling text output instead of TUI dashboard
#   ./bootstrap.sh --demo       # Preview the live TUI dashboard without changing the system
#   ./bootstrap.sh --reset-state # Clear checkpoint state and run from step 1
# =============================================================================

set -euo pipefail

DOT="${DOT:-$HOME/my-rig}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/my-rig"
STATE_FILE="$STATE_DIR/bootstrap-state.json"

UNIVERSAL_ONLY=0
MINIMAL=0
CHECK_ONLY=0
AUTO_YES=0
RESET_STATE=0
NO_TUI=0
DEMO_TUI=0
GAMING_OPT=""
RUN_SINGLE_STEP=""
APP_ARGS=()
PASS_ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --universal)   UNIVERSAL_ONLY=1; PASS_ARGS+=("--universal"); shift ;;
    --minimal)     MINIMAL=1; APP_ARGS+=("--minimal"); PASS_ARGS+=("--minimal"); shift ;;
    --gaming)      GAMING_OPT="yes"; shift ;;
    --no-gaming)   GAMING_OPT="no"; shift ;;
    --check)       CHECK_ONLY=1; shift ;;
    --yes|-y)      AUTO_YES=1; shift ;;
    --no-tui)      NO_TUI=1; shift ;;
    --demo)        DEMO_TUI=1; shift ;;
    --reset-state) RESET_STATE=1; shift ;;
    --run-step)    RUN_SINGLE_STEP="${2:-}"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

DE_LOWER="$(echo "${XDG_CURRENT_DESKTOP:-}" | tr '[:upper:]' '[:lower:]')"
IS_COSMIC=0
if [ "$UNIVERSAL_ONLY" -eq 0 ] && [[ "$DE_LOWER" == *cosmic* ]]; then
  IS_COSMIC=1
fi

mkdir -p "$STATE_DIR"
[ "$RESET_STATE" -eq 1 ] && rm -f "$STATE_FILE"

CURRENT_STEP="init"
on_interrupt() {
  echo ""
  echo "⏸  Paused safely during step '${CURRENT_STEP}'."
  echo "   Progress saved in $STATE_FILE — re-run '$0' anytime to resume from here."
  exit 130
}
trap on_interrupt INT TERM

# ---------------------------------------------------------------------------
# Atomic JSON Checkpoint Helpers (Python stdlib, zero extra deps)
# ---------------------------------------------------------------------------
state_is_done() {
  local key="$1"
  python3 - "$STATE_FILE" "$key" <<'PY'
import json, sys
from pathlib import Path
f, k = Path(sys.argv[1]), sys.argv[2]
if not f.exists(): sys.exit(1)
try:
    d = json.loads(f.read_text(encoding="utf-8"))
except Exception:
    sys.exit(1)
if k == "__completed__":
    sys.exit(0 if d.get("completed") is True else 1)
sys.exit(0 if d.get("steps", {}).get(k) == "done" else 1)
PY
}

state_mark_done() {
  local key="$1"
  python3 - "$STATE_FILE" "$key" <<'PY'
import json, os, sys, time
from pathlib import Path
f, k = Path(sys.argv[1]), sys.argv[2]
d = {}
if f.exists():
    try: d = json.loads(f.read_text(encoding="utf-8"))
    except Exception: d = {}
d.setdefault("steps", {})
if k == "__completed__":
    d["completed"] = True
    d["completed_at"] = int(time.time())
else:
    d["steps"][k] = "done"
    d["updated_at"] = int(time.time())
tmp = f.with_suffix(".tmp")
tmp.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
os.replace(tmp, f)
PY
}

state_get_gaming() {
  python3 - "$STATE_FILE" <<'PY'
import json, sys
from pathlib import Path
f = Path(sys.argv[1])
if not f.exists(): sys.exit(0)
try:
    d = json.loads(f.read_text(encoding="utf-8"))
    v = d.get("gaming")
    if v is True: print("yes")
    elif v is False: print("no")
except Exception:
    pass
PY
}

state_set_gaming() {
  local val="$1"
  python3 - "$STATE_FILE" "$val" <<'PY'
import json, os, sys
from pathlib import Path
f, v = Path(sys.argv[1]), sys.argv[2] == "yes"
d = {}
if f.exists():
    try: d = json.loads(f.read_text(encoding="utf-8"))
    except Exception: d = {}
d.setdefault("steps", {})
d["gaming"] = v
tmp = f.with_suffix(".tmp")
tmp.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
os.replace(tmp, f)
PY
}

confirm_action() {
  local prompt="$1"
  if [ "$AUTO_YES" -eq 1 ]; then
    return 0
  fi
  local ans=""
  read -r -p "$prompt [y/N] " ans
  [[ "$ans" =~ ^[yY]([eE][sS])?$ ]]
}

# ---------------------------------------------------------------------------
# Reusable Step Implementations
# ---------------------------------------------------------------------------
stow_cmd_args() {
  if [ "$IS_COSMIC" -eq 1 ]; then
    printf '%s\n' "--restow" "-t" "$HOME" "."
  else
    printf '%s\n' "--restow" \
      "--ignore=^\.config/cosmic(\$|-wallpicker)" \
      "--ignore=^\.local/share/cosmic-wallpicker" \
      "--ignore=^\.config/autostart/awww-daemon\.desktop" \
      "-t" "$HOME" "."
  fi
}

step_packages() {
  local extra=("$@")
  if command -v pacman >/dev/null 2>&1; then
    "$DOT/install-apps.sh" "${APP_ARGS[@]}" "${extra[@]}"
  elif command -v dnf >/dev/null 2>&1; then
    if ! grep -qi 'max_parallel_downloads' /etc/dnf/dnf.conf 2>/dev/null; then
      printf '\nmax_parallel_downloads=10\nfastestmirror=True\n' | sudo tee -a /etc/dnf/dnf.conf >/dev/null || true
    fi
    sudo dnf install -y stow git curl unzip powertop thermald NetworkManager upower python3 duperemove kitty zsh btop || true
  elif command -v apt >/dev/null 2>&1; then
    sudo apt update && sudo apt install -y stow git curl unzip powertop thermald network-manager upower python3 duperemove kitty zsh btop || true
  else
    echo "  [info] Unsupported package manager; skipping automatic package install."
  fi
}

fetch_wallpapers_no_gif() {
  local pic_dir wall_target
  pic_dir="$(xdg-user-dir PICTURES 2>/dev/null || echo "$HOME/Pictures")"
  wall_target="$pic_dir/Wallpapers/aesthetic-wallpapers"
  if [ -d "$wall_target" ] || [ -d "$HOME/Shared_Storage/Pictures/Wallpapers/aesthetic-wallpapers" ]; then
    echo "  [wallpapers] already present"
    return 0
  fi
  mkdir -p "$(dirname "$wall_target")"
  if git clone --depth 1 --filter=blob:none --no-checkout https://github.com/D3Ext/aesthetic-wallpapers.git "$wall_target"; then
    git -C "$wall_target" sparse-checkout set --no-cone '/images/*' '!*.gif' '!*.GIF' \
      && git -C "$wall_target" checkout || true
    find "$wall_target" -type f -iname '*.gif' -delete 2>/dev/null || true
    echo "  [wallpapers] cloned static images (GIFs excluded)"
  fi
}

fetch_morewaita() {
  [ "$IS_COSMIC" -eq 1 ] || return 0
  if [ -d "$HOME/.local/share/icons/MoreWaita" ]; then
    echo "  [MoreWaita] already present"
    return 0
  fi
  mkdir -p "$HOME/.local/share/icons"
  git clone --depth 1 https://github.com/somepaulo/MoreWaita.git "$HOME/.local/share/icons/MoreWaita"
  rm -rf "$HOME/.local/share/icons/MoreWaita/.git"
  gtk-update-icon-cache -f -q "$HOME/.local/share/icons/MoreWaita" || true
  echo "  [MoreWaita] installed"
}

fetch_realesrgan() {
  [ "$IS_COSMIC" -eq 1 ] || return 0
  local esrgan_dir="$DOT/.local/share/cosmic-wallpicker/realesrgan"
  if [ -x "$esrgan_dir/realesrgan-ncnn-vulkan" ]; then
    echo "  [Real-ESRGAN] already present"
    return 0
  fi
  mkdir -p "$esrgan_dir"
  local tmp_zip
  tmp_zip="$(mktemp)"
  curl -fsSL -o "$tmp_zip" "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
  unzip -o "$tmp_zip" -d "$esrgan_dir" >/dev/null
  rm -f "$tmp_zip" "$esrgan_dir/input.jpg" "$esrgan_dir/input2.jpg" "$esrgan_dir/onepiece_demo.mp4"
  chmod +x "$esrgan_dir/realesrgan-ncnn-vulkan"
  echo "  [Real-ESRGAN] installed"
}

step_parallel_assets() {
  echo "==> Running independent network fetches in parallel (MoreWaita, Real-ESRGAN, aesthetic-wallpapers, GitHub Brave extensions)..."
  local pids=()
  fetch_morewaita & pids+=($!)
  fetch_realesrgan & pids+=($!)
  fetch_wallpapers_no_gif & pids+=($!)
  if [ -x "$DOT/.local/bin/brave-sync-extensions" ]; then
    "$DOT/.local/bin/brave-sync-extensions" & pids+=($!)
  fi

  local fail=0
  for p in "${pids[@]}"; do
    wait "$p" || fail=1
  done
  [ "$fail" -eq 0 ] || echo "  [warn] One or more background asset tasks reported a non-fatal warning."
}

step_stow() {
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
    "$DOT/.local/bin/ludusavi-configure" \
    "$DOT/install-gaming.sh" \
    "$DOT/.local/share/cosmic-wallpicker/wallpicker.py" \
    "$DOT/.local/share/cosmic-wallpicker/theme_sync.py" \
    "$DOT/.local/share/cosmic-clip/clip.py" 2>/dev/null || true

  mapfile -t sargs < <(stow_cmd_args)
  (cd "$DOT" && stow "${sargs[@]}")
}

get_drifted_etc_files() {
  [ -d "$DOT/system/etc" ] || return 0
  while IFS= read -r -d '' src; do
    local rel="${src#$DOT/system/etc/}"
    local dst="/etc/$rel"
    if [ ! -f "$dst" ] || ! cmp -s "$src" "$dst" 2>/dev/null; then
      printf '%s\n' "$rel"
    fi
  done < <(find "$DOT/system/etc" -type f -print0 | sort -z)
}

step_etc_configs() {
  local only_files=("$@")
  if [ ${#only_files[@]} -gt 0 ]; then
    for rel in "${only_files[@]}"; do
      sudo install -D -m 644 "$DOT/system/etc/$rel" "/etc/$rel"
    done
  elif [ -d "$DOT/system/etc" ]; then
    sudo cp -r "$DOT/system/etc/." /etc/
  fi
  sudo usermod -aG i2c,input "$USER" 2>/dev/null || true
  sudo systemd-tmpfiles --create /etc/tmpfiles.d/intel-turbo.conf 2>/dev/null || true
  sudo udevadm control --reload-rules
  sudo udevadm trigger --subsystem-match=usb
  sudo systemctl daemon-reload
  sudo systemctl restart systemd-journald 2>/dev/null || true
}

expected_sys_units() {
  printf '%s\n' powertop.service thermald.service
  command -v paccache >/dev/null 2>&1 && printf '%s\n' paccache.timer
  [ "$(findmnt -no FSTYPE / 2>/dev/null || true)" = "btrfs" ] && command -v duperemove >/dev/null 2>&1 && printf '%s\n' btrfs-dedup.timer
  systemctl list-unit-files 2>/dev/null | grep -q '^asusd\.service' && printf '%s\n' asusd.service
}

expected_user_units() {
  printf '%s\n' \
    cosmic-auto-refresh.service \
    cosmic-auto-turbo.service \
    cosmic-clean-user.timer \
    wl-clip-persist.service \
    cliphist-text.service \
    cliphist-image.service \
    ydotool.service
  command -v psd >/dev/null 2>&1 && printf '%s\n' psd.service
}

step_sys_services() {
  mapfile -t units < <(expected_sys_units)
  if [ ${#units[@]} -gt 0 ]; then
    sudo systemctl enable --now "${units[@]}" 2>/dev/null || true
  fi
  if systemctl list-unit-files 2>/dev/null | grep -q '^asusd\.service'; then
    asusctl battery limit 80 2>/dev/null || true
  fi
  if command -v envycontrol >/dev/null 2>&1 && lspci | grep -qi nvidia; then
    sudo systemctl disable --now nvidia-persistenced.service nvidia-powerd.service 2>/dev/null || true
    sudo systemctl enable nvidia-suspend.service nvidia-resume.service nvidia-hibernate.service 2>/dev/null || true
  fi
}

step_user_services() {
  systemctl --user daemon-reload
  mapfile -t uunits < <(expected_user_units)
  systemctl --user enable --now "${uunits[@]}" || true
  if [ "$IS_COSMIC" -eq 1 ] && [ -n "${WAYLAND_DISPLAY:-}" ] && command -v awww-daemon >/dev/null 2>&1 && ! awww query >/dev/null 2>&1; then
    nohup awww-daemon >/dev/null 2>&1 &
  fi
}

step_brave_config() {
  "$HOME/.local/bin/brave-apply-config" || true
  if command -v obs >/dev/null 2>&1 && [ -x "$HOME/.local/bin/obs-setup-apply" ]; then
    "$HOME/.local/bin/obs-setup-apply" || true
  fi
  if [ -x "$HOME/.local/bin/handy-setup-apply" ]; then
    "$HOME/.local/bin/handy-setup-apply" || true
  fi
}

step_gaming() {
  if command -v pacman >/dev/null 2>&1 && [ -x "$DOT/install-gaming.sh" ]; then
    DOT="$DOT" "$DOT/install-gaming.sh"
  else
    echo "  [info] Gaming meta-installer is tuned for CachyOS/Arch; configuring Ludusavi only."
    [ -x "$HOME/.local/bin/ludusavi-configure" ] && "$HOME/.local/bin/ludusavi-configure" || true
  fi
}

# ---------------------------------------------------------------------------
# Multi-Run Drift Detection Mode (when initial run already completed OR --check)
# ---------------------------------------------------------------------------
run_drift_mode() {
  echo "==> Previous setup completed — checking for uninstalled apps or changed configs..."

  # 1. Missing packages (plus gaming packages if gaming profile was enabled)
  local missing_pkgs=()
  if command -v pacman >/dev/null 2>&1; then
    mapfile -t missing_pkgs < <("$DOT/install-apps.sh" "${APP_ARGS[@]}" --check-missing)
    if [ "$(state_get_gaming)" = "yes" ] && [ -x "$DOT/install-gaming.sh" ]; then
      local missing_gaming=()
      mapfile -t missing_gaming < <(DOT="$DOT" "$DOT/install-gaming.sh" --check-missing)
      missing_pkgs+=("${missing_gaming[@]}")
    fi
  fi

  # 2. Modified or missing /etc/ configs
  local drifted_etc=()
  mapfile -t drifted_etc < <(get_drifted_etc_files)

  # 3. Stow drift check (simulate plain stow without --restow so clean links report 0 drift)
  local stow_drift=0
  local check_sargs=()
  while IFS= read -r a; do
    [ "$a" = "--restow" ] || check_sargs+=("$a")
  done < <(stow_cmd_args)
  local stow_out
  stow_out="$(cd "$DOT" && stow -n -v "${check_sargs[@]}" 2>&1 || true)"
  if printf '%s\n' "$stow_out" | grep -qE '^(LINK|UNLINK|MKDIR|CONFLICT|WARNING:.*cannot)'; then
    stow_drift=1
  fi

  # 4. Stopped/disabled services
  local stopped_sys=()
  while IFS= read -r u; do
    [ -n "$u" ] || continue
    systemctl is-active --quiet "$u" 2>/dev/null || stopped_sys+=("$u")
  done < <(expected_sys_units)

  local stopped_user=()
  while IFS= read -r u; do
    [ -n "$u" ] || continue
    systemctl --user is-active --quiet "$u" 2>/dev/null || stopped_user+=("$u")
  done < <(expected_user_units)

  # 5. Missing assets (MoreWaita, Real-ESRGAN, wallpapers, brave-flags.conf)
  local missing_assets=()
  if [ "$IS_COSMIC" -eq 1 ]; then
    [ -d "$HOME/.local/share/icons/MoreWaita" ] || missing_assets+=("MoreWaita icons")
    [ -x "$DOT/.local/share/cosmic-wallpicker/realesrgan/realesrgan-ncnn-vulkan" ] || missing_assets+=("Real-ESRGAN upscaler")
  fi
  local pic_dir="$(xdg-user-dir PICTURES 2>/dev/null || echo "$HOME/Pictures")"
  if [ ! -d "$pic_dir/Wallpapers/aesthetic-wallpapers" ] && [ ! -d "$HOME/Shared_Storage/Pictures/Wallpapers/aesthetic-wallpapers" ]; then
    missing_assets+=("aesthetic-wallpapers")
  fi
  [ -f "$HOME/.config/brave-flags.conf" ] || missing_assets+=("brave-flags.conf")

  local total_drift=$(( ${#missing_pkgs[@]} + ${#drifted_etc[@]} + stow_drift + ${#stopped_sys[@]} + ${#stopped_user[@]} + ${#missing_assets[@]} ))

  if [ "$total_drift" -eq 0 ]; then
    echo "✓ Already up to date — no apps uninstalled and no configs changed. Nothing to do."
    return 0
  fi

  echo ""
  echo "Detected changes since last run:"
  [ ${#missing_pkgs[@]} -gt 0 ]   && echo "  • Missing apps (${#missing_pkgs[@]}): ${missing_pkgs[*]}"
  [ ${#drifted_etc[@]} -gt 0 ]    && echo "  • Modified/missing /etc/ configs (${#drifted_etc[@]}): ${drifted_etc[*]}"
  [ "$stow_drift" -eq 1 ]         && echo "  • Home symlink drift detected (GNU Stow)"
  [ ${#stopped_sys[@]} -gt 0 ]    && echo "  • Stopped system services (${#stopped_sys[@]}): ${stopped_sys[*]}"
  [ ${#stopped_user[@]} -gt 0 ]   && echo "  • Stopped user services (${#stopped_user[@]}): ${stopped_user[*]}"
  [ ${#missing_assets[@]} -gt 0 ] && echo "  • Missing assets (${#missing_assets[@]}): ${missing_assets[*]}"

  if [ "$CHECK_ONLY" -eq 1 ]; then
    echo ""
    echo "(Read-only --check mode; run without --check to selectively restore.)"
    return 0
  fi

  echo ""
  if [ ${#missing_pkgs[@]} -gt 0 ]; then
    if confirm_action "Reinstall ONLY the ${#missing_pkgs[@]} missing app(s) (${missing_pkgs[*]})?"; then
      step_packages --only "${missing_pkgs[@]}"
    fi
  fi

  if [ ${#drifted_etc[@]} -gt 0 ]; then
    if confirm_action "Restore ONLY the ${#drifted_etc[@]} modified/missing /etc/ config(s) (${drifted_etc[*]})?"; then
      step_etc_configs "${drifted_etc[@]}"
    fi
  fi

  if [ "$stow_drift" -eq 1 ]; then
    if confirm_action "Re-link drifted home symlinks via GNU Stow?"; then
      step_stow
    fi
  fi

  if [ ${#stopped_sys[@]} -gt 0 ]; then
    if confirm_action "Re-enable stopped system service(s) (${stopped_sys[*]})?"; then
      sudo systemctl enable --now "${stopped_sys[@]}" 2>/dev/null || true
    fi
  fi

  if [ ${#stopped_user[@]} -gt 0 ]; then
    if confirm_action "Re-enable stopped user service(s) (${stopped_user[*]})?"; then
      systemctl --user enable --now "${stopped_user[@]}" || true
    fi
  fi

  if [ ${#missing_assets[@]} -gt 0 ]; then
    if confirm_action "Fetch missing asset(s) (${missing_assets[*]}) in parallel?"; then
      step_parallel_assets
    fi
  fi

  echo ""
  echo "✓ Selective restore complete!"
}

# ---------------------------------------------------------------------------
# Main Entrypoint
# ---------------------------------------------------------------------------
MODE_LABEL="$( [ "$IS_COSMIC" -eq 1 ] && echo 'COSMIC + Universal' || echo 'Universal (DE-agnostic)' )"

# Demo mode: preview the live TUI dashboard safely with zero system modifications
if [ "$DEMO_TUI" -eq 1 ]; then
  DOT="$DOT" MY_RIG_MODE_LABEL="$MODE_LABEL (Demo Preview)" exec python3 "$DOT/tui_runner.py" --demo
fi

# Single-step worker mode (invoked internally by tui_runner.py)
if [ -n "$RUN_SINGLE_STEP" ]; then
  case "$RUN_SINGLE_STEP" in
    packages)        step_packages ;;
    stow)            step_stow ;;
    parallel_assets) step_parallel_assets ;;
    etc_configs)     step_etc_configs ;;
    sys_services)    step_sys_services ;;
    user_and_brave)  step_user_services; step_brave_config ;;
    gaming)          step_gaming ;;
    *) echo "Unknown step: $RUN_SINGLE_STEP" >&2; exit 1 ;;
  esac
  exit 0
fi

echo "==> my-rig Linux Bootstrap | Desktop: ${XDG_CURRENT_DESKTOP:-unknown} | Mode: $MODE_LABEL"

if [ "$CHECK_ONLY" -eq 1 ] || state_is_done "__completed__"; then
  if [ "$GAMING_OPT" = "yes" ]; then
    state_set_gaming "yes"
    if ! state_is_done "gaming"; then
      step_gaming
      state_mark_done "gaming"
    fi
  elif [ "$GAMING_OPT" = "no" ]; then
    state_set_gaming "no"
  fi
  run_drift_mode
  exit 0
fi

# Resolve optional Gamer Setup choice on first run (saved into checkpoint state)
SAVED_GAMING="$(state_get_gaming)"
if [ -n "$GAMING_OPT" ]; then
  ENABLE_GAMING="$GAMING_OPT"
elif [ -n "$SAVED_GAMING" ]; then
  ENABLE_GAMING="$SAVED_GAMING"
elif [ -t 0 ] && [ "$AUTO_YES" -eq 0 ]; then
  echo ""
  read -r -p "🎮 Include optional Gamer Setup (Steam, Heroic, Faugus, Proton-CachyOS, Gamescope, MangoHud, Ludusavi)? [y/N] " g_ans
  if [[ "$g_ans" =~ ^[yY]([eE][sS])?$ ]]; then
    ENABLE_GAMING="yes"
  else
    ENABLE_GAMING="no"
  fi
else
  ENABLE_GAMING="no"
fi
state_set_gaming "$ENABLE_GAMING"
[ "$ENABLE_GAMING" = "yes" ] && PASS_ARGS+=("--gaming")

# Launch aesthetic TUI dashboard automatically on interactive terminals
if [ "$NO_TUI" -eq 0 ] && [ -t 1 ] && [ -x "$DOT/tui_runner.py" ] && command -v python3 >/dev/null 2>&1; then
  echo "==> Authenticating sudo once before launching live TUI dashboard..."
  sudo -v
  # Keep sudo credential fresh cleanly while TUI runs
  ( while true; do sleep 50; sudo -n true 2>/dev/null || exit; done ) &
  SUDO_KEEPALIVE_PID=$!
  trap 'kill "$SUDO_KEEPALIVE_PID" 2>/dev/null || true' EXIT
  DOT="$DOT" MY_RIG_MODE_LABEL="$MODE_LABEL" python3 "$DOT/tui_runner.py" "${PASS_ARGS[@]}"
  rc=$?
  kill "$SUDO_KEEPALIVE_PID" 2>/dev/null || true
  exit $rc
fi

# Plain-text fallback (--no-tui or non-interactive pipe)
run_step() {
  local key="$1"
  local label="$2"
  shift 2
  CURRENT_STEP="$key"
  if state_is_done "$key"; then
    echo "==> [SKIP - already completed] $label"
    return 0
  fi
  echo "==> [RUN] $label"
  "$@"
  state_mark_done "$key"
}

step_user_and_brave() {
  step_user_services
  step_brave_config
}

run_step "packages"        "1/6 Packages, fastest mirrors & parallel downloads" step_packages
run_step "stow"            "2/6 Stowing user configs into $HOME"               step_stow
run_step "parallel_assets" "3/6 Parallel asset fetch (icons, upscaler, wallpapers, GitHub extensions)" step_parallel_assets
run_step "etc_configs"     "4/6 Installing /etc/ power, mouse, turbo, journald, Btrfs & Brave policies" step_etc_configs
run_step "sys_services"    "5/6 Enabling system services & timers"             step_sys_services
run_step "user_and_brave"  "6/6 Enabling user services, timers & Brave defaults" step_user_and_brave
if [ "$ENABLE_GAMING" = "yes" ]; then
  run_step "gaming"        "7/7 Optional Gamer Setup (Steam, Heroic, Faugus, Proton-CachyOS, Gamescope, MangoHud, Ludusavi)" step_gaming
fi

state_mark_done "__completed__"
echo ""
echo "==> Done! Checkpoint saved. Re-running bootstrap.sh will now only check for drift."
echo "    Run 'system-explain' anytime to verify every active optimization."
