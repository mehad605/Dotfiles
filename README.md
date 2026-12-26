# my-rig — Personal Owner's Manual & Cross-Platform Setup Engine

Your single source of truth for **everything** installed, tuned, and automated on your **CachyOS + COSMIC** laptop, **Universal Linux** (`--universal`), and **Windows 10/11** (`windows/`). Everything on Linux is GNU Stow-managed (`~`) with mirrored `/etc/` templates (`system/etc/`).

- **Deep technical WHY/HOW manifest (for troubleshooting):** [SYSTEM_NOTES.md](SYSTEM_NOTES.md) (or run `system-explain --full`)
- **Instructions for AI agents deploying this repo onto any machine:** [AGENTS.md](AGENTS.md)

---

## Quick Lookup — What Do I Press or Type?

| I want to… | Press / Type |
|---|---|
| **Change wallpaper / theme color** | **`Alt + L`** (click any of the 4 color dots to apply instantly + remember it) |
| **Upscale a low-res wallpaper / GIF** | Highlight it in `Alt + L` → press **`Ctrl + U`** (replaces low-res original) |
| **Filter & bulk-delete wallpapers** | Press **`D`** inside `Alt + L` (filter by folder/size/width/height → `Ctrl`/`Shift` select → `D`) |
| **Voice-to-Text anywhere (Parakeet V3 + AI prompts)** | **`Alt + Space`** to start, **`Alt + Space`** again to stop & auto-paste (`handy` opens settings) |
| **Open clipboard history & auto-paste** | **`Super + V`** (`Enter` pastes, `Shift+Enter` pastes in terminal, `Alt+1..9` quick paste) |
| **Take a screenshot (copy + save, zero popups)** | **`Print`** (area on cursor monitor) · **`Super+Print`** (full cursor monitor) · **`Alt+Print`** (all monitors) |
| **Record screen quickly (no OBS)** | `rec-quick` (stop with `Ctrl+C` or `rec-stop`) |
| **Record with OBS Studio** | Open **OBS** → pick Scene `1`–`4` → **`F9`** Start/Stop · **`F10`** Pause · **`F8`** Save last 60s |
| **Mute mic in OBS** | **`Ctrl + Shift + M`** |
| **Trim a recording (0.1s, lossless)** | `rec-trim <file.mp4> 00:05 01:20` |
| **Shrink a recording for Discord/WhatsApp** | `rec-shrink <file.mp4> 9.5` |
| **Open Recordings folder** | `rec-open` (or `rec-list` in terminal) |
| **Play audio on wired + Bluetooth at once** | `audio-dual-on` / `audio-dual-off` (or visual patchbay: `qpwgraph`) |
| **Mark current Wi-Fi as Home (save power on AC)** | `add-wifi` (60 Hz) and/or `add-wifi-cpu` (Turbo OFF) — independent lists |
| **Force 60 Hz / 144 Hz or Turbo ON / OFF** | `hz60` / `hz144` · `turbo-on` / `turbo-off` · `refresh-status` · `turbo` |
| **Check GPU mode / switch Hybrid / Integrated** | `gpu-status` · `hybrid` · `integrated` · `dedicated` |
| **Toggle Gaming FPS HUD (MangoHud)** | **`RightShift + F12`** |
| **Free disk space safely / check duplicates** | `clean-preview` · `clean-system` · `runtime-audit` |
| **Update / check / re-link `my-rig`** | `rig-update` · `rig-check` · `rig-sync` · `rig-gaming` |
| **Dump full live system state for troubleshooting** | `system-explain --full` |

---

## 1. Fresh Machine Restore (Literally One Line)

### Linux (CachyOS + COSMIC, or any Linux)
```bash
git clone https://github.com/mehad605/my-rig ~/my-rig && ~/my-rig/bootstrap.sh
```
That single line handles everything: live progress TUI, fastest mirrors, apps, Stow configs, `/etc/` tweaks, Brave, OBS, wallpapers, and asks once if you want the Gaming setup. If interrupted, just run `rig-update` to resume right where it left off.

<details>
<summary>Optional Linux flags & 1-word maintenance aliases (click to expand)</summary>

