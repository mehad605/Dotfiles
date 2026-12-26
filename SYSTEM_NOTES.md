# SYSTEM_NOTES.md — Self-Documenting Architecture & Troubleshooting Manifest

> **For any human or AI assistant troubleshooting this machine:**
> Run `system-explain` to see live status of every subsystem below.
> All user configs live in `~/my-rig/` (managed via GNU Stow into `~`) and
> system `/etc/` templates live in `~/my-rig/system/etc/`.
> **NEVER delete `~/Downloads`, `~/Documents`, `~/Shared_Storage`, `~/.t3`, `~/.lmstudio`, `~/Android`, or `~/.config/BraveSoftware`.**

---

## 1. Power, Refresh Rate, CPU Turbo & Battery Stack
| Subsystem | Files / Services | WHY It Was Done | Safe Troubleshooting / Rollback |
| :--- | :--- | :--- | :--- |
| **AC + Wi-Fi Refresh Rate** | `~/.local/bin/cosmic-auto-refresh`, `~/.config/cosmic-refresh/config.json`, `cosmic-auto-refresh.service` (user) | Laptop `eDP-1` is 144 Hz. Runs 144 Hz on AC (office), drops to 60 Hz on battery or any Wi-Fi in `low_power_ssids`. **Multi-DE/WM:** auto-detects `cosmic-randr`, `kscreen-doctor` (KDE), `hyprctl` (Hyprland), `niri`, `wlr-randr` (Sway), and `xrandr` (X11). Uses event monitors (`upower`/`nmcli`, 0% idle CPU). | `refresh-status`, `hz60`, `hz144`, `add-wifi`, `remove-wifi "<SSID>"`. Disable: `systemctl --user disable --now cosmic-auto-refresh.service`. |
| **AC + Wi-Fi Intel Turbo** | `~/.local/bin/cosmic-auto-turbo`, `~/.config/cosmic-turbo/config.json`, `cosmic-auto-turbo.service` (user), `/etc/tmpfiles.d/intel-turbo.conf` | **Separate** Wi-Fi list from refresh rate. Keeps Turbo **ALWAYS OFF on battery** (`no_turbo=1`), OFF on AC + listed home Wi-Fi, ON otherwise. `tmpfiles.d` grants `wheel` group write access to `no_turbo` (no sudo needed). | `turbo-status`, `turbo-on`, `turbo-off`, `add-wifi-cpu`, `remove-wifi-cpu "<SSID>"`. Disable: `systemctl --user disable --now cosmic-auto-turbo.service`. |
| **Hybrid GPU + RTD3** | `~/.aliases` (`integrated`/`hybrid`/`dedicated`/`gpu-status`), `/etc/modprobe.d/nvidia.conf`, `/etc/udev/rules.d/80-nvidia-pm.rules` | HDMI is wired to NVIDIA GTX 1650. Hybrid `--rtd3` keeps HDMI working while letting dGPU drop to ~0W when idle/unplugged. `nvidia-suspend/resume/hibernate` enabled; `nvidia-persistenced/powerd` disabled so GPU sleeps. | Check `gpu-status`. Switch with `hybrid` or `integrated`. |
| **ASUS Battery 80% Cap** | `/etc/asusd/asusd.ron` (`charge_control_end_threshold: 80`), `asusd.service` | Preserves battery health while plugged in at home/office. | Temporarily allow 100%: `asusctl battery limit 100`. |
| **Powertop + Mouse Lag Fix** | `/etc/systemd/system/powertop.service`, `/etc/udev/rules.d/99-disable-mouse-autosuspend.rules` | `powertop --auto-tune` lowers idle wattage, but puts USB mice to sleep causing wake lag. The udev rule + `ExecStartPost` exempt ALL USB HID boot mice (`03:02`, `046d`, `0000:3825`). | If a new mouse lags: check `cat /sys/bus/usb/devices/*/power/control` and add its `idVendor` to `99-disable-mouse-autosuspend.rules`. |
| **Native Touchpad Auto-Disable** | `~/.config/cosmic/com.system76.CosmicComp/v1/input_touchpad` (`state: DisabledOnExternalMouse`) | Replaced an older root `evtest --grab` daemon with COSMIC's native libinput setting (0 background processes). | `touchpad-on`, `touchpad-auto`, `touchpad-off`. |

---

