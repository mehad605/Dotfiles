#!/usr/bin/env python3
"""
COSMIC Clip — True Wayland Layer-Shell Material 3 Clipboard Popup (0% idle cost).
- True floating overlay via wlr-layer-shell (GtkLayerShell): never tiles, never shows in dock, click outside to dismiss
- Single-instance toggle (press Super+V again to close)
- Live Matugen Material 3 palette + dynamic slanted live-wallpaper Cairo art header & topographic preview backdrop
- Full-text multi-token + fuzzy ranked search across entire multi-line clipboard history
- Compact split layout: crisp list with Alt+1..9 keycaps & clean image metadata | slim live preview pane
- Persistent pins, safe exact-item delete, category filters (Tab), backed by wl-clip-persist + cliphist
"""

import atexit
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

os.environ.setdefault("GDK_BACKEND", "wayland")

import cairo
import gi
from PIL import Image, ImageEnhance, ImageOps

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
try:
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GtkLayerShell

    HAS_LAYER_SHELL = True
except Exception:
    GtkLayerShell = None
    HAS_LAYER_SHELL = False

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

PINS_FILE = Path.home() / ".local/share/cosmic-clip/pins.json"
PALETTE_FILE = Path.home() / ".cache/cosmic-wallpicker/palette.json"
CACHE_DIR = Path.home() / ".cache/cosmic-clip"
IMG_CACHE_DIR = CACHE_DIR / "images"
PID_FILE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "cosmic-clip.pid"

COSMIC_BG_FILES = [
    Path.home() / ".config/cosmic/com.system76.CosmicBackground.Dark/v1/all",
    Path.home() / ".config/cosmic/com.system76.CosmicBackground.Light/v1/all",
    Path.home() / ".config/cosmic/com.system76.CosmicBackground/v1/all",
]

URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
BIN_IMG_RE = re.compile(
    r"^\[\[\s*binary data\s+([^\]]+?)\s+(png|jpe?g|webp|gif|bmp|avif)\s+(\d+x\d+)\s*\]\]$",
    re.IGNORECASE,
)
CODE_HINTS = (
    "def ", "class ", "function ", "const ", "let ", "import ",
    "sudo ", "git ", "systemctl ", "{", "=>", "#!/", "SELECT ", "export ",
)

MAX_VISIBLE_ROWS = 140


# ---------------------------------------------------------------------------
# Color & Palette Helpers
# ---------------------------------------------------------------------------
def hex_to_rgb(h: str) -> Tuple[float, float, float]:
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) < 6:
        return (0.5, 0.5, 0.5)
    return (
        int(s[0:2], 16) / 255.0,
        int(s[2:4], 16) / 255.0,
        int(s[4:6], 16) / 255.0,
    )


def rgba_css(h: str, alpha: float) -> str:
    r, g, b = hex_to_rgb(h)
    return f"rgba({int(r * 255)}, {int(g * 255)}, {int(b * 255)}, {alpha:.3f})"


def load_palette() -> Dict[str, str]:
    pal = {
        "surface": "#181825",
        "surface_container_lowest": "#11111b",
        "surface_container_low": "#1e1e2e",
        "surface_container": "#242436",
        "surface_container_high": "#313244",
        "surface_container_highest": "#3c3e54",
        "primary": "#b4befe",
        "primary_container": "#45475a",
        "on_primary": "#181825",
        "on_primary_container": "#cdd6f4",
        "secondary": "#cba6f7",
        "tertiary": "#f9e2af",
        "on_surface": "#e6e8f5",
        "on_surface_variant": "#a6adc8",
        "outline": "#6c7086",
        "outline_variant": "#45475a",
        "error": "#f38ba8",
    }
    try:
        if PALETTE_FILE.exists():
            c = json.loads(PALETTE_FILE.read_text(encoding="utf-8"))
            for k in list(pal.keys()):
                if k in c and c[k]:
                    pal[k] = c[k]
    except Exception:
        pass
    return pal


# ---------------------------------------------------------------------------
# Live Wallpaper Discovery & Cached Art Banner
# ---------------------------------------------------------------------------
def get_live_wallpaper_path() -> Optional[Path]:
    # 1. Try active awww daemon first (reflects instant GIF/static changes)
    try:
        out = subprocess.check_output(["awww", "query"], stderr=subprocess.DEVNULL, text=True, timeout=0.4)
        for line in out.splitlines():
            m = re.search(r"image:\s*(.+)$", line)
            if m:
                p = Path(m.group(1).strip())
                if p.exists():
                    return p
    except Exception:
        pass

    # 2. Fallback to COSMIC background config
    for bg_file in COSMIC_BG_FILES:
        try:
            if bg_file.exists():
                m = re.search(r'source:\s*Path\("([^"]+)"\)', bg_file.read_text(encoding="utf-8"))
                if m:
                    p = Path(m.group(1))
                    if p.exists():
                        return p
        except Exception:
            pass
    return None


def load_wallpaper_banner_surface(width: int, height: int) -> Optional[cairo.ImageSurface]:
    """Return a cached, fast-loading Cairo ImageSurface of the active wallpaper cropped for the header."""
    wall = get_live_wallpaper_path()
    if not wall:
        return None
    try:
        st = wall.stat()
        key = hashlib.md5(f"{wall}:{st.st_mtime_ns}:{width}x{height}".encode("utf-8")).hexdigest()[:12]
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_png = CACHE_DIR / f"banner_{key}.png"
        if not cache_png.exists():
            # Clean stale banners
            for old in CACHE_DIR.glob("banner_*.png"):
                try:
                    old.unlink()
                except OSError:
                    pass
            with Image.open(wall) as im:
                im.seek(0)
                rgb = im.convert("RGB")
                # Center-upper crop (usually catches the hero subject in wallpapers)
                fitted = ImageOps.fit(rgb, (width, height), method=Image.Resampling.LANCZOS, centering=(0.55, 0.35))
                fitted = ImageEnhance.Color(fitted).enhance(1.18)
                fitted = ImageEnhance.Contrast(fitted).enhance(1.06)
                fitted.save(cache_png, format="PNG", optimize=False)
        return cairo.ImageSurface.create_from_png(str(cache_png))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Clipboard Data, Classification & Search
