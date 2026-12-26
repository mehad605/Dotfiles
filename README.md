# my-rig — Cross-Platform Machine Setup & Optimization Engine

Personal provisioning, optimization, Material You theming, and automated maintenance engine for **CachyOS + COSMIC**, **Universal Linux** (`--universal`), and **Windows 10/11** (`windows/`). Everything on Linux is GNU Stow-ready (`~`) with mirrored `/etc/` templates (`system/etc/`).

- **Troubleshooting & full WHY/HOW manifest:** [SYSTEM_NOTES.md](SYSTEM_NOTES.md) (or run `system-explain --full`)
- **For AI agents setting up another machine from this repo:** [AGENTS.md](AGENTS.md)

---

## Fresh CachyOS + COSMIC Restore (One Command)

```bash
git clone https://github.com/mehad605/my-rig ~/my-rig
~/my-rig/bootstrap.sh               # Full restore (auto-resumes if interrupted; multi-run drift check after completion)
~/my-rig/bootstrap.sh --universal   # Universal optimizations ONLY (any distro / any DE or WM — skips COSMIC configs)
~/my-rig/bootstrap.sh --minimal     # Skip heavy apps (Android Studio, Flutter, LM Studio, LibreOffice, OBS)
~/my-rig/bootstrap.sh --gaming      # Include optional Gamer Setup without prompting (or --no-gaming to skip)
~/my-rig/bootstrap.sh --check       # Read-only drift & status check (shows uninstalled apps / changed configs)
~/my-rig/bootstrap.sh --demo        # Preview the live TrueColor TUI dashboard safely (no changes)
~/my-rig/bootstrap.sh --no-tui      # Plain scrolling text mode instead of the live TUI
~/my-rig/bootstrap.sh --reset-state # Clear saved checkpoint and run from step 1
```

To install/update just the curated apps later:

```bash
~/my-rig/install-apps.sh
```

If you only need to re-link your home configs (no package install or `/etc/` copy):

```bash
cd ~/my-rig && stow --restow -t ~ .
```

### What `bootstrap.sh` Restores Automatically
- **Packages:** `stow`, `awww`, `matugen`, `papirus-icon-theme`, `python-pyqt6`, `python-pillow`, `qt6-wayland`, `powertop`, `thermald`, `networkmanager`, `upower`, `eza`, `ddcutil`, `asusctl`, `envycontrol`
- **Icons & Upscaler:** Clones `MoreWaita` into `~/.local/share/icons/MoreWaita` and downloads `realesrgan-ncnn-vulkan` into `~/my-rig/.local/share/cosmic-wallpicker/realesrgan/`
- **Home Configs (`stow`):** Zsh (live green history dropdown + `Ctrl+↑/↓`), `.aliases`, COSMIC settings (`1px` active border/gaps, `Alt+L`, `Super+V`, `Print`), Kitty, Rofi, WallPicker + Matugen theme sync, `cosmic-clip`, `cosmic-screenshot-wrap`, `cosmic-auto-refresh`, `cosmic-auto-turbo`, `awww-daemon` autostart
- **System `/etc/` Configs (`system/etc/`):**
  - `powertop.service` + `99-disable-mouse-autosuspend.rules` (all USB HID boot mice exempt from autosuspend)
  - `intel-turbo.conf` (`wheel`-writable `no_turbo`, no sudo needed)
  - `99-powercap.rules` (non-root Intel RAPL power stats)
  - `80-nvidia-pm.rules` & `nvidia.conf` (Hybrid RTD3 ~0W idle + proper sleep)
  - `i2c-dev.conf` (HDMI DDC monitor brightness)
  - `asusd.ron` (80% battery charge cap + LowPower on battery / Performance on AC)
  - `brave/policies/managed/debloat-performance.json` & `extensions.json` (disables Rewards/Wallet/Leo/News/Talk/VPN/Tor/P3A/Background Mode, enables Energy Saver on battery + Memory Saver, and silently installs 14 curated Web Store extensions)
  - `brave-apply-config` & `brave-sync-extensions` (auto-detects Intel/AMD VA-API video decode flags, clones your 4 GitHub extensions, applies sanitized UI/GTK-theme/vertical-tabs/adblock defaults from `brave-profile-defaults.json`, and includes sanitized JSON presets in `.config/brave-extension-configs/`)