## 2. Wallpaper Selector & Full Material You Theming
| Subsystem | Files / Services | WHY It Was Done | Safe Troubleshooting / Rollback |
| :--- | :--- | :--- | :--- |
| **COSMIC WallPicker (`Alt+L`)** | `~/.local/share/cosmic-wallpicker/wallpicker.py`, `~/.local/bin/cosmic-wallpicker`, `awww-daemon` | Fast PyQt6 skewed-parallelogram/M3 wallpaper picker for 1,200+ static + animated GIF wallpapers with `awww` Wayland background-layer circular ripple (`0%` idle cost) & on-demand Real-ESRGAN Vulkan 4K/GIF upscaling (`Ctrl+U`). | If ripple fails: check `awww query` or start `awww-daemon &`. |
| **Matugen Material 3 Sync** | `~/.local/share/cosmic-wallpicker/theme_sync.py` | Runs `matugen 4.2` once on wallpaper change (~30 ms) and writes COSMIC **v2 hex RON** themes (`CosmicTheme.Dark/v2/*`), MoreWaita-Matugen 3D folders (`MoreWaita-Matugen-A/B`), GTK3/4 `settings.ini`, Kitty `current-theme.conf` (`SIGUSR1`), Rofi `matugen-colors.rasi`, and VS Code `workbench.colorCustomizations`. | Toggle off inside WallPicker (`Theme: Off`) or run `theme-sync <image>`. Note: COSMIC 1.12 watches `v2/` (hex strings), NOT `v1/`. |

---

## 3. Storage Optimization, Runtime Sharing & Auto-Maintenance
| Subsystem | Files / Services | WHY It Was Done | Safe Troubleshooting / Rollback |
| :--- | :--- | :--- | :--- |
| **Weekly User Cache Cleaner** | `~/.local/bin/cosmic-auto-clean`, `cosmic-clean-user.timer` (user) | Prevents 40+ GB cache buildup (`paru`, old Trash >30d, stale Gradle/Maven/Cargo >30d, old Claude/agy binaries, `awww` >14d, large `npm`/Brave HTTP caches). Never touches personal files/configs. | Preview: `clean-preview`. Run: `clean-system`. Disable: `systemctl --user disable --now cosmic-clean-user.timer`. |
| **Weekly Pacman Cache** | `paccache.timer` + `/etc/systemd/system/paccache.service.d/keep-1.conf` | Keeps 1 rollback version of installed packages (`-rk1`) and drops uninstalled tarballs (`-ruk0`). | Disable: `sudo systemctl disable --now paccache.timer`. |
| **Journal Log Size Cap** | `/etc/systemd/journald.conf.d/size-cap.conf` | Caps `/var/log/journal` to `150M` (`RuntimeMaxUse=64M`) so logs never grow to multi-GB. | Remove file & `sudo systemctl restart systemd-journald`. |
| **Weekly Btrfs Dedup (AC-only)** | `/etc/systemd/system/btrfs-dedup.{service,timer}` (`duperemove`) | Merges identical data blocks across `/opt` & `/usr/lib` (Electron apps, libs) via Btrfs CoW reflinks with zero app breakage. Runs ONLY on AC power (`ConditionACPower=true`). | Disable: `sudo systemctl disable --now btrfs-dedup.timer` and `sudo rm -f /var/cache/duperemove.hash`. |
| **Gradle Single-JDK Policy** | `~/.gradle/gradle.properties` (`auto-download=false`, `fromEnv=JAVA_HOME`) | Stops Gradle from secretly downloading duplicate 500 MB JDKs; reuses system JDK (`/usr/lib/jvm/java-21-openjdk`). | **If a build says "Cannot find Java installation matching languageVersion=17":** install `sudo pacman -S jdk17-openjdk` or run Gradle with `-Porg.gradle.java.installations.auto-download=true`. |
| **uv System-Python Preference** | `~/.zshrc` (`export UV_PYTHON_PREFERENCE=system`) | Tells `uv` to reuse system Python first before downloading extra Python versions. | Override per-command: `UV_PYTHON_PREFERENCE=managed uv ...`. |
| **Interactive Runtime Audit** | `~/.local/bin/runtime-audit` | Zero-AI interactive prompt to inspect/remove duplicate JDK, Node, Python, Rust, or Claude versions. | Run `runtime-audit` (or `runtime-audit --report`). |

---