# ---------------------------------------------------------------------------
def load_pins() -> List[dict]:
    try:
        if PINS_FILE.exists():
            data = json.loads(PINS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def save_pins(pins: List[dict]) -> None:
    PINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PINS_FILE.write_text(json.dumps(pins, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def classify_text(text: str) -> str:
    s = text.strip()
    if HEX_COLOR_RE.match(s):
        return "color"
    if URL_RE.match(s):
        return "url"
    if "\n" in s or any(h in s for h in CODE_HINTS):
        return "code"
    return "text"


def format_image_label(preview: str) -> str:
    m = BIN_IMG_RE.match(preview.strip())
    if m:
        size_s, fmt, dims = m.group(1), m.group(2).upper(), m.group(3).replace("x", "×")
        return f"{fmt} Image  ·  {dims}  ·  {size_s}"
    cleaned = preview.strip().lstrip("[").rstrip("]").strip()
    return cleaned or "Binary Image"


def fuzzy_score(query: str, text: str) -> int:
    """Accurate multi-token + substring + fuzzy scoring (higher is better, 0 = no match)."""
    if not query:
        return 1
    q = query.lower().strip()
    t = text.lower()
    if q == t.strip():
        return 1000
    if t.startswith(q):
        return 850
    pos = t.find(q)
    if pos != -1:
        return max(500, 750 - min(250, pos))

    tokens = [tok for tok in q.split() if tok]
    if len(tokens) > 1 and all(tok in t for tok in tokens):
        first_pos = min(t.find(tok) for tok in tokens)
        return max(300, 480 - min(180, first_pos))

    if len(q) <= 24:
        it = iter(t)
        if all(ch in it for ch in q.replace(" ", "")):
            return 150
    return 0


def list_cliphist() -> List[dict]:
    try:
        out = subprocess.check_output(["cliphist", "list"], stderr=subprocess.DEVNULL)
    except Exception:
        return []

    items: List[dict] = []
    for raw_line in out.splitlines():
        line = raw_line.decode("utf-8", errors="replace")
        if "\t" not in line:
            continue
        cid, preview = line.split("\t", 1)
        is_img = preview.startswith("[[ binary data ")
        kind = "image" if is_img else classify_text(preview)
        items.append(
            {
                "id": cid,
                "raw_line": line,
                "preview": preview,
                "full_text": None if is_img else preview,
                "kind": kind,
                "pinned": False,
                "img_bytes": None,
            }
        )
    return items


def decode_cliphist_bytes(cid: str) -> bytes:
    try:
        return subprocess.check_output(["cliphist", "decode", cid], stderr=subprocess.DEVNULL)
    except Exception:
        return b""


# ---------------------------------------------------------------------------
# Custom Cairo Artwork Widgets
# ---------------------------------------------------------------------------
def _rounded_rect_path(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float, top_only: bool = False) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    if top_only:
        cr.line_to(x + w, y + h)
        cr.line_to(x, y + h)
    else:
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class ArtHeaderCanvas(Gtk.DrawingArea):
    """
    Signature skewed-parallelogram live-wallpaper art header with Matugen color grading,
    slanted neon accent stripes, geometric dot matrix, vector emblem, and palette orbs.
    """

    def __init__(self, pal: Dict[str, str]):
        super().__init__()
        self.pal = pal
        self.set_size_request(-1, 72)
        self._banner_surf: Optional[cairo.ImageSurface] = None
        self._banner_loaded = False
        self.connect("draw", self._on_draw)

    def _ensure_banner(self, w: int, h: int) -> None:
        if not self._banner_loaded:
            self._banner_loaded = True
            self._banner_surf = load_wallpaper_banner_surface(max(520, int(w * 0.70)), max(72, h))

    def _on_draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = widget.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        if w <= 2 or h <= 2:
            return False

        self._ensure_banner(int(w), int(h))

        p = self.pal
        sr, sg, sb = hex_to_rgb(p["surface_container_low"])
        pr, pg, pb = hex_to_rgb(p["primary"])
        scr, scg, scb = hex_to_rgb(p["secondary"])
        tr, tg, tb = hex_to_rgb(p["tertiary"])
        pcr, pcg, pcb = hex_to_rgb(p["primary_container"])

        cr.save()
        _rounded_rect_path(cr, 0, 0, w, h, 18.0, top_only=True)
        cr.clip()

        # 1. Base rich Material 3 gradient
        base_grad = cairo.LinearGradient(0, 0, w, h)
        base_grad.add_color_stop_rgba(0.0, sr, sg, sb, 1.0)
        base_grad.add_color_stop_rgba(0.55, pcr * 0.45 + sr * 0.55, pcg * 0.45 + sg * 0.55, pcb * 0.45 + sb * 0.55, 1.0)
        base_grad.add_color_stop_rgba(1.0, sr * 0.85, sg * 0.85, sb * 0.85, 1.0)
        cr.set_source(base_grad)
        cr.paint()

        # 2. Subtle geometric dot grid on left half
        cr.set_source_rgba(pr, pg, pb, 0.11)
        for gx in range(18, int(w * 0.48), 14):
            for gy in range(10, int(h) - 6, 14):
                cr.arc(gx, gy, 1.1, 0, math.tau)
                cr.fill()

        # 3. Slanted parallelogram live wallpaper slice on the right ~62%
        seam_top_x = w * 0.39
        seam_bot_x = seam_top_x - 28.0

        cr.save()
        cr.new_path()
        cr.move_to(seam_top_x, 0)
        cr.line_to(w, 0)
        cr.line_to(w, h)
        cr.line_to(seam_bot_x, h)
        cr.close_path()
        cr.clip()

        if self._banner_surf is not None:
            bw = self._banner_surf.get_width()
            bh = self._banner_surf.get_height()
            slice_w = w - seam_bot_x
            scale = max(slice_w / max(1, bw), h / max(1, bh))
            cr.save()
            cr.translate(seam_bot_x, (h - bh * scale) / 2.0)
            cr.scale(scale, scale)
            cr.set_source_surface(self._banner_surf, 0, 0)
            cr.paint_with_alpha(0.74)
            cr.restore()

            # Smooth atmospheric duotone fade from seam into the wallpaper art
            fade = cairo.LinearGradient(seam_bot_x, 0, w, 0)
            fade.add_color_stop_rgba(0.0, sr, sg, sb, 0.92)
            fade.add_color_stop_rgba(0.28, sr, sg, sb, 0.36)
            fade.add_color_stop_rgba(0.75, pcr, pcg, pcb, 0.22)
            fade.add_color_stop_rgba(1.0, sr, sg, sb, 0.62)
            cr.set_source(fade)
            cr.paint()
        else:
            # Procedural geometric prism art fallback when no wallpaper image exists
            for i in range(6):
                ox = seam_bot_x + i * 74
                cr.move_to(ox + 26, 0)
                cr.line_to(ox + 68, 0)
                cr.line_to(ox + 42, h)
                cr.line_to(ox, h)
                cr.close_path()
                cr.set_source_rgba(pr, pg, pb, 0.08 + (i % 3) * 0.05)
                cr.fill()

        # Soft topographic wave shimmer across the art slice
        cr.set_line_width(1.2)
        for wave_i in range(3):
            cr.move_to(seam_bot_x - 10, h * (0.28 + wave_i * 0.24))
            for sx in range(int(seam_bot_x), int(w) + 12, 16):
                wy = h * (0.28 + wave_i * 0.24) + math.sin(sx * 0.025 + wave_i * 1.4) * 7.5
                cr.line_to(sx, wy)
            cr.set_source_rgba(pr, pg, pb, 0.22 - wave_i * 0.05)
            cr.stroke()
        cr.restore()

        # 4. Crisp slanted accent ribbons along the diagonal cut (wallpicker signature!)
        cr.set_line_width(2.2)
        cr.move_to(seam_top_x, 0)
        cr.line_to(seam_bot_x, h)
        cr.set_source_rgba(pr, pg, pb, 0.85)
        cr.stroke()

        cr.set_line_width(1.1)
        cr.move_to(seam_top_x - 8, 0)
        cr.line_to(seam_bot_x - 8, h)
        cr.set_source_rgba(tr, tg, tb, 0.45)
        cr.stroke()

        # 5. Custom geometric layered-clipboard emblem on the left
        ex, ey = 20.0, 17.0
        # Back tilted card
        cr.save()
        cr.translate(ex + 17, ey + 19)
        cr.rotate(-0.14)
        _rounded_rect_path(cr, -13, -15, 26, 30, 6.0)
        cr.set_source_rgba(tr, tg, tb, 0.26)
        cr.fill()
        cr.restore()
        # Front crisp card
        _rounded_rect_path(cr, ex + 4, ey + 5, 26, 30, 6.5)
        cr.set_source_rgba(pr, pg, pb, 0.22)
        cr.fill_preserve()
        cr.set_source_rgba(pr, pg, pb, 0.92)
        cr.set_line_width(1.6)
        cr.stroke()
        # Top clip tab
        _rounded_rect_path(cr, ex + 10.5, ey + 1.5, 13, 6, 3.0)
        cr.set_source_rgba(pr, pg, pb, 0.95)
        cr.fill()
        # Mini text bars inside emblem
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(1.8)
        cr.set_source_rgba(pr, pg, pb, 0.9)
        cr.move_to(ex + 10, ey + 16)
        cr.line_to(ex + 24, ey + 16)
        cr.move_to(ex + 10, ey + 21.5)
        cr.line_to(ex + 21, ey + 21.5)
        cr.move_to(ex + 10, ey + 27)
        cr.line_to(ex + 18, ey + 27)
        cr.stroke()

        # 6. Three live Matugen palette orbs in bottom-right of banner
        orbs = [(pr, pg, pb), (scr, scg, scb), (tr, tg, tb)]
        for idx, (or_, og_, ob_) in enumerate(orbs):
            cx = w - 64.0 + idx * 14.0
            cy = h - 14.0
            cr.arc(cx, cy, 4.3, 0, math.tau)
            cr.set_source_rgba(or_, og_, ob_, 0.95)
            cr.fill()
            cr.arc(cx, cy, 4.3, 0, math.tau)
            cr.set_source_rgba(sr, sg, sb, 0.7)
            cr.set_line_width(1.0)
            cr.stroke()

        # Bottom subtle separator line
        cr.move_to(0, h - 0.5)
        cr.line_to(w, h - 0.5)
        cr.set_source_rgba(pr, pg, pb, 0.22)
        cr.set_line_width(1.0)
        cr.stroke()

        cr.restore()
        return False


class PreviewArtCanvas(Gtk.DrawingArea):
    """Subtle procedural topographic contour & slanted geometric art backdrop for the compact preview pane."""

    def __init__(self, pal: Dict[str, str]):
        super().__init__()
        self.pal = pal
        self.connect("draw", self._on_draw)

    def _on_draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = widget.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        if w <= 2 or h <= 2:
            return False

        p = self.pal
        sr, sg, sb = hex_to_rgb(p["surface_container"])
        pr, pg, pb = hex_to_rgb(p["primary"])
        tr, tg, tb = hex_to_rgb(p["tertiary"])

        cr.save()
        _rounded_rect_path(cr, 0, 0, w, h, 14.0)
        cr.clip()

        # Base container fill
        cr.set_source_rgba(sr, sg, sb, 0.96)
        cr.paint()

        # Soft radial accent glow in bottom-right corner
        glow = cairo.RadialGradient(w * 0.88, h * 0.86, 6, w * 0.88, h * 0.86, max(w, h) * 0.72)
        glow.add_color_stop_rgba(0.0, pr, pg, pb, 0.14)
        glow.add_color_stop_rgba(0.55, tr, tg, tb, 0.04)
        glow.add_color_stop_rgba(1.0, sr, sg, sb, 0.0)
        cr.set_source(glow)
        cr.paint()

        # Delicate topographic wave contours along bottom-right
        cr.set_line_width(1.0)
        for i in range(6):
            r_base = 34.0 + i * 24.0
            cr.new_path()
            for deg in range(180, 275, 4):
                rad = math.radians(deg)
                wobble = math.sin(rad * 4.0 + i * 0.7) * 5.0
                px = w + 12.0 + math.cos(rad) * (r_base + wobble)
                py = h + 12.0 + math.sin(rad) * (r_base + wobble)
                if deg == 180:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            cr.set_source_rgba(pr, pg, pb, 0.13 - i * 0.015)
            cr.stroke()

        # Subtle slanted accent notches in top-right corner
        for k in range(3):
            ox = w - 16.0 - k * 9.0
            cr.move_to(ox, 0)
            cr.line_to(ox - 10.0, 18.0)
            cr.set_source_rgba(pr, pg, pb, 0.22 - k * 0.05)
            cr.set_line_width(1.3)
            cr.stroke()

        cr.restore()
        return False


class ColorSwatchCanvas(Gtk.DrawingArea):
    """Artistic skewed color swatch card shown in preview when a #hex color is selected."""

    def __init__(self, pal: Dict[str, str]):
        super().__init__()
        self.pal = pal
        self.hex_val = "#b4befe"
        self.set_size_request(-1, 140)
        self.connect("draw", self._on_draw)

    def set_hex(self, hex_val: str) -> None:
        self.hex_val = hex_val.strip()
        self.queue_draw()

    def _on_draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = widget.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        r, g, b = hex_to_rgb(self.hex_val)
        sr, sg, sb = hex_to_rgb(self.pal["surface_container_high"])
        txr, txg, txb = hex_to_rgb(self.pal["on_surface"])

        # Skewed parallelogram swatch card
        pad = 16.0
        skew = 18.0
        cr.move_to(pad + skew, pad)
        cr.line_to(w - pad, pad)
        cr.line_to(w - pad - skew, h - 38.0)
        cr.line_to(pad, h - 38.0)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 1.0)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.25)
        cr.set_line_width(1.5)
        cr.stroke()

        # RGB label below
        cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.5)
        txt = f"{self.hex_val.upper()}   rgb({int(r*255)}, {int(g*255)}, {int(b*255)})"
        ext = cr.text_extents(txt)
        cr.set_source_rgba(txr, txg, txb, 0.92)
        cr.move_to((w - ext.width) / 2.0, h - 14.0)
        cr.show_text(txt)
        return False


