#!/usr/bin/env python3
"""
COSMIC WallPicker — Fast Material 3 & Skewed Parallelogram (skwd-wall style)
Wallpaper Selector for COSMIC Desktop (cosmic-bg).
"""

import atexit
import colorsys
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageFilter, ImageOps
from PyQt6.QtCore import (
    QEasingCurve,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------
def _default_wallpaper_dir() -> Path:
    cands = [Path.home() / "Shared_Storage/Pictures/Wallpapers"]
    try:
        pic = subprocess.check_output(["xdg-user-dir", "PICTURES"], stderr=subprocess.DEVNULL, text=True).strip()
        if pic:
            cands.append(Path(pic) / "Wallpapers")
    except Exception:
        pass
    cands.extend([Path.home() / "Pictures/Wallpapers", Path.home() / "Wallpapers"])
    for cand in cands:
        if cand.exists():
            return cand
    return cands[1] if len(cands) > 1 else Path.home() / "Pictures/Wallpapers"


DEFAULT_WALLPAPER_DIR = _default_wallpaper_dir()
COSMIC_BG_FILES = [
    Path.home() / ".config/cosmic/com.system76.CosmicBackground.Dark/v1/all",
    Path.home() / ".config/cosmic/com.system76.CosmicBackground.Light/v1/all",
    Path.home() / ".config/cosmic/com.system76.CosmicBackground/v1/all",
]
CONFIG_DIR = Path.home() / ".config/cosmic-wallpicker"
CONFIG_FILE = CONFIG_DIR / "config.json"
WALLPAPER_COLORS_FILE = CONFIG_DIR / "wallpaper_colors.json"


def wallpaper_pref_key(image_path: str) -> str:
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
CACHE_DIR = Path.home() / ".cache/cosmic-wallpicker/thumbs"
REALESRGAN_BIN = Path.home() / ".local/share/cosmic-wallpicker/realesrgan/realesrgan-ncnn-vulkan"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".bmp", ".gif"}

THUMB_W = 420
THUMB_H = 560

# Material 3 Dynamic Surface Palette (loaded from Matugen cache if present)
M3_SURFACE = QColor(24, 24, 34, 238)
M3_SURFACE_CONTAINER = QColor(36, 36, 50, 242)
M3_SURFACE_HIGH = QColor(49, 50, 68, 245)
M3_PRIMARY = QColor(180, 190, 254)
M3_ON_PRIMARY = QColor(24, 24, 37)
M3_TEXT = QColor(230, 232, 245)
M3_SUBTEXT = QColor(166, 173, 200)
M3_OUTLINE = QColor(108, 112, 134, 110)

M3_HEX = {
    "surface": "#181822",
    "surface_container": "#242432",
    "surface_high": "#313244",
    "primary": "#b4befe",
    "on_primary": "#181825",
    "on_surface": "#e6e8f5",
    "on_surface_variant": "#a6adc8",
    "outline": "#6c7086",
}


def _load_wallpicker_palette() -> None:
    global M3_SURFACE, M3_SURFACE_CONTAINER, M3_SURFACE_HIGH, M3_PRIMARY, M3_ON_PRIMARY, M3_TEXT, M3_SUBTEXT, M3_OUTLINE
    pal_file = Path.home() / ".cache/cosmic-wallpicker/palette.json"
    if not pal_file.exists():
        return
    try:
        c = json.loads(pal_file.read_text(encoding="utf-8"))
        def _qc(key: str, fallback: str, alpha: int = 255) -> QColor:
            col = QColor(c.get(key, fallback))
            col.setAlpha(alpha)
            return col
        M3_SURFACE = _qc("surface", "#181822", 238)
        M3_SURFACE_CONTAINER = _qc("surface_container", "#242432", 242)
        M3_SURFACE_HIGH = _qc("surface_container_high", "#313244", 245)
        M3_PRIMARY = _qc("primary", "#b4befe", 255)
        M3_ON_PRIMARY = _qc("on_primary", "#181825", 255)
        M3_TEXT = _qc("on_surface", "#e6e8f5", 255)
        M3_SUBTEXT = _qc("on_surface_variant", "#a6adc8", 255)
        M3_OUTLINE = _qc("outline", "#6c7086", 115)
        M3_HEX.update({
            "surface": c.get("surface", M3_HEX["surface"]),
            "surface_container": c.get("surface_container", M3_HEX["surface_container"]),
            "surface_high": c.get("surface_container_high", M3_HEX["surface_high"]),
            "primary": c.get("primary", M3_HEX["primary"]),
            "on_primary": c.get("on_primary", M3_HEX["on_primary"]),
            "on_surface": c.get("on_surface", M3_HEX["on_surface"]),
            "on_surface_variant": c.get("on_surface_variant", M3_HEX["on_surface_variant"]),
            "outline": c.get("outline", M3_HEX["outline"]),
        })
    except Exception:
        pass


_load_wallpicker_palette()


# ---------------------------------------------------------------------------
# Config & COSMIC Integration
# ---------------------------------------------------------------------------
COSMIC_THEME_DARK_V2 = Path.home() / ".config/cosmic/com.system76.CosmicTheme.Dark/v2"
COSMIC_THEME_BUILDER_V2 = Path.home() / ".config/cosmic/com.system76.CosmicTheme.Dark.Builder/v2"
COSMIC_BUNDLE_THEME_V2 = Path.home() / ".config/cosmic/com.system76.CosmicThemeBundle.custom-dark.Theme/v2"
COSMIC_BUNDLE_BUILDER_V2 = Path.home() / ".config/cosmic/com.system76.CosmicThemeBundle.custom-dark.Builder/v2"


def load_config() -> dict:
    defaults = {
        "wallpaper_dir": "",  # empty = auto-detect via _default_wallpaper_dir()
        "card_style": "parallelogram",  # "parallelogram" | "rounded"
        "skew_px": 42,
        "auto_theme": True,
        "theme_mode": "auto",  # "auto" | "silver" | "charcoal" | "off"
        "last_category": "All",
        "last_wallpaper": "",
    }
    try:
        if CONFIG_FILE.exists():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            defaults.update(data)
            if "theme_mode" not in data:
                defaults["theme_mode"] = "auto" if defaults.get("auto_theme", True) else "off"
    except Exception:
        pass
    return defaults


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_current_cosmic_wallpaper() -> Optional[str]:
    for bg_file in COSMIC_BG_FILES:
        try:
            if bg_file.exists():
                text = bg_file.read_text(encoding="utf-8")
                m = re.search(r'source:\s*Path\("([^"]+)"\)', text)
                if m:
                    return m.group(1)
        except Exception:
            pass
    return None


def get_current_active_wallpaper() -> Optional[str]:
    """Read currently displayed wallpaper from awww (covers static, GIF, & animated WebP), falling back to cosmic-bg."""
    if shutil.which("awww"):
        try:
            out = subprocess.check_output(["awww", "query"], stderr=subprocess.DEVNULL, text=True, timeout=1.5)
            for line in out.splitlines():
                m = re.search(r"currently displaying:\s*image:\s*(.+)$", line)
                if m:
                    cand = m.group(1).strip()
                    if cand and os.path.exists(cand):
                        return cand
        except Exception:
            pass
    return get_current_cosmic_wallpaper()


