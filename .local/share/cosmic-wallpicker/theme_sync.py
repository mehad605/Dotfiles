#!/usr/bin/env python3
"""
COSMIC WallPicker — Full-Desktop Material You (Matugen) Theme Synchronizer.
Generates a complete Material 3 tonal palette via `matugen` (~30 ms, 0% idle cost)
and live-applies it across:
  - COSMIC Desktop v2 (full tinted surfaces, containers, accents, borders, palette)
  - COSMIC Dynamic Icon Theme (Universe - Red / Orange / Green / Blue)
  - GTK3 / GTK4 (via cosmic-settings-daemon + gentle gsettings reload)
  - Kitty Terminal (current-theme.conf + SIGUSR1 live reload)
  - Rofi Launcher (matugen-colors.rasi + matugen.rasi)
  - VS Code (workbench.colorCustomizations in settings.json — instant live reload)
  - Firefox / Zen Browser (pywal-compatible colors.json + pywalfox update if installed)
  - COSMIC WallPicker UI (palette.json)
"""

import colorsys
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

COSMIC_THEME_DARK_V2 = Path.home() / ".config/cosmic/com.system76.CosmicTheme.Dark/v2"
COSMIC_THEME_BUILDER_V2 = Path.home() / ".config/cosmic/com.system76.CosmicTheme.Dark.Builder/v2"
COSMIC_BUNDLE_THEME_V2 = Path.home() / ".config/cosmic/com.system76.CosmicThemeBundle.custom-dark.Theme/v2"
COSMIC_BUNDLE_BUILDER_V2 = Path.home() / ".config/cosmic/com.system76.CosmicThemeBundle.custom-dark.Builder/v2"
COSMIC_TK_V1 = Path.home() / ".config/cosmic/com.system76.CosmicTk/v1"

KITTY_THEME_FILE = Path.home() / ".config/kitty/current-theme.conf"
ROFI_DIR = Path.home() / ".config/rofi"
ROFI_THEMES_DIR = ROFI_DIR / "themes"
VSCODE_SETTINGS = Path.home() / ".config/Code/User/settings.json"
WAL_COLORS_JSON = Path.home() / ".cache/wal/colors.json"
WALLPICKER_PALETTE_JSON = Path.home() / ".cache/cosmic-wallpicker/palette.json"


def _atomic_write(p: Path, data: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, p)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _hex_to_rgb(h: str) -> Tuple[float, float, float]:
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(round(r * 255)))),
        max(0, min(255, int(round(g * 255)))),
        max(0, min(255, int(round(b * 255)))),
    )


def _rgba(hex6: str, alpha: float = 1.0) -> str:
    h = hex6.lstrip("#")[:6].upper()
    ai = max(0, min(255, int(round(alpha * 255))))
    return f"#{h}{ai:02X}"


def _mix(hex_a: str, hex_b: str, t: float) -> str:
    ra, ga, ba = _hex_to_rgb(hex_a)
    rb, gb, bb = _hex_to_rgb(hex_b)
    return _rgb_to_hex(ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t)


def _ensure_static_image(image_path: str) -> Tuple[str, Optional[str]]:
    """Matugen handles PNG/JPG/WebP; for animated GIFs extract frame 0 to a temp PNG."""
    if image_path.lower().endswith(".gif"):
        fd, tmp = tempfile.mkstemp(suffix=".png", prefix="matugen_f0_")
        os.close(fd)
        with Image.open(image_path) as im:
            im.seek(0)
            im.convert("RGB").save(tmp, "PNG")
        return tmp, tmp
    return image_path, None


SCHEME_ALIASES = {
    "silver": "scheme-monochrome",
    "mono": "scheme-monochrome",
    "monochrome": "scheme-monochrome",
    "charcoal": "scheme-neutral",
    "neutral": "scheme-neutral",
    "vibrant": "scheme-vibrant",
    "tonal": "scheme-tonal-spot",
}


def _iter_rgb_pixels(rgb_im: Image.Image):
    return rgb_im.get_flattened_data() if hasattr(rgb_im, "get_flattened_data") else rgb_im.getdata()


def detect_matugen_scheme(image_path: str) -> str:
    """Detect monochrome/silver/charcoal wallpapers (~3ms) so B&W images stay crisp silver/charcoal."""
    try:
        with Image.open(image_path) as im:
            im.seek(0)
            rgb = im.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
            sats = []
            for r, g, b in _iter_rgb_pixels(rgb):
                _, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                if v > 0.08:
                    sats.append(s)
        if not sats:
            return "scheme-monochrome"
        sats.sort()
        mean_sat = sum(sats) / len(sats)
        p90_sat = sats[int(len(sats) * 0.90)]
        if mean_sat < 0.14 and p90_sat < 0.28:
            return "scheme-monochrome"
        if mean_sat < 0.22 and p90_sat < 0.38:
            return "scheme-neutral"
    except Exception:
        pass
    return "scheme-tonal-spot"