# ---------------------------------------------------------------------------
# Main Layer-Shell Popup Window
# ---------------------------------------------------------------------------
class CosmicClipPopup(Gtk.Window):
    FILTERS = [
        ("All", "All"),
        ("Pinned", "★ Pin"),
        ("Text", "Text"),
        ("Images", "Img"),
        ("URLs", "URL"),
        ("Code", "Code"),
    ]

    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.pal = load_palette()
        self.pins = load_pins()
        self.history_items = list_cliphist()
        self.items_by_id: Dict[str, dict] = {it["id"]: it for it in self.history_items}
        self.filtered_items: List[dict] = []
        self.active_filter = "All"
        self.stop_event = threading.Event()
        self._updating_list = False
        self._active_image_id: Optional[str] = None
        self._filter_buttons: Dict[str, Gtk.Button] = {}

        # Determine compact popup card dimensions based on active monitor
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() if disp else None
        if mon is None and disp and disp.get_n_monitors() > 0:
            mon = disp.get_monitor(0)
        geo = mon.get_geometry() if mon else Gdk.Rectangle()
        mon_w = geo.width if geo.width > 0 else 1920
        mon_h = geo.height if geo.height > 0 else 1080
        self.card_w = min(780, max(620, mon_w - 80))
        self.card_h = min(475, max(400, mon_h - 80))

        self.set_title("COSMIC Clip")
        self.set_decorated(False)
        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if visual is not None:
            self.set_visual(visual)

        self._use_layer_shell = HAS_LAYER_SHELL and GtkLayerShell.is_supported()
        if self._use_layer_shell:
            GtkLayerShell.init_for_window(self)
            GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
            GtkLayerShell.set_namespace(self, "cosmic-clip")
            GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)
            GtkLayerShell.set_exclusive_zone(self, -1)
            for edge in (
                GtkLayerShell.Edge.TOP,
                GtkLayerShell.Edge.BOTTOM,
                GtkLayerShell.Edge.LEFT,
                GtkLayerShell.Edge.RIGHT,
            ):
                GtkLayerShell.set_anchor(self, edge, True)
                GtkLayerShell.set_margin(self, edge, 0)
        else:
            self.set_default_size(self.card_w, self.card_h)
            self.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
            self.set_type_hint(Gdk.WindowTypeHint.DIALOG)

        self._apply_css()
        self._build_ui()

        self.connect("draw", self._on_window_draw)
        self.connect("key-press-event", self._on_key_press)
        self.connect("button-press-event", self._on_backdrop_click)
        self.connect("destroy", self._on_destroy)

        self._refresh_list()
        self._start_fulltext_preloader()

    def _apply_css(self) -> None:
        p = self.pal
        css = f"""
        * {{
            font-family: "Inter", "Adwaita Sans", "Noto Sans", sans-serif;
        }}
        window {{
            background-color: transparent;
        }}
        #clip-card {{
            background-color: {rgba_css(p['surface'], 0.96)};
            border: 1.5px solid {rgba_css(p['primary'], 0.45)};
            border-radius: 20px;
        }}
        #header-title {{
            color: {p['on_surface']};
            font-size: 14px;
            font-weight: 800;
            letter-spacing: 1.8px;
        }}
        #header-sub {{
            color: {p['on_surface_variant']};
            font-size: 11px;
            font-weight: 500;
        }}
        #close-btn {{
            background-color: {rgba_css(p['surface_container_high'], 0.85)};
            color: {p['on_surface']};
            border: 1px solid {rgba_css(p['outline'], 0.35)};
            border-radius: 14px;
            min-width: 28px;
            min-height: 28px;
            padding: 0;
            font-size: 12px;
            font-weight: 700;
        }}
        #close-btn:hover {{
            background-color: {p['error']};
            color: {p['surface']};
            border-color: {p['error']};
        }}
        #search-entry {{
            background-color: {p['surface_container_high']};
            color: {p['on_surface']};
            border: 1.2px solid {rgba_css(p['outline'], 0.45)};
            border-radius: 16px;
            padding: 4px 12px;
            min-height: 30px;
            font-size: 12.5px;
            caret-color: {p['primary']};
        }}
        #search-entry:focus {{
            border-color: {p['primary']};
            background-color: {p['surface_container']};
        }}
        .filter-chip {{
            background-color: {rgba_css(p['surface_container_high'], 0.75)};
            color: {p['on_surface_variant']};
            border: 1px solid transparent;
            border-radius: 11px;
            padding: 2px 9px;
            min-height: 22px;
            font-size: 11px;
            font-weight: 600;
        }}
        .filter-chip:hover {{
            background-color: {p['surface_container_highest']};
            color: {p['on_surface']};
        }}
        .filter-chip.active {{
            background-color: {p['primary']};
            color: {p['on_primary']};
        }}
        #clear-chip {{
            background-color: transparent;
            color: {p['on_surface_variant']};
            border: 1px solid {rgba_css(p['outline'], 0.32)};
            border-radius: 11px;
            padding: 2px 9px;
            min-height: 22px;
            font-size: 10.5px;
            font-weight: 600;
        }}
        #clear-chip:hover {{
            background-color: {rgba_css(p['error'], 0.22)};
            color: {p['error']};
            border-color: {p['error']};
        }}
        #list-scroll {{
            background-color: {rgba_css(p['surface_container'], 0.90)};
            border: 1px solid {rgba_css(p['outline_variant'], 0.55)};
            border-radius: 14px;
        }}
        #clip-list {{
            background-color: transparent;
            padding: 4px;
        }}
        #clip-list row {{
            background-color: transparent;
            border-radius: 10px;
            border: 1px solid transparent;
            padding: 5px 8px;
            margin: 1px 0;
        }}
        #clip-list row:hover {{
            background-color: {rgba_css(p['surface_container_high'], 0.72)};
        }}
        #clip-list row:selected {{
            background-color: {rgba_css(p['primary_container'], 0.52)};
            border: 1px solid {rgba_css(p['primary'], 0.78)};
        }}
        .keycap {{
            background-color: {rgba_css(p['surface_container_highest'], 0.95)};
            color: {p['primary']};
            border: 1px solid {rgba_css(p['primary'], 0.30)};
            border-radius: 6px;
            padding: 1px 5px;
            font-size: 10px;
            font-weight: 700;
            font-family: monospace;
        }}
        .keycap-pin {{
            background-color: {rgba_css(p['tertiary'], 0.20)};
            color: {p['tertiary']};
            border: 1px solid {rgba_css(p['tertiary'], 0.50)};
            border-radius: 6px;
            padding: 1px 5px;
            font-size: 10.5px;
            font-weight: 700;
        }}
        .keycap-dot {{
            color: {rgba_css(p['on_surface_variant'], 0.55)};
            font-size: 11px;
            padding: 1px 5px;
        }}
        .row-text {{
            color: {p['on_surface']};
            font-size: 12.2px;
        }}
        .kind-pill {{
            background-color: {rgba_css(p['surface_container_highest'], 0.85)};
            color: {p['on_surface_variant']};
            border-radius: 6px;
            padding: 1px 6px;
            font-size: 9.5px;
            font-weight: 700;
        }}
        .kind-img {{
            background-color: {rgba_css(p['tertiary'], 0.18)};
            color: {p['tertiary']};
        }}
        .kind-url {{
            background-color: {rgba_css(p['secondary'], 0.18)};
            color: {p['secondary']};
        }}
        .kind-code {{
            background-color: {rgba_css(p['primary'], 0.18)};
            color: {p['primary']};
        }}
        #preview-wrap {{
            border: 1px solid {rgba_css(p['outline_variant'], 0.55)};
            border-radius: 14px;
        }}
        #preview-meta {{
            color: {p['primary']};
            font-size: 10.5px;
            font-weight: 700;
            letter-spacing: 0.4px;
        }}
        #preview-text, #preview-text text {{
            background-color: transparent;
            color: {p['on_surface']};
            font-family: "JetBrains Mono", "Fira Code", monospace;
            font-size: 11px;
        }}
        .act-btn {{
            background-color: {rgba_css(p['surface_container_high'], 0.90)};
            color: {p['on_surface']};
            border: 1px solid {rgba_css(p['outline'], 0.35)};
            border-radius: 12px;
            padding: 3px 9px;
            min-height: 24px;
            font-size: 11px;
            font-weight: 600;
        }}
        .act-btn:hover {{
            border-color: {p['primary']};
            background-color: {p['surface_container_highest']};
        }}
        #copy-btn {{
            background-color: {p['primary']};
            color: {p['on_primary']};
            border: none;
            border-radius: 12px;
            padding: 3px 12px;
            min-height: 24px;
            font-size: 11px;
            font-weight: 700;
        }}
        #copy-btn:hover {{
            background-color: {p['on_surface']};
            color: {p['surface']};
        }}
        #footer-hint {{
            color: {rgba_css(p['on_surface_variant'], 0.78)};
            font-size: 10px;
        }}
        scrollbar slider {{
            min-width: 5px;
            min-height: 24px;
            border-radius: 3px;
            background-color: {rgba_css(p['outline'], 0.45)};
        }}
        scrollbar slider:hover {{
            background-color: {p['primary']};
        }}
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_ui(self) -> None:
        # Outer wrapper centers the compact popup card inside the full-screen overlay
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_halign(Gtk.Align.CENTER)
        outer.set_valign(Gtk.Align.CENTER)
        self.add(outer)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.card.set_name("clip-card")
        self.card.set_size_request(self.card_w, self.card_h)
        outer.pack_start(self.card, False, False, 0)

        # 1. Dynamic Live-Wallpaper Cairo Art Header
        header_overlay = Gtk.Overlay()
        header_overlay.set_size_request(-1, 72)
        self.art_header = ArtHeaderCanvas(self.pal)
        header_overlay.add(self.art_header)

        hdr_fg = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hdr_fg.set_margin_start(62)
        hdr_fg.set_margin_end(14)
        hdr_fg.set_margin_top(14)
        hdr_fg.set_margin_bottom(14)

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_col.set_valign(Gtk.Align.CENTER)
        title_lbl = Gtk.Label(label="CLIPBOARD")
        title_lbl.set_name("header-title")
        title_lbl.set_halign(Gtk.Align.START)
        self.sub_lbl = Gtk.Label(label="")
        self.sub_lbl.set_name("header-sub")
        self.sub_lbl.set_halign(Gtk.Align.START)
        title_col.pack_start(title_lbl, False, False, 0)
        title_col.pack_start(self.sub_lbl, False, False, 0)
        hdr_fg.pack_start(title_col, True, True, 0)

        close_btn = Gtk.Button(label="✕")
        close_btn.set_name("close-btn")
        close_btn.set_can_focus(False)
        close_btn.set_valign(Gtk.Align.START)
        close_btn.connect("clicked", lambda _: self.quit_cleanly())
        hdr_fg.pack_end(close_btn, False, False, 0)

        header_overlay.add_overlay(hdr_fg)
        self.card.pack_start(header_overlay, False, False, 0)

        # Inner body container
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.set_margin_start(12)
        body.set_margin_end(12)
        body.set_margin_top(10)
        body.set_margin_bottom(8)
        self.card.pack_start(body, True, True, 0)

        # 2. Compact Search Entry
        self.search = Gtk.Entry()
        self.search.set_name("search-entry")
        self.search.set_placeholder_text("Search full clipboard history…  (Tab filters · Alt+1..9 quick copy)")
        self.search.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "edit-find-symbolic")
        self.search.connect("changed", lambda _: self._refresh_list())
        body.pack_start(self.search, False, False, 0)

        # 3. Inline Filter Chips + Clear button
        chip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        for fid, label in self.FILTERS:
            btn = Gtk.Button(label=label)
            btn.set_can_focus(False)
            btn.get_style_context().add_class("filter-chip")
            if fid == self.active_filter:
                btn.get_style_context().add_class("active")
            btn.connect("clicked", lambda _, f=fid: self._set_filter(f))
            self._filter_buttons[fid] = btn
            chip_row.pack_start(btn, False, False, 0)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.set_name("clear-chip")
        clear_btn.set_can_focus(False)
        clear_btn.set_tooltip_text("Clear unpinned history (Ctrl+Shift+Del)")
        clear_btn.connect("clicked", lambda _: self._clear_unpinned())
        chip_row.pack_end(clear_btn, False, False, 0)
        body.pack_start(chip_row, False, False, 0)

        # 4. Compact Split Content: Left List (~64%) | Right Slim Preview (~36%)
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        body.pack_start(split, True, True, 0)

        left_w = int((self.card_w - 34) * 0.63)
        right_w = (self.card_w - 34) - left_w

        # Left List
        self.list_scroll = Gtk.ScrolledWindow()
        self.list_scroll.set_name("list-scroll")
        self.list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list_scroll.set_size_request(left_w, -1)

        self.listbox = Gtk.ListBox()
        self.listbox.set_name("clip-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(False)
        self.listbox.connect("row-selected", self._on_row_selected)
        self.listbox.connect("row-activated", lambda *_: self._copy_selected())
        self.list_scroll.add(self.listbox)
        split.pack_start(self.list_scroll, True, True, 0)

        # Right Slim Artistic Preview Pane
        preview_overlay = Gtk.Overlay()
        preview_overlay.set_name("preview-wrap")
        preview_overlay.set_size_request(right_w, -1)
        self.preview_bg = PreviewArtCanvas(self.pal)
        preview_overlay.add(self.preview_bg)

        pv_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pv_box.set_margin_start(10)
        pv_box.set_margin_end(10)
        pv_box.set_margin_top(9)
        pv_box.set_margin_bottom(9)

        self.preview_meta = Gtk.Label(label="PREVIEW")
        self.preview_meta.set_name("preview-meta")
        self.preview_meta.set_halign(Gtk.Align.START)
        self.preview_meta.set_ellipsize(Pango.EllipsizeMode.END)
        pv_box.pack_start(self.preview_meta, False, False, 0)

        # Preview Stack: Text | Image | Color Swatch
        self.preview_stack = Gtk.Stack()
        self.preview_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.preview_stack.set_transition_duration(90)

        txt_scroll = Gtk.ScrolledWindow()
        txt_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.preview_text = Gtk.TextView()
        self.preview_text.set_name("preview-text")
        self.preview_text.set_editable(False)
        self.preview_text.set_cursor_visible(False)
        self.preview_text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.preview_text.set_can_focus(False)
        txt_scroll.add(self.preview_text)
        self.preview_stack.add_named(txt_scroll, "text")

        self.preview_img = Gtk.Image()
        self.preview_img.set_halign(Gtk.Align.CENTER)
        self.preview_img.set_valign(Gtk.Align.CENTER)
        self.preview_stack.add_named(self.preview_img, "image")

        self.preview_color = ColorSwatchCanvas(self.pal)
        self.preview_stack.add_named(self.preview_color, "color")

        pv_box.pack_start(self.preview_stack, True, True, 0)

        # Compact Action Footer inside Preview
        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)

        self.pin_btn = Gtk.Button(label="★ Pin")
        self.pin_btn.set_can_focus(False)
        self.pin_btn.get_style_context().add_class("act-btn")
        self.pin_btn.connect("clicked", lambda _: self._toggle_pin_selected())
        act_row.pack_start(self.pin_btn, False, False, 0)

        self.del_btn = Gtk.Button(label="Del")
        self.del_btn.set_can_focus(False)
        self.del_btn.get_style_context().add_class("act-btn")
        self.del_btn.connect("clicked", lambda _: self._delete_selected())
        act_row.pack_start(self.del_btn, False, False, 0)

        copy_btn = Gtk.Button(label="Paste ↵")
        copy_btn.set_name("copy-btn")
        copy_btn.set_can_focus(False)
        copy_btn.set_tooltip_text("Enter: Auto-paste (Ctrl+V)  ·  Shift+Enter: Terminal paste (Ctrl+Shift+V)  ·  Ctrl+Enter: Copy only")
        copy_btn.connect("clicked", lambda _: self._copy_selected("normal"))
        act_row.pack_end(copy_btn, False, False, 0)

        pv_box.pack_end(act_row, False, False, 0)
        preview_overlay.add_overlay(pv_box)
        split.pack_end(preview_overlay, False, False, 0)

        # 5. Ultra-slim Footer Hint Bar
        hint = Gtk.Label(label="↑/↓ Nav  ·  ↵ Paste  ·  ⇧↵ Term Paste  ·  ^↵ Copy  ·  Alt+1..9  ·  Tab Filter  ·  ^P Pin  ·  Del  ·  Esc")
        hint.set_name("footer-hint")
        hint.set_halign(Gtk.Align.CENTER)
        body.pack_end(hint, False, False, 0)

    def _on_window_draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        if self._use_layer_shell:
            # Subtle transparent dim backdrop behind the centered popup card
            cr.set_source_rgba(0.03, 0.02, 0.04, 0.28)
        else:
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()

        # Soft floating elevation shadow right under the centered card
        if self._use_layer_shell and hasattr(self, "card"):
            alloc = self.card.get_allocation()
            if alloc.width > 10 and alloc.height > 10:
                cr.set_operator(cairo.OPERATOR_OVER)
                for spread, alpha in ((18, 0.10), (10, 0.16), (4, 0.22)):
                    _rounded_rect_path(
                        cr,
                        alloc.x - spread * 0.5,
                        alloc.y - spread * 0.2 + 6,
                        alloc.width + spread,
                        alloc.height + spread,
                        20.0 + spread * 0.35,
                    )
                    cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
                    cr.fill()
        return False

    def _on_backdrop_click(self, widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if not self._use_layer_shell:
            return False
        alloc = self.card.get_allocation()
        inside = (
            alloc.x <= event.x <= alloc.x + alloc.width
            and alloc.y <= event.y <= alloc.y + alloc.height
        )
        if not inside:
            self.quit_cleanly()
            return True
        return False

    # -----------------------------------------------------------------------
    # Background Full-Text & Image Decoders
    # -----------------------------------------------------------------------
    def _start_fulltext_preloader(self) -> None:
        cids = [it["id"] for it in self.history_items if it["kind"] != "image"][:90]
        if not cids:
            return

        def worker() -> None:
            for cid in cids:
                if self.stop_event.is_set():
                    return
                raw = decode_cliphist_bytes(cid)
                if self.stop_event.is_set():
                    return
                if raw:
                    txt = raw.decode("utf-8", errors="replace")
                    GLib.idle_add(self._on_full_text_ready, cid, txt)

        threading.Thread(target=worker, daemon=True).start()

    def _on_full_text_ready(self, cid: str, full_text: str) -> bool:
        if self.stop_event.is_set():
            return False
        it = self.items_by_id.get(cid)
        if not it:
            return False
        it["full_text"] = full_text
        it["kind"] = classify_text(full_text)
        if self.search.get_text().strip():
            self._refresh_list()
        else:
            sel = self._get_selected_item()
            if sel and sel["id"] == cid:
                self._show_preview(it)
        return False

    def _request_image_decode(self, cid: str) -> None:
        def worker() -> None:
            if self.stop_event.is_set():
                return
            IMG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_f = IMG_CACHE_DIR / f"{cid}.bin"
            if cache_f.exists():
                data = cache_f.read_bytes()
            else:
                data = decode_cliphist_bytes(cid)
                if data:
                    try:
                        cache_f.write_bytes(data)
                    except OSError:
                        pass
            if data and not self.stop_event.is_set():
                GLib.idle_add(self._on_image_ready, cid, data)

        threading.Thread(target=worker, daemon=True).start()

    def _on_image_ready(self, cid: str, raw_bytes: bytes) -> bool:
        if self.stop_event.is_set():
            return False
        it = self.items_by_id.get(cid)
        if not it:
            return False
        it["img_bytes"] = raw_bytes
        sel = self._get_selected_item()
        if sel and sel["id"] == cid:
            self._show_preview(it)
        return False

    # -----------------------------------------------------------------------
    # Filtering, Rendering Rows & Preview Sync
    # -----------------------------------------------------------------------
    def _combined_items(self) -> List[dict]:
        combined: List[dict] = []
        seen_hashes = set()
        for pin in self.pins:
            txt = pin.get("text", "")
            h = hashlib.md5(txt.encode("utf-8")).hexdigest()
            seen_hashes.add(h)
            combined.append(
                {
                    "id": f"pin:{h}",
                    "raw_line": None,
                    "preview": txt,
                    "full_text": txt,
                    "kind": classify_text(txt),
                    "pinned": True,
                    "img_bytes": None,
                }
            )
        for it in self.history_items:
            if it["kind"] != "image":
                txt = it["full_text"] or it["preview"]
                h = hashlib.md5(txt.encode("utf-8")).hexdigest()
                if h in seen_hashes:
                    continue
            combined.append(it)
        return combined

    def _matches_filter(self, it: dict) -> bool:
        f = self.active_filter
        if f == "All":
            return True
        if f == "Pinned":
            return it["pinned"]
        if f == "Images":
            return it["kind"] == "image"
        if f == "URLs":
            return it["kind"] == "url"
        if f == "Code":
            return it["kind"] == "code"
        if f == "Text":
            return it["kind"] in ("text", "color")
        return True

    def _make_row(self, it: dict, rank: int) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_can_focus(False)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add(box)

        # Keycap / Pin badge
        if it["pinned"]:
            b = Gtk.Label(label="★")
            b.get_style_context().add_class("keycap-pin")
        elif rank <= 9:
            b = Gtk.Label(label=str(rank))
            b.get_style_context().add_class("keycap")
        else:
            b = Gtk.Label(label="·")
            b.get_style_context().add_class("keycap-dot")
        b.set_width_chars(2)
        b.set_halign(Gtk.Align.CENTER)
        box.pack_start(b, False, False, 0)

        # Inline swatch for #hex color
        if it["kind"] == "color":
            sw = Gtk.DrawingArea()
            sw.set_size_request(14, 14)
            sw.set_valign(Gtk.Align.CENTER)
            col_hex = it["preview"].strip()

            def _draw_sw(_w, cr, hx=col_hex):
                rr, gg, bb = hex_to_rgb(hx)
                _rounded_rect_path(cr, 0.5, 0.5, 13, 13, 4.0)
                cr.set_source_rgba(rr, gg, bb, 1.0)
                cr.fill_preserve()
                cr.set_source_rgba(1, 1, 1, 0.35)
                cr.set_line_width(1.0)
                cr.stroke()
                return False

            sw.connect("draw", _draw_sw)
            box.pack_start(sw, False, False, 0)

        # Clean summary label
        if it["kind"] == "image":
            summary = format_image_label(it["preview"])
        else:
            txt = (it["full_text"] or it["preview"]).strip()
            summary = " ".join(txt.splitlines())
            if len(summary) > 120:
                summary = summary[:119] + "…"

        lbl = Gtk.Label(label=summary)
        lbl.set_halign(Gtk.Align.START)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.get_style_context().add_class("row-text")
        box.pack_start(lbl, True, True, 0)

        # Compact kind tag
        tag_map = {"image": "IMG", "url": "URL", "code": "CODE", "color": "HEX", "text": "TXT"}
        tag = Gtk.Label(label=tag_map.get(it["kind"], "TXT"))
        tag.get_style_context().add_class("kind-pill")
        if it["kind"] in ("image", "url", "code"):
            tag.get_style_context().add_class(f"kind-{it['kind']}")
        box.pack_end(tag, False, False, 0)

        row.show_all()
        return row

    def _refresh_list(self) -> None:
        q = self.search.get_text().strip()
        all_items = self._combined_items()
        pin_count = len(self.pins)
        sub_txt = f"{len(self.history_items)} items" + (f"  ·  ★ {pin_count} pinned" if pin_count else "")
        self.sub_lbl.set_text(sub_txt)

        scored: List[Tuple[int, int, dict]] = []
        for idx, it in enumerate(all_items):
            if not self._matches_filter(it):
                continue
            hay = (
                f"image {format_image_label(it['preview'])} {it['preview']}"
                if it["kind"] == "image"
                else (it["full_text"] or it["preview"])
            )
            sc = fuzzy_score(q, hay)
            if sc > 0:
                boost = 50 if (not q and it["pinned"]) else 0
                scored.append((sc + boost, -idx, it))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        self.filtered_items = [x[2] for x in scored[:MAX_VISIBLE_ROWS]]

        self._updating_list = True
        for child in self.listbox.get_children():
            self.listbox.remove(child)

        for rank, it in enumerate(self.filtered_items, start=1):
            self.listbox.add(self._make_row(it, rank))
        self._updating_list = False

        if self.filtered_items:
            first = self.listbox.get_row_at_index(0)
            if first is not None:
                self.listbox.select_row(first)
                self._scroll_to_row(0)
                self._show_preview(self.filtered_items[0])
        else:
            self.preview_meta.set_text("NO MATCHES")
            self.preview_text.get_buffer().set_text("")
            self.preview_stack.set_visible_child_name("text")

    def _get_selected_index(self) -> int:
        row = self.listbox.get_selected_row()
        return row.get_index() if row is not None else -1

    def _get_selected_item(self) -> Optional[dict]:
        idx = self._get_selected_index()
        if 0 <= idx < len(self.filtered_items):
            return self.filtered_items[idx]
        return None

    def _scroll_to_row(self, idx: int) -> None:
        row = self.listbox.get_row_at_index(idx)
        if row is None:
            return
        adj = self.list_scroll.get_vadjustment()
        alloc = row.get_allocation()
        if alloc.height <= 0:
            return
        top = alloc.y
        bot = alloc.y + alloc.height
        val = adj.get_value()
        page = adj.get_page_size()
        if top < val:
            adj.set_value(top)
        elif bot > val + page:
            adj.set_value(bot - page)

    def _on_row_selected(self, _lb: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if self._updating_list or row is None:
            return
        idx = row.get_index()
        if 0 <= idx < len(self.filtered_items):
            self._show_preview(self.filtered_items[idx])

    def _show_preview(self, it: dict) -> None:
        self.pin_btn.set_label("★ Unpin" if it["pinned"] else "★ Pin")
        self.pin_btn.set_sensitive(it["kind"] != "image")

        if it["kind"] == "image":
            self._active_image_id = it["id"]
            if it["img_bytes"] is None:
                self.preview_meta.set_text("IMAGE  ·  LOADING…")
                self.preview_text.get_buffer().set_text("Decoding image preview…")
                self.preview_stack.set_visible_child_name("text")
                self._request_image_decode(it["id"])
                return
            data = it["img_bytes"]
            try:
                loader = GdkPixbuf.PixbufLoader()
                loader.write(data)
                loader.close()
                pb = loader.get_pixbuf()
                if pb is not None:
                    ow, oh = pb.get_width(), pb.get_height()
                    kb = max(1, len(data) // 1024)
                    self.preview_meta.set_text(f"IMG  ·  {ow}×{oh}  ·  {kb} KB")
                    max_w, max_h = 232, 225
                    scale = min(max_w / max(1, ow), max_h / max(1, oh), 1.0)
                    sw = max(1, int(ow * scale))
                    sh = max(1, int(oh * scale))
                    scaled = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
                    self.preview_img.set_from_pixbuf(scaled)
                    self.preview_stack.set_visible_child_name("image")
                    return
            except Exception:
                pass
            self.preview_meta.set_text("IMG  ·  BINARY")
            self.preview_text.get_buffer().set_text(format_image_label(it["preview"]))
            self.preview_stack.set_visible_child_name("text")
            return

        if it["kind"] == "color":
            txt = (it["full_text"] or it["preview"]).strip()
            pin_lbl = "★ " if it["pinned"] else ""
            self.preview_meta.set_text(f"{pin_lbl}HEX COLOR  ·  {txt.upper()}")
            self.preview_color.set_hex(txt)
            self.preview_stack.set_visible_child_name("color")
            return

        txt = it["full_text"] or it["preview"]
        lines = txt.count("\n") + 1
        chars = len(txt)
        pin_lbl = "★ " if it["pinned"] else ""
        self.preview_meta.set_text(f"{pin_lbl}{it['kind'].upper()}  ·  {lines}L  ·  {chars}c")
        self.preview_text.get_buffer().set_text(txt[:16000])
        self.preview_stack.set_visible_child_name("text")

    # -----------------------------------------------------------------------
    # Actions
    # -----------------------------------------------------------------------
    def _set_filter(self, fid: str) -> None:
        self.active_filter = fid
        for k, btn in self._filter_buttons.items():
            ctx = btn.get_style_context()
            if k == fid:
                ctx.add_class("active")
            else:
                ctx.remove_class("active")
        self._refresh_list()

    def _cycle_filter(self, step: int = 1) -> None:
        ids = [f[0] for f in self.FILTERS]
        idx = (ids.index(self.active_filter) + step) % len(ids)
        self._set_filter(ids[idx])

    def _copy_item(self, it: dict, paste_mode: str = "normal", paste_delay: float = 0.08) -> None:
        if it["kind"] == "image":
            data = it["img_bytes"] or decode_cliphist_bytes(it["id"])
        else:
            txt = it["full_text"]
            if txt is None and not it["pinned"]:
                txt = decode_cliphist_bytes(it["id"]).decode("utf-8", errors="replace")
            if txt is None:
                txt = it["preview"]
            data = txt.encode("utf-8")

        # Close the EXCLUSIVE layer-shell overlay FIRST so Wayland releases
        # keyboard focus (allowing both wl-copy to register immediately and
        # focus to return cleanly to the underlying app before auto-paste).
        self.quit_cleanly()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)

        if not data:
            return

        # Write payload to a private runtime temp file and let a tiny detached
        # helper run wl-copy -> brief settle -> ydotool paste -> unlink.
        try:
            tmp_path = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"cosmic-clip-paste-{os.getpid()}.bin"
            tmp_path.write_bytes(data)
            paste_cmd = ""
            if paste_mode == "normal":
                paste_cmd = f" && sleep {paste_delay:.2f} && ydotool key 29:1 47:1 47:0 29:0"
            elif paste_mode == "terminal":
                paste_cmd = f" && sleep {paste_delay:.2f} && ydotool key 29:1 42:1 47:1 47:0 42:0 29:0"
            cmd = f'sleep 0.04 && wl-copy < "{tmp_path}"{paste_cmd}; rm -f "{tmp_path}"'
            subprocess.Popen(
                ["sh", "-c", cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

    def _copy_selected(self, paste_mode: str = "normal") -> None:
        it = self._get_selected_item()
        if it is not None:
            self._copy_item(it, paste_mode=paste_mode)

    def _toggle_pin_selected(self) -> None:
        it = self._get_selected_item()
        if it is None or it["kind"] == "image":
            return
        txt = it["full_text"] or it["preview"]
        if it["pinned"]:
            self.pins = [p for p in self.pins if p.get("text") != txt]
        else:
            if not any(p.get("text") == txt for p in self.pins):
                self.pins.insert(0, {"text": txt})
        save_pins(self.pins)
        self._refresh_list()

    def _delete_selected(self) -> None:
        idx = self._get_selected_index()
        it = self._get_selected_item()
        if it is None:
            return
        if it["pinned"]:
            txt = it["full_text"] or it["preview"]
            self.pins = [p for p in self.pins if p.get("text") != txt]
            save_pins(self.pins)
        elif it["raw_line"]:
            subprocess.run(
                ["cliphist", "delete"],
                input=(it["raw_line"] + "\n").encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.history_items = [x for x in self.history_items if x["id"] != it["id"]]
            self.items_by_id.pop(it["id"], None)
        self._refresh_list()
        if self.filtered_items:
            target = min(idx, len(self.filtered_items) - 1)
            row = self.listbox.get_row_at_index(target)
            if row:
                self.listbox.select_row(row)
                self._scroll_to_row(target)

    def _clear_unpinned(self) -> None:
        subprocess.run(["cliphist", "wipe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.history_items.clear()
        self.items_by_id.clear()
        self._refresh_list()

    def _move_selection(self, delta: int) -> None:
        n = len(self.filtered_items)
        if n == 0:
            return
        cur = self._get_selected_index()
        nxt = max(0, min(n - 1, (cur if cur >= 0 else 0) + delta))
        row = self.listbox.get_row_at_index(nxt)
        if row is not None:
            self.listbox.select_row(row)
            self._scroll_to_row(nxt)

    # -----------------------------------------------------------------------
    # Keyboard Navigation
    # -----------------------------------------------------------------------
    def _on_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        key = event.keyval
        state = event.state
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & Gdk.ModifierType.MOD1_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)

        if key == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
            else:
                self.quit_cleanly()
            return True

        if key == Gdk.KEY_Down:
            self._move_selection(1)
            return True
        if key == Gdk.KEY_Up:
            self._move_selection(-1)
            return True
        if key == Gdk.KEY_Page_Down:
            self._move_selection(6)
            return True
        if key == Gdk.KEY_Page_Up:
            self._move_selection(-6)
            return True

        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if ctrl:
                self._copy_selected("none")
            elif shift:
                self._copy_selected("terminal")
            else:
                self._copy_selected("normal")
            return True

        if key == Gdk.KEY_Tab:
            self._cycle_filter(1)
            return True
        if key == Gdk.KEY_ISO_Left_Tab:
            self._cycle_filter(-1)
            return True

        if ctrl and key in (Gdk.KEY_p, Gdk.KEY_P):
            self._toggle_pin_selected()
            return True
        if ctrl and shift and key == Gdk.KEY_Delete:
            self._clear_unpinned()
            return True
        if key == Gdk.KEY_Delete or (ctrl and key in (Gdk.KEY_d, Gdk.KEY_D)):
            self._delete_selected()
            return True

        # Alt+1..9 instant quick-paste
        if alt and Gdk.KEY_1 <= key <= Gdk.KEY_9:
            idx = key - Gdk.KEY_1
            if idx < len(self.filtered_items):
                self._copy_item(self.filtered_items[idx], paste_mode="normal", paste_delay=0.16)
            return True

        # Keep typing focused in search entry automatically
        if not self.search.has_focus() and not (ctrl or alt):
            self.search.grab_focus()
        return False

    def quit_cleanly(self) -> None:
        self.stop_event.set()
        self.destroy()
        Gtk.main_quit()

    def _on_destroy(self, *_args) -> None:
        self.stop_event.set()


# ---------------------------------------------------------------------------
# Single-Instance Toggle & Entry Point
# ---------------------------------------------------------------------------
def _toggle_existing_instance() -> bool:
    """If another cosmic-clip popup is open, close it and return True."""
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if pid > 1 and pid != os.getpid():
                cmdline = Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8", errors="ignore")
                if "cosmic-clip" in cmdline or "clip.py" in cmdline:
                    os.kill(pid, signal.SIGTERM)
                    try:
                        PID_FILE.unlink()
                    except OSError:
                        pass
                    return True
        except Exception:
            pass
    return False


def _cleanup_pid() -> None:
    try:
        if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink()
    except OSError:
        pass


def main() -> int:
    if _toggle_existing_instance():
        return 0

    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(_cleanup_pid)

    win = CosmicClipPopup()

    def _sig_quit(*_a):
        win.quit_cleanly()
        return False

    try:
        from gi.repository import GLibUnix
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _sig_quit)
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _sig_quit)
    except Exception:
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _sig_quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _sig_quit)

    win.show_all()
    win.search.grab_focus()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