def _update_single_bg_file(bg_file: Path, escaped: str) -> bool:
    bg_file.parent.mkdir(parents=True, exist_ok=True)
    if bg_file.exists():
        text = bg_file.read_text(encoding="utf-8")
        if re.search(r'source:\s*Path\("[^"]*"\)', text):
            new_text = re.sub(
                r'source:\s*Path\("[^"]*"\)',
                f'source: Path("{escaped}")',
                text,
                count=1,
            )
        else:
            new_text = re.sub(
                r"source:\s*[^,\n]+",
                f'source: Path("{escaped}")',
                text,
                count=1,
            )
    else:
        new_text = (
            "(\n"
            '    output: "all",\n'
            f'    source: Path("{escaped}"),\n'
            "    filter_by_theme: false,\n"
            "    rotation_frequency: 300,\n"
            "    transition_duration: 500,\n"
            "    filter_method: Lanczos,\n"
            "    scaling_mode: Zoom,\n"
            "    sampling_method: Alphanumeric,\n"
            ")\n"
        )

    # Write in-place so cosmic-bg's inotify watcher triggers immediately
    with open(bg_file, "w", encoding="utf-8") as f:
        f.write(new_text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.chmod(bg_file, 0o644)
    except OSError:
        pass
    return True


def extract_material_accent(image_path: str) -> Tuple[float, float, float]:
    """Extract a vibrant, readable Material You accent RGB (0.0-1.0) from a wallpaper."""
    with Image.open(image_path) as im:
        im = im.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
        # Quantize to 12 dominant colors
        quant = im.quantize(colors=12, method=Image.Quantize.MEDIANCUT)
        palette = quant.getpalette()
        counts = quant.getcolors() or []

    best_score = -1.0
    best_rgb = (0.7176, 0.7412, 0.9725)  # Catppuccin Lavender fallback

    for count, idx in counts:
        r = palette[idx * 3] / 255.0
        g = palette[idx * 3 + 1] / 255.0
        b = palette[idx * 3 + 2] / 255.0
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        # Prefer saturated, mid-to-bright colors (avoid black/white/muddy greys)
        if v < 0.18 or s < 0.12:
            continue
        score = (s ** 1.4) * (1.0 - abs(v - 0.72)) * (count ** 0.35)
        if score > best_score:
            best_score = score
            # Normalize into a pleasant Material 3 dark-mode accent range
            ns = max(0.45, min(0.82, s))
            nv = max(0.76, min(0.95, max(v, 0.80)))
            best_rgb = colorsys.hsv_to_rgb(h, ns, nv)

    return best_rgb


def _rgba_hex(r: float, g: float, b: float, a: float = 1.0) -> str:
    ri = max(0, min(255, int(round(r * 255))))
    gi = max(0, min(255, int(round(g * 255))))
    bi = max(0, min(255, int(round(b * 255))))
    ai = max(0, min(255, int(round(a * 255))))
    return f"#{ri:02X}{gi:02X}{bi:02X}{ai:02X}"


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


def apply_cosmic_theme_from_wallpaper(
    image_path: str, scheme: str = "auto", source_index: int = 0
) -> bool:
    """Launch full Material You 3 sync asynchronously so WallPicker closes & ripples instantly."""
    try:
        sync_script = Path(__file__).resolve().parent / "theme_sync.py"
        if not sync_script.exists():
            return False
        cmd = [sys.executable, str(sync_script), image_path, "--scheme", scheme]
        if source_index:
            cmd.extend(["--index", str(int(source_index))])
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def is_animated_image(path: str) -> bool:
    low = path.lower()
    if low.endswith(".gif"):
        try:
            with Image.open(path) as im:
                return getattr(im, "n_frames", 1) > 1
        except Exception:
            return True
    if low.endswith(".webp"):
        cached = _META_CACHE.get(path)
        if cached:
            return cached[4]
        try:
            with Image.open(path) as im:
                return bool(getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1)
        except Exception:
            return False
    return False


def get_live_refresh_fps() -> int:
    try:
        scr = QGuiApplication.primaryScreen()
        if scr and scr.refreshRate() >= 50:
            return int(round(scr.refreshRate()))
    except Exception:
        pass
    return 60


def set_wallpaper_with_awww(image_path: str, async_run: bool = False) -> bool:
    """Apply wallpaper via awww on Wayland's background layer with a smooth circular ripple."""
    if not shutil.which("awww"):
        return False

    fps = max(60, min(144, get_live_refresh_fps()))

    # Ensure awww-daemon is running
    check = subprocess.run(["awww", "query"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if check.returncode != 0 and shutil.which("awww-daemon"):
        subprocess.Popen(
            ["awww-daemon"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(20):
            time.sleep(0.05)
            if subprocess.run(["awww", "query"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break

    if is_animated_image(image_path):
        # Two-stage instant GIF apply:
        # 1) Immediately ripple-in frame 0 (instant, <50ms, native refresh rate, zero stall)
        # 2) Swap to the live animated GIF seamlessly with --transition-type none
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        frame0 = CACHE_DIR / (hashlib.md5(image_path.encode("utf-8")).hexdigest() + "_f0.png")
        try:
            if not frame0.exists():
                with Image.open(image_path) as im:
                    im.seek(0)
                    im.convert("RGB").save(frame0, "PNG")
        except Exception:
            frame0 = None

        if frame0 and frame0.exists():
            shell_cmd = (
                f'awww img {shlex.quote(str(frame0))} --resize crop '
                f'--transition-type grow --transition-pos center '
                f'--transition-duration 0.85 --transition-fps {fps} --transition-bezier .22,1,.36,1 && '
                f'awww img {shlex.quote(image_path)} --resize crop --filter Nearest --transition-type none'
            )
            subprocess.Popen(
                ["sh", "-c", shell_cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True

    cmd = [
        "awww",
        "img",
        image_path,
        "--resize", "crop",
        "--transition-type", "grow",
        "--transition-pos", "center",
        "--transition-duration", "0.85",
        "--transition-fps", str(fps),
        "--transition-bezier", ".22,1,.36,1",
    ]
    if async_run:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True

    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0


def set_cosmic_wallpaper(image_path: str) -> bool:
    """Update COSMIC's Dark, Light, and default cosmic-bg configs live."""
    escaped = image_path.replace("\\", "\\\\").replace('"', '\\"')
    ok = False
    for bg_file in COSMIC_BG_FILES:
        try:
            if _update_single_bg_file(bg_file, escaped):
                ok = True
        except Exception:
            pass
    return ok


# ---------------------------------------------------------------------------
# Fast Recursive Scanner (skips .git and hidden dirs)
# ---------------------------------------------------------------------------
def scan_wallpapers(root_dir: Path) -> Tuple[List[dict], List[str]]:
    items: List[dict] = []
    categories = set()
    root_str = str(root_dir)

    if not root_dir.exists():
        return items, []

    for dirpath, dirnames, filenames in os.walk(root_str):
        # Prune hidden directories (like .git) in-place for speed
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        dirnames.sort()

        rel_dir = os.path.relpath(dirpath, root_str)
        top_cat = "Root" if rel_dir == "." else rel_dir.split(os.sep)[0]

        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            ext = os.path.splitext(fname)[1].lower()
            if ext in IMAGE_EXTS:
                full_path = os.path.join(dirpath, fname)
                stem = os.path.splitext(fname)[0]
                rel_path = os.path.relpath(full_path, root_str)
                items.append(
                    {
                        "path": full_path,
                        "name": stem,
                        "rel": rel_path,
                        "cat": top_cat,
                        "search": f"{stem} {rel_path}".lower(),
                    }
                )
                categories.add(top_cat)

    return items, sorted(categories)


# ---------------------------------------------------------------------------
# Async Disk-Cached Thumbnail Loader
# ---------------------------------------------------------------------------
class ThumbSignals(QObject):
    loaded = pyqtSignal(str, QImage)


class _SwatchSignals(QObject):
    ready = pyqtSignal(str, list)


_SWATCH_CACHE: Dict[str, List[Dict[str, str]]] = {}


def _load_theme_sync_swatches(image_path: str) -> List[Dict[str, object]]:
    if image_path in _SWATCH_CACHE:
        return _SWATCH_CACHE[image_path]
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import theme_sync  # type: ignore

        sw = theme_sync.extract_matugen_swatches(image_path, count=4)
        _SWATCH_CACHE[image_path] = sw
        return sw
    except Exception:
        return []


class _SwatchTask(QRunnable):
    def __init__(self, path: str, signals: _SwatchSignals):
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self) -> None:
        sw = _load_theme_sync_swatches(self.path)
        try:
            self.signals.ready.emit(self.path, sw)
        except RuntimeError:
            pass


class UpscaleSignals(QObject):
    progress = pyqtSignal(str)
    finished = pyqtSignal(bool, str, str)  # ok, new_path_or_err, message


_META_CACHE: Dict[str, Tuple[int, int, int, int, bool]] = {}  # path -> (mtime_ns, w, h, size_bytes, is_anim)


def fmt_file_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def get_image_meta(path: str) -> Tuple[int, int, int]:
    """Fast cached (width, height, size_bytes) using Pillow header-only read (zero pixel decode)."""
    try:
        st = os.stat(path)
        cached = _META_CACHE.get(path)
        if cached and cached[0] == st.st_mtime_ns:
            return cached[1], cached[2], cached[3]
        with Image.open(path) as im:
            w, h = im.size
            is_anim = bool(getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1)
        _META_CACHE[path] = (st.st_mtime_ns, w, h, st.st_size, is_anim)
        return w, h, st.st_size
    except Exception:
        try:
            return 0, 0, os.path.getsize(path)
        except OSError:
            return 0, 0, 0


def cached_thumb_path(path: str) -> Optional[Path]:
    try:
        st = os.stat(path)
        key = hashlib.md5(f"{path}:{st.st_mtime_ns}:{THUMB_W}x{THUMB_H}".encode("utf-8")).hexdigest()
        p = CACHE_DIR / f"{key}.jpg"
        return p if p.exists() else None
    except OSError:
        return None


def delete_wallpaper_file(path: str, prune_pref: bool = True) -> bool:
    """Safely delete a wallpaper file, its cached thumbnail, and any remembered color pref."""
    tp = cached_thumb_path(path)
    try:
        os.unlink(path)
        _META_CACHE.pop(path, None)
        _SWATCH_CACHE.pop(path, None)
        if tp:
            tp.unlink(missing_ok=True)
        if prune_pref and WALLPAPER_COLORS_FILE.exists():
            k = wallpaper_pref_key(path)
            prefs = load_wallpaper_color_prefs()
            if k in prefs:
                del prefs[k]
                save_wallpaper_color_prefs(prefs)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Hardware-Agnostic Adaptive Upscaling Engine
# ---------------------------------------------------------------------------
_VULKAN_GPU_CACHE: Optional[List[dict]] = None


def _is_on_battery() -> bool:
    """Return True if running on laptop battery power; False on AC or desktop."""
    ps_root = Path("/sys/class/power_supply")
    if not ps_root.exists():
        return False
    saw_battery = False
    for dev in ps_root.iterdir():
        try:
            ptype = (dev / "type").read_text(encoding="utf-8").strip().lower()
            if ptype == "mains":
                if (dev / "online").read_text(encoding="utf-8").strip() == "1":
                    return False
            elif ptype == "battery":
                saw_battery = True
                if (dev / "status").read_text(encoding="utf-8").strip().lower() == "discharging":
                    return True
        except OSError:
            continue
    return False if not saw_battery else False


def _short_gpu_name(name: str) -> str:
    s = re.sub(r"\b(NVIDIA|GeForce|AMD|Radeon|Intel\(R\)|Corporation|Graphics|TM)\b", "", name, flags=re.IGNORECASE)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:22] if s else name[:22]


def _detect_vulkan_gpus() -> List[dict]:
    """Enumerate hardware Vulkan GPUs in exact realesrgan-ncnn-vulkan `-g` order."""
    global _VULKAN_GPU_CACHE
    if _VULKAN_GPU_CACHE is not None:
        return list(_VULKAN_GPU_CACHE)

    gpus: List[dict] = []
    if shutil.which("vulkaninfo"):
        try:
            out = subprocess.check_output(
                ["vulkaninfo"], stderr=subprocess.DEVNULL, text=True, timeout=5
            )
            # Parse per-GPU blocks: GPU0:, GPU1:, ...
            blocks = re.split(r"(?m)^GPU(\d+):\s*$", out)
            for i in range(1, len(blocks) - 1, 2):
                idx = int(blocks[i])
                body = blocks[i + 1]
                m_type = re.search(r"deviceType\s*=\s*PHYSICAL_DEVICE_TYPE_(\w+)", body)
                m_name = re.search(r"deviceName\s*=\s*(.+)", body)
                raw_type = m_type.group(1).upper() if m_type else "OTHER"
                name = m_name.group(1).strip() if m_name else f"GPU {idx}"
                lname = name.lower()
                if raw_type == "CPU" or any(sw in lname for sw in ("llvmpipe", "lavapipe", "swiftshader", "software")):
                    gtype = "cpu"
                elif raw_type == "DISCRETE_GPU":
                    gtype = "discrete"
                elif raw_type == "INTEGRATED_GPU":
                    gtype = "integrated"
                else:
                    gtype = "other"

                # Extract largest DEVICE_LOCAL VRAM heap size
                vram_gb = 0.0
                heap_blocks = re.split(r"memoryHeaps\[\d+\]:", body)
                for hb in heap_blocks[1:]:
                    # Stop at next major section
                    hb_cut = hb.split("memoryTypes:")[0]
                    if "MEMORY_HEAP_DEVICE_LOCAL_BIT" in hb_cut:
                        ms = re.search(r"size\s*=\s*(\d+)", hb_cut)
                        if ms:
                            gb = int(ms.group(1)) / (1024 ** 3)
                            if gb > vram_gb:
                                vram_gb = gb

                gpus.append({
                    "index": idx,
                    "type": gtype,
                    "name": name,
                    "short_name": _short_gpu_name(name),
                    "vram_gb": round(vram_gb, 2),
                })
        except Exception:
            pass

    # Fallback probe when vulkaninfo is not installed (let realesrgan auto-select `-g` = None)
    if not gpus:
        if shutil.which("nvidia-smi"):
            try:
                line = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                    stderr=subprocess.DEVNULL, text=True, timeout=3,
                ).strip().splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                vram_gb = round(float(parts[1]) / 1024.0, 2) if len(parts) > 1 else 4.0
                gpus.append({
                    "index": None,
                    "type": "discrete",
                    "name": parts[0],
                    "short_name": _short_gpu_name(parts[0]),
                    "vram_gb": vram_gb,
                })
            except Exception:
                pass
        if not gpus:
            # Check Linux DRM render nodes for non-NVIDIA AMD/Intel hardware GPUs
            drm = Path("/sys/class/drm")
            if drm.exists():
                for card in sorted(drm.glob("card[0-9]")):
                    vram_file = card / "device/mem_info_vram_total"
                    if vram_file.exists():
                        try:
                            vram_gb = round(int(vram_file.read_text().strip()) / (1024 ** 3), 2)
                            gpus.append({
                                "index": None,
                                "type": "discrete" if vram_gb >= 3.5 else "integrated",
                                "name": f"GPU ({card.name})",
                                "short_name": card.name.upper(),
                                "vram_gb": vram_gb,
                            })
                        except OSError:
                            pass

    _VULKAN_GPU_CACHE = gpus
    return list(gpus)


def get_upscale_profile(
    gpus: Optional[List[dict]] = None,
    on_battery: Optional[bool] = None,
    has_realesrgan: Optional[bool] = None,
) -> dict:
    """
    Choose the optimal upscaling strategy automatically for the current hardware & power state:
      - high_dgpu (dGPU >= 7.5 GB VRAM on AC): realesrgan-x4plus (max photo detail, auto tiles) for static;
        realesr-animevideov3 (auto tiles, up to 240 unique frames) for animated GIF/WebP.
      - mid_dgpu (dGPU < 7.5 GB VRAM, or high-end dGPU on battery): fast realesr-animevideov3 with smart
        2x/3x/4x scale & balanced tiles (minimal battery draw, ~4s on GTX 1650).
      - igpu (integrated GPU only): desktop-safe realesr-animevideov3 (-t 200, -j 1:1:1) for static and
        short animations (<= 24 unique frames); fast CPU Lanczos+UnsharpMask for long GIFs.
      - cpu_only (no Vulkan GPU / software llvmpipe / missing binary): fast CPU Lanczos + UnsharpMask.
    """
    if has_realesrgan is None:
        has_realesrgan = REALESRGAN_BIN.exists()
    if on_battery is None:
        on_battery = _is_on_battery()
    if gpus is None:
        gpus = _detect_vulkan_gpus()

    discrete = [g for g in gpus if g.get("type") == "discrete"]
    integrated = [g for g in gpus if g.get("type") == "integrated"]
    other_hw = [g for g in gpus if g.get("type") == "other"]
    models_dir = REALESRGAN_BIN.parent / "models"
    has_x4plus = (models_dir / "realesrgan-x4plus.bin").exists()

    if has_realesrgan and discrete:
        # Pick the discrete GPU with the most dedicated VRAM
        best = max(discrete, key=lambda g: g.get("vram_gb", 0.0))
        vram = float(best.get("vram_gb", 4.0))
        igpu_fallback = integrated[0]["index"] if integrated else None

        if vram >= 7.5 and not on_battery:
            return {
                "tier": "high_dgpu",
                "backend": "vulkan",
                "gpu_index": best["index"],
                "fallback_gpu_index": igpu_fallback,
                "gpu_label": best.get("short_name") or best.get("name", "dGPU"),
                "vram_gb": vram,
                "on_battery": False,
                "static_model": "realesrgan-x4plus" if has_x4plus else "realesr-animevideov3",
                "static_fixed_scale": "4" if has_x4plus else None,
                "anim_model": "realesr-animevideov3",
                "tile": "0",       # auto-size full VRAM tiles for max speed
                "threads": "2:4:2",
                "webp_quality": 90,
                "webp_method": 2,
                "anim_quality": 85,
                "max_ai_frames": 240,
            }

        tile = "400" if vram >= 3.5 else "256"
        return {
            "tier": "mid_dgpu",
            "backend": "vulkan",
            "gpu_index": best["index"],
            "fallback_gpu_index": igpu_fallback,
            "gpu_label": best.get("short_name") or best.get("name", "dGPU"),
            "vram_gb": vram,
            "on_battery": bool(on_battery),
            "static_model": "realesr-animevideov3",
            "static_fixed_scale": None,
            "anim_model": "realesr-animevideov3",
            "tile": tile,
            "threads": "2:2:2",
            "webp_quality": 86,
            "webp_method": 1,
            "anim_quality": 82,
            "max_ai_frames": 120 if on_battery else 200,
        }

    if has_realesrgan and (integrated or other_hw):
        best = (integrated or other_hw)[0]
        return {
            "tier": "igpu",
            "backend": "vulkan",
            "gpu_index": best["index"],
            "fallback_gpu_index": None,
            "gpu_label": best.get("short_name") or best.get("name", "iGPU"),
            "vram_gb": float(best.get("vram_gb", 0.0)),
            "on_battery": bool(on_battery),
            "static_model": "realesr-animevideov3",
            "static_fixed_scale": None,
            "anim_model": "realesr-animevideov3",
            "tile": "200",         # desktop-safe tile size for shared-RAM iGPUs
            "threads": "1:1:1",
            "webp_quality": 86,
            "webp_method": 1,
            "anim_quality": 82,
            "max_ai_frames": 16 if on_battery else 28,
        }

    return {
        "tier": "cpu_only",
        "backend": "cpu",
        "gpu_index": None,
        "fallback_gpu_index": None,
        "gpu_label": "CPU Lanczos",
        "vram_gb": 0.0,
        "on_battery": bool(on_battery),
        "static_model": "lanczos",
        "static_fixed_scale": None,
        "anim_model": "lanczos",
        "tile": "0",
        "threads": "1:1:1",
        "webp_quality": 88,
        "webp_method": 1,
        "anim_quality": 82,
        "max_ai_frames": 0,
    }


def _cpu_upscale_image(im: Image.Image, max_w: int, max_h: int) -> Image.Image:
    """Fast, crisp hardware-independent CPU upscale fallback (Lanczos + subtle UnsharpMask)."""
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGB")
    sw, sh = im.size
    if sw <= 0 or sh <= 0:
        return im
    factor = min(max_w / sw, max_h / sh)
    if factor > 1.01:
        nw = max(1, int(round(sw * factor)))
        nh = max(1, int(round(sh * factor)))
        im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.15, percent=90, threshold=2))
    elif im.width > max_w or im.height > max_h:
        im.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return im


def _extract_gif_frames(src: Path) -> Tuple[List[Image.Image], List[int]]:
    """Extract all frames from GIF or animated WebP with proper RGBA compositing & safe durations."""
    frames: List[Image.Image] = []
    durations: List[int] = []
    with Image.open(src) as im:
        n_frames = getattr(im, "n_frames", 1)
        bg_canvas = Image.new("RGB", im.size, (18, 18, 24))
        for idx in range(n_frames):
            im.seek(idx)
            dur = int(im.info.get("duration", 60) or 60)
            durations.append(max(20, min(5000, dur)))
            rgba = im.convert("RGBA")
            comp = bg_canvas.copy()
            comp.paste(rgba, (0, 0), rgba)
            frames.append(comp)
    return frames, durations


class UpscaleTask(QRunnable):
    def __init__(self, src_path: str, signals: UpscaleSignals, profile: Optional[dict] = None):
        super().__init__()
        self.src_path = src_path
        self.signals = signals
        self._profile_override = profile

    def _emit_progress(self, text: str) -> None:
        try:
            self.signals.progress.emit(text)
        except RuntimeError:
            pass

    @staticmethod
    def _build_esrgan_cmd(
        inp: str, outp: str, model: str, scale: str, tile: str, threads: str, gpu_idx: Optional[int]
    ) -> List[str]:
        cmd = [
            str(REALESRGAN_BIN),
            "-i", inp,
            "-o", outp,
            "-n", model,
            "-s", scale,
            "-t", tile,
            "-j", threads,
            "-f", "png",
        ]
        if gpu_idx is not None:
            cmd.extend(["-g", str(gpu_idx)])
        return cmd

    def run(self) -> None:
        profile = self._profile_override or get_upscale_profile()
        if is_animated_image(self.src_path):
            self._upscale_animated(profile)
            return
        self._upscale_static(profile)

    def _upscale_static(self, profile: dict) -> None:
        tmp_png = None
        try:
            src = Path(self.src_path)
            with Image.open(src) as sim:
                sw, sh = sim.size
            if sw >= 2560 or sh >= 1440:
                self.signals.finished.emit(False, "", f"Already crisp ({sw}×{sh}) — no upscaling needed")
                return

            stem = src.stem
            if not stem.endswith("-4k"):
                out_path = src.with_name(f"{stem}-4k.webp")
            else:
                out_path = src.with_suffix(".webp")

            t0 = time.monotonic()
            used_label = profile["gpu_label"]
            ai_ok = False

            if profile["backend"] == "vulkan" and REALESRGAN_BIN.exists():
                if profile.get("static_fixed_scale"):
                    scale = profile["static_fixed_scale"]
                elif sw <= 960 and sh <= 540:
                    scale = "4"
                elif sw <= 1280 and sh <= 720:
                    scale = "3"
                else:
                    scale = "2"

                fd, tmp_png = tempfile.mkstemp(suffix=".png", prefix="wallpicker_up_")
                os.close(fd)

                # Attempt primary GPU, then optional iGPU fallback if primary Vulkan device fails
                attempts = [(profile["gpu_index"], profile["tile"], profile["threads"], profile["static_model"], scale, profile["gpu_label"])]
                if profile.get("fallback_gpu_index") is not None:
                    fb_scale = "4" if (sw <= 960 and sh <= 540) else ("3" if (sw <= 1280 and sh <= 720) else "2")
                    attempts.append((profile["fallback_gpu_index"], "200", "1:1:1", "realesr-animevideov3", fb_scale, "iGPU"))

                for g_idx, tile, threads, model, sc, lbl in attempts:
                    self._emit_progress(f"Upscaling {src.stem} to 4K on {lbl}…")
                    cmd = self._build_esrgan_cmd(str(src), tmp_png, model, sc, tile, threads, g_idx)
                    try:
                        res = subprocess.run(
                            cmd,
                            cwd=str(REALESRGAN_BIN.parent),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            text=True,
                            timeout=90,
                        )
                        if res.returncode == 0 and os.path.exists(tmp_png) and os.path.getsize(tmp_png) >= 1024:
                            ai_ok = True
                            used_label = lbl
                            break
                    except subprocess.TimeoutExpired:
                        continue

            if ai_ok and tmp_png:
                with Image.open(tmp_png) as im:
                    if im.mode not in ("RGB", "RGBA"):
                        im = im.convert("RGB")
                    if im.width > 3840 or im.height > 2160:
                        im.thumbnail((3840, 2160), Image.Resampling.LANCZOS)
                    w, h = im.size
                    im.save(out_path, "WEBP", quality=profile["webp_quality"], method=profile["webp_method"])
            else:
                # Hardware-agnostic CPU fallback (no GPU / software Vulkan / driver error)
                used_label = "CPU Lanczos"
                self._emit_progress(f"Upscaling {src.stem} to 4K via CPU Lanczos…")
                with Image.open(src) as im:
                    im = ImageOps.exif_transpose(im)
                    up_im = _cpu_upscale_image(im, 3840, 2160)
                    w, h = up_im.size
                    up_im.save(out_path, "WEBP", quality=profile["webp_quality"], method=1)

            # Verify new 4K WebP is valid before deleting the low-res original
            if out_path.exists() and out_path.stat().st_size > 2048:
                with Image.open(out_path) as chk:
                    chk.verify()
                if out_path.resolve() != src.resolve():
                    old_k, new_k = wallpaper_pref_key(str(src)), wallpaper_pref_key(str(out_path))
                    if old_k != new_k and WALLPAPER_COLORS_FILE.exists():
                        prefs = load_wallpaper_color_prefs()
                        if old_k in prefs:
                            prefs[new_k] = prefs.pop(old_k)
                            save_wallpaper_color_prefs(prefs)
                    delete_wallpaper_file(str(src), prune_pref=False)

            dt = time.monotonic() - t0
            sz_str = fmt_file_size(out_path.stat().st_size)
            self.signals.finished.emit(
                True,
                str(out_path),
                f"Upscaled to 4K via {used_label} ({w}×{h}, {sz_str}) in {dt:.1f}s · replaced original",
            )
        except Exception as e:
            self.signals.finished.emit(False, "", f"Upscale error: {e}")
        finally:
            if tmp_png and os.path.exists(tmp_png):
                try:
                    os.unlink(tmp_png)
                except OSError:
                    pass

    def _upscale_animated(self, profile: dict) -> None:
        tmp_dir = None
        try:
            src = Path(self.src_path)
            with Image.open(src) as sim:
                sw, sh = sim.size
                n_frames = getattr(sim, "n_frames", 1)

            # Single-frame .gif is actually a static image -> send to 4K static path
            if n_frames <= 1:
                self._upscale_static(profile)
                return

            # Guard against needlessly upscaling already-HD animated wallpapers (prevents multi-minute stalls!)
            if sw >= 1920 or sh >= 1080:
                self.signals.finished.emit(False, "", f"Already HD ({sw}×{sh}, {n_frames} frames) — no upscaling needed")
                return

            stem = src.stem
            if not stem.endswith("-hd"):
                out_path = src.with_name(f"{stem}-hd.webp")
            else:
                out_path = src.with_suffix(".webp")

            t0 = time.monotonic()
            self._emit_progress(f"Extracting {n_frames} frames from {src.name}…")
            raw_frames, durations = _extract_gif_frames(src)
            if not raw_frames:
                self.signals.finished.emit(False, "", "Could not extract animation frames")
                return

            # Lossless deduplication: identical frames are only upscaled once!
            unique_frames: List[Image.Image] = []
            frame_map: List[int] = []
            seen: Dict[bytes, int] = {}
            for fr in raw_frames:
                digest = hashlib.blake2b(fr.tobytes(), digest_size=16).digest()
                uid = seen.get(digest)
                if uid is None:
                    uid = len(unique_frames)
                    seen[digest] = uid
                    unique_frames.append(fr)
                frame_map.append(uid)

            n_unique = len(unique_frames)
            use_ai = (
                profile["backend"] == "vulkan"
                and REALESRGAN_BIN.exists()
                and n_unique <= int(profile.get("max_ai_frames", 0))
            )

            upscaled_unique: List[Image.Image] = []
            used_label = profile["gpu_label"]

            if use_ai:
                tmp_dir = Path(tempfile.mkdtemp(prefix="wallpicker_gif_"))
                in_dir = tmp_dir / "in"
                up_dir = tmp_dir / "up"
                in_dir.mkdir()
                up_dir.mkdir()

                for uid, fr in enumerate(unique_frames):
                    fr.save(in_dir / f"{uid:05d}.png", "PNG", compress_level=1)

                # Smart scale targeting <= 1920x1080 without wasting GPU work on 4K intermediate frames
                anim_scale = "3" if (sw <= 640 and sh <= 360) else "2"
                anim_tile = "160" if profile["tier"] == "igpu" else profile["tile"]
                cmd = self._build_esrgan_cmd(
                    str(in_dir), str(up_dir),
                    profile["anim_model"], anim_scale, anim_tile, profile["threads"], profile["gpu_index"],
                )
                timeout_s = max(90, n_unique * (6 if profile["tier"] == "igpu" else 3))
                self._emit_progress(f"Upscaling {n_unique} unique frames on {used_label}…")

                proc = subprocess.Popen(
                    cmd,
                    cwd=str(REALESRGAN_BIN.parent),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                deadline = time.monotonic() + timeout_s
                while proc.poll() is None:
                    if time.monotonic() > deadline:
                        proc.kill()
                        proc.wait()
                        break
                    done = sum(1 for _ in up_dir.iterdir())
                    self._emit_progress(f"Upscaling GIF on {used_label} ({done}/{n_unique} frames)…")
                    time.sleep(0.35)

                if proc.returncode == 0:
                    ok_all = True
                    for uid in range(n_unique):
                        fp = up_dir / f"{uid:05d}.png"
                        if not fp.exists():
                            ok_all = False
                            break
                        with Image.open(fp) as fim:
                            fr = fim.convert("RGB")
                            if fr.width > 1920 or fr.height > 1080:
                                fr.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
                            upscaled_unique.append(fr)
                    if not ok_all:
                        upscaled_unique.clear()

            # Hardware-agnostic CPU fallback (iGPU long-GIF protection, CPU-only, or AI failure)
            if len(upscaled_unique) != n_unique:
                upscaled_unique.clear()
                used_label = "CPU Lanczos"
                for uid, fr in enumerate(unique_frames):
                    if uid % 10 == 0 or uid == n_unique - 1:
                        self._emit_progress(f"Upscaling GIF via CPU Lanczos ({uid + 1}/{n_unique} frames)…")
                    upscaled_unique.append(_cpu_upscale_image(fr, 1920, 1080))

            final_frames = [upscaled_unique[uid] for uid in frame_map]
            w, h = final_frames[0].size

            self._emit_progress(f"Encoding {len(final_frames)}-frame animated WebP ({w}×{h})…")
            final_frames[0].save(
                out_path,
                "WEBP",
                save_all=True,
                append_images=final_frames[1:],
                duration=durations[: len(final_frames)],
                loop=0,
                quality=profile["anim_quality"],
                method=1,
            )

            # Strictly verify animated WebP integrity before deleting the original GIF
            if out_path.exists() and out_path.stat().st_size > 2048:
                with Image.open(out_path) as chk:
                    if not getattr(chk, "is_animated", False) or getattr(chk, "n_frames", 0) < 2:
                        raise RuntimeError("Encoded WebP is not a valid multi-frame animation")
                if out_path.resolve() != src.resolve():
                    old_k, new_k = wallpaper_pref_key(str(src)), wallpaper_pref_key(str(out_path))
                    if old_k != new_k and WALLPAPER_COLORS_FILE.exists():
                        prefs = load_wallpaper_color_prefs()
                        if old_k in prefs:
                            prefs[new_k] = prefs.pop(old_k)
                            save_wallpaper_color_prefs(prefs)
                    delete_wallpaper_file(str(src), prune_pref=False)
            else:
                raise RuntimeError("Animated WebP output is missing or too small")

            dt = time.monotonic() - t0
            sz_str = fmt_file_size(out_path.stat().st_size)
            self.signals.finished.emit(
                True,
                str(out_path),
                f"Upscaled animation via {used_label} ({w}×{h}, {len(final_frames)}f, {sz_str}) in {dt:.1f}s · replaced original",
            )
        except Exception as e:
            self.signals.finished.emit(False, "", f"GIF upscale error: {e}")
        finally:
            if tmp_dir and tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)


class ThumbTask(QRunnable):
    def __init__(self, path: str, signals: ThumbSignals):
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self) -> None:
        try:
            st = os.stat(self.path)
            key = hashlib.md5(
                f"{self.path}:{st.st_mtime_ns}:{THUMB_W}x{THUMB_H}".encode("utf-8")
            ).hexdigest()
            cache_file = CACHE_DIR / f"{key}.jpg"

            if cache_file.exists():
                img = QImage(str(cache_file))
                if not img.isNull():
                    self.signals.loaded.emit(self.path, img)
                    return

            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with Image.open(self.path) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGB")
                elif im.mode == "RGBA":
                    bg = Image.new("RGB", im.size, (24, 24, 34))
                    bg.paste(im, mask=im.split()[3])
                    im = bg
                im = ImageOps.fit(
                    im, (THUMB_W, THUMB_H), method=Image.Resampling.LANCZOS
                )
                im.save(cache_file, "JPEG", quality=85, optimize=True)

            img = QImage(str(cache_file))
            if not img.isNull():
                self.signals.loaded.emit(self.path, img)
        except Exception:
            pass


class _WebpAnimPlayer(QObject):
    """Lightweight Pillow-backed preview player for animated WebP (when Qt6 lacks libqwebp QMovie)."""

    frameChanged = pyqtSignal()

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self._path = path
        self._im: Optional[Image.Image] = None
        self._n_frames = 0
        self._idx = 0
        self._pm = QPixmap()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._advance)
        try:
            im = Image.open(path)
            nf = getattr(im, "n_frames", 1)
            if nf > 1:
                self._im = im
                self._n_frames = nf
            else:
                im.close()
        except Exception:
            self._im = None

    def isValid(self) -> bool:
        return self._im is not None and self._n_frames > 1

    def start(self) -> None:
        if self.isValid():
            self._idx = 0
            self._advance()

    def stop(self) -> None:
        self._timer.stop()
        if self._im is not None:
            try:
                self._im.close()
            except Exception:
                pass
            self._im = None

    def currentPixmap(self) -> QPixmap:
        return self._pm

    def _advance(self) -> None:
        if not self._im:
            return
        try:
            self._im.seek(self._idx)
            dur = int(self._im.info.get("duration", 60) or 60)
            frame = ImageOps.fit(self._im.convert("RGB"), (THUMB_W, THUMB_H), method=Image.Resampling.BILINEAR)
            data = frame.tobytes("raw", "RGB")
            qimg = QImage(data, frame.width, frame.height, frame.width * 3, QImage.Format.Format_RGB888).copy()
            self._pm = QPixmap.fromImage(qimg)
            self._idx = (self._idx + 1) % self._n_frames
            self.frameChanged.emit()
            # Cap preview frame rate to <=20fps so animated previews stay cool on battery
            self._timer.start(max(50, min(2000, dur)))
        except Exception:
            self.stop()


# ---------------------------------------------------------------------------
# Parallelogram / Rounded Material 3 Carousel Canvas
# ---------------------------------------------------------------------------
class CarouselWidget(QWidget):
    selectionChanged = pyqtSignal(dict)
    applyRequested = pyqtSignal(dict)

    def __init__(self, card_style: str = "parallelogram", skew_px: int = 42, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.items: List[dict] = []
        self.card_style = card_style
        self.skew_px = skew_px

        self.current_index: int = 0
        self.scroll_pos: float = 0.0
        self.scroll_vel: float = 0.0
        self.target_pos: float = 0.0
        self.hover_index: int = -1
        self._last_tick: float = time.perf_counter()

        self.pixmaps: Dict[str, QPixmap] = {}
        self.pending: set = set()
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(max(2, min(6, (os.cpu_count() or 4))))
        self.signals = ThumbSignals()
        self.signals.loaded.connect(self._on_thumb_loaded)

        # Adaptive refresh-rate spring physics timer (144fps on AC/office, 60fps on battery/home; 0% idle)
        fps = max(60, min(144, get_live_refresh_fps()))
        self.anim_timer = QTimer(self)
        self.anim_timer.setInterval(max(6, int(round(1000.0 / fps))))
        self.anim_timer.timeout.connect(self._tick)

        self._card_hitboxes: List[Tuple[int, QPainterPath]] = []
        self._active_movie: Optional[QMovie] = None
        self._active_movie_path: Optional[str] = None
        self._folder_anim: float = 1.0  # 0.0 -> 1.0 vertical slide + fade on folder switch
        self._folder_badge_text: str = "All"
        self._folder_badge_alpha: float = 0.0

    def trigger_folder_transition(self, folder_name: str, count: int) -> None:
        self._folder_anim = 0.0
        self._folder_badge_text = f"{folder_name}  ·  {count}"
        self._folder_badge_alpha = 1.0
        if not self.anim_timer.isActive():
            self.anim_timer.start()

    def _sync_active_movie(self) -> None:
        if not self.items or self.current_index >= len(self.items):
            self._stop_active_movie()
            return
        path = self.items[self.current_index]["path"]
        if is_animated_image(path):
            if self._active_movie_path == path and self._active_movie:
                return
            self._stop_active_movie()
            movie = QMovie(path)
            if movie.isValid():
                movie.setCacheMode(QMovie.CacheMode.CacheNone)
                movie.setScaledSize(QSize(THUMB_W, THUMB_H))
                movie.frameChanged.connect(self.update)
                movie.start()
                self._active_movie = movie
                self._active_movie_path = path
            else:
                # Fallback for animated WebP when Qt6 imageformats lacks libqwebp
                player = _WebpAnimPlayer(path, self)
                if player.isValid():
                    player.frameChanged.connect(self.update)
                    player.start()
                    self._active_movie = player
                    self._active_movie_path = path
        else:
            self._stop_active_movie()

    def _stop_active_movie(self) -> None:
        if self._active_movie is not None:
            try:
                self._active_movie.stop()
                self._active_movie.frameChanged.disconnect(self.update)
            except Exception:
                pass
            self._active_movie = None
            self._active_movie_path = None

    def set_items(self, items: List[dict], select_path: Optional[str] = None) -> None:
        self.items = items
        idx = 0
        if select_path:
            for i, it in enumerate(items):
                if it["path"] == select_path:
                    idx = i
                    break
        self.current_index = idx
        self.scroll_pos = float(idx)
        self.target_pos = float(idx)
        self._prefetch_around(idx)
        self._sync_active_movie()
        self.update()
        if self.items:
            self.selectionChanged.emit(self.items[idx])

    def set_card_style(self, style: str) -> None:
        self.card_style = style
        self.update()

    def jump_to(self, index: int) -> None:
        if not self.items:
            return
        index = max(0, min(len(self.items) - 1, index))
        self.current_index = index
        self.target_pos = float(index)
        if not self.anim_timer.isActive():
            self._last_tick = time.perf_counter()
            self.anim_timer.start()
        self._prefetch_around(index)
        self._sync_active_movie()
        self.selectionChanged.emit(self.items[index])

    def step(self, delta: int) -> None:
        self.jump_to(self.current_index + delta)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, max(0.001, now - self._last_tick))
        self._last_tick = now

        still_running = False
        # Critically-damped spring physics (buttery smooth at both 60 Hz and 144 Hz)
        disp = self.target_pos - self.scroll_pos
        if abs(disp) < 0.0015 and abs(self.scroll_vel) < 0.01:
            self.scroll_pos = self.target_pos
            self.scroll_vel = 0.0
        else:
            stiffness = 260.0
            damping = 28.0
            accel = stiffness * disp - damping * self.scroll_vel
            self.scroll_vel += accel * dt
            self.scroll_pos += self.scroll_vel * dt
            still_running = True

        if self._folder_anim < 1.0:
            self._folder_anim = min(1.0, self._folder_anim + dt * 4.8)
            still_running = True

        if self._folder_badge_alpha > 0.35:
            self._folder_badge_alpha = max(0.35, self._folder_badge_alpha - dt * 0.9)
            still_running = True

        if not still_running:
            self.anim_timer.stop()
        self.update()

    def _prefetch_around(self, center: int) -> None:
        if not self.items:
            return
        start = max(0, center - 8)
        end = min(len(self.items) - 1, center + 8)
        for i in range(start, end + 1):
            p = self.items[i]["path"]
            if p not in self.pixmaps and p not in self.pending:
                self.pending.add(p)
                self.pool.start(ThumbTask(p, self.signals))

        # Keep RAM bounded: evict thumbnails far from current view
        if len(self.pixmaps) > 120:
            keep = {self.items[i]["path"] for i in range(max(0, center - 35), min(len(self.items), center + 36))}
            for k in list(self.pixmaps.keys()):
                if k not in keep:
                    del self.pixmaps[k]

    def _on_thumb_loaded(self, path: str, img: QImage) -> None:
        self.pending.discard(path)
        self.pixmaps[path] = QPixmap.fromImage(img)
        self.update()

    def _build_card_path(self, rect: QRectF, is_center: bool) -> QPainterPath:
        path = QPainterPath()
        if self.card_style == "parallelogram":
            skew = self.skew_px * (1.0 if is_center else 0.9)
            r = 14.0
            # Parallelogram vertices: top shifted right, bottom shifted left
            tl = QPointF(rect.left() + skew, rect.top())
            tr = QPointF(rect.right(), rect.top())
            br = QPointF(rect.right() - skew, rect.bottom())
            bl = QPointF(rect.left(), rect.bottom())

            # Rounded corners on the parallelogram
            def lerp(a: QPointF, b: QPointF, dist: float) -> QPointF:
                dx, dy = b.x() - a.x(), b.y() - a.y()
                length = max(1e-5, (dx * dx + dy * dy) ** 0.5)
                t = min(0.4, dist / length)
                return QPointF(a.x() + dx * t, a.y() + dy * t)

            p_tl_in = lerp(tl, bl, r)
            p_tl_out = lerp(tl, tr, r)
            p_tr_in = lerp(tr, tl, r)
            p_tr_out = lerp(tr, br, r)
            p_br_in = lerp(br, tr, r)
            p_br_out = lerp(br, bl, r)
            p_bl_in = lerp(bl, br, r)
            p_bl_out = lerp(bl, tl, r)

            path.moveTo(p_tl_out)
            path.lineTo(p_tr_in)
            path.quadTo(tr, p_tr_out)
            path.lineTo(p_br_in)
            path.quadTo(br, p_br_out)
            path.lineTo(p_bl_in)
            path.quadTo(bl, p_bl_out)
            path.lineTo(p_tl_in)
            path.quadTo(tl, p_tl_out)
            path.closeSubpath()
        else:
            path.addRoundedRect(rect, 24.0, 24.0)
        return path

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        self._card_hitboxes.clear()

        if not self.items:
            painter.setPen(M3_SUBTEXT)
            painter.setFont(QFont("Sans Serif", 14))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No wallpapers match your filter")
            return

        w = self.width()
        h = self.height()
        cx = w / 2.0
        # Smooth ease-out vertical slide when switching folders
        folder_ease = 1.0 - (1.0 - self._folder_anim) ** 3
        y_slide = (1.0 - folder_ease) * 34.0
        cy = h / 2.0 + y_slide

        base_h = min(h * 0.84, 480.0)
        center_w = min(base_h * 0.78, 360.0)
        side_w = center_w * 0.62
        gap = 18.0 if self.card_style == "parallelogram" else 22.0

        center_idx = int(round(self.scroll_pos))
        visible_range = range(max(0, center_idx - 5), min(len(self.items), center_idx + 6))

        # Draw outer cards first, center card last (proper z-order)
        ordered = sorted(visible_range, key=lambda i: abs(i - self.scroll_pos), reverse=True)

        for i in ordered:
            offset = i - self.scroll_pos
            dist = abs(offset)
            focus = max(0.0, 1.0 - min(1.0, dist))

            card_w = side_w + (center_w - side_w) * focus
            card_h = base_h * (0.78 + 0.22 * focus)

            # Position along X with smooth spacing
            stride = side_w * 0.86 + gap
            extra_center = (center_w - side_w) * 0.52
            if offset > 0:
                x = cx + offset * stride + extra_center * min(1.0, offset)
            elif offset < 0:
                x = cx + offset * stride - extra_center * min(1.0, -offset)
            else:
                x = cx

            rect = QRectF(x - card_w / 2.0, cy - card_h / 2.0, card_w, card_h)
            if rect.right() < -60 or rect.left() > w + 60:
                continue

            is_center = dist < 0.45
            card_path = self._build_card_path(rect, is_center)
            self._card_hitboxes.append((i, card_path))

            opacity = max(0.28, 1.0 - dist * 0.22) * (0.2 + 0.8 * folder_ease)
            painter.save()
            painter.setOpacity(opacity)

            # Subtle drop shadow for center card
            if focus > 0.3:
                painter.save()
                painter.translate(0, 8 * focus)
                painter.fillPath(card_path, QColor(0, 0, 0, int(110 * focus)))
                painter.restore()

            # Clip and draw thumbnail
            painter.save()
            painter.setClipPath(card_path)
            painter.fillRect(rect, M3_SURFACE_CONTAINER)

            pm = None
            if (
                is_center
                and self._active_movie is not None
                and self._active_movie_path == self.items[i]["path"]
            ):
                pm = self._active_movie.currentPixmap()
            if pm is None or pm.isNull():
                pm = self.pixmaps.get(self.items[i]["path"])
            if pm and not pm.isNull():
                scaled = pm.scaled(
                    int(rect.width()),
                    int(rect.height()),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                sx = (scaled.width() - rect.width()) / 2.0
                sy = (scaled.height() - rect.height()) / 2.0
                painter.drawPixmap(
                    rect,
                    scaled,
                    QRectF(sx, sy, rect.width(), rect.height()),
                )
            else:
                painter.setPen(M3_SUBTEXT)
                painter.setFont(QFont("Sans Serif", 10))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Loading…")

            # Subtle dark gradient at bottom of center card for title readability
            if focus > 0.4:
                grad = QLinearGradient(rect.left(), rect.bottom() - 90, rect.left(), rect.bottom())
                grad.setColorAt(0.0, QColor(17, 17, 27, 0))
                grad.setColorAt(1.0, QColor(17, 17, 27, int(215 * focus)))
                painter.fillRect(QRectF(rect.left(), rect.bottom() - 90, rect.width(), 90), grad)

                painter.setPen(QColor(240, 242, 255, int(255 * focus)))
                title_font = QFont("Sans Serif", 11, QFont.Weight.DemiBold)
                painter.setFont(title_font)
                fm = QFontMetrics(title_font)
                label_w = int(rect.width() - (self.skew_px if self.card_style == "parallelogram" else 24) - 24)
                elided = fm.elidedText(self.items[i]["name"], Qt.TextElideMode.ElideRight, max(60, label_w))
                text_rect = QRectF(rect.left() + 18, rect.bottom() - 40, rect.width() - 36, 28)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

            painter.restore()

            # Material 3 outline / highlight border
            if is_center:
                pen = QPen(M3_PRIMARY, 2.6)
            elif i == self.hover_index:
                pen = QPen(QColor(180, 190, 254, 150), 1.8)
            else:
                pen = QPen(M3_OUTLINE, 1.2)
            painter.setPen(pen)
            painter.drawPath(card_path)
            painter.restore()

        # Subtle, unobtrusive folder pill at top-center of carousel
        if self._folder_badge_text:
            painter.save()
            badge_font = QFont("Sans Serif", 10, QFont.Weight.DemiBold)
            painter.setFont(badge_font)
            fm = QFontMetrics(badge_font)
            tw = fm.horizontalAdvance(self._folder_badge_text)
            pill_w = tw + 28
            pill_h = 26
            pill_rect = QRectF(cx - pill_w / 2.0, 6.0, pill_w, pill_h)
            pill_path = QPainterPath()
            pill_path.addRoundedRect(pill_rect, 13.0, 13.0)
            alpha_boost = max(0.55, self._folder_badge_alpha)
            painter.setOpacity(alpha_boost)
            painter.fillPath(pill_path, QColor(30, 30, 46, 200))
            painter.setPen(QPen(QColor(180, 190, 254, 130), 1.0))
            painter.drawPath(pill_path)
            painter.setPen(M3_PRIMARY)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self._folder_badge_text)
            painter.restore()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta > 0:
            self.step(-1)
        elif delta < 0:
            self.step(1)

    def mouseMoveEvent(self, event) -> None:
        pt = event.position()
        hovered = -1
        for idx, path in reversed(self._card_hitboxes):
            if path.contains(pt):
                hovered = idx
                break
        if hovered != self.hover_index:
            self.hover_index = hovered
            self.setCursor(
                QCursor(Qt.CursorShape.PointingHandCursor)
                if hovered != -1
                else QCursor(Qt.CursorShape.ArrowCursor)
            )
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pt = event.position()
        for idx, path in reversed(self._card_hitboxes):
            if path.contains(pt):
                if idx == self.current_index:
                    self.applyRequested.emit(self.items[idx])
                else:
                    self.jump_to(idx)
                return


# ---------------------------------------------------------------------------
# Fullscreen Circular Ripple Reveal Overlay (0% idle cost — closes after 650ms)
# ---------------------------------------------------------------------------
class RippleTransitionWindow(QWidget):
    def __init__(self, image_path: str, duration_ms: int = 680, on_done=None):
        super().__init__()
        self.on_done = on_done
        self.duration_ms = max(250, duration_ms)
        self.elapsed_ms = 0
        self.progress = 0.0
        self._applied_bg = False
        self.image_path = image_path

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        screen = QGuiApplication.primaryScreen()
        geo = screen.geometry() if screen else QRectF(0, 0, 1920, 1080).toRect()
        self.setGeometry(geo)

        # Load & scale wallpaper to screen size (Zoom/Cover mode matching cosmic-bg)
        pm = QPixmap(image_path)
        if not pm.isNull():
            scaled = pm.scaled(
                geo.width(),
                geo.height(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = (scaled.width() - geo.width()) // 2
            sy = (scaled.height() - geo.height()) // 2
            self.wallpaper = scaled.copy(sx, sy, geo.width(), geo.height())
        else:
            self.wallpaper = QPixmap()

        self.max_radius = ((geo.width() / 2.0) ** 2 + (geo.height() / 2.0) ** 2) ** 0.5 + 80.0

        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)

    def start(self) -> None:
        self.showFullScreen()
        self.timer.start()

    def _tick(self) -> None:
        self.elapsed_ms += 16
        t = min(1.0, self.elapsed_ms / float(self.duration_ms))
        # Smooth ease-out cubic for organic ripple expansion
        self.progress = 1.0 - (1.0 - t) ** 3

        # Apply cosmic-bg slightly before overlay finishes so handoff is seamless
        if not self._applied_bg and t >= 0.72:
            self._applied_bg = True
            set_cosmic_wallpaper(self.image_path)

        self.update()

        if t >= 1.0:
            self.timer.stop()
            if not self._applied_bg:
                set_cosmic_wallpaper(self.image_path)
            # Brief hold (120ms) so cosmic-bg finishes painting underneath
            QTimer.singleShot(120, self._finish)

    def _finish(self) -> None:
        self.close()
        if self.on_done:
            self.on_done()

    def paintEvent(self, event) -> None:
        if self.wallpaper.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        radius = max(1.0, self.max_radius * self.progress)
        feather = 95.0

        # Render the new wallpaper masked by a soft-edged expanding circle
        buf = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        buf.fill(Qt.GlobalColor.transparent)

        bp = QPainter(buf)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.drawPixmap(0, 0, self.wallpaper)

        # Soft radial alpha mask (opaque inside, feathered edge outside)
        grad = QRadialGradient(cx, cy, radius + feather)
        inner_stop = max(0.0, min(0.98, (radius - feather * 0.4) / (radius + feather)))
        grad.setColorAt(0.0, QColor(0, 0, 0, 255))
        grad.setColorAt(inner_stop, QColor(0, 0, 0, 255))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        bp.fillRect(0, 0, w, h, grad)
        bp.end()

        painter.drawImage(0, 0, buf)


# ---------------------------------------------------------------------------
# Help Overlay (Triggered silently via 'H' — never advertised in main UI)
# ---------------------------------------------------------------------------
class HelpOverlay(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setFixedWidth(520)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {M3_HEX['surface']};
                border: 1.5px solid {M3_HEX['primary']};
                border-radius: 22px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)

        title = QLabel("Keyboard Shortcuts")
        title.setStyleSheet(f"color: {M3_HEX['primary']}; font-size: 16px; font-weight: 700;")
        lay.addWidget(title)

        shortcuts = [
            ("← / →  or  Wheel", "Navigate wallpapers"),
            ("Tab  /  Shift+Tab", "Switch wallpaper folder"),
            ("Enter  /  Click", "Apply wallpaper with ripple & theme sync"),
            ("Alt + 1..4", "Apply wallpaper with swatch 1..4 (1 = Auto)"),
            ("Ctrl + U", "Fast GPU Upscale to 4K WebP (replaces original)"),
            ("Ctrl + R", "Jump to a random wallpaper"),
            ("D", "Open Filter & Batch-Delete Manager"),
            ("/  or  Type", "Search wallpapers (click bar or press / for H or D)"),
            ("Esc", "Clear search or close"),
        ]
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        for row, (k, desc) in enumerate(shortcuts):
            kl = QLabel(k)
            kl.setStyleSheet(
                f"color: {M3_HEX['on_surface']}; background-color: {M3_HEX['surface_high']}; "
                f"border-radius: 7px; padding: 3px 9px; font-family: monospace; font-size: 11.5px; font-weight: 600;"
            )
            dl = QLabel(desc)
            dl.setStyleSheet(f"color: {M3_HEX['on_surface_variant']}; font-size: 12px;")
            grid.addWidget(kl, row, 0, Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(dl, row, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        foot = QLabel("Click anywhere or press Esc to close")
        foot.setStyleSheet(f"color: {M3_HEX['outline']}; font-size: 11px; margin-top: 6px;")
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(foot)

        outer.addWidget(card)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 145))

    def mousePressEvent(self, event) -> None:
        self.hide()


# ---------------------------------------------------------------------------
# Filter & Batch-Delete Manager Dialog (Triggered via 'D')
# ---------------------------------------------------------------------------
class ConfirmDeleteDialog(QDialog):
    def __init__(self, parent: QWidget, paths: List[str], total_bytes: int):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {M3_HEX['surface']};
                border: 1.5px solid #f38ba8;
                border-radius: 18px;
            }}
            QLabel {{ background: transparent; border: none; }}
            """
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        hdr = QLabel(f"Delete {len(paths)} wallpaper{'s' if len(paths) != 1 else ''}?")
        hdr.setStyleSheet("color: #f38ba8; font-size: 15px; font-weight: 700;")
        lay.addWidget(hdr)

        sub = QLabel(f"This will permanently delete {fmt_file_size(total_bytes)} from disk:")
        sub.setStyleSheet(f"color: {M3_HEX['on_surface']}; font-size: 12px;")
        lay.addWidget(sub)

        preview_names = [Path(p).name for p in paths[:6]]
        if len(paths) > 6:
            preview_names.append(f"… and {len(paths) - 6} more")
        plist = QLabel("\n".join(f"  • {n}" for n in preview_names))
        plist.setStyleSheet(f"color: {M3_HEX['on_surface_variant']}; font-size: 11.5px;")
        lay.addWidget(plist)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(34)
        cancel_btn.setDefault(True)
        cancel_btn.clicked.connect(self.reject)
        cancel_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {M3_HEX['outline']};
                border-radius: 17px;
                padding: 0 18px;
                font-size: 12px;
            }}
            QPushButton:hover {{ border-color: {M3_HEX['primary']}; }}
            """
        )
        btns.addWidget(cancel_btn)

        del_btn = QPushButton("Delete Permanently")
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setFixedHeight(34)
        del_btn.clicked.connect(self.accept)
        del_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #f38ba8;
                color: #11111b;
                border: none;
                border-radius: 17px;
                padding: 0 18px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #ff9eb8; }
            """
        )
        btns.addWidget(del_btn)
        lay.addLayout(btns)
        root.addWidget(card)


class _MetaScanSignals(QObject):
    finished = pyqtSignal(list)


class _MetaScanTask(QRunnable):
    def __init__(self, items: List[dict], signals: _MetaScanSignals, stop_ev: threading.Event):
        super().__init__()
        self.items = items
        self.signals = signals
        self.stop_ev = stop_ev

    def run(self) -> None:
        enriched = []
        for it in self.items:
            if self.stop_ev.is_set():
                return
            w, h, sz = get_image_meta(it["path"])
            enriched.append({**it, "w": w, "h": h, "size": sz})
        if not self.stop_ev.is_set():
            try:
                self.signals.finished.emit(enriched)
            except RuntimeError:
                pass


class WallpaperManagerDialog(QDialog):
    """Filter wallpapers by folder, file size, width, height, or type & batch-delete with Ctrl/Shift multi-select."""

    deletedAny = pyqtSignal()

    def __init__(self, parent: QWidget, all_items: List[dict], categories: List[str]):
        super().__init__(parent)
        self.setWindowTitle("Filter & Manage Wallpapers")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        self.all_enriched: List[dict] = []
        self.visible_rows: List[dict] = []
        self.categories = categories
        self._stop_ev = threading.Event()
        self._scan_signals = _MetaScanSignals()
        self._scan_signals.finished.connect(self._on_meta_ready)
        self._did_delete = False

        pw = parent.width() if parent else 1200
        ph = parent.height() if parent else 680
        self.resize(min(1060, max(820, int(pw * 0.86))), min(640, max(500, int(ph * 0.90))))

        self._build_ui()
        QThreadPool.globalInstance().start(_MetaScanTask(list(all_items), self._scan_signals, self._stop_ev))

    def closeEvent(self, event) -> None:
        self._stop_ev.set()
        if self._did_delete:
            self.deletedAny.emit()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        card = QFrame()
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {M3_HEX['surface']};
                border: 1.5px solid {M3_HEX['primary']};
                border-radius: 22px;
            }}
            QLabel {{ background: transparent; border: none; color: {M3_HEX['on_surface']}; }}
            QLineEdit, QComboBox {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {M3_HEX['outline']};
                border-radius: 10px;
                padding: 4px 8px;
                font-size: 12px;
                min-height: 24px;
            }}
            QLineEdit:focus, QComboBox:focus {{ border-color: {M3_HEX['primary']}; }}
            QComboBox QAbstractItemView {{
                background-color: {M3_HEX['surface_container']};
                color: {M3_HEX['on_surface']};
                selection-background-color: {M3_HEX['surface_high']};
            }}
            """
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        # Header
        hdr_row = QHBoxLayout()
        title = QLabel("Filter & Cleanup Manager")
        title.setStyleSheet(f"color: {M3_HEX['primary']}; font-size: 15px; font-weight: 700;")
        hdr_row.addWidget(title)
        hdr_row.addStretch(1)

        reset_btn = QPushButton("Reset Filters")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.clicked.connect(self._reset_filters)
        self._style_btn(reset_btn)
        hdr_row.addWidget(reset_btn)

        close_btn = QPushButton("✕")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(32, 32)
        close_btn.clicked.connect(self.close)
        close_btn.setStyleSheet(
            f"QPushButton {{ background: {M3_HEX['surface_high']}; color: {M3_HEX['on_surface']}; "
            f"border: none; border-radius: 16px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: #f38ba8; color: #11111b; }}"
        )
        hdr_row.addWidget(close_btn)
        lay.addLayout(hdr_row)

        # Filter Grid (every field optional — leave blank for Any)
        fg = QGridLayout()
        fg.setHorizontalSpacing(8)
        fg.setVerticalSpacing(6)

        self.folder_cb = QComboBox()
        self.folder_cb.addItem("All Folders")
        for c in self.categories:
            self.folder_cb.addItem(c)
        self.folder_cb.currentIndexChanged.connect(self._apply_filters)

        self.type_cb = QComboBox()
        self.type_cb.addItems(["All Types", "Static Only", "Animated Only"])
        self.type_cb.currentIndexChanged.connect(self._apply_filters)

        self.sort_cb = QComboBox()
        self.sort_cb.addItems([
            "Size: Largest first",
            "Size: Smallest first",
            "Resolution: Lowest first",
            "Resolution: Highest first",
            "Name A–Z",
        ])
        self.sort_cb.currentIndexChanged.connect(self._apply_filters)

        self.min_mb = QLineEdit(); self.min_mb.setPlaceholderText("Min MB")
        self.max_mb = QLineEdit(); self.max_mb.setPlaceholderText("Max MB")
        self.min_w = QLineEdit(); self.min_w.setPlaceholderText("Min W px")
        self.max_w = QLineEdit(); self.max_w.setPlaceholderText("Max W px")
        self.min_h = QLineEdit(); self.min_h.setPlaceholderText("Min H px")
        self.max_h = QLineEdit(); self.max_h.setPlaceholderText("Max H px")

        for le in (self.min_mb, self.max_mb, self.min_w, self.max_w, self.min_h, self.max_h):
            le.setFixedWidth(92)
            le.textChanged.connect(self._apply_filters)

        fg.addWidget(QLabel("Folder"), 0, 0)
        fg.addWidget(self.folder_cb, 0, 1, 1, 2)
        fg.addWidget(QLabel("Type"), 0, 3)
        fg.addWidget(self.type_cb, 0, 4)
        fg.addWidget(QLabel("Sort"), 0, 5)
        fg.addWidget(self.sort_cb, 0, 6, 1, 2)

        fg.addWidget(QLabel("Size (MB)"), 1, 0)
        fg.addWidget(self.min_mb, 1, 1)
        fg.addWidget(self.max_mb, 1, 2)
        fg.addWidget(QLabel("Width"), 1, 3)
        fg.addWidget(self.min_w, 1, 4)
        fg.addWidget(self.max_w, 1, 5)
        fg.addWidget(QLabel("Height"), 1, 6)
        fg.addWidget(self.min_h, 1, 7)
        fg.addWidget(self.max_h, 1, 8)
        lay.addLayout(fg)

        # Multi-select Table (Ctrl+Click, Shift+Click, Ctrl+A just like a file browser)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Wallpaper", "Folder", "Resolution", "Size"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setIconSize(QSize(56, 36))
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._update_sel_summary)
        self.table.installEventFilter(self)
        self.table.setStyleSheet(
            f"""
            QTableWidget {{
                background-color: {M3_HEX['surface_container']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {M3_HEX['outline']};
                border-radius: 14px;
                outline: none;
                font-size: 12px;
            }}
            QHeaderView::section {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface_variant']};
                border: none;
                padding: 6px 10px;
                font-size: 11px;
                font-weight: 700;
            }}
            QTableWidget::item {{ padding: 4px 8px; }}
            QTableWidget::item:selected {{
                background-color: {M3_HEX['primary']};
                color: {M3_HEX['on_primary']};
            }}
            """
        )
        lay.addWidget(self.table, stretch=1)

        # Footer Bar
        foot = QHBoxLayout()
        foot.setSpacing(10)

        self.status_lbl = QLabel("Scanning wallpaper sizes & resolutions…")
        self.status_lbl.setStyleSheet(f"color: {M3_HEX['on_surface_variant']}; font-size: 12px;")
        foot.addWidget(self.status_lbl, stretch=1)

        sel_all_btn = QPushButton("Select All (Ctrl+A)")
        sel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sel_all_btn.clicked.connect(self.table.selectAll)
        self._style_btn(sel_all_btn)
        foot.addWidget(sel_all_btn)

        self.del_btn = QPushButton("Delete Selected (D)")
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._confirm_and_delete)
        self.del_btn.setFixedHeight(34)
        self.del_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #f38ba8;
                color: #11111b;
                border: none;
                border-radius: 17px;
                padding: 0 18px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:disabled {
                background-color: #45475a;
                color: #7f849c;
            }
            QPushButton:hover:!disabled { background-color: #ff9eb8; }
            """
        )
        foot.addWidget(self.del_btn)
        lay.addLayout(foot)

        root.addWidget(card)

    def _style_btn(self, btn: QPushButton) -> None:
        btn.setFixedHeight(32)
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {M3_HEX['outline']};
                border-radius: 16px;
                padding: 0 14px;
                font-size: 11.5px;
            }}
            QPushButton:hover {{ border-color: {M3_HEX['primary']}; }}
            """
        )

    def _on_meta_ready(self, enriched: List[dict]) -> None:
        self.all_enriched = enriched
        self._apply_filters()

    def _reset_filters(self) -> None:
        self.folder_cb.setCurrentIndex(0)
        self.type_cb.setCurrentIndex(0)
        for le in (self.min_mb, self.max_mb, self.min_w, self.max_w, self.min_h, self.max_h):
            le.clear()
        self._apply_filters()

    @staticmethod
    def _parse_float(le: QLineEdit) -> Optional[float]:
        s = le.text().strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None

    @staticmethod
    def _parse_int(le: QLineEdit) -> Optional[int]:
        s = le.text().strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return None

    def _apply_filters(self) -> None:
        if not self.all_enriched:
            return
        folder = self.folder_cb.currentText()
        ftype = self.type_cb.currentText()
        min_b = self._parse_float(self.min_mb)
        max_b = self._parse_float(self.max_mb)
        min_w = self._parse_int(self.min_w)
        max_w = self._parse_int(self.max_w)
        min_h = self._parse_int(self.min_h)
        max_h = self._parse_int(self.max_h)

        rows = []
        for it in self.all_enriched:
            if folder != "All Folders" and it["cat"] != folder:
                continue
            is_anim = is_animated_image(it["path"])
            if ftype == "Static Only" and is_anim:
                continue
            if ftype == "Animated Only" and not is_anim:
                continue
            if min_b is not None and it["size"] < min_b * 1024 * 1024:
                continue
            if max_b is not None and it["size"] > max_b * 1024 * 1024:
                continue
            if min_w is not None and it["w"] < min_w:
                continue
            if max_w is not None and it["w"] > max_w:
                continue
            if min_h is not None and it["h"] < min_h:
                continue
            if max_h is not None and it["h"] > max_h:
                continue
            rows.append(it)

        sidx = self.sort_cb.currentIndex()
        if sidx == 0:
            rows.sort(key=lambda x: x["size"], reverse=True)
        elif sidx == 1:
            rows.sort(key=lambda x: x["size"])
        elif sidx == 2:
            rows.sort(key=lambda x: x["w"] * x["h"])
        elif sidx == 3:
            rows.sort(key=lambda x: x["w"] * x["h"], reverse=True)
        else:
            rows.sort(key=lambda x: x["name"].lower())

        self.visible_rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for r, it in enumerate(rows):
            name_item = QTableWidgetItem(it["name"])
            tp = cached_thumb_path(it["path"])
            if tp:
                name_item.setIcon(QIcon(str(tp)))
            self.table.setItem(r, 0, name_item)
            self.table.setItem(r, 1, QTableWidgetItem(it["cat"]))
            res_txt = f"{it['w']}×{it['h']}" if it["w"] and it["h"] else "—"
            self.table.setItem(r, 2, QTableWidgetItem(res_txt))
            self.table.setItem(r, 3, QTableWidgetItem(fmt_file_size(it["size"])))
        self.table.blockSignals(False)
        self._update_sel_summary()

    def _selected_items(self) -> List[dict]:
        idxs = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        return [self.visible_rows[r] for r in idxs if 0 <= r < len(self.visible_rows)]

    def _update_sel_summary(self) -> None:
        sel = self._selected_items()
        tot_vis = sum(x["size"] for x in self.visible_rows)
        if sel:
            sel_sz = sum(x["size"] for x in sel)
            self.status_lbl.setText(
                f"Showing {len(self.visible_rows)} / {len(self.all_enriched)} ({fmt_file_size(tot_vis)})"
                f"   ·   Selected: {len(sel)} ({fmt_file_size(sel_sz)})"
            )
            self.del_btn.setEnabled(True)
        else:
            self.status_lbl.setText(
                f"Showing {len(self.visible_rows)} / {len(self.all_enriched)} ({fmt_file_size(tot_vis)})"
                f"   ·   Ctrl/Shift+Click to select, press D to delete"
            )
            self.del_btn.setEnabled(False)

    def _confirm_and_delete(self) -> None:
        sel = self._selected_items()
        if not sel:
            return
        paths = [x["path"] for x in sel]
        total_bytes = sum(x["size"] for x in sel)
        dlg = ConfirmDeleteDialog(self, paths, total_bytes)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            deleted_set = set()
            for p in paths:
                if delete_wallpaper_file(p):
                    deleted_set.add(p)
            if deleted_set:
                self._did_delete = True
                self.all_enriched = [x for x in self.all_enriched if x["path"] not in deleted_set]
                self._apply_filters()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.table and event.type() == event.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            no_mods = not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))
            if no_mods and key in (Qt.Key.Key_D, Qt.Key.Key_Delete):
                self._confirm_and_delete()
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        focused = self.focusWidget()
        in_input = isinstance(focused, QLineEdit)
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
        elif not in_input and (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_A:
            self.table.selectAll()
        elif not in_input and key in (Qt.Key.Key_D, Qt.Key.Key_Delete):
            self._confirm_and_delete()
        else:
            super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# Main Material 3 Floating Overlay Window
# ---------------------------------------------------------------------------
class WallPickerWindow(QWidget):
    def __init__(self, wallpaper_dir: Optional[Path] = None):
        super().__init__()
        self.cfg = load_config()
        self._color_prefs: Dict[str, dict] = load_wallpaper_color_prefs()
        cfg_dir = self.cfg.get("wallpaper_dir")
        self.wall_dir = wallpaper_dir or (Path(os.path.expanduser(cfg_dir)) if cfg_dir else DEFAULT_WALLPAPER_DIR)
        self.all_items, self.categories = scan_wallpapers(self.wall_dir)
        self.active_category = "All"

        self.setWindowTitle("COSMIC WallPicker")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        # Size to ~86% width, ~68% height of primary screen
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRectF(0, 0, 1920, 1080).toRect()
        w = min(1560, int(geo.width() * 0.88))
        h = min(720, int(geo.height() * 0.70))
        self.resize(w, h)
        self.move(geo.center().x() - w // 2, geo.center().y() - h // 2)

        self._build_ui()

        # Restore remembered folder & active wallpaper focus
        live_wall = get_current_active_wallpaper()
        saved_wall = self.cfg.get("last_wallpaper", "")
        saved_cat = self.cfg.get("last_category", "All")
        target_wall = live_wall or (saved_wall if saved_wall and os.path.exists(saved_wall) else None)

        if saved_cat in (["All"] + self.categories):
            if not target_wall or saved_cat == "All" or any(
                it["path"] == target_wall and it["cat"] == saved_cat for it in self.all_items
            ):
                self.active_category = saved_cat
        self.cat_btn.setText(f"Folder: {self.active_category} ▾")

        self._apply_filter(select_path=target_wall)
        self.carousel.setFocus()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        # Top Material 3 Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.search_input.setPlaceholderText(f"Start typing to search {len(self.all_items)} wallpapers…")
        self.search_input.textChanged.connect(lambda: self._apply_filter())
        self.search_input.installEventFilter(self)
        self.search_input.setFixedHeight(40)
        self.search_input.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {M3_HEX['outline']};
                border-radius: 20px;
                padding: 0 18px;
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border: 1.5px solid {M3_HEX['primary']};
                background-color: {M3_HEX['surface_container']};
            }}
            """
        )
        top_bar.addWidget(self.search_input, stretch=3)

        # Category dropdown button (click opens folder picker menu; Tab/Shift+Tab cycles)
        self.cat_btn = QPushButton("Folder: All ▾")
        self.cat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cat_btn.clicked.connect(lambda _checked=False: self._open_folder_menu())
        self._style_pill(self.cat_btn)
        top_bar.addWidget(self.cat_btn)

        # Shape toggle button (Parallelogram <-> Rounded Material 3)
        self.shape_btn = QPushButton()
        self.shape_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shape_btn.clicked.connect(self._toggle_shape)
        self._style_pill(self.shape_btn, accent=True)
        self._update_shape_label()
        top_bar.addWidget(self.shape_btn)

        # Auto-theme toggle button
        self.theme_btn = QPushButton()
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.clicked.connect(self._toggle_auto_theme)
        self._style_pill(self.theme_btn)
        self._update_theme_label()
        top_bar.addWidget(self.theme_btn)

        # Random button
        self.rand_btn = QPushButton("Random")
        self.rand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rand_btn.clicked.connect(self._pick_random)
        self._style_pill(self.rand_btn)
        top_bar.addWidget(self.rand_btn)

        # Close button
        close_btn = QPushButton("✕")
        close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(40, 40)
        close_btn.clicked.connect(self.close)
        close_btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(49, 50, 68, 200);
                color: #cdd6f4;
                border: none;
                border-radius: 20px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(243, 139, 168, 210);
                color: #11111b;
            }
            """
        )
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # Carousel
        self.carousel = CarouselWidget(
            card_style=self.cfg.get("card_style", "parallelogram"),
            skew_px=int(self.cfg.get("skew_px", 42)),
        )
        self.carousel.selectionChanged.connect(self._on_selection_changed)
        self.carousel.applyRequested.connect(self._apply_wallpaper)
        root.addWidget(self.carousel, stretch=1)

        # Clean, Spacious Bottom Bar (essential info only — zero clutter)
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(12)

        self.info_label = QLabel("")
        self.info_label.setStyleSheet(f"color: {M3_HEX['on_surface_variant']}; font-size: 12.5px;")
        bottom_bar.addWidget(self.info_label, stretch=1)

        # Android-style 4-dot live theme swatches (dot 1 = smart center-weighted Auto; click any to override)
        self._swatch_signals = _SwatchSignals()
        self._swatch_signals.ready.connect(self._on_swatches_ready)
        self._swatch_timer = QTimer(self)
        self._swatch_timer.setSingleShot(True)
        self._swatch_timer.timeout.connect(self._fetch_current_swatches)
        self._current_swatches: List[Dict[str, str]] = []
        self._selected_swatch_idx: int = 0
        self._user_picked_swatch: bool = False

        self.swatch_box = QFrame()
        self.swatch_box.setFixedHeight(34)
        self.swatch_box.setStyleSheet(
            f"QFrame {{ background-color: {M3_HEX['surface_high']}; border: 1px solid {M3_HEX['outline']}; border-radius: 17px; }}"
        )
        sw_lay = QHBoxLayout(self.swatch_box)
        sw_lay.setContentsMargins(10, 0, 10, 0)
        sw_lay.setSpacing(7)
        self.swatch_btns: List[QPushButton] = []
        for idx in range(4):
            sb = QPushButton()
            sb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.setFixedSize(18, 18)
            sb.clicked.connect(lambda _checked=False, i=idx: self._select_swatch(i))
            sb.hide()
            sw_lay.addWidget(sb)
            self.swatch_btns.append(sb)
        self.swatch_box.setVisible(self.cfg.get("theme_mode", "auto") != "off")
        bottom_bar.addWidget(self.swatch_box)

        self.upscale_signals = UpscaleSignals()
        self.upscale_signals.progress.connect(self.info_label.setText)
        self.upscale_signals.finished.connect(self._on_upscale_finished)
        self._upscaling = False

        self.upscale_btn = QPushButton("Upscale 4K")
        self.upscale_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upscale_btn.clicked.connect(self._upscale_current)
        self._style_pill(self.upscale_btn)
        self.upscale_btn.setFixedHeight(38)
        bottom_bar.addWidget(self.upscale_btn)

        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply_current)
        self.apply_btn.setFixedHeight(38)
        self.apply_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {M3_HEX['primary']};
                color: {M3_HEX['on_primary']};
                border: none;
                border-radius: 19px;
                padding: 0 22px;
                font-size: 13px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {M3_HEX['on_surface']};
                color: {M3_HEX['surface']};
            }}
            """
        )
        bottom_bar.addWidget(self.apply_btn)
        root.addLayout(bottom_bar)

        # Silent Help Overlay (opened only via 'H', never mentioned in UI)
        self.help_overlay = HelpOverlay(self)
        self.help_overlay.setGeometry(self.rect())

    def _style_pill(self, btn: QPushButton, accent: bool = False) -> None:
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setFixedHeight(40)
        border = M3_HEX["primary"] if accent else M3_HEX["outline"]
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {M3_HEX['surface_high']};
                color: {M3_HEX['on_surface']};
                border: 1px solid {border};
                border-radius: 20px;
                padding: 0 16px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {M3_HEX['surface_container']};
                border-color: {M3_HEX['primary']};
            }}
            """
        )

    def _update_shape_label(self) -> None:
        if self.cfg.get("card_style") == "parallelogram":
            self.shape_btn.setText("Shape: Parallelogram")
        else:
            self.shape_btn.setText("Shape: Rounded M3")

    def _toggle_shape(self) -> None:
        new_style = "rounded" if self.cfg.get("card_style") == "parallelogram" else "parallelogram"
        self.cfg["card_style"] = new_style
        save_config(self.cfg)
        self.carousel.set_card_style(new_style)
        self._update_shape_label()

    def _update_theme_label(self) -> None:
        labels = {
            "auto": "Theme: Auto",
            "silver": "Theme: Silver",
            "charcoal": "Theme: Charcoal",
            "off": "Theme: Off",
        }
        mode = self.cfg.get("theme_mode", "auto")
        self.theme_btn.setText(labels.get(mode, "Theme: Auto"))

    def _toggle_auto_theme(self) -> None:
        order = ["auto", "silver", "charcoal", "off"]
        cur = self.cfg.get("theme_mode", "auto")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "auto"
        self.cfg["theme_mode"] = nxt
        self.cfg["auto_theme"] = (nxt != "off")
        save_config(self.cfg)
        self._update_theme_label()
        if hasattr(self, "swatch_box"):
            self.swatch_box.setVisible(nxt != "off")
            self._user_picked_swatch = False
            self._selected_swatch_idx = 0
            self._render_swatch_dots()

    def _set_category(self, category: str) -> None:
        opts = ["All"] + self.categories
        if category not in opts:
            category = "All"
        if category == self.active_category:
            return
        self.active_category = category
        self.cat_btn.setText(f"Folder: {self.active_category} ▾")
        self._apply_filter(animate_folder=True)

    def _cycle_category(self, step: int = 1) -> None:
        opts = ["All"] + self.categories
        idx = (opts.index(self.active_category) + int(step)) % len(opts) if self.active_category in opts else 0
        self._set_category(opts[idx])

    def _open_folder_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"""
            QMenu {{
                background-color: {M3_HEX['surface_container']};
                color: {M3_HEX['on_surface']};
                border: 1.5px solid {M3_HEX['primary']};
                border-radius: 14px;
                padding: 6px;
                font-size: 12.5px;
            }}
            QMenu::item {{
                padding: 7px 18px 7px 14px;
                border-radius: 9px;
            }}
            QMenu::item:selected {{
                background-color: {M3_HEX['primary']};
                color: {M3_HEX['on_primary']};
            }}
            """
        )
        counts: Dict[str, int] = {}
        for it in self.all_items:
            counts[it["cat"]] = counts.get(it["cat"], 0) + 1

        for opt in ["All"] + self.categories:
            cnt = len(self.all_items) if opt == "All" else counts.get(opt, 0)
            prefix = "✓  " if opt == self.active_category else "    "
            act = QAction(f"{prefix}{opt}  ({cnt})", menu)
            act.triggered.connect(lambda _checked=False, c=opt: self._set_category(c))
            menu.addAction(act)

        pos = self.cat_btn.mapToGlobal(self.cat_btn.rect().bottomLeft())
        pos.setY(pos.y() + 6)
        menu.exec(pos)
        self.carousel.setFocus()

    def _apply_filter(self, select_path: Optional[str] = None, animate_folder: bool = False) -> None:
        q = self.search_input.text().strip().lower()
        filtered = [
            it
            for it in self.all_items
            if (self.active_category == "All" or it["cat"] == self.active_category)
            and (not q or q in it["search"])
        ]
        self.carousel.set_items(filtered, select_path=select_path)
        if animate_folder:
            self.carousel.trigger_folder_transition(self.active_category, len(filtered))
        else:
            self.carousel._folder_badge_text = f"{self.active_category}  ·  {len(filtered)}"
            self.carousel.update()
        if not filtered:
            self.info_label.setText("0 wallpapers")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "help_overlay"):
            self.help_overlay.setGeometry(self.rect())

    def _on_selection_changed(self, item: dict) -> None:
        idx = self.carousel.current_index + 1
        total = len(self.carousel.items)
        w, h, sz = get_image_meta(item["path"])
        parts = [f"{idx} / {total}"]
        if w and h:
            parts.append(f"{w}×{h}")
        if sz > 0:
            parts.append(fmt_file_size(sz))
        name = item["name"]
        if len(name) > 46:
            name = name[:45] + "…"
        parts.append(name)
        self.info_label.setText("   ·   ".join(parts))

        # Restore remembered swatch (O(1) RAM lookup) or default to Auto (dot 0)
        self._selected_swatch_idx = 0
        self._user_picked_swatch = False
        if item["path"] in _SWATCH_CACHE:
            self._current_swatches = _SWATCH_CACHE[item["path"]]
            self._selected_swatch_idx = self._saved_swatch_index_for(item["path"], self._current_swatches)
            self._render_swatch_dots()
        else:
            self._current_swatches = []
            self._swatch_timer.start(75)

    def _saved_swatch_index_for(self, path: str, swatches: List[Dict[str, object]]) -> int:
        saved = self._color_prefs.get(wallpaper_pref_key(path))
        if not isinstance(saved, dict):
            return 0
        s_scheme = saved.get("scheme")
        s_idx = int(saved.get("index", 0))
        for i, sw in enumerate(swatches):
            if sw.get("scheme") == s_scheme and int(sw.get("index", 0)) == s_idx:
                return i
        return 0

    def _fetch_current_swatches(self) -> None:
        if not self.carousel.items:
            return
        path = self.carousel.items[self.carousel.current_index]["path"]
        if path in _SWATCH_CACHE:
            self._current_swatches = _SWATCH_CACHE[path]
            self._selected_swatch_idx = self._saved_swatch_index_for(path, self._current_swatches)
            self._render_swatch_dots()
            return
        QThreadPool.globalInstance().start(_SwatchTask(path, self._swatch_signals))

    def _on_swatches_ready(self, path: str, swatches: List[Dict[str, object]]) -> None:
        if not self.carousel.items:
            return
        if self.carousel.items[self.carousel.current_index]["path"] != path:
            return
        self._current_swatches = swatches
        if not self._user_picked_swatch:
            self._selected_swatch_idx = self._saved_swatch_index_for(path, swatches)
        elif self._selected_swatch_idx >= len(swatches):
            self._selected_swatch_idx = 0
        self._render_swatch_dots()

    def _select_swatch(self, idx: int) -> None:
        if 0 <= idx < len(self._current_swatches):
            self._selected_swatch_idx = idx
            self._user_picked_swatch = True
            self._render_swatch_dots()
            self._apply_current()

    def _render_swatch_dots(self) -> None:
        if not hasattr(self, "swatch_btns"):
            return
        if not self._current_swatches or self.cfg.get("theme_mode", "auto") == "off":
            self.swatch_box.hide()
            return
        self.swatch_box.show()
        for i, btn in enumerate(self.swatch_btns):
            if i < len(self._current_swatches):
                sw = self._current_swatches[i]
                hx = sw["hex"]
                selected = (i == self._selected_swatch_idx)
                border = "2.5px solid #ffffff" if selected else "1px solid rgba(255,255,255,0.28)"
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {hx}; border: {border}; border-radius: 9px; }}"
                    f"QPushButton:hover {{ border: 2px solid #ffffff; }}"
                )
                role = "Auto" if i == 0 else f"Swatch {i + 1}"
                if (
                    selected
                    and i != 0
                    and self.carousel.items
                    and wallpaper_pref_key(self.carousel.items[self.carousel.current_index]["path"]) in self._color_prefs
                ):
                    role = f"{role} (Remembered)"
                btn.setToolTip(f"{role}: {sw['label']}")
                btn.show()
            else:
                btn.hide()

    def _open_manager(self) -> None:
        self.carousel._stop_active_movie()
        dlg = WallpaperManagerDialog(self, self.all_items, self.categories)
        dlg.deletedAny.connect(self._reload_after_delete)
        dlg.exec()
        self.carousel._sync_active_movie()
        self.carousel.setFocus()

    def _reload_after_delete(self) -> None:
        self.all_items, self.categories = scan_wallpapers(self.wall_dir)
        if self.active_category != "All" and self.active_category not in self.categories:
            self.active_category = "All"
            self.cat_btn.setText("Folder: All ▾")
        self._apply_filter()

    def _toggle_help(self) -> None:
        if self.help_overlay.isVisible():
            self.help_overlay.hide()
        else:
            self.help_overlay.setGeometry(self.rect())
            self.help_overlay.raise_()
            self.help_overlay.show()

    def _upscale_current(self) -> None:
        if self._upscaling or not self.carousel.items:
            return
        item = self.carousel.items[self.carousel.current_index]
        self._upscaling = True
        self.upscale_btn.setEnabled(False)
        self.upscale_btn.setText("Upscaling…")
        label = "animation" if is_animated_image(item["path"]) else "4K WebP"
        self.info_label.setText(f"Preparing {item['name']} ({label})…")
        QThreadPool.globalInstance().start(UpscaleTask(item["path"], self.upscale_signals))

    def _on_upscale_finished(self, ok: bool, new_path: str, msg: str) -> None:
        self._upscaling = False
        self.upscale_btn.setEnabled(True)
        self.upscale_btn.setText("Upscale 4K")
        if ok and new_path:
            self.all_items, self.categories = scan_wallpapers(self.wall_dir)
            self._apply_filter(select_path=new_path)
            self.info_label.setText(msg)
            # Apply the newly upscaled 4K wallpaper immediately
            if self.carousel.items:
                self._apply_wallpaper(self.carousel.items[self.carousel.current_index])
        else:
            self.info_label.setText(msg)

    def _pick_random(self) -> None:
        if self.carousel.items:
            self.carousel.jump_to(random.randrange(len(self.carousel.items)))

    def _apply_current(self) -> None:
        if self.carousel.items:
            self._apply_wallpaper(self.carousel.items[self.carousel.current_index])

    def _apply_wallpaper(self, item: dict) -> None:
        self.carousel._stop_active_movie()
        self.cfg["last_category"] = self.active_category
        self.cfg["last_wallpaper"] = item["path"]
        save_config(self.cfg)
        self.hide()
        QApplication.processEvents()
        is_anim = is_animated_image(item["path"])
        # Non-blocking awww launch so animated (GIF/WebP) and static wallpapers start immediately
        if not set_wallpaper_with_awww(item["path"], async_run=True):
            if not is_anim:
                set_cosmic_wallpaper(item["path"])
        elif not is_anim:
            set_cosmic_wallpaper(item["path"])
        mode = self.cfg.get("theme_mode", "auto" if self.cfg.get("auto_theme", True) else "off")
        if mode != "off":
            pref_k = wallpaper_pref_key(item["path"])
            saved = self._color_prefs.get(pref_k)
            source_index = 0
            eff_scheme = mode

            if self._user_picked_swatch and self._current_swatches and 0 <= self._selected_swatch_idx < len(self._current_swatches):
                sw = self._current_swatches[self._selected_swatch_idx]
                eff_scheme = str(sw["scheme"])
                source_index = int(sw.get("index", 0))
                # Persist non-default choice; clear if user explicitly reset back to Auto (dot 0)
                if self._selected_swatch_idx == 0 and mode == "auto":
                    if pref_k in self._color_prefs:
                        del self._color_prefs[pref_k]
                        save_wallpaper_color_prefs(self._color_prefs)
                else:
                    self._color_prefs[pref_k] = {
                        "scheme": eff_scheme,
                        "index": source_index,
                        "hex": str(sw.get("hex", "")),
                    }
                    save_wallpaper_color_prefs(self._color_prefs)
            elif mode == "auto" and isinstance(saved, dict) and saved.get("scheme"):
                # Instant O(1) apply of remembered color (even if user hit Enter before dots loaded!)
                eff_scheme = str(saved["scheme"])
                source_index = int(saved.get("index", 0))
            elif mode == "auto" and self._current_swatches and 0 <= self._selected_swatch_idx < len(self._current_swatches):
                sw = self._current_swatches[self._selected_swatch_idx]
                eff_scheme = str(sw["scheme"])
                source_index = int(sw.get("index", 0))

            apply_cosmic_theme_from_wallpaper(item["path"], scheme=eff_scheme, source_index=source_index)
        self.close()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 28.0, 28.0)
        painter.fillPath(path, M3_SURFACE)
        border_col = QColor(M3_PRIMARY)
        border_col.setAlpha(90)
        painter.setPen(QPen(border_col, 1.5))
        painter.drawPath(path)

    def focusNextPrevChild(self, next_child: bool) -> bool:
        # Prevent Qt from using Tab/Shift+Tab to move focus between buttons
        return False

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search_input and event.type() == event.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Right:
                self.carousel.step(1)
                return True
            if key == Qt.Key.Key_Left:
                self.carousel.step(-1)
                return True
            if key == Qt.Key.Key_Tab:
                self._cycle_category(1)
                return True
            if key == Qt.Key.Key_Backtab:
                self._cycle_category(-1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._apply_current()
                return True
            if key == Qt.Key.Key_Escape:
                if self.search_input.text():
                    self.search_input.clear()
                    self.carousel.setFocus()
                else:
                    self.close()
                return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event) -> None:
        self.carousel._stop_active_movie()
        QThreadPool.globalInstance().clear()
        super().closeEvent(event)
        QApplication.quit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        no_mods = not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))

        if self.help_overlay.isVisible():
            if key in (Qt.Key.Key_Escape, Qt.Key.Key_H):
                self.help_overlay.hide()
            return

        if key == Qt.Key.Key_Escape:
            if self.search_input.text():
                self.search_input.clear()
            else:
                self.close()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._apply_current()
        elif key == Qt.Key.Key_Tab:
            self._cycle_category(1)
        elif key == Qt.Key.Key_Backtab:
            self._cycle_category(-1)
        elif key == Qt.Key.Key_Right:
            self.carousel.step(1)
        elif key == Qt.Key.Key_Left:
            self.carousel.step(-1)
        elif (mods & Qt.KeyboardModifier.AltModifier) and key in (
            Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4
        ):
            self._select_swatch(key - Qt.Key.Key_1)
        elif (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_R:
            self._pick_random()
        elif (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_U:
            self._upscale_current()
        elif no_mods and not self.search_input.hasFocus() and key == Qt.Key.Key_H:
            self._toggle_help()
        elif no_mods and not self.search_input.hasFocus() and key == Qt.Key.Key_D:
            self._open_manager()
        elif no_mods and not self.search_input.hasFocus() and key == Qt.Key.Key_Slash:
            self.search_input.setFocus()
        elif key == Qt.Key.Key_Backspace and not self.search_input.hasFocus():
            self.search_input.setFocus()
            self.search_input.backspace()
        elif (
            not self.search_input.hasFocus()
            and event.text()
            and event.text().isprintable()
            and no_mods
        ):
            # Type anywhere to search immediately
            self.search_input.setFocus()
            self.search_input.insert(event.text())
        else:
            super().keyPressEvent(event)


PID_FILE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "cosmic-wallpicker.pid"


def _toggle_existing_instance() -> bool:
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if pid > 1 and pid != os.getpid():
                cmd = Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8", errors="ignore")
                if "wallpicker.py" in cmd:
                    os.kill(pid, signal.SIGTERM)
                    PID_FILE.unlink(missing_ok=True)
                    return True
        except Exception:
            pass
    return False


def _cleanup_pid() -> None:
    try:
        if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> int:
    if _toggle_existing_instance():
        return 0

    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(_cleanup_pid)

    app = QApplication(sys.argv)
    app.setApplicationName("cosmic-wallpicker")
    wall_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    win = WallPickerWindow(wall_dir)
    win.show()
    win.carousel.setFocus()
    rc = app.exec()
    _cleanup_pid()
    # Force-exit cleanly so background Qt thumbnail threads never keep wallpicker lingering in RAM
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
