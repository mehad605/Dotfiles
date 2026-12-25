# AGENTS.md — AI Agent Setup & Adaptation Playbook

If a user points you to this repository and asks you to optimize or set up their machine using what fits best, follow this exact workflow. **Never apply hardware-specific or destructive changes blindly.**

---

## Windows 10/11 Target Machine?

If the target machine is **Windows**, skip the Linux probe below and use the `windows/` directory instead (shares the exact same Brave policies and sanitized configs):
- `windows/bootstrap.ps1` (`-Minimal`, `-SkipApps`, `-HardenPrivacy`) — installs curated apps via `winget`, writes Brave Registry policies, applies battery CPU Turbo OFF, single-JDK Gradle & `uv` system-Python rules, PowerShell live-autocomplete profile, weekly AC-only cache cleaner task, and `aesthetic-wallpapers`.
- `windows/privacy-permissions.ps1` (`-ReportOnly` / `-Harden` / `-Revert`) — audits & optionally hardens Windows app permissions, telemetry, background UWP apps, and startup items.
- `windows/clean-system.ps1` (`-DryRun`) & `windows/runtime-audit.ps1` (`-ReportOnly`) — safe cache cleanup & duplicate runtime inspection.

Always ask the user before running `-HardenPrivacy`, installing apps, or applying personal Brave extensions.

---

## Phase 1 — Inspect the Target Machine First (Read-Only, Linux)

Run a single read-only probe before recommending or changing anything:

```bash
cat /etc/os-release
echo "DE=$XDG_CURRENT_DESKTOP SESSION=$XDG_SESSION_TYPE"
lscpu | grep -E 'Vendor ID|Model name'
lspci | grep -iE 'vga|3d|display'
ls /sys/class/power_supply/ 2>/dev/null || true
cat /sys/devices/virtual/dmi/id/sys_vendor 2>/dev/null || true
findmnt -no FSTYPE /
```

Determine these 7 booleans:
1. **Distro family:** Arch/CachyOS (`pacman`) | Fedora (`dnf`) | Debian/Ubuntu (`apt`) | Other
2. **Desktop / WM:** `COSMIC` | `KDE` | `GNOME` | `Hyprland` | `Niri` | `Sway/wlroots` | `X11`
3. **Form factor:** Laptop (has `BAT*` in `/sys/class/power_supply/`) vs Desktop
4. **CPU vendor:** Intel (`intel_pstate` present at `/sys/devices/system/cpu/intel_pstate/no_turbo`) vs AMD
5. **GPU setup:** Hybrid Intel/AMD + NVIDIA vs Single GPU
6. **Hardware vendor:** ASUS (for `asusctl`/`asusd`) vs Other
7. **Filesystem:** `btrfs` vs `ext4`/other
8. **High-refresh laptop display:** Check if built-in panel (`eDP-*`) supports >60 Hz (e.g. 120/144 Hz) alongside 60 Hz.

---

## Phase 2 — Decision Matrix (What Fits vs. What to Skip)