| Command | What it does |
|---|---|
| `rig-update` | Re-run bootstrap (checks for uninstalled apps or changed configs only) |
| `rig-check` | Read-only drift audit (shows what changed without touching anything) |
| `rig-sync` | Re-link home dotfiles only (`stow --restow`) |
| `rig-gaming` | Install/configure the optional Gaming stack anytime |
| `~/my-rig/bootstrap.sh --universal` | Any Linux distro / any DE or WM (skips COSMIC-only files) |
| `~/my-rig/bootstrap.sh --minimal` | Skip heavy apps (Android Studio, Flutter, LM Studio, LibreOffice, OBS) |
| `~/my-rig/bootstrap.sh --gaming` | Include Gamer Setup without prompting (`--no-gaming` to skip) |
| `~/my-rig/bootstrap.sh --demo` | Preview the live TUI dashboard safely (no changes) |
| `~/my-rig/bootstrap.sh --no-tui` | Plain scrolling text output instead of TUI |
| `~/my-rig/bootstrap.sh --reset-state` | Clear saved resume checkpoint and start from step 1 |

</details>

<details>
<summary>What Linux restore sets up automatically (click to expand)</summary>

- **Packages:** `stow`, `awww`, `matugen`, `papirus-icon-theme`, `python-pyqt6`, `python-pillow`, `qt6-wayland`, `kitty`, `rofi`, `cliphist`, `wl-clipboard`, `wl-clip-persist`, `ydotool`, `gtk-layer-shell`, `flameshot`, `qpwgraph`, `pwvucontrol`, `powertop`, `thermald`, `networkmanager`, `upower`, `eza`, `bat`, `fzf`, `ripgrep`, `zoxide`, `jq`, `imagemagick`, `rate-mirrors`, `profile-sync-daemon`, `micro`, `asusctl`, `envycontrol`, `brave-bin`, `zen-browser-bin`, `obs-studio-browser`, `obs-vkcapture`, `obs-pipewire-audio-capture`, `gpu-screen-recorder`, `android-tools`, `scrcpy`, and more.
- **Parallel Asset Downloads:** `MoreWaita` icons, `realesrgan-ncnn-vulkan`, static-only `aesthetic-wallpapers` (GIFs skipped), and your 4 GitHub Brave extensions.
- **System `/etc/` Tweaks (`system/etc/`):** `powertop` + USB mouse autosuspend exemption, non-sudo Intel Turbo (`intel-turbo.conf`), RAPL power stats, Hybrid NVIDIA RTD3 ~0 W sleep, HDMI DDC brightness, ASUS 80% charge cap + `LowPower`/`Performance`, Brave debloat/Energy Saver/14 Web Store extensions policies.
- **App Auto-Config:** `brave-apply-config` (VA-API, GTK dark, vertical tabs, Shields lists, 4 GitHub extensions) and `obs-setup` (`Studio_HQ_Small` + `Studio_Easy`).
- **Services:** `powertop`, `thermald`, `asusd`, `paccache.timer`, `btrfs-dedup.timer`, `nvidia-suspend/resume/hibernate`, `cosmic-auto-refresh`, `cosmic-auto-turbo`, `cosmic-clean-user.timer`, `wl-clip-persist`, `cliphist-*`, `ydotool`, `psd`, `awww-daemon`.

</details>

**After a fresh Linux install (only 2 things left for you):**
1. When connected to your **home Wi-Fi**, run `add-wifi` (60 Hz) and/or `add-wifi-cpu` (Turbo OFF) once.
2. Check `gpu-status` — if not in Hybrid RTD3 yet, run `hybrid` and reboot once.

---

### Windows 10/11 (Literally One Line in Admin PowerShell)
```powershell
git clone https://github.com/mehad605/my-rig $HOME\my-rig; powershell -EP Bypass -File $HOME\my-rig\windows\bootstrap.ps1
```
Sets up your curated `winget` apps (fast `wininet`), identical Brave policies/extensions/defaults, CPU Turbo OFF on battery, shared Gradle/Python runtimes, live PowerShell autocomplete (`windows/profile.ps1`), weekly AC-only cleaner, privacy audit, runtime dedup, and static `aesthetic-wallpapers`.