## 4. Clipboard, Brave Extensions & Audio Routing
- **Wayland Clipboard (`Super + V` → `cosmic-clip`):**
  - **Persistence:** `wl-clip-persist.service` holds clipboard ownership so closing apps never empties `Ctrl+V`.
  - **History:** `cliphist-text.service` & `cliphist-image.service` (`Restart=always`, `-max-items 500`).
  - **UI:** `~/.local/share/cosmic-clip/clip.py` — True Wayland `wlr-layer-shell` (`GtkLayerShell`) floating overlay popup (never tiles, never enters dock, click outside or press `Super + V` again to toggle close), live Matugen Material 3 palette + Cairo slanted live-wallpaper art header & topographic preview backdrop, full-text multi-token & fuzzy search, compact split preview (text/image/#hex), pins (`~/.local/share/cosmic-clip/pins.json`), safe exact-item delete, `Alt+1..9` quick paste, and instant auto-paste via `ydotool` (`Enter` → `Ctrl+V`, `Shift+Enter` → `Ctrl+Shift+V` for terminals, `Ctrl+Enter` → copy only).
  - **If clipboard stops recording:** `systemctl --user restart wl-clip-persist.service cliphist-text.service cliphist-image.service`.
- **Audio Routing (PipeWire — CLI + Visual):**
  - **CLI (`~/.local/bin/audio-ctl`):** `audio-ctl status`, `audio-ctl dual on|off` (simultaneous wired + Bluetooth via `module-combine-sink`), `audio-ctl route <app> <sink>` (send different apps to different outputs), `audio-ctl default <sink>`.
  - **Visual:** `qpwgraph` (drag-and-drop PipeWire patchbay with saved presets) + `pwvucontrol` (per-app playback dropdown & latency offset).
- **Wallpapers (`bootstrap.sh`):** Automatically clones `https://github.com/D3Ext/aesthetic-wallpapers` into `$(xdg-user-dir PICTURES)/Wallpapers/aesthetic-wallpapers` if not already present.
- **Brave Debloat, VA-API, UI State & Extensions:**
  - **Managed Policies (`/etc/brave/policies/managed/`):** `debloat-performance.json` disables Brave Rewards, Wallet, Leo AI, News, Talk, VPN, Tor, P3A telemetry, and Background Mode, while enabling Memory Saver & Energy Saver (on battery). `extensions.json` silently installs your curated Web Store extensions (`normal_installed`; Dark Reader, Crunchyroll Enhancer, and GHunt Companion excluded).
  - **Hardware Video Decode & Local Extensions (`~/.local/bin/brave-sync-extensions`):** Auto-detects Intel/AMD VA-API drivers and writes crash-safe Wayland + VA-API flags (`AcceleratedVideoDecodeLinuxGL`, `AcceleratedVideoDecodeLinuxZeroCopyGL`) plus `--load-extension` for your 4 GitHub extensions into `~/.config/brave-flags.conf`.
  - **Sanitized UI & Extension Presets (`~/.local/bin/brave-apply-config`):** Safely merges `~/.config/brave-profile-defaults.json` (vertical tabs, clean NTP, bookmarks bar, close confirmation, Energy/Memory Saver) into `Default/Preferences` & `Local State` only when Brave is closed (never stores cookies, tokens, emails, or history). Clean extension JSON presets live in `~/.config/brave-extension-configs/`.
  - **If an extension causes Brave issues:** Remove it from `~/.config/brave-local-extensions.json` and re-run `brave-sync-extensions` (or edit `~/.config/brave-flags.conf`).
- **Optional Gamer Setup (`~/my-rig/install-gaming.sh` + `system-gaming/`):** Asked on first run of `bootstrap.sh` / `windows/bootstrap.ps1` (`--gaming` / `--no-gaming`). Installs `cachyos-gaming-meta`, `steam`, `heroic-games-launcher`, `faugus-launcher`, `gamescope`, `mangohud` + `lib32-mangohud`, `protonup-qt`, `ludusavi-bin`, and `/etc/sysctl.d/99-gaming.conf` (`vm.max_map_count = 2147483642`). Includes compact horizontal `~/.config/MangoHud/MangoHud.conf` (`RightShift+F12`), upgraded `~/.local/bin/game-auto-gpu` (hybrid NVIDIA PRIME + `__VK_LAYER_NV_optimus=NVIDIA_only` + `game-performance`), and `~/.local/bin/ludusavi-configure` (dark theme, `zstd` x3 backups).
- **Windows 10/11 Companion (`~/my-rig/windows/`):** Ignored by GNU Stow on Linux (`.stow-local-ignore`). Mirrors all applicable features natively via PowerShell: `bootstrap.ps1` (`winget` apps, HKLM Brave policies from shared JSONs, Battery CPU Turbo OFF, single-JDK/uv policies, live-autocomplete PSReadLine `profile.ps1`, AC-only weekly `clean-system.ps1` task, `aesthetic-wallpapers`), `privacy-permissions.ps1` (app permissions/startup/telemetry monitor & reversible hardener), and `runtime-audit.ps1`.

---

## 5. Future Ideas / Optional Enhancements (Backlog)
- **Zsh Live Autocomplete — Dual History + Command/Alias Mode:** Currently the live dropdown (`zsh-autocomplete`) stays locked to matching previous commands (`history-incremental-search-backward`). Later, we could optionally add a quick toggle (or split/combined view) that also surfaces matching **aliases and installed commands** starting with what you typed (e.g. typing `brave` shows `brave`, `brave-apply-config`, `brave-sync-extensions` even if you haven't run them yet).