### A. Hardware-Gated Modules (Auto-SKIP if hardware does not match)
| Module | Apply ONLY If | Skip If |
| :--- | :--- | :--- |
| **COSMIC configs, WallPicker (`Alt+L`), Matugen COSMIC v2, MoreWaita-Matugen** | `XDG_CURRENT_DESKTOP` contains `COSMIC` | Any other DE/WM (use `./bootstrap.sh --universal`) |
| **AC + Wi-Fi Refresh Rate (`cosmic-auto-refresh`, `add-wifi`)** | Laptop + panel supports multiple Hz (e.g. 60 & 144 Hz) + supported backend (`cosmic-randr`, `kscreen-doctor`, `hyprctl`, `niri`, `wlr-randr`, `xrandr`) | Desktop PC or fixed 60 Hz-only screen |
| **AC + Wi-Fi Intel Turbo (`cosmic-auto-turbo`, `add-wifi-cpu`, `intel-turbo.conf`)** | Laptop + Intel CPU with `/sys/devices/system/cpu/intel_pstate/no_turbo` | AMD CPU or Desktop PC |
| **NVIDIA Hybrid RTD3 (`80-nvidia-pm.rules`, `nvidia.conf`, `envycontrol`)** | Hybrid laptop with NVIDIA dGPU | No NVIDIA GPU or single-GPU desktop |
| **ASUS Battery 80% Cap & Profiles (`asusd.ron`, `asusctl`)** | ASUS laptop (`sys_vendor` contains `ASUSTeK`) | Non-ASUS hardware (use vendor equivalent like TLP/ThinkPad thresholds instead) |
| **Thermal Daemon (`thermald`)** | Intel CPU | AMD CPU |
| **Btrfs Deduplication (`btrfs-dedup.timer`, `duperemove`)** | Root `/` filesystem is `btrfs` | `ext4`, `xfs`, `zfs` |
| **Pacman Cache Timer (`paccache.timer`, `keep-1.conf`)** | Arch / CachyOS (`pacman` + `paccache`) | Non-Arch distros |

### B. Universal Modules (Safe on almost any Linux machine)
- **Powertop + All-USB-HID Mouse Lag Fix:** `system/etc/systemd/system/powertop.service` + `system/etc/udev/rules.d/99-disable-mouse-autosuspend.rules` *(laptops only; skip on desktops)*.
- **Journald 150M Cap:** `system/etc/systemd/journald.conf.d/size-cap.conf`.
- **Weekly Safe User Cache Cleaner:** `.local/bin/cosmic-auto-clean` + `cosmic-clean-user.{service,timer}` *(never touches personal folders, configs, logins, or projects; 30-day Trash safety window)*.
- **Runtime Deduplication:** `.gradle/gradle.properties` (single-JDK sharing), `UV_PYTHON_PREFERENCE=system`, `.local/bin/runtime-audit` (interactive keep/remove).
- **PipeWire Dual Audio:** `audio-dual-on` / `audio-dual-off` aliases (if `pactl`/PipeWire is active).
- **Self-Documentation:** `.local/bin/system-explain` + `SYSTEM_NOTES.md`.

---

## Phase 3 — Approval Gate (ALWAYS Ask the User Before Proceeding)

Before writing files to `/etc/`, stowing into `~`, or installing/removing packages, present a concise **Proposed Plan** tailored to Phase 1's findings and get explicit approval for:
1. **Scope:** Universal optimizations only (`--universal`) vs full COSMIC setup vs custom subset.
2. **Existing dotfiles conflict check:** Run `stow -n -v -t ~ .` first; if existing user dotfiles conflict, ask whether to back them up before stowing.
3. **App installation:** Full `install-apps.sh` vs `--minimal` vs skip apps (do NOT install personal/niche apps like Android Studio, Flutter, LM Studio, or Brave extensions without asking).
4. **Brave Extensions:** Ask before installing `system/etc/brave/policies/managed/extensions.json` (18 Web Store extensions) or `.config/brave-local-extensions.json` (author's 5 personal GitHub extensions).
5. **Battery 80% Cap & Power Rules:** Confirm if the user wants an 80% battery cap and Intel Turbo disabled on battery.
6. **Sudo changes:** Summarize every `/etc/` file and systemd service/timer to be created or enabled before requesting `sudo`.

---

## Phase 4 — Apply Safely & Verify

1. Apply ONLY the approved modules.
2. Never overwrite or delete user data (`~/Downloads`, `~/Documents`, `~/Pictures`, browser profiles/logins, SSH/GPG keys, password databases).
3. Verify after applying:
   - Run `system-explain` (and confirm expected services/timers are `active`).
   - Run `stow -n -v -t ~ .` (confirm 0 conflicts if stowed).
   - Report clearly what was applied, what was intentionally skipped for their hardware, and how to undo any change (see `SYSTEM_NOTES.md`).