- **Wallpapers:** Automatically clones `aesthetic-wallpapers` (static images only, skipping GIFs via blobless sparse-checkout) into `$(xdg-user-dir PICTURES)/Wallpapers/aesthetic-wallpapers` if missing
- **Services Enabled:** `powertop`, `thermald`, `asusd`, `paccache.timer`, `btrfs-dedup.timer`, `nvidia-suspend/resume/hibernate`, `cosmic-auto-refresh` (user), `cosmic-auto-turbo` (user), `cosmic-clean-user.timer` (user), `wl-clip-persist`, `cliphist-text`, `cliphist-image`, `ydotool` (user), `psd` (user), `awww-daemon`

### One-Time Manual Steps After Fresh Install
1. **Home Wi-Fi (when at home):** Run `add-wifi` (60 Hz) and/or `add-wifi-cpu` (Turbo OFF) once while connected.
2. **Hybrid GPU (if fresh install isn't in RTD3 hybrid yet):** Run `hybrid` and reboot once.
3. **Optional Brave Extension Presets:** Import any local-only presets you want from `~/.config/brave-extension-configs/` (or sign into Brave Sync).

---

## Fresh Windows 10/11 Restore (One Command)

Run in an elevated PowerShell window:

```powershell
git clone https://github.com/mehad605/my-rig $HOME\my-rig
cd $HOME\my-rig
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1                  # Full restore (auto-resumes; multi-run drift check)
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Minimal         # Skip Android Studio, LibreOffice, OBS
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Gaming          # Include optional Gamer Setup (Steam, Heroic, Ludusavi)
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Check           # Read-only drift & status audit
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -Demo            # Preview the live TUI dashboard safely
powershell -ExecutionPolicy Bypass -File .\windows\bootstrap.ps1 -HardenPrivacy   # Also disable telemetry, Ad ID & background UWP bloat
```

What `windows/bootstrap.ps1` sets up automatically (sharing the exact same Brave policies & configs as Linux):
- **Curated Apps (`winget` with fast `wininet` downloader):** Windows Terminal, PowerShell 7, Git, `gh`, `fzf`, `rg`, `zoxide`, `bat`, `eza`, `uv`, Node LTS, Go, Rust, JDK 21, ADB, `scrcpy`, Brave, Zen, Obsidian, KeePassXC, Anki, VLC, `yt-dlp`, qBittorrent, LocalSend, KDE Connect, ProtonVPN, VS Code (+ Android Studio, LibreOffice, OBS unless `-Minimal`; + Steam, Heroic, Ludusavi if `-Gaming`).
- **Brave Browser (Single Source of Truth):** Applies `debloat-performance.json` & `extensions.json` to `HKLM:\SOFTWARE\Policies\BraveSoftware\Brave`, clones your 4 personal GitHub extensions, and merges sanitized UI/adblock defaults (`brave-profile-defaults.json`).
- **Power & Battery:** Disables CPU Turbo Boost on battery (`powercfg PERFBOOSTMODE=0` on DC, enabled on AC).
- **Runtime Sharing:** Copies `.gradle/gradle.properties` (no duplicate JDK downloads) and sets `UV_PYTHON_PREFERENCE=system`.
- **Live Autocomplete Shell (`windows/profile.ps1`):** `PSReadLine` `ListView` live history dropdown as you type + `Ctrl+↑/↓` history stepping + `zoxide`.
- **Weekly Safe Auto-Cleaner (`windows/clean-system.ps1`):** Registers AC-only Sunday task `DotfilesWeeklyClean` (`clean-preview`, `clean-system`).
- **Privacy & Permissions Monitor (`windows/privacy-permissions.ps1`):** Audits Camera/Mic/Location/Startup/Telemetry (`privacy-audit`, `privacy-harden`, `-Revert`).
- **Runtime Duplicate Auditor (`windows/runtime-audit.ps1`):** Interactive duplicate JDK/Python/Node/Gradle cleanup (`runtime-audit`).
- **Wallpapers:** Clones `aesthetic-wallpapers` (static images only, excluding GIFs) into `Pictures\Wallpapers\aesthetic-wallpapers` in parallel with GitHub extensions.

---

## Daily Commands & Shortcuts

### Wallpaper, Clipboard, Screenshots & Terminal UX
- **`Alt + L`** (or `wallpicker`) — Open COSMIC WallPicker (parallelogram / M3 carousel, `Tab` swaps folders, type anywhere to search, `←/→` navigate, `Enter` applies with circular ripple + full Matugen theme across COSMIC, MoreWaita folders, GTK, Kitty, Rofi, VS Code; `Ctrl+U` runs the hardware-agnostic adaptive upscaler — auto-selects `realesrgan-x4plus` on high-end ≥8 GB dGPUs, fast `realesr-animevideov3` on mid dGPUs/battery/iGPUs, or CPU Lanczos fallback when no Vulkan GPU is present — replacing low-res originals for both static images and animated GIFs/WebPs with live progress & preview playback; `D` opens the Filter & Batch-Delete Manager with Folder/Type/Size/Width/Height filters & Ctrl/Shift multi-select).
- **`Super + V`** (or `cosmic-clip`) — Open true Wayland layer-shell Material 3 Clipboard Popup (live wallpaper Cairo art header, backed by `wl-clip-persist` + `cliphist`, full-text fuzzy search, split preview, `Enter` auto-pastes via `ydotool`, `Shift+Enter` terminal paste, `Ctrl+Enter` copy-only, `Alt+1..9` quick paste, `Tab` filter, `Ctrl+P` pin, `Del` delete).
- **`Print`** / **`Super + Print`** — Instant Flameshot area / monitor screenshot (`cosmic-screenshot-wrap` pipes single-MIME raw PNG to `wl-copy` in ~15 ms with zero clipboard stall and saves to `Screenshots/`).
- **Kitty / Zsh Live Autocomplete** — Typing immediately shows a crisp green `fzf-tab`-styled history dropdown (`↓`/`↑`/`Tab` navigate, `Ctrl+↑`/`Ctrl+↓` step backward/forward through full chronological history, `Ctrl+R` opens full fuzzy `fzf` history).
- `theme-sync <image>` — Re-run full Matugen theme sync manually on any image (uses native Android Material You `matugen` extraction + auto Silver/Charcoal detection, and shows all 4 native extracted Material You swatch dots in `Alt + L` for optional 1-click / `Alt+1..4` overrides; or force anytime with `theme-silver`, `theme-charcoal`, `theme-auto`, `--index 0..3`, or via the `Theme` button).

### Refresh Rate (Independent AC + Wi-Fi List)
- **Rules:** Battery = `60 Hz` | AC + home Wi-Fi = `60 Hz` | AC + other Wi-Fi = `144 Hz`
- `add-wifi` — Add current Wi-Fi as home (60 Hz) & switch immediately
- `remove-wifi "<SSID>"` — Remove Wi-Fi from 60 Hz list
- `refresh-status` — Show current Hz, power, Wi-Fi & 60 Hz list
- `hz60` / `hz144` — Force 60 Hz or 144 Hz right now

### Intel CPU Turbo Boost (Independent AC + Wi-Fi List)
- **Rules:** Battery = **always OFF** | AC + CPU home Wi-Fi = **OFF** | AC + other Wi-Fi = **ON**
- `add-wifi-cpu` — Add current Wi-Fi as CPU low-power (Turbo OFF) & apply immediately
- `remove-wifi-cpu "<SSID>"` — Remove Wi-Fi from Turbo-OFF list
- `turbo` / `turbo-status` — Show Turbo state, power, Wi-Fi & Turbo-OFF list
- `turbo-on` / `turbo-off` — Force Turbo ON or OFF right now (no sudo)

### Recording Studio (OBS Studio + Quick Side Tools)
Run `obs-setup` anytime (auto-run by `bootstrap.sh`) to apply the portable, hardware-agnostic **`Studio_HQ_Small`** profile & **`Studio_Easy`** beginner scene collection:
- **Highest Quality / Smallest Size:** Hardware **Intel QuickSync VA-API HEVC (H.265) CQP 22** (auto-falls back to NVENC HEVC / H.264 / x264 on other hardware) inside **crash-proof Hybrid MP4** (`1080p60`, ~15–35 MB/min, 0 W NVIDIA wake on hybrid laptops).
- **3-Track Smart Audio (`libfdk_aac` 160 kbps):** Track 1 = **Combined Mix** (plays both Desktop + Mic immediately on YouTube/Discord/VLC), Track 2 = Desktop Only, Track 3 = Mic Only — plus pre-configured **Studio Mic Filter Chain** (RNNoise AI noise suppression, Noise Gate, Compressor, `-2 dB` Safety Limiter).
- **4 Beginner Scenes:** `1. Full Screen` · `2. Single Window` · `3. Game Capture` (`obs-vkcapture` + optional per-app PipeWire audio) · `4. Screen + Webcam` (webcam hidden by default until you click its eye icon).
- **Global Hotkeys:** **`F9`** Start/Stop Recording · **`F10`** Pause/Resume · **`F8`** Save last 60s Instant Replay · **`Ctrl+Shift+M`** Mute/Unmute Mic.
- **Recordings Storage:** Saved to `~/Shared_Storage/Videos/Recordings` (symlinked at `~/Videos/Recordings`).
- **Quick Side Commands:** `rec-quick` / `rec-stop` (ultra-light `<1%` CPU `gpu-screen-recorder` HEVC VFR clip without opening OBS) · `rec-trim <file> <start> [end]` (0.1s lossless trim) · `rec-shrink <file> [target_MB]` (hardware HEVC shrink for 10 MB Discord/WhatsApp) · `rec-open` / `rec-list`.

### Optional Gamer Setup (`install-gaming.sh` / `--gaming`)
Asked automatically on first run of `bootstrap.sh` (or run `~/my-rig/install-gaming.sh` anytime):
- **Stack:** `cachyos-gaming-meta` (`proton-cachyos-slr`, `wine-cachyos-opt`, `umu-launcher`, `winetricks`, `protontricks`, 32/64-bit Vulkan & audio libs), `steam`, `heroic-games-launcher` (Epic/GOG/Amazon), `faugus-launcher` (minimalist runner for standalone `.exe` games), `gamescope` (FSR upscaling & Wayland fullscreen fix), `mangohud` + `lib32-mangohud`, `protonup-qt`, `ludusavi-bin`, plus `/etc/sysctl.d/99-gaming.conf` (`vm.max_map_count=2147483642`).
- **Launch wrapper (`game-auto-gpu`):** Put `game-auto-gpu %command%` (or `MANGOHUD=1 game-auto-gpu %command%`) in Steam / Heroic / Faugus launch options — auto-offloads OpenGL + Vulkan/DXVK to NVIDIA GTX 1650 in hybrid mode, enables NVAPI, and chains CachyOS `game-performance`.
- **MangoHud:** Ultra-compact single-row horizontal HUD at top-left (`FPS + 1% Low`, `ms`, `GPU % / °C / VRAM`, `CPU % / °C`, `RAM`) — press **`RightShift + F12`** to toggle on/off.
- **Ludusavi (`ludusavi-configure`):** Dark theme, `zstd` compressed backups (3 snapshots, store screenshots excluded) saved to `~/Shared_Storage/000-backup/ludusavi`, auto-scanning Steam, Heroic, and `~/Shared_Storage/Games`.

### GPU, Touchpad, Battery & Auto-Maintenance
- `integrated` / `hybrid` / `dedicated` / `gpu-status` — EnvyControl GPU mode switching & RTD3 status
- `touchpad-auto` / `touchpad-off` / `touchpad-on` — Native COSMIC touchpad control (`DisabledOnExternalMouse` by default)
- `asusctl battery limit 80` — Battery charge cap (already set to 80%)
- `audio-status` / `audio-dual-on` / `audio-dual-off` / `audio-route <app> <sink>` — PipeWire CLI audio control (plus visual `qpwgraph` patchbay & `pwvucontrol` mixer)
- `clean-system` / `clean-preview` — Run (or dry-run) the safe cache cleaner manually; runs automatically every week via `cosmic-clean-user.timer` + `paccache.timer` + `btrfs-dedup.timer` (AC-only)
- `runtime-audit` — Interactive check for duplicate JDK/Node/Python/Rust/CLI versions (choose keep vs remove)
- `system-explain` (`--full`) — Self-documenting live status & troubleshooting dump for you or any future AI (full docs in `SYSTEM_NOTES.md`)