<details>
<summary>Optional Windows flags (click to expand)</summary>

Add any flag to the end of `bootstrap.ps1`: `-Minimal` · `-Gaming` · `-Check` · `-Demo` · `-HardenPrivacy`

</details>

---

## 2. Recording Studio — "Me-Proof" Step-by-Step Guide

Everything is pre-configured for **highest visual crispness at the smallest file size**, with **zero fiddling required**.

### Where Do My Recordings Go?
- Always saved to **`~/Shared_Storage/Videos/Recordings`** (or `~/Videos/Recordings` on machines without `Shared_Storage`).
- Named cleanly without spaces: `2026-12-26_20-15-00.mp4` (OBS) or `Quick_2026-12-26_20-15-00.mp4` (`rec-quick`).
- Run **`rec-open`** to open the folder in Files, or **`rec-list`** to see recent clips + sizes in terminal.

### Option A — Ultra-Fast 10-Second Clip (Don't Even Open OBS)
Need a quick bug report, tutorial snippet, or demo?
1. Run **`rec-quick`** in terminal (or `rec-quick --no-mic` if you don't want your mic recorded).
2. Pick your screen or window in the popup — it starts recording immediately in **Hardware HEVC VFR** (`<1%` CPU, tiny file size, both Desktop + Mic audio).
3. Press **`Ctrl + C`** (or run **`rec-stop`** from another terminal) to finish — it prints the exact file path and size.

### Option B — Full Recording Studio (OBS Studio)
Just open **OBS Studio**. Profile **`Studio_HQ_Small`** and Scene Collection **`Studio_Easy`** are already active:

#### Step 1: Pick One of the 4 Scenes (Bottom-Left Box)
| Scene | When to Use It |
|---|---|
| **`1. Full Screen`** | Recording your entire desktop, browser, coding, or tutorials |
| **`2. Single Window`** | Recording **only one app window** (hides notifications & everything else) |
| **`3. Game Capture`** | Recording Vulkan/OpenGL games at max FPS (`obs-vkcapture`) + optional single-app audio |
| **`4. Screen + Webcam`** | Full screen with a neatly sized bottom-right facecam (**camera is OFF by default** — click the eye icon next to `Webcam` when you want it on) |

#### Step 2: Hit Record (Hotkeys Work Even When OBS Is Minimized!)
- **`F9`** — Start / Stop Recording
- **`F10`** — Pause / Resume Recording
- **`F8`** — Save **Instant Replay** (last 60 seconds! Click *Start Replay Buffer* before gaming/working; uses RAM only, zero disk wear until you press `F8`)
- **`Ctrl + Shift + M`** — Mute / Unmute Microphone

#### Why Your OBS Files Look Crisp & Stay Small (Under the Hood)
- **Hardware HEVC (H.265) CQP 22 (`1080p60`):** Uses **Intel QuickSync VA-API** on hybrid laptops (`hevc_ffmpeg_vaapi_tex`, ~15–35 MB/min on desktop — ~50% smaller than H.264 — and **0 W NVIDIA wake**, so it even works on battery!). On other hardware, `obs-setup` auto-selects NVENC HEVC → VA-API H.264 → x264.
- **Crash-Proof Hybrid MP4:** If your laptop crashes or loses power mid-recording, the `.mp4` is **still playable** — yet it uploads directly to Discord, YouTube, WhatsApp, VLC, and editors with zero converting.
- **3-Track Smart Audio (`libfdk_aac` 160 kbps):**
  - **Track 1 (Combined Mix):** Desktop + Mic mixed together → **just upload or play it directly anywhere and both voices & sound work immediately.**
  - **Track 2 (Desktop Only)** & **Track 3 (Mic Only):** Kept separate inside the same `.mp4` in case you ever edit it later and want to lower game volume without touching your voice.
- **Studio Mic Filter Chain (Pre-Applied on `Microphone (Studio)`):**
  1. **AI Noise Removal (`RNNoise`)** — kills laptop fan noise, keyboard clacks, and room hum live.
  2. **Noise Gate** — silences background between sentences.
  3. **Voice Compressor** — evens out quiet and loud speech.
  4. **Safety Limiter (`-2 dB`)** — stops audio clipping/distortion completely.

#### Step 3: Trim or Shrink in One Second (No Heavy Video Editor Needed)
```bash
rec-trim video.mp4 00:05 01:20   # Instant 0.1s LOSSLESS cut (keeps 00:05 -> 01:20, zero quality loss)
rec-shrink video.mp4 9.5         # Hardware HEVC shrink to fit under 10 MB for free Discord / WhatsApp!
rec-shrink video.mp4             # General high-efficiency HEVC shrink (CQP 26)
```

#### Quick Troubleshooting (OBS)
- **First time clicking Scene 1 or 2 and preview is black?** Double-click `Full Screen (PipeWire)` (or `Single Window`) in Sources → click **Select Screen / Window** once. COSMIC remembers it after that.
- **Want to capture a game cleanly in Scene 3?** Set the game's launch option to `obs-gamecapture game-auto-gpu %command%`.
- **Want to record ONLY one app's audio (e.g., game only, no Discord)?** In Scene 3, mute `Desktop Audio`, unmute `Single App Audio (Optional)`, double-click it, and pick your app.
- **Accidentally messed up OBS settings?** Run **`obs-setup`** in terminal to restore the clean `Studio_HQ_Small` + `Studio_Easy` setup instantly (`obs-setup --status` shows your active encoder & folder).

---

## 3. Wallpapers & Material You Theming (`Alt + L`)

- **Open Picker:** Press **`Alt + L`** (or run `wallpicker`). Pressing `Alt + L` again closes it cleanly.
- **Remembers Your Spot:** Automatically reopens in the exact folder (`All` or a specific folder) and centers on your active wallpaper (works for static images, GIFs, and animated WebPs).
- **Switch Folders:** Click **`Folder: <name> ▾`** for a dropdown menu with counts, or press **`Tab` / `Shift+Tab`**.
- **Search:** Just start typing anywhere (or press `/` first if your search starts with `d`).
- **Apply & Theme Sync:**
  - Press **`Enter`** (or click a card) to apply with a circular ripple (`awww`) + automatic native Android Material You (`matugen`) theming across **COSMIC**, **MoreWaita 3D folders**, **GTK**, **Kitty**, **Rofi**, and **VS Code**.
  - **4 Live Color Swatch Dots (Bottom Bar):** Shows all 4 native extracted Material You colors for the focused wallpaper. **Dot 1 (`Auto`)** is selected by default; **single-click any dot** (or press **`Alt+1..4`**) to apply immediately with that color **and remember it** (`~/.config/cosmic-wallpicker/wallpaper_colors.json`). Next time you pick that wallpaper, your chosen color auto-applies in O(1) time! Click Dot 1 (`Auto`) again to clear the override.
  - **Silver / Charcoal / Off Modes:** Monochrome & muted wallpapers automatically choose Silver (`scheme-monochrome`) or Charcoal (`scheme-neutral`) with brushed-silver 3D folders. Override anytime via the `Theme` pill or `theme-silver`, `theme-charcoal`, `theme-auto`, `theme-sync <image> [--index 0..3]`.
- **Hardware-Agnostic Upscaler (`Ctrl + U` or `Upscale 4K`):**
  - Auto-detects your GPU/VRAM/battery: **High-end dGPU (≥8 GB on AC)** → `realesrgan-x4plus` (max photo detail) · **Mid dGPU (GTX 1650) / Battery** → `realesr-animevideov3` (~4s, ~0 idle battery) · **iGPU-only** → desktop-safe `-t 200` · **CPU-only / VM** → fast Pillow Lanczos fallback.
  - Handles **both static images (→ 4K WebP) and animated GIFs (→ HD animated WebP with live progress & playback)**, skips images already crisp, migrates remembered colors, and safely deletes the low-res original after verification.
- **Filter & Batch-Delete Manager (`D`):**
  - Press **`D`** in WallPicker to filter by any combination of **Folder**, **Static / Animated**, **Min/Max Size (MB)**, **Min/Max Width**, **Min/Max Height**, and **Sort**.
  - Multi-select like a file browser (**Click**, **`Ctrl+Click`**, **`Shift+Click`**, **`Ctrl+A`**), then press **`D`** / **`Del`** → confirm in the safety popup to delete & refresh the carousel.

---

## 4. Voice-to-Text (`Alt + Space`), Clipboard, Screenshots & Terminal UX

- **System-Wide Voice Dictation (`Alt + Space` — Handy):**
  - Press **`Alt + Space`** anywhere (Brave, Kitty, Obsidian, Discord, VS Code) to start recording, and **`Alt + Space`** again to stop, transcribe locally on CPU (0 W GTX 1650 wake!), and auto-paste via `ydotool` (`Shift+Insert`, works in terminals & GUI apps).
  - **Swap Speech Models Anytime:** Open **`handy`** (or click tray icon) → **Models** → 1-click download/switch between **Parakeet V3**, **Parakeet V2**, **Whisper**, **Moonshine**, etc. Auto-unloads from RAM after 5 min idle (**0% idle CPU / ~25 MB idle RAM**).
  - **Optional Multi-Prompt AI Rewrite (ChatGPT / Gemini / Groq / Ollama):** Open **`handy`** → **Post Processing** → turn ON, pick **OpenAI (ChatGPT)** or **Google Gemini** (`https://generativelanguage.googleapis.com/v1beta/openai`), paste your API key once, and switch anytime between your 5 pre-loaded system prompts (*Clean Dictation*, *Concise Chat*, *Coding / AI Prompt*, *Professional Email*, *Bullet Points*) or add your own!
  - Re-apply defaults anytime with `handy-setup` (or update binary with `handy-setup --install`).
- **Clipboard Popup (`Super + V` / `cosmic-clip`):** True Wayland layer-shell Material 3 popup with live wallpaper art header (`wl-clip-persist` + `cliphist`).
  - **`Enter`** = auto-paste (`ydotool`) · **`Shift+Enter`** = terminal paste (`Ctrl+Shift+V`) · **`Ctrl+Enter`** = copy only · **`Alt+1..9`** = quick paste · **`Tab`** = filter · **`Ctrl+P`** = pin · **`Del`** = delete.
- **Screenshots (`Print` / `Super + Print` / `Alt + Print` — Zero Monitor-Picker Popups, All Editable):**
  - Automatic mouse-cursor monitor detection (`cosmic-screenshot-wrap`, single-MIME `wl-copy --type image/png` ~15 ms, auto-saves to `Screenshots/`):
    - **`Print`** — Opens **Flameshot** directly on whichever monitor your mouse cursor is on (drag box + edit; **`Enter`** copies & saves; **`Esc`** cancels).
    - **`Super + Print`** — Opens **Flameshot** directly on your cursor's monitor with the **entire monitor pre-selected** (edit if you want, or just hit **`Enter`**).
    - **`Alt + Print`** — Captures **both / all monitors at once** into the Flameshot-style dual-monitor editor (arrow/box/pen/highlight/blur/crop; **`Enter`** copies & saves; **`Esc`** cancels).
- **Kitty / Zsh Live Autocomplete:** Typing shows a clean green live history dropdown (`↓`/`↑`/`Tab` navigate, **`Ctrl+↑`/`Ctrl+↓`** step through full chronological history, **`Ctrl+R`** opens full fuzzy `fzf` history).

---

## 5. Battery, Power, Refresh Rate, CPU Turbo & GPU

### What Happens Automatically When You Unplug vs. Plug In
| Subsystem | On Battery | On AC (Non-Home Wi-Fi) | On AC (Home Wi-Fi List) |
|---|---|---|---|
| **Display Refresh Rate** | **`60 Hz`** | **`144 Hz`** | **`60 Hz`** (if in `add-wifi` list) |
| **Intel CPU Turbo Boost** | **Always OFF** (`≤2.3 GHz`) | **ON** (`up to 4.5 GHz`) | **OFF** (if in `add-wifi-cpu` list) |
| **ASUS / ACPI Profile** | **`LowPower`** (`EPP=power`) | **`Performance`** (`EPP=performance`) | `Performance` |
| **NVIDIA GTX 1650** | **`suspended` (~0 W)** *(HDMI unplugged)* | Active if HDMI/game uses it; else `suspended` | Same |
| **Battery Charge Limit** | — | Stops charging at **`80%`** (`asusd`) | Stops at **`80%`** |
| **Weekly Auto-Cleaner** | **Skipped on battery** | Runs weekly on AC only | Runs weekly on AC only |

### Power & Hardware Commands
- **Refresh Rate (independent Wi-Fi list):** `add-wifi` · `remove-wifi "<SSID>"` · `refresh-status` · `hz60` · `hz144`
- **Intel CPU Turbo (independent Wi-Fi list, no sudo):** `add-wifi-cpu` · `remove-wifi-cpu "<SSID>"` · `turbo` / `turbo-status` · `turbo-on` · `turbo-off`
- **GPU Mode (EnvyControl + RTD3):** `gpu-status` · `hybrid` · `integrated` · `dedicated`
- **Touchpad:** `touchpad-auto` (`DisabledOnExternalMouse`, default) · `touchpad-off` · `touchpad-on`

---

## 6. Audio Control (Dual Output & Per-App Routing)

- **`audio-status`** — Show active audio outputs & running app streams
- **`audio-dual-on`** / **`audio-dual-off`** — Send the exact same audio to wired earphones + Bluetooth earbuds simultaneously (zero extra packages, pure PipeWire combine sink)
- **`audio-route <app> <sink>`** — Send one app (e.g. Spotify) to one output and another app (e.g. game) to another
- **Visual Tools:** Open **`qpwgraph`** (visual cable patchbay) or **`pwvucontrol`** (modern PipeWire mixer)

---

## 7. Optional Gaming Setup (`--gaming` / `install-gaming.sh`)

Prompted once on first `bootstrap.sh` run (or run `~/my-rig/install-gaming.sh` anytime):
- **Installed Stack:** `cachyos-gaming-meta` (`proton-cachyos-slr`, `wine-cachyos-opt`, `umu-launcher`, `winetricks`, `protontricks`, 32/64-bit Vulkan & audio libs), `steam`, `heroic-games-launcher`, `faugus-launcher` (minimalist runner for standalone `.exe` games), `gamescope`, `mangohud` + `lib32-mangohud`, `protonup-qt`, `ludusavi-bin`, and `/etc/sysctl.d/99-gaming.conf` (`vm.max_map_count=2147483642`).
- **Steam / Heroic / Faugus Launch Options:**
  - Normal gaming on GTX 1650: `game-auto-gpu %command%`
  - With FPS/Temp HUD: `MANGOHUD=1 game-auto-gpu %command%`
  - With OBS Game Capture: `obs-gamecapture game-auto-gpu %command%`
- **MangoHud:** Ultra-compact single-row top-left HUD (`FPS + 1% Low`, `ms`, `GPU % / °C / VRAM`, `CPU % / °C`, `RAM`) — toggle anytime with **`RightShift + F12`**.
- **Game Save Backups (`ludusavi-configure`):** Dark theme, `zstd` compressed (3 snapshots, store screenshots excluded) saved to `~/Shared_Storage/000-backup/ludusavi`.

---

## 8. Browser, Maintenance & Self-Diagnostics

- **Brave Browser:** Run `brave-apply-config` anytime to re-sync your 4 GitHub extensions, VA-API flags, and sanitized UI defaults (managed policies in `/etc/brave/policies/managed/` keep bloat off and 14 Web Store extensions synced automatically).
- **Safe Weekly Cleaner:** Runs automatically on AC every week (`cosmic-clean-user.timer`, `paccache.timer`, `btrfs-dedup.timer`). Run **`clean-preview`** (dry-run) or **`clean-system`** manually anytime.
- **Shared Runtimes & Duplicate Auditor:** Gradle & `uv` share system JDK/Python automatically; run **`runtime-audit`** anytime to inspect/remove duplicate JDK/Node/Python/CLI copies interactively.
- **Self-Documenting Diagnostics:** If anything ever behaves unexpectedly, run **`system-explain --full`** (or point any AI to [SYSTEM_NOTES.md](SYSTEM_NOTES.md) / [AGENTS.md](AGENTS.md)) for an instant live health dump and the full rationale behind every tweak.
