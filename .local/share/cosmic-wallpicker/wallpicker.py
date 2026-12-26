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
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageOps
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
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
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
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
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


def apply_cosmic_theme_from_wallpaper(image_path: str, scheme: str = "auto") -> bool:
    """Launch full Material You 3 sync asynchronously so WallPicker closes & ripples instantly."""
    try:
        sync_script = Path(__file__).resolve().parent / "theme_sync.py"
        if not sync_script.exists():
            return False
        subprocess.Popen(
            [sys.executable, str(sync_script), image_path, "--scheme", scheme],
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
        return True
    if low.endswith(".webp"):
        try:
            with Image.open(path) as im:
                return getattr(im, "is_animated", False)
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


class UpscaleSignals(QObject):
    finished = pyqtSignal(bool, str, str)  # ok, new_path_or_err, message


class UpscaleTask(QRunnable):
    def __init__(self, src_path: str, signals: UpscaleSignals):
        super().__init__()
        self.src_path = src_path
        self.signals = signals

    def run(self) -> None:
        if not REALESRGAN_BIN.exists():
            self.signals.finished.emit(False, "", "Real-ESRGAN binary not found")
            return
        if self.src_path.lower().endswith(".gif"):
            self._upscale_gif()
            return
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

            fd, tmp_png = tempfile.mkstemp(suffix=".png", prefix="wallpicker_up_")
            os.close(fd)

            res = subprocess.run(
                [
                    str(REALESRGAN_BIN),
                    "-i", str(src),
                    "-o", tmp_png,
                    "-n", "realesrgan-x4plus",
                    "-t", "256",
                    "-g", "1",
                    "-f", "png",
                ],
                cwd=str(REALESRGAN_BIN.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                timeout=90,
            )
            if res.returncode != 0 or not os.path.exists(tmp_png):
                self.signals.finished.emit(False, "", "Upscale failed")
                return

            with Image.open(tmp_png) as im:
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGB")
                # Cap to 4K (3840x2160) preserving aspect ratio so storage stays tiny
                if im.width > 3840 or im.height > 2160:
                    im.thumbnail((3840, 2160), Image.Resampling.LANCZOS)
                w, h = im.size
                im.save(out_path, "WEBP", quality=88, method=4)

            kb = out_path.stat().st_size // 1024
            self.signals.finished.emit(True, str(out_path), f"Saved 4K WebP ({w}×{h}, {kb} KB)")
        except Exception as e:
            self.signals.finished.emit(False, "", f"Upscale error: {e}")
        finally:
            if tmp_png and os.path.exists(tmp_png):
                try:
                    os.unlink(tmp_png)
                except OSError:
                    pass

    def _upscale_gif(self) -> None:
        tmp_dir = None
        try:
            src = Path(self.src_path)
            out_path = src.with_name(f"{src.stem}-hd.webp")
            tmp_dir = Path(tempfile.mkdtemp(prefix="wallpicker_gif_"))
            in_dir = tmp_dir / "in"
            up_dir = tmp_dir / "up"
            in_dir.mkdir()
            up_dir.mkdir()

            durations: List[int] = []
            with Image.open(src) as im:
                n_frames = getattr(im, "n_frames", 1)
                for idx in range(n_frames):
                    im.seek(idx)
                    durations.append(int(im.info.get("duration", 50) or 50))
                    im.convert("RGB").save(in_dir / f"{idx:05d}.png", "PNG")

            res = subprocess.run(
                [
                    str(REALESRGAN_BIN),
                    "-i", str(in_dir),
                    "-o", str(up_dir),
                    "-n", "realesr-animevideov3",
                    "-s", "2",
                    "-g", "1",
                    "-f", "png",
                ],
                cwd=str(REALESRGAN_BIN.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            if res.returncode != 0:
                self.signals.finished.emit(False, "", "GIF upscale failed")
                return

            frames = []
            w = h = 0
            for idx in range(len(durations)):
                fp = up_dir / f"{idx:05d}.png"
                if not fp.exists():
                    continue
                with Image.open(fp) as fim:
                    frame = fim.convert("RGB")
                    if frame.width > 1920 or frame.height > 1080:
                        frame.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
                    w, h = frame.size
                    frames.append(frame)

            if not frames:
                self.signals.finished.emit(False, "", "No upscaled GIF frames produced")
                return

            frames[0].save(
                out_path,
                "WEBP",
                save_all=True,
                append_images=frames[1:],
                duration=durations[: len(frames)],
                loop=0,
                quality=82,
                method=4,
            )
            kb = out_path.stat().st_size // 1024
            self.signals.finished.emit(True, str(out_path), f"Saved HD animated WebP ({w}×{h}, {kb} KB)")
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
            movie.setCacheMode(QMovie.CacheMode.CacheNone)
            movie.setScaledSize(QSize(THUMB_W, THUMB_H))
            movie.frameChanged.connect(self.update)
            movie.start()
            self._active_movie = movie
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
# Main Material 3 Floating Overlay Window
# ---------------------------------------------------------------------------
class WallPickerWindow(QWidget):
    def __init__(self, wallpaper_dir: Optional[Path] = None):
        super().__init__()
        self.cfg = load_config()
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
        self._apply_filter(select_path=get_current_cosmic_wallpaper())

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        # Top Material 3 Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        self.search_input = QLineEdit()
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

        # Category cycle button
        self.cat_btn = QPushButton("Folder: All")
        self.cat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cat_btn.clicked.connect(self._cycle_category)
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

        # Bottom Status / Action Bar
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(12)

        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #a6adc8; font-size: 12px;")
        bottom_bar.addWidget(self.info_label, stretch=1)

        hint_label = QLabel("Type to Search  •  ←/→ Navigate  •  Tab Folder  •  Enter Apply  •  Ctrl+U 4K  •  Esc Close")
        hint_label.setStyleSheet("color: rgba(166, 173, 200, 170); font-size: 11px;")
        bottom_bar.addWidget(hint_label)

        self.upscale_signals = UpscaleSignals()
        self.upscale_signals.finished.connect(self._on_upscale_finished)
        self._upscaling = False

        self.upscale_btn = QPushButton("Upscale 4K")
        self.upscale_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upscale_btn.clicked.connect(self._upscale_current)
        self._style_pill(self.upscale_btn)
        self.upscale_btn.setFixedHeight(38)
        bottom_bar.addWidget(self.upscale_btn)

        self.apply_btn = QPushButton("Apply Wallpaper")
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

    def _style_pill(self, btn: QPushButton, accent: bool = False) -> None:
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

    def _cycle_category(self, step: int = 1) -> None:
        opts = ["All"] + self.categories
        idx = (opts.index(self.active_category) + step) % len(opts) if self.active_category in opts else 0
        self.active_category = opts[idx]
        self.cat_btn.setText(f"Folder: {self.active_category}")
        self._apply_filter(animate_folder=True)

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

    def _on_selection_changed(self, item: dict) -> None:
        idx = self.carousel.current_index + 1
        total = len(self.carousel.items)
        res_str = ""
        try:
            with Image.open(item["path"]) as im:
                w, h = im.size
                res_str = f"  •  {w}×{h}"
        except Exception:
            pass
        self.info_label.setText(f"{idx} / {total}{res_str}  •  {item['rel']}")

    def _upscale_current(self) -> None:
        if self._upscaling or not self.carousel.items:
            return
        item = self.carousel.items[self.carousel.current_index]
        self._upscaling = True
        self.upscale_btn.setEnabled(False)
        self.upscale_btn.setText("Upscaling…")
        self.info_label.setText(f"Upscaling {item['name']} to 4K WebP on GPU…")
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
        self.hide()
        QApplication.processEvents()
        is_gif = item["path"].lower().endswith(".gif")
        # Non-blocking awww launch so GIF/static wallpapers start transitioning immediately
        if not set_wallpaper_with_awww(item["path"], async_run=True):
            if not is_gif:
                set_cosmic_wallpaper(item["path"])
        elif not is_gif:
            set_cosmic_wallpaper(item["path"])
        mode = self.cfg.get("theme_mode", "auto" if self.cfg.get("auto_theme", True) else "off")
        if mode != "off":
            apply_cosmic_theme_from_wallpaper(item["path"], scheme=mode)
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
        elif (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_R:
            self._pick_random()
        elif (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_U:
            self._upscale_current()
        elif key == Qt.Key.Key_Backspace and not self.search_input.hasFocus():
            self.search_input.setFocus()
            self.search_input.backspace()
        elif (
            not self.search_input.hasFocus()
            and event.text()
            and event.text().isprintable()
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))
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
