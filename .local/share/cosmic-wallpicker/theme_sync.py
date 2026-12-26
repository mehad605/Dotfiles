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
from concurrent.futures import ThreadPoolExecutor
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
WALLPAPER_COLORS_FILE = Path.home() / ".config/cosmic-wallpicker/wallpaper_colors.json"


def wallpaper_pref_key(image_path: str) -> str:
    """Fast, portable, collision-free key for per-wallpaper color memory."""
    norm = image_path.replace("\\", "/")
    m = re.search(r"(?i)/wallpapers/(.+)$", norm)
    return m.group(1) if m else os.path.basename(norm)


def load_wallpaper_color_prefs() -> Dict[str, dict]:
    try:
        if WALLPAPER_COLORS_FILE.exists():
            data = json.loads(WALLPAPER_COLORS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_wallpaper_color_prefs(prefs: Dict[str, dict]) -> None:
    try:
        _atomic_write(WALLPAPER_COLORS_FILE, json.dumps(prefs, separators=(",", ":"), sort_keys=True) + "\n")
    except Exception:
        pass


def migrate_wallpaper_color_pref(old_path: str, new_path: str) -> None:
    """Carry over remembered color choice when a wallpaper is upscaled/replaced."""
    old_k, new_k = wallpaper_pref_key(old_path), wallpaper_pref_key(new_path)
    if old_k == new_k or not WALLPAPER_COLORS_FILE.exists():
        return
    prefs = load_wallpaper_color_prefs()
    if old_k in prefs:
        prefs[new_k] = prefs.pop(old_k)
        save_wallpaper_color_prefs(prefs)


def remove_wallpaper_color_pref(path: str) -> None:
    if not WALLPAPER_COLORS_FILE.exists():
        return
    k = wallpaper_pref_key(path)
    prefs = load_wallpaper_color_prefs()
    if k in prefs:
        del prefs[k]
        save_wallpaper_color_prefs(prefs)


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


def extract_matugen_swatches(image_path: str, count: int = 4) -> List[Dict[str, object]]:
    """
    Extract native Android Material You (matugen `QuantizerCelebi` + `Score`) candidate swatches
    for `--source-color-index 0..3` in parallel on a 128x128 downscale (~80-140ms, 0% idle).
    Returns: [{"hex": "<M3 primary>", "scheme": "scheme-...", "index": 0, "label": "..."}, ...]
    """
    scheme_auto = detect_matugen_scheme(image_path)
    matugen_swatches: List[Dict[str, object]] = []
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".png", prefix="matugen_sw_")
        os.close(fd)
        with Image.open(image_path) as im:
            im.seek(0)
            try:
                im.draft("RGB", (128, 128))
            except Exception:
                pass
            im.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR).save(
                tmp_path, "PNG", compress_level=1
            )

        def _probe(idx: int) -> Optional[Dict[str, object]]:
            r = subprocess.run(
                [
                    "matugen",
                    "image",
                    tmp_path,
                    "--source-color-index",
                    str(idx),
                    "-m",
                    "dark",
                    "-t",
                    "scheme-tonal-spot",
                    "--json",
                    "hex",
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if r.returncode != 0:
                return None
            colors = json.loads(r.stdout).get("colors", {})
            primary = colors.get("primary", {}).get("dark", {}).get("color")
            if not primary:
                return None
            return {
                "hex": primary,
                "scheme": "scheme-tonal-spot",
                "index": idx,
                "label": primary.upper(),
            }

        with ThreadPoolExecutor(max_workers=count) as ex:
            seen_hex = set()
            for item in ex.map(_probe, range(count)):
                if item and item["hex"] not in seen_hex:
                    seen_hex.add(item["hex"])
                    matugen_swatches.append(item)
    except Exception:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    silver_sw: Dict[str, object] = {"hex": "#d4d8e0", "scheme": "scheme-monochrome", "index": 0, "label": "Silver"}
    charcoal_sw: Dict[str, object] = {"hex": "#7f8590", "scheme": "scheme-neutral", "index": 0, "label": "Charcoal"}

    result: List[Dict[str, object]] = []
    if scheme_auto == "scheme-monochrome":
        result.append(silver_sw)
        result.append(charcoal_sw)
        result.extend(matugen_swatches[: max(0, count - 2)])
    elif scheme_auto == "scheme-neutral":
        result.append(charcoal_sw)
        result.append(silver_sw)
        result.extend(matugen_swatches[: max(0, count - 2)])
    else:
        result.extend(matugen_swatches[:count])
        if len(result) < count:
            result.append(silver_sw)
        if len(result) < count:
            result.append(charcoal_sw)

    return result[:count]


def generate_matugen_palette(
    image_path: str, scheme: str = "auto", source_index: int = 0
) -> Dict[str, str]:
    """Run stock matugen 4.2 Material You 3 dark-mode tonal palette (with auto monochrome/charcoal)."""
    src_path, tmp_file = _ensure_static_image(image_path)
    try:
        req = (scheme or "auto").strip().lower()
        if req == "auto":
            resolved_scheme = detect_matugen_scheme(src_path)
        else:
            resolved_scheme = SCHEME_ALIASES.get(req, req if req.startswith("scheme-") else "scheme-tonal-spot")

        idx = max(0, int(source_index))
        cmd = [
            "matugen",
            "image",
            src_path,
            "--source-color-index",
            str(idx),
            "-m",
            "dark",
            "-t",
            resolved_scheme,
            "--json",
            "hex",
            "--dry-run",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 and idx > 0:
            # Fallback to index 0 if the image has fewer than idx+1 color clusters
            cmd[4] = "0"
            res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "matugen failed")

        data = json.loads(res.stdout)
        colors_raw = data.get("colors", {})
        c: Dict[str, str] = {"_scheme": resolved_scheme}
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
    image_path: str, scheme: str = "auto", source_index: int = 0, explicit_override: bool = False
) -> Dict[str, str]:
    eff_scheme = scheme
    eff_index = source_index
    if not explicit_override and scheme == "auto" and source_index == 0:
        saved = load_wallpaper_color_prefs().get(wallpaper_pref_key(image_path))
        if isinstance(saved, dict) and saved.get("scheme"):
            eff_scheme = str(saved["scheme"])
            eff_index = int(saved.get("index", 0))
    c = generate_matugen_palette(image_path, scheme=eff_scheme, source_index=eff_index)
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
    source_index = 0
    explicit = False
    img: Optional[str] = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--silver", "--mono", "--monochrome"):
            scheme = "silver"
            explicit = True
        elif a in ("--charcoal", "--neutral"):
            scheme = "charcoal"
            explicit = True
        elif a == "--auto":
            scheme = "auto"
        elif a == "--scheme" and i + 1 < len(args):
            scheme = args[i + 1]
            if scheme != "auto":
                explicit = True
            i += 1
        elif a == "--index" and i + 1 < len(args):
            try:
                source_index = int(args[i + 1])
                explicit = True
            except ValueError:
                source_index = 0
            i += 1
        elif not a.startswith("-"):
            img = a
        i += 1

    if not img:
        img = _get_live_wallpaper()
    if not img:
        print("Usage: theme_sync.py [image_path] [--silver | --charcoal | --auto | --scheme <name>] [--index 0..3]")
        sys.exit(1)

    pal = sync_all_themes(img, scheme=scheme, source_index=source_index, explicit_override=explicit)
    print(
        f"Synced Material 3 palette ({pal.get('_scheme')}):",
        pal.get("primary"),
        "bg:",
        pal.get("surface"),
        "icons:",
        ICON_SLOT_FILE.read_text().strip() if ICON_SLOT_FILE.exists() else "?",
    )