def extract_focal_swatches(image_path: str, count: int = 4) -> List[Dict[str, str]]:
    """
    Center-weighted perceptual Material You seed extractor (~25ms, 0% idle).
    Gives the visual focal region (center / rule-of-thirds) stronger weight than extreme corners
    (which are often neon sun glows or covered by panels/docks), returning up to `count`
    Android-style swatch candidates: [{"hex": "#...", "scheme": "scheme-...", "label": "..."}].
    """
    scheme_auto = detect_matugen_scheme(image_path)
    peaks: List[Tuple[float, float, str]] = []
    try:
        with Image.open(image_path) as im:
            im.seek(0)
            try:
                im.draft("RGB", (96, 54))
            except Exception:
                pass
            rgb = im.convert("RGB").resize((80, 45), Image.Resampling.BILINEAR)
            px = list(_iter_rgb_pixels(rgb))

        W, H = 80, 45
        N_BINS = 12  # 30° perceptual hue families
        bins = [[0.0, 0.0, 0.0, 0.0] for _ in range(N_BINS)]  # [w, r*w, g*w, b*w]

        for i, (r, g, b) in enumerate(px):
            rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
            h, s, v = colorsys.rgb_to_hsv(rf, gf, bf)
            if v < 0.16 or s < 0.18 or (v > 0.94 and s < 0.22):
                continue
            x = (i % W) / (W - 1)
            y = (i // W) / (H - 1)
            dx = (x - 0.5) * 2.0
            dy = (y - 0.5) * 2.0
            dist2 = dx * dx + dy * dy
            # Center/focal boost (~3.0x center vs ~0.25x extreme corners)
            focal_w = 0.22 + 2.85 * math.exp(-dist2 * 1.65)
            # Fair chroma curve so vivid corner glare doesn't drown lush centerpiece colors
            chroma_w = (min(1.0, s / 0.42) ** 0.55) * (0.40 + 0.60 * min(1.0, v / 0.65))
            w = focal_w * chroma_w
            b_idx = int(h * N_BINS) % N_BINS
            bn = bins[b_idx]
            bn[0] += w
            bn[1] += rf * w
            bn[2] += gf * w
            bn[3] += bf * w

        for b_idx in range(N_BINS):
            w_tot = bins[b_idx][0]
            if w_tot <= 0:
                continue
            smooth = w_tot + 0.40 * bins[(b_idx - 1) % N_BINS][0] + 0.40 * bins[(b_idx + 1) % N_BINS][0]
            rr, gg, bb = bins[b_idx][1] / w_tot, bins[b_idx][2] / w_tot, bins[b_idx][3] / w_tot
            hh, ss, vv = colorsys.rgb_to_hsv(rr, gg, bb)
            ns = max(0.38, min(0.85, ss * 1.1))
            nv = max(0.55, min(0.90, vv * 1.05))
            nr, ng, nb = colorsys.hsv_to_rgb(hh, ns, nv)
            hx = _rgb_to_hex(nr, ng, nb)
            peaks.append((smooth, hh * 360.0, hx))
    except Exception:
        pass

    peaks.sort(key=lambda x: -x[0])
    hue_swatches: List[Dict[str, str]] = []
    chosen_hues: List[float] = []
    for _score, deg, hx in peaks:
        if all(min(abs(deg - ch), 360.0 - abs(deg - ch)) >= 36.0 for ch in chosen_hues):
            hue_swatches.append({"hex": hx, "scheme": "scheme-tonal-spot", "label": hx.upper()})
            chosen_hues.append(deg)
            if len(hue_swatches) >= count:
                break

    silver_sw = {"hex": "#d4d8e0", "scheme": "scheme-monochrome", "label": "Silver"}
    charcoal_sw = {"hex": "#7f8590", "scheme": "scheme-neutral", "label": "Charcoal"}

    result: List[Dict[str, str]] = []
    if scheme_auto == "scheme-monochrome":
        result.append(silver_sw)
        result.append(charcoal_sw)
        result.extend(hue_swatches[: max(0, count - 2)])
    elif scheme_auto == "scheme-neutral":
        result.append(charcoal_sw)
        result.append(silver_sw)
        result.extend(hue_swatches[: max(0, count - 2)])
    else:
        result.extend(hue_swatches[:count])
        if len(result) < count:
            result.append(silver_sw)
        if len(result) < count:
            result.append(charcoal_sw)

    return result[:count]


def generate_matugen_palette(
    image_path: str, scheme: str = "auto", seed_hex: Optional[str] = None
) -> Dict[str, str]:
    """Run matugen 4.2 to get a full Material You 3 dark-mode tonal palette (focal auto seed or explicit swatch)."""
    src_path, tmp_file = _ensure_static_image(image_path)
    try:
        req = (scheme or "auto").strip().lower()
        chosen_seed = seed_hex.strip() if seed_hex else None

        if req == "auto":
            if chosen_seed:
                resolved_scheme = "scheme-tonal-spot"
            else:
                swatches = extract_focal_swatches(src_path, count=1)
                if swatches:
                    resolved_scheme = swatches[0]["scheme"]
                    if resolved_scheme == "scheme-tonal-spot":
                        chosen_seed = swatches[0]["hex"]
                else:
                    resolved_scheme = detect_matugen_scheme(src_path)
        else:
            resolved_scheme = SCHEME_ALIASES.get(req, req if req.startswith("scheme-") else "scheme-tonal-spot")
            if resolved_scheme in ("scheme-monochrome", "scheme-neutral") and not chosen_seed:
                chosen_seed = None

        raw = None
        if chosen_seed and re.fullmatch(r"#?[0-9a-fA-F]{6}", chosen_seed):
            hx = chosen_seed if chosen_seed.startswith("#") else f"#{chosen_seed}"
            try:
                raw = subprocess.check_output(
                    [
                        "matugen",
                        "color",
                        "hex",
                        hx,
                        "-m",
                        "dark",
                        "-t",
                        resolved_scheme,
                        "--json",
                        "hex",
                        "--dry-run",
                    ],
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
            except Exception:
                raw = None

        if raw is None:
            raw = subprocess.check_output(
                [
                    "matugen",
                    "image",
                    src_path,
                    "--source-color-index",
                    "0",
                    "-m",
                    "dark",
                    "-t",
                    resolved_scheme,
                    "--json",
                    "hex",
                    "--dry-run",
                ],
                stderr=subprocess.DEVNULL,
                text=True,
            )

        data = json.loads(raw)
        colors_raw = data.get("colors", {})
        c: Dict[str, str] = {"_scheme": resolved_scheme}
        if chosen_seed:
            c["_seed"] = chosen_seed
        for k, v in colors_raw.items():
            if isinstance(v, dict):
                val = v.get("dark", {}).get("color") or v.get("default", {}).get("color")
                if val:
                    c[k] = val
        return c
    finally:
        if tmp_file and os.path.exists(tmp_file):
            try:
                os.unlink(tmp_file)
            except OSError:
                pass


ICONS_BASE_DIR = Path.home() / ".local/share/icons"
ICON_SLOT_FILE = Path.home() / ".cache/cosmic-wallpicker/icon_slot"
ADWAITA_PLACES = Path("/usr/share/icons/Adwaita/scalable/places")
MOREWAITA_DIR = ICONS_BASE_DIR / "MoreWaita"


def apply_material_you_icons(c: Dict[str, str]) -> str:
    """Use genuine MoreWaita + Adwaita icons directly inside MoreWaita-Matugen-A/B + Matugen-tinted 3D folders."""
    primary = c.get("primary", "#b4befe")
    surface = c.get("surface", "#181825")
    on_surf = c.get("on_surface", "#f0dede")

    # Modern GNOME 47+ 3D Adwaita folder tones derived from Matugen Material 3 palette
    pr, pg, pb = _hex_to_rgb(primary)
    _, p_sat, _ = colorsys.rgb_to_hsv(pr, pg, pb)
    if c.get("_scheme") == "scheme-monochrome" or p_sat < 0.06:
        # Brushed anodized silver / titanium graphite 3D folders for Silver & Charcoal themes
        front_hex = "#c2c6ce"
        back_hex = "#686d76"
        rim_hex = "#8f95a0"
        hi1_hex = "#e4e7ec"
        hi2_hex = "#f4f6f8"
        emblem_hex = "#43474f"
    else:
        front_hex = _mix(primary, on_surf, 0.14)       # Soft luminous front face (#a4caee)
        back_hex = _mix(primary, surface, 0.34)        # Rich deeper back tab (#438de6)
        rim_hex = _mix(primary, surface, 0.18)         # 3D bottom lip (#62a0ea)
        hi1_hex = _mix(primary, "#ffffff", 0.38)       # Specular edge highlight (#afd4ff)
        hi2_hex = _mix(primary, "#ffffff", 0.45)       # Specular edge highlight (#c0d5ea)
        emblem_hex = _mix(primary, surface, 0.42)      # Crisp folder emblem tint (#3584e4 / #1c71d8)

    prev_slot = ICON_SLOT_FILE.read_text(encoding="utf-8").strip() if ICON_SLOT_FILE.exists() else "B"
    slot = "A" if prev_slot == "B" else "B"
    theme_name = f"MoreWaita-Matugen-{slot}"
    _atomic_write(ICON_SLOT_FILE, slot)

    theme_dir = ICONS_BASE_DIR / theme_name
    dst_places = theme_dir / "scalable" / "places"
    dst_apps = theme_dir / "scalable" / "apps"
    dst_places.mkdir(parents=True, exist_ok=True)
    dst_apps.mkdir(parents=True, exist_ok=True)

    # Link MoreWaita's apps, mimetypes, devices, status, and symbolic dirs directly inside the active theme
    # so COSMIC's freedesktop-icons resolver always finds MoreWaita icons (Kitty, Brave, VS Code, etc.)
    dirs_list = ["scalable/places", "scalable/apps"]
    if MOREWAITA_DIR.exists():
        mw_apps = MOREWAITA_DIR / "scalable" / "apps"
        if mw_apps.exists():
            for svg in mw_apps.iterdir():
                dst_link = dst_apps / svg.name
                if not dst_link.exists() and not dst_link.is_symlink():
                    try:
                        dst_link.symlink_to(svg)
                    except OSError:
                        pass
        for sub in ("scalable/mimetypes", "scalable/devices", "scalable/status", "symbolic/apps", "symbolic/places"):
            src_sub = MOREWAITA_DIR / sub
            dst_sub = theme_dir / sub
            if src_sub.exists():
                dst_sub.parent.mkdir(parents=True, exist_ok=True)
                if not dst_sub.exists() and not dst_sub.is_symlink():
                    try:
                        dst_sub.symlink_to(src_sub)
                    except OSError:
                        pass
                dirs_list.append(sub)

    index_lines = [
        "[Icon Theme]",
        f"Name={theme_name}",
        "Comment=MoreWaita + Adwaita with Dynamic Material You 3D Folders",
        "Inherits=MoreWaita,Adwaita,AdwaitaLegacy,Cosmic,hicolor",
        "Directories=" + ",".join(dirs_list),
        "",
        "[scalable/places]",
        "Size=128",
        "MinSize=16",
        "MaxSize=512",
        "Context=Places",
        "Type=Scalable",
        "",
        "[scalable/apps]",
        "Size=96",
        "MinSize=16",
        "MaxSize=512",
        "Context=Applications",
        "Type=Scalable",
        "",
    ]
    for sub in dirs_list[2:]:
        ctx = "MimeTypes" if "mimetypes" in sub else ("Devices" if "devices" in sub else ("Status" if "status" in sub else ("Places" if "places" in sub else "Applications")))
        index_lines.extend([
            f"[{sub}]",
            "Size=96" if "scalable" in sub else "Size=16",
            "MinSize=16",
            "MaxSize=512",
            f"Context={ctx}",
            "Type=Scalable",
            "",
        ])
    _atomic_write(theme_dir / "index.theme", "\n".join(index_lines))

    folder_main_svg = None
    if ADWAITA_PLACES.exists():
        for sp in ADWAITA_PLACES.glob("*.svg"):
            if not (sp.name.startswith("folder") or sp.name in ("user-home.svg", "user-desktop.svg")):
                continue
            svg = sp.read_text(encoding="utf-8")
            svg = re.sub(r"#a4caee", front_hex, svg, flags=re.IGNORECASE)
            svg = re.sub(r"#438de6", back_hex, svg, flags=re.IGNORECASE)
            svg = re.sub(r"#62a0ea", rim_hex, svg, flags=re.IGNORECASE)
            svg = re.sub(r"#afd4ff", hi1_hex, svg, flags=re.IGNORECASE)
            svg = re.sub(r"#c0d5ea", hi2_hex, svg, flags=re.IGNORECASE)
            svg = re.sub(r"#3584e4|#1c71d8|#1a5fb4", emblem_hex, svg, flags=re.IGNORECASE)
            _atomic_write(dst_places / sp.name, svg)
            if sp.name == "folder.svg":
                folder_main_svg = svg
                _atomic_write(dst_places / "inode-directory.svg", svg)

    # Give Files (Nautilus) on the dock the sleek Matugen-tinted 3D folder icon instead of the old blue cabinet
    if folder_main_svg:
        for app_icon in ("org.gnome.Nautilus.svg", "system-file-manager.svg", "com.system76.CosmicFiles.svg"):
            p = dst_apps / app_icon
            if p.is_symlink():
                p.unlink()
            _atomic_write(p, folder_main_svg)

    if shutil.which("gtk-update-icon-cache"):
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "-q", str(theme_dir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # Update gtk-3.0 and gtk-4.0 settings.ini so Nautilus & GTK apps immediately pick up MoreWaita
    for ini_path in (Path.home() / ".config/gtk-3.0/settings.ini", Path.home() / ".config/gtk-4.0/settings.ini"):
        if ini_path.exists():
            try:
                txt = ini_path.read_text(encoding="utf-8")
                if re.search(r"^gtk-icon-theme-name=.*$", txt, flags=re.MULTILINE):
                    new_txt = re.sub(r"^gtk-icon-theme-name=.*$", f"gtk-icon-theme-name={theme_name}", txt, flags=re.MULTILINE)
                else:
                    new_txt = txt.rstrip() + f"\ngtk-icon-theme-name={theme_name}\n"
                _atomic_write(ini_path, new_txt)
            except Exception:
                pass

    if shutil.which("gsettings"):
        subprocess.run(
            ["gsettings", "set", "org.gnome.desktop.interface", "icon-theme", theme_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # Refresh COSMIC dock app-list applet (cosmic-panel respawns it cleanly in ~0.2s with the new icons)
    subprocess.Popen(
        ["sh", "-c", "sleep 0.15; pkill -x cosmic-app-list >/dev/null 2>&1 || true"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    return theme_name


def apply_cosmic_v2(c: Dict[str, str]) -> None:
    primary = c.get("primary", "#b4befe")
    on_primary = c.get("on_primary", "#181825")
    secondary = c.get("secondary", "#cba6f7")
    tertiary = c.get("tertiary", "#f5c2e7")
    error = c.get("error", "#f38ba8")

    bg = c.get("surface", c.get("background", "#1a1112"))
    surf_low = c.get("surface_container_low", _mix(bg, "#ffffff", 0.04))
    surf_cont = c.get("surface_container", _mix(bg, "#ffffff", 0.08))
    surf_high = c.get("surface_container_high", _mix(bg, "#ffffff", 0.13))
    surf_highest = c.get("surface_container_highest", _mix(bg, "#ffffff", 0.19))

    on_surf = c.get("on_surface", "#f0dede")
    on_surf_var = c.get("on_surface_variant", "#c8b8b8")
    outline = c.get("outline", "#8f7e7e")
    outline_var = c.get("outline_variant", "#4a3e3e")

    p_hover = _mix(primary, on_surf, 0.14)
    p_pressed = _mix(primary, bg, 0.35)
    p_on_dis = _mix(primary, bg, 0.50)

    r, g, b = _hex_to_rgb(primary)

    accent_ron = (
        "(\n"
        f'    base: "{_rgba(primary)}",\n'
        f'    hover: "{_rgba(p_hover)}",\n'
        f'    pressed: "{_rgba(p_pressed)}",\n'
        f'    selected: "{_rgba(p_hover)}",\n'
        f'    selected_text: "{_rgba(primary)}",\n'
        f'    focus: "{_rgba(primary)}",\n'
        f'    divider: "{_rgba(on_primary)}",\n'
        f'    on: "{_rgba(on_primary)}",\n'
        f'    disabled: "{_rgba(primary)}",\n'
        f'    on_disabled: "{_rgba(p_on_dis)}",\n'
        f'    border: "{_rgba(primary)}",\n'
        f'    disabled_border: "{_rgba(primary, 0.5)}",\n'
        ")\n"
    )

    def _container_ron(base_c: str, comp_c: str, alpha: float = 1.0) -> str:
        c_hov = _mix(comp_c, on_surf, 0.10)
        c_prs = _mix(comp_c, on_surf, 0.18)
        return (
            "(\n"
            f'    base: "{_rgba(base_c, alpha)}",\n'
            "    component: (\n"
            f'        base: "{_rgba(comp_c, alpha)}",\n'
            f'        hover: "{_rgba(c_hov, min(1.0, alpha + 0.04))}",\n'
            f'        pressed: "{_rgba(c_prs, min(1.0, alpha + 0.08))}",\n'
            f'        selected: "{_rgba(c_hov, min(1.0, alpha + 0.04))}",\n'
            f'        selected_text: "{_rgba(primary)}",\n'
            f'        focus: "{_rgba(primary)}",\n'
            f'        divider: "{_rgba(on_surf, 0.20)}",\n'
            f'        on: "{_rgba(on_surf)}",\n'
            f'        disabled: "{_rgba(comp_c, alpha * 0.5)}",\n'
            f'        on_disabled: "{_rgba(on_surf_var, 0.65)}",\n'
            f'        border: "{_rgba(primary)}",\n'
            f'        disabled_border: "{_rgba(primary, 0.5)}",\n'
            "    ),\n"
            f'    divider: "{_rgba(outline_var)}",\n'
            f'    on: "{_rgba(on_surf)}",\n'
            f'    small_widget: "{_rgba(surf_high, 0.35)}",\n'
            ")\n"
        )

    button_ron = (
        "(\n"
        f'    base: "{_rgba(surf_high, 0.45)}",\n'
        f'    hover: "{_rgba(surf_highest, 0.65)}",\n'
        f'    pressed: "{_rgba(bg, 0.70)}",\n'
        f'    selected: "{_rgba(surf_highest, 0.65)}",\n'
        f'    selected_text: "{_rgba(primary)}",\n'
        f'    focus: "{_rgba(primary)}",\n'
        f'    divider: "{_rgba(on_surf, 0.20)}",\n'
        f'    on: "{_rgba(on_surf)}",\n'
        f'    disabled: "{_rgba(surf_high, 0.22)}",\n'
        f'    on_disabled: "{_rgba(on_surf_var, 0.65)}",\n'
        f'    border: "{_rgba(primary)}",\n'
        f'    disabled_border: "{_rgba(primary, 0.5)}",\n'
        ")\n"
    )

    icon_btn_ron = (
        "(\n"
        '    base: "#00000000",\n'
        f'    hover: "{_rgba(surf_highest, 0.40)}",\n'
        f'    pressed: "{_rgba(bg, 0.60)}",\n'
        f'    selected: "{_rgba(surf_highest, 0.40)}",\n'
        f'    selected_text: "{_rgba(primary)}",\n'
        f'    focus: "{_rgba(primary)}",\n'
        f'    divider: "{_rgba(on_surf_var, 0.20)}",\n'
        f'    on: "{_rgba(on_surf)}",\n'
        '    disabled: "#00000000",\n'
        f'    on_disabled: "{_rgba(on_surf_var, 0.65)}",\n'
        f'    border: "{_rgba(primary)}",\n'
        f'    disabled_border: "{_rgba(primary, 0.5)}",\n'
        ")\n"
    )

    text_btn_ron = (
        "(\n"
        '    base: "#00000000",\n'
        f'    hover: "{_rgba(surf_highest, 0.35)}",\n'
        f'    pressed: "{_rgba(bg, 0.55)}",\n'
        f'    selected: "{_rgba(surf_highest, 0.35)}",\n'
        f'    selected_text: "{_rgba(primary)}",\n'
        f'    focus: "{_rgba(primary)}",\n'
        f'    divider: "{_rgba(primary, 0.20)}",\n'
        f'    on: "{_rgba(primary)}",\n'
        '    disabled: "#00000000",\n'
        f'    on_disabled: "{_rgba(primary, 0.65)}",\n'
        f'    border: "{_rgba(primary)}",\n'
        f'    disabled_border: "{_rgba(primary, 0.5)}",\n'
        ")\n"
    )

    window_hint_ron = (
        "Some((\n"
        f"    red: {r:.6f},\n"
        f"    green: {g:.6f},\n"
        f"    blue: {b:.6f},\n"
        "))\n"
    )

    # Neutral ramp from dark surface to light text
    neutrals = [_mix(bg, on_surf, i / 11.0) for i in range(11)]
    palette_ron = (
        "(\n"
        '    name: "Matugen Material 3",\n'
        f'    bright_red: "{_rgba(error)}",\n'
        f'    bright_green: "{_rgba(tertiary)}",\n'
        f'    bright_orange: "{_rgba(secondary)}",\n'
        f'    gray_1: "{_rgba(surf_low)}",\n'
        f'    gray_2: "{_rgba(bg)}",\n'
        + "".join(f'    neutral_{i}: "{_rgba(neutrals[i])}",\n' for i in range(11))
        + f'    accent_blue: "{_rgba(primary)}",\n'
        f'    accent_indigo: "{_rgba(secondary)}",\n'
        f'    accent_purple: "{_rgba(primary)}",\n'
        f'    accent_pink: "{_rgba(tertiary)}",\n'
        f'    accent_red: "{_rgba(error)}",\n'
        f'    accent_orange: "{_rgba(secondary)}",\n'
        f'    accent_yellow: "{_rgba(tertiary)}",\n'
        f'    accent_green: "{_rgba(tertiary)}",\n'
        f'    accent_warm_grey: "{_rgba(outline)}",\n'
        f'    ext_warm_grey: "{_rgba(outline)}",\n'
        f'    ext_orange: "{_rgba(secondary)}",\n'
        f'    ext_yellow: "{_rgba(tertiary)}",\n'
        f'    ext_blue: "{_rgba(primary)}",\n'
        f'    ext_purple: "{_rgba(primary)}",\n'
        f'    ext_pink: "{_rgba(tertiary)}",\n'
        f'    ext_indigo: "{_rgba(secondary)}",\n'
        ")\n"
    )

    icon_theme = apply_material_you_icons(c)
    icon_ron = f'"{icon_theme}"\n'

    files = {
        "accent": accent_ron,
        "accent_button": accent_ron,
        "window_hint": window_hint_ron,
        "background": _container_ron(bg, surf_cont, 1.0),
        "primary": _container_ron(surf_cont, surf_high, 1.0),
        "secondary": _container_ron(surf_high, surf_highest, 1.0),
        "transparent_background": _container_ron(bg, surf_cont, 0.80),
        "transparent_primary": _container_ron(surf_cont, surf_high, 0.88),
        "transparent_secondary": _container_ron(surf_high, surf_highest, 0.92),
        "button": button_ron,
        "icon_button": icon_btn_ron,
        "list_button": icon_btn_ron,
        "link_button": text_btn_ron,
        "text_button": text_btn_ron,
        "palette": palette_ron,
        "icon_theme": icon_ron,
    }

    theme_dirs = [COSMIC_THEME_DARK_V2]
    if COSMIC_BUNDLE_THEME_V2.exists():
        theme_dirs.append(COSMIC_BUNDLE_THEME_V2)
    for tdir in theme_dirs:
        for fname, content in files.items():
            _atomic_write(tdir / fname, content)

    builder_dirs = [COSMIC_THEME_BUILDER_V2]
    if COSMIC_BUNDLE_BUILDER_V2.exists():
        builder_dirs.append(COSMIC_BUNDLE_BUILDER_V2)
    for bdir in builder_dirs:
        _atomic_write(bdir / "accent", f'Some("{_rgba(primary)}")\n')
        _atomic_write(bdir / "window_hint", f'Some("{_rgba(primary)}")\n')
        _atomic_write(bdir / "bg_color", f'Some("{_rgba(bg)}")\n')
        _atomic_write(bdir / "primary_container_bg", f'Some("{_rgba(surf_cont)}")\n')
        _atomic_write(bdir / "secondary_container_bg", f'Some("{_rgba(surf_high)}")\n')
        _atomic_write(bdir / "palette", palette_ron)

    # Sync global icon theme in CosmicTk
    if COSMIC_TK_V1.exists():
        _atomic_write(COSMIC_TK_V1 / "icon_theme", icon_ron)


def apply_kitty(c: Dict[str, str]) -> None:
    if not KITTY_THEME_FILE.parent.exists():
        return
    bg = c.get("surface", c.get("background", "#1a1112"))
    fg = c.get("on_surface", "#f0dede")
    primary = c.get("primary", "#b4befe")
    on_primary = c.get("on_primary", "#181825")
    secondary = c.get("secondary", "#cba6f7")
    tertiary = c.get("tertiary", "#f5c2e7")
    error = c.get("error", "#f38ba8")
    surf_cont = c.get("surface_container", _mix(bg, fg, 0.08))
    surf_high = c.get("surface_container_high", _mix(bg, fg, 0.14))
    outline = c.get("outline", "#8f7e7e")

    # Harmonized, readable ANSI 16 palette blended toward Material 3 primary
    c_red = error
    c_green = _mix("#a6da95", tertiary, 0.30)
    c_yellow = _mix("#eed49f", tertiary, 0.35)
    c_blue = primary
    c_magenta = secondary
    c_cyan = _mix("#8bd5ca", primary, 0.30)

    conf = f"""# Auto-generated by COSMIC WallPicker (Matugen Material 3)
foreground              {fg}
background              {bg}
selection_foreground    {on_primary}
selection_background    {primary}

cursor                  {primary}
cursor_text_color       {on_primary}

url_color               {primary}

active_border_color     {primary}
inactive_border_color   {surf_high}
bell_border_color       {error}

active_tab_foreground   {on_primary}
active_tab_background   {primary}
inactive_tab_foreground {fg}
inactive_tab_background {surf_cont}
tab_bar_background      {bg}

color0  {surf_cont}
color8  {outline}
color1  {c_red}
color9  {_mix(c_red, fg, 0.2)}
color2  {c_green}
color10 {_mix(c_green, fg, 0.2)}
color3  {c_yellow}
color11 {_mix(c_yellow, fg, 0.2)}
color4  {c_blue}
color12 {_mix(c_blue, fg, 0.2)}
color5  {c_magenta}
color13 {_mix(c_magenta, fg, 0.2)}
color6  {c_cyan}
color14 {_mix(c_cyan, fg, 0.2)}
color7  {c.get("on_surface_variant", fg)}
color15 {fg}
"""
    _atomic_write(KITTY_THEME_FILE, conf)
    # Live-reload every open Kitty terminal window
    subprocess.run(["pkill", "-USR1", "-x", "kitty"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def apply_rofi(c: Dict[str, str]) -> None:
    if not ROFI_THEMES_DIR.exists():
        return
    bg = c.get("surface", c.get("background", "#1a1112"))
    surf_low = c.get("surface_container_low", _mix(bg, "#ffffff", 0.04))
    surf_cont = c.get("surface_container", _mix(bg, "#ffffff", 0.08))
    surf_high = c.get("surface_container_high", _mix(bg, "#ffffff", 0.13))
    surf_highest = c.get("surface_container_highest", _mix(bg, "#ffffff", 0.19))
    fg = c.get("on_surface", "#f0dede")
    fg_var = c.get("on_surface_variant", "#c8b8b8")
    outline = c.get("outline", "#8f7e7e")
    primary = c.get("primary", "#b4befe")
    secondary = c.get("secondary", "#cba6f7")
    tertiary = c.get("tertiary", "#f5c2e7")
    error = c.get("error", "#f38ba8")

    # Drop-in replacement variables matching catppuccin-default.rasi
    colors_rasi = f"""/* Auto-generated by COSMIC WallPicker (Matugen Material 3) */
* {{
  rosewater: {fg};
  flamingo: {tertiary};
  pink: {tertiary};
  mauve: {secondary};
  red: {error};
  maroon: {error};
  peach: {secondary};
  yellow: {tertiary};
  green: {tertiary};
  teal: {primary};
  sky: {primary};
  sapphire: {primary};
  blue: {primary};
  lavender: {primary};
  text: {fg};
  subtext1: {fg};
  subtext0: {fg_var};
  overlay2: {outline};
  overlay1: {outline};
  overlay0: {c.get("outline_variant", outline)};
  surface2: {surf_highest};
  surface1: {surf_high};
  surface0: {surf_cont};
  base: {bg};
  mantle: {surf_low};
  crust: {c.get("surface_dim", bg)};
}}
"""
    _atomic_write(ROFI_THEMES_DIR / "matugen-colors.rasi", colors_rasi)

    # Create wrapper theme that imports matugen-colors + preserves user's catppuccin-default layout
    wrapper_rasi = (
        '@import "matugen-colors"\n'
        '@import "catppuccin-default"\n'
    )
    _atomic_write(ROFI_THEMES_DIR / "matugen.rasi", wrapper_rasi)
    _atomic_write(ROFI_DIR / "config.rasi", '@theme "~/.config/rofi/themes/matugen.rasi"\n')


def apply_vscode(c: Dict[str, str]) -> None:
    if not VSCODE_SETTINGS.parent.exists():
        return
    try:
        data = json.loads(VSCODE_SETTINGS.read_text(encoding="utf-8")) if VSCODE_SETTINGS.exists() else {}
        if not isinstance(data, dict):
            return
    except Exception:
        return

    bg = c.get("surface", c.get("background", "#1a1112"))
    surf_dim = c.get("surface_dim", bg)
    surf_low = c.get("surface_container_low", _mix(bg, "#ffffff", 0.04))
    surf_cont = c.get("surface_container", _mix(bg, "#ffffff", 0.08))
    surf_high = c.get("surface_container_high", _mix(bg, "#ffffff", 0.13))
    fg = c.get("on_surface", "#f0dede")
    fg_var = c.get("on_surface_variant", "#c8b8b8")
    outline_var = c.get("outline_variant", "#4a3e3e")
    primary = c.get("primary", "#b4befe")
    on_primary = c.get("on_primary", "#181825")
    secondary = c.get("secondary", "#cba6f7")

    data["workbench.colorCustomizations"] = {
        "focusBorder": primary,
        "foreground": fg,
        "editor.background": bg,
        "editor.foreground": fg,
        "editorCursor.foreground": primary,
        "editor.selectionBackground": f"{primary}40",
        "editor.lineHighlightBackground": f"{surf_cont}99",
        "editorGroupHeader.tabsBackground": surf_low,
        "tab.activeBackground": bg,
        "tab.inactiveBackground": surf_low,
        "tab.activeForeground": fg,
        "tab.inactiveForeground": fg_var,
        "tab.activeBorderTop": primary,
        "sideBar.background": surf_low,
        "sideBar.foreground": fg,
        "sideBar.border": outline_var,
        "sideBarSectionHeader.background": surf_cont,
        "activityBar.background": surf_dim,
        "activityBar.foreground": primary,
        "activityBar.inactiveForeground": fg_var,
        "activityBar.activeBorder": primary,
        "activityBarBadge.background": primary,
        "activityBarBadge.foreground": on_primary,
        "titleBar.activeBackground": surf_dim,
        "titleBar.activeForeground": fg,
        "titleBar.inactiveBackground": surf_dim,
        "statusBar.background": surf_low,
        "statusBar.foreground": fg,
        "statusBar.border": outline_var,
        "statusBarItem.remoteBackground": primary,
        "statusBarItem.remoteForeground": on_primary,
        "panel.background": surf_low,
        "panel.border": outline_var,
        "panelTitle.activeBorder": primary,
        "panelTitle.activeForeground": fg,
        "terminal.background": bg,
        "terminal.foreground": fg,
        "input.background": surf_cont,
        "input.foreground": fg,
        "input.border": outline_var,
        "button.background": primary,
        "button.foreground": on_primary,
        "button.hoverBackground": secondary,
        "list.activeSelectionBackground": f"{primary}35",
        "list.activeSelectionForeground": fg,
        "list.hoverBackground": f"{surf_high}80",
        "badge.background": primary,
        "badge.foreground": on_primary,
    }
    _atomic_write(VSCODE_SETTINGS, json.dumps(data, indent=4) + "\n")


def apply_wal_and_browser(c: Dict[str, str], image_path: str) -> None:
    """Write pywal-compatible colors.json (for Firefox/Zen pywalfox) & save WallPicker palette."""
    bg = c.get("surface", c.get("background", "#1a1112"))
    fg = c.get("on_surface", "#f0dede")
    primary = c.get("primary", "#b4befe")
    secondary = c.get("secondary", "#cba6f7")
    tertiary = c.get("tertiary", "#f5c2e7")
    error = c.get("error", "#f38ba8")
    surf_cont = c.get("surface_container", _mix(bg, fg, 0.08))
    outline = c.get("outline", "#8f7e7e")

    wal = {
        "wallpaper": image_path,
        "alpha": "100",
        "special": {"background": bg, "foreground": fg, "cursor": primary},
        "colors": {
            "color0": bg,
            "color1": error,
            "color2": tertiary,
            "color3": secondary,
            "color4": primary,
            "color5": secondary,
            "color6": primary,
            "color7": fg,
            "color8": outline,
            "color9": error,
            "color10": tertiary,
            "color11": secondary,
            "color12": primary,
            "color13": secondary,
            "color14": surf_cont,
            "color15": fg,
        },
    }
    _atomic_write(WAL_COLORS_JSON, json.dumps(wal, indent=2) + "\n")
    _atomic_write(WALLPICKER_PALETTE_JSON, json.dumps(c, indent=2) + "\n")

    if shutil.which("pywalfox"):
        subprocess.Popen(["pywalfox", "update"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def reload_gtk_live() -> None:
    if shutil.which("gsettings"):
        reload_script = (
            "sleep 0.25; "
            "cur=$(gsettings get org.gnome.desktop.interface gtk-theme 2>/dev/null); "
            "if [ -n \"$cur\" ]; then "
            "  gsettings set org.gnome.desktop.interface gtk-theme 'Adwaita' >/dev/null 2>&1; "
            "  sleep 0.05; "
            "  gsettings set org.gnome.desktop.interface gtk-theme \"$cur\" >/dev/null 2>&1; "
            "fi"
        )
        subprocess.Popen(["sh", "-c", reload_script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _get_live_wallpaper() -> Optional[str]:
    try:
        out = subprocess.check_output(["awww", "query"], stderr=subprocess.DEVNULL, text=True, timeout=0.5)
        for ln in out.splitlines():
            m = re.search(r"image:\s*(.+)$", ln)
            if m and Path(m.group(1).strip()).exists():
                return m.group(1).strip()
    except Exception:
        pass
    return None


def sync_all_themes(
    image_path: str, scheme: str = "auto", seed_hex: Optional[str] = None
) -> Dict[str, str]:
    c = generate_matugen_palette(image_path, scheme=scheme, seed_hex=seed_hex)
    apply_cosmic_v2(c)
    apply_kitty(c)
    apply_rofi(c)
    apply_vscode(c)
    apply_wal_and_browser(c, image_path)
    reload_gtk_live()
    return c


if __name__ == "__main__":
    args = sys.argv[1:]
    scheme = "auto"
    seed_hex: Optional[str] = None
    img: Optional[str] = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--silver", "--mono", "--monochrome"):
            scheme = "silver"
        elif a in ("--charcoal", "--neutral"):
            scheme = "charcoal"
        elif a == "--auto":
            scheme = "auto"
        elif a == "--scheme" and i + 1 < len(args):
            scheme = args[i + 1]
            i += 1
        elif a == "--seed" and i + 1 < len(args):
            seed_hex = args[i + 1]
            i += 1
        elif not a.startswith("-"):
            img = a
        i += 1

    if not img:
        img = _get_live_wallpaper()
    if not img:
        print("Usage: theme_sync.py [image_path] [--silver | --charcoal | --auto | --scheme <name>] [--seed <#RRGGBB>]")
        sys.exit(1)

    pal = sync_all_themes(img, scheme=scheme, seed_hex=seed_hex)
    print(
        f"Synced Material 3 palette ({pal.get('_scheme')}):",
        pal.get("primary"),
        "bg:",
        pal.get("surface"),
        "icons:",
        ICON_SLOT_FILE.read_text().strip() if ICON_SLOT_FILE.exists() else "?",
    )
