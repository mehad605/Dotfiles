#!/usr/bin/env python3
"""
COSMIC Clip — Modern Material 3 Wayland Clipboard Manager (0% idle cost).
- Dynamically matches your live Matugen Material 3 palette (~/.cache/cosmic-wallpicker/palette.json)
- Full-text multi-token + fuzzy ranked search across entire multi-line clipboard entries
- Split-pane live preview (full text/code + aspect-preserved high-res image preview + live #hex color swatch)
- Pinned favorites (survive history wipes), safe exact-item delete, category filters (Tab), Alt+1..9 quick copy
- Backed by wl-clip-persist + cliphist (zero lost copies when windows close)
"""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image
from PyQt6.QtCore import (
    QEvent,
    QObject,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

PINS_FILE = Path.home() / ".local/share/cosmic-clip/pins.json"
PALETTE_FILE = Path.home() / ".cache/cosmic-wallpicker/palette.json"
IMG_CACHE_DIR = Path.home() / ".cache/cosmic-clip/images"

URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
CODE_HINTS = ("def ", "class ", "function ", "const ", "let ", "import ", "sudo ", "git ", "systemctl ", "{", "=>", "#!/", "SELECT ", "http://", "https://")


def load_palette() -> Dict[str, str]:
    pal = {
        "surface": "#181825",
        "surface_container": "#232334",
        "surface_high": "#313244",
        "primary": "#b4befe",
        "on_primary": "#181825",
        "secondary": "#cba6f7",
        "on_surface": "#e6e8f5",
        "on_surface_variant": "#a6adc8",
        "outline": "#585b70",
        "error": "#f38ba8",
    }
    try:
        if PALETTE_FILE.exists():
            c = json.loads(PALETTE_FILE.read_text(encoding="utf-8"))
            for k in list(pal.keys()):
                src_k = "surface_container_high" if k == "surface_high" else k
                if src_k in c and c[src_k]:
                    pal[k] = c[src_k]
    except Exception:
        pass
    return pal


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

    # Multi-token AND match (e.g. "docker compose" matches anywhere in a snippet)
    tokens = [tok for tok in q.split() if tok]
    if len(tokens) > 1 and all(tok in t for tok in tokens):
        first_pos = min(t.find(tok) for tok in tokens)
        return max(300, 480 - min(180, first_pos))

    # Ordered character subsequence fuzzy match (only for short queries <= 24 chars)
    if len(q) <= 24:
        it = iter(t)
        if all(ch in it for ch in q.replace(" ", "")):
            return 150
    return 0


def list_cliphist() -> List[dict]:
    """Read cliphist list cleanly without truncating or corrupting IDs."""
    try:
        out = subprocess.check_output(["cliphist", "list"], stderr=subprocess.DEVNULL)
    except Exception:
        return []

    items: List[dict] = []
    for raw_line in out.splitlines():
        try:
            line = raw_line.decode("utf-8", errors="replace")
        except Exception:
            continue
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


class DecodeSignals(QObject):
    text_ready = pyqtSignal(str, str)   # cid, full_text
    image_ready = pyqtSignal(str, bytes)  # cid, raw_bytes


class FullTextPreloader(QRunnable):
    """Background worker that decodes full text of recent cliphist items for accurate full-body search."""

    def __init__(self, cids: List[str], signals: DecodeSignals, stop_event: threading.Event):
        super().__init__()
        self.cids = cids
        self.signals = signals
        self.stop_event = stop_event

    def run(self) -> None:
        for cid in self.cids:
            if self.stop_event.is_set():
                return
            raw = decode_cliphist_bytes(cid)
            if self.stop_event.is_set():
                return
            if raw:
                txt = raw.decode("utf-8", errors="replace")
                try:
                    self.signals.text_ready.emit(cid, txt)
                except RuntimeError:
                    return


class ImageDecoderTask(QRunnable):
    def __init__(self, cid: str, signals: DecodeSignals, stop_event: threading.Event):
        super().__init__()
        self.cid = cid
        self.signals = signals
        self.stop_event = stop_event

    def run(self) -> None:
        if self.stop_event.is_set():
            return
        IMG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_f = IMG_CACHE_DIR / f"{self.cid}.bin"
        if cache_f.exists():
            data = cache_f.read_bytes()
        else:
            data = decode_cliphist_bytes(self.cid)
            if data:
                try:
                    cache_f.write_bytes(data)
                except OSError:
                    pass
        if data and not self.stop_event.is_set():
            try:
                self.signals.image_ready.emit(self.cid, data)
            except RuntimeError:
                return


class ClipRowWidget(QWidget):
    def __init__(self, item: dict, rank_num: int, pal: Dict[str, str]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(10)

        # Quick-select badge (Alt+1..9) or Pin star
        badge_txt = "★" if item["pinned"] else (str(rank_num) if rank_num <= 9 else "•")
        badge = QLabel(badge_txt)
        badge.setFixedWidth(20)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_col = pal["primary"] if (item["pinned"] or rank_num <= 9) else pal["on_surface_variant"]
        badge.setStyleSheet(f"color: {badge_col}; font-weight: 700; font-size: 12px; background: transparent;")
        lay.addWidget(badge)

        # Live color swatch for #hex colors
        if item["kind"] == "color":
            sw = QLabel()
            sw.setFixedSize(18, 18)
            sw.setStyleSheet(
                f"background-color: {item['preview'].strip()}; border: 1px solid {pal['outline']}; border-radius: 5px;"
            )
            lay.addWidget(sw)

        # Content single-line summary
        text_src = (item["full_text"] or item["preview"]).strip()
        one_line = " ".join(text_src.splitlines())
        if len(one_line) > 85:
            one_line = one_line[:84] + "…"
        lbl = QLabel(one_line)
        lbl.setStyleSheet(f"color: {pal['on_surface']}; font-size: 13px; background: transparent;")
        lay.addWidget(lbl, stretch=1)

        # Kind pill
        kind_map = {
            "image": "IMG",
            "url": "URL",
            "code": "CODE",
            "color": "HEX",
            "text": "TXT",
        }
        tag = QLabel(kind_map.get(item["kind"], "TXT"))
        tag.setStyleSheet(
            f"color: {pal['on_surface_variant']}; background-color: {pal['surface_high']}; "
            f"border-radius: 6px; padding: 2px 6px; font-size: 10px; font-weight: 600;"
        )
        lay.addWidget(tag)


class CosmicClipWindow(QWidget):
    FILTERS = ["All", "Pinned", "Text", "Images", "URLs", "Code"]

    def __init__(self):
        super().__init__()
        self.pal = load_palette()
        self.pins = load_pins()
        self.history_items = list_cliphist()
        self.items_by_id: Dict[str, dict] = {it["id"]: it for it in self.history_items}
        self.filtered_items: List[dict] = []
        self.active_filter = "All"

        self.signals = DecodeSignals()
        self.signals.text_ready.connect(self._on_full_text_ready)
        self.signals.image_ready.connect(self._on_image_ready)
        self.stop_event = threading.Event()
        self.pool = QThreadPool.globalInstance()

        self.setWindowTitle("COSMIC Clip")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRectF(0, 0, 1920, 1080).toRect()
        w = min(1040, int(geo.width() * 0.62))
        h = min(640, int(geo.height() * 0.65))
        self.resize(w, h)
        self.move(geo.center().x() - w // 2, geo.center().y() - h // 2)

        self._build_ui()
        self._refresh_list()

        # Preload full text for the 80 most recent text items in background for deep full-text search
        text_cids = [it["id"] for it in self.history_items if it["kind"] != "image"][:80]
        if text_cids:
            self.pool.start(FullTextPreloader(text_cids, self.signals, self.stop_event))

    def closeEvent(self, event) -> None:
        self.stop_event.set()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        p = self.pal
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        # Top Search + Filter Bar
        top = QHBoxLayout()
        top.setSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Type to fuzzy-search full clipboard history…")
        self.search.textChanged.connect(self._refresh_list)
        self.search.installEventFilter(self)
        self.search.setFixedHeight(40)
        self.search.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: {p['surface_high']};
                color: {p['on_surface']};
                border: 1.5px solid {p['outline']};
                border-radius: 20px;
                padding: 0 16px;
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border-color: {p['primary']};
                background-color: {p['surface_container']};
            }}
            """
        )
        top.addWidget(self.search, stretch=1)

        self.filter_btn = QPushButton("Filter: All")
        self.filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_btn.clicked.connect(lambda: self._cycle_filter(1))
        self._style_pill(self.filter_btn, accent=True)
        top.addWidget(self.filter_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setToolTip("Clear unpinned history (Ctrl+Shift+Del)")
        clear_btn.clicked.connect(self._clear_unpinned)
        self._style_pill(clear_btn)
        top.addWidget(clear_btn)

        close_btn = QPushButton("✕")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(38, 38)
        close_btn.clicked.connect(self.close)
        close_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {p['surface_high']};
                color: {p['on_surface']};
                border: none;
                border-radius: 19px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {p['error']};
                color: {p['surface']};
            }}
            """
        )
        top.addWidget(close_btn)
        root.addLayout(top)

        # Split Pane: Left List | Right Full Preview
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(10)
        splitter.setStyleSheet("QSplitter::handle { background: transparent; }")

        self.list_widget = QListWidget()
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        self.list_widget.itemDoubleClicked.connect(lambda _: self._copy_selected())
        self.list_widget.setStyleSheet(
            f"""
            QListWidget {{
                background-color: {p['surface_container']};
                border: 1px solid {p['outline']};
                border-radius: 16px;
                padding: 6px;
                outline: none;
            }}
            QListWidget::item {{
                border-radius: 10px;
                margin: 2px 0;
            }}
            QListWidget::item:selected {{
                background-color: {p['surface_high']};
                border: 1px solid {p['primary']};
            }}
            QListWidget::item:hover {{
                background-color: {p['surface_high']};
            }}
            """
        )
        splitter.addWidget(self.list_widget)

        # Right Preview Panel
        preview_frame = QFrame()
        preview_frame.setStyleSheet(
            f"""
            QFrame {{
                background-color: {p['surface_container']};
                border: 1px solid {p['outline']};
                border-radius: 16px;
            }}
            """
        )
        pv_lay = QVBoxLayout(preview_frame)
        pv_lay.setContentsMargins(14, 12, 14, 12)
        pv_lay.setSpacing(8)

        self.preview_meta = QLabel("Preview")
        self.preview_meta.setStyleSheet(f"color: {p['primary']}; font-size: 11px; font-weight: 600; border: none;")
        pv_lay.addWidget(self.preview_meta)

        self.preview_text = QPlainTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setStyleSheet(
            f"""
            QPlainTextEdit {{
                background-color: transparent;
                color: {p['on_surface']};
                border: none;
                font-family: monospace;
                font-size: 12px;
            }}
            """
        )
        pv_lay.addWidget(self.preview_text, stretch=1)

        self.preview_img = QLabel()
        self.preview_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_img.setStyleSheet("border: none; background: transparent;")
        self.preview_img.hide()
        pv_lay.addWidget(self.preview_img, stretch=1)

        # Action buttons inside preview footer
        pv_actions = QHBoxLayout()
        pv_actions.setSpacing(8)

        self.pin_btn = QPushButton("Pin (Ctrl+P)")
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.clicked.connect(self._toggle_pin_selected)
        self._style_pill(self.pin_btn)
        self.pin_btn.setFixedHeight(34)
        pv_actions.addWidget(self.pin_btn)

        self.del_btn = QPushButton("Delete (Del)")
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.clicked.connect(self._delete_selected)
        self._style_pill(self.del_btn)
        self.del_btn.setFixedHeight(34)
        pv_actions.addWidget(self.del_btn)

        pv_actions.addStretch(1)

        copy_btn = QPushButton("Copy (Enter)")
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._copy_selected)
        copy_btn.setFixedHeight(34)
        copy_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {p['primary']};
                color: {p['on_primary']};
                border: none;
                border-radius: 17px;
                padding: 0 18px;
                font-weight: 600;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {p['on_surface']};
                color: {p['surface']};
            }}
            """
        )
        pv_actions.addWidget(copy_btn)
        pv_lay.addLayout(pv_actions)

        splitter.addWidget(preview_frame)
        splitter.setSizes([int(self.width() * 0.54), int(self.width() * 0.46)])
        root.addWidget(splitter, stretch=1)

        # Bottom hints
        hint = QLabel("Type to Search  •  ↑/↓ Navigate  •  Enter Copy  •  Alt+1..9 Quick Copy  •  Tab Filter  •  Ctrl+P Pin  •  Del Delete  •  Esc Close")
        hint.setStyleSheet(f"color: {p['on_surface_variant']}; font-size: 11px;")
        root.addWidget(hint)

    def _style_pill(self, btn: QPushButton, accent: bool = False) -> None:
        p = self.pal
        border = p["primary"] if accent else p["outline"]
        btn.setFixedHeight(38)
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {p['surface_high']};
                color: {p['on_surface']};
                border: 1px solid {border};
                border-radius: 19px;
                padding: 0 14px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {p['surface_container']};
                border-color: {p['primary']};
            }}
            """
        )

    def _combined_items(self) -> List[dict]:
        combined: List[dict] = []
        seen_pin_hashes = set()
        for pin in self.pins:
            txt = pin.get("text", "")
            h = hashlib.md5(txt.encode("utf-8")).hexdigest()
            seen_pin_hashes.add(h)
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
                if h in seen_pin_hashes:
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

    def _refresh_list(self) -> None:
        q = self.search.text().strip()
        scored: List[Tuple[int, int, dict]] = []
        for idx, it in enumerate(self._combined_items()):
            if not self._matches_filter(it):
                continue
            search_hay = (it["full_text"] or it["preview"]) if it["kind"] != "image" else f"image png {it['preview']}"
            sc = fuzzy_score(q, search_hay)
            if sc > 0:
                # Keep pins boosted when query is empty
                boost = 50 if (not q and it["pinned"]) else 0
                scored.append((sc + boost, -idx, it))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        self.filtered_items = [x[2] for x in scored]

        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for rank, it in enumerate(self.filtered_items, start=1):
            litem = QListWidgetItem()
            litem.setSizeHint(QSize(0, 42))
            self.list_widget.addItem(litem)
            self.list_widget.setItemWidget(litem, ClipRowWidget(it, rank, self.pal))
        self.list_widget.blockSignals(False)

        if self.filtered_items:
            self.list_widget.setCurrentRow(0)
            self._on_row_changed(0)
        else:
            self.preview_meta.setText("No matching items")
            self.preview_img.hide()
            self.preview_text.show()
            self.preview_text.setPlainText("")

    def _on_full_text_ready(self, cid: str, full_text: str) -> None:
        it = self.items_by_id.get(cid)
        if not it:
            return
        it["full_text"] = full_text
        it["kind"] = classify_text(full_text)
        # Re-run search live if user is currently typing a query
        if self.search.text().strip():
            self._refresh_list()
        else:
            cur = self.list_widget.currentRow()
            if 0 <= cur < len(self.filtered_items) and self.filtered_items[cur]["id"] == cid:
                self._show_preview(it)

    def _on_image_ready(self, cid: str, raw_bytes: bytes) -> None:
        it = self.items_by_id.get(cid)
        if not it:
            return
        it["img_bytes"] = raw_bytes
        cur = self.list_widget.currentRow()
        if 0 <= cur < len(self.filtered_items) and self.filtered_items[cur]["id"] == cid:
            self._show_preview(it)

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self.filtered_items):
            self._show_preview(self.filtered_items[row])

    def _show_preview(self, it: dict) -> None:
        self.pin_btn.setText("Unpin (Ctrl+P)" if it["pinned"] else "Pin (Ctrl+P)")
        self.pin_btn.setEnabled(it["kind"] != "image")

        if it["kind"] == "image":
            self.preview_text.hide()
            self.preview_img.show()
            if it["img_bytes"] is None:
                self.preview_meta.setText("Image  •  Loading preview…")
                self.preview_img.setText("Loading image…")
                self.pool.start(ImageDecoderTask(it["id"], self.signals, self.stop_event))
                return
            data = it["img_bytes"]
            pm = QPixmap()
            if pm.loadFromData(data):
                kb = len(data) // 1024
                self.preview_meta.setText(f"IMAGE  •  {pm.width()}×{pm.height()}  •  {kb} KB")
                max_w = max(240, self.preview_img.width() - 12)
                max_h = max(220, self.preview_img.height() - 12)
                scaled = pm.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                self.preview_img.setPixmap(scaled)
            else:
                self.preview_meta.setText("IMAGE  •  Preview unavailable")
                self.preview_img.setText("Binary image")
        else:
            self.preview_img.hide()
            self.preview_text.show()
            txt = it["full_text"] or it["preview"]
            lines = txt.count("\n") + 1
            chars = len(txt)
            pin_lbl = "★ PINNED  •  " if it["pinned"] else ""
            self.preview_meta.setText(f"{pin_lbl}{it['kind'].upper()}  •  {lines} line{'s' if lines != 1 else ''}  •  {chars} chars")
            self.preview_text.setPlainText(txt)

    def _copy_item(self, it: dict) -> None:
        if it["kind"] == "image":
            data = it["img_bytes"] or decode_cliphist_bytes(it["id"])
            if data:
                subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).communicate(data)
        else:
            txt = it["full_text"]
            if txt is None and not it["pinned"]:
                txt = decode_cliphist_bytes(it["id"]).decode("utf-8", errors="replace")
            if txt is None:
                txt = it["preview"]
            subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).communicate(txt.encode("utf-8"))
        self.close()

    def _copy_selected(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < len(self.filtered_items):
            self._copy_item(self.filtered_items[row])

    def _toggle_pin_selected(self) -> None:
        row = self.list_widget.currentRow()
        if not (0 <= row < len(self.filtered_items)):
            return
        it = self.filtered_items[row]
        if it["kind"] == "image":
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
        row = self.list_widget.currentRow()
        if not (0 <= row < len(self.filtered_items)):
            return
        it = self.filtered_items[row]
        if it["pinned"]:
            txt = it["full_text"] or it["preview"]
            self.pins = [p for p in self.pins if p.get("text") != txt]
            save_pins(self.pins)
        elif it["raw_line"]:
            # Safe exact-item delete via cliphist delete (stdin exact line, NEVER delete-query!)
            subprocess.run(["cliphist", "delete"], input=(it["raw_line"] + "\n").encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.history_items = [x for x in self.history_items if x["id"] != it["id"]]
            self.items_by_id.pop(it["id"], None)
        self._refresh_list()

    def _clear_unpinned(self) -> None:
        subprocess.run(["cliphist", "wipe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.history_items.clear()
        self.items_by_id.clear()
        self._refresh_list()

    def _cycle_filter(self, step: int = 1) -> None:
        idx = (self.FILTERS.index(self.active_filter) + step) % len(self.FILTERS)
        self.active_filter = self.FILTERS[idx]
        self.filter_btn.setText(f"Filter: {self.active_filter}")
        self._refresh_list()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 24.0, 24.0)
        bg = QColor(self.pal["surface"])
        bg.setAlpha(242)
        painter.fillPath(path, bg)
        bd = QColor(self.pal["primary"])
        bd.setAlpha(95)
        painter.setPen(QPen(bd, 1.5))
        painter.drawPath(path)

    def focusNextPrevChild(self, next_child: bool) -> bool:
        return False

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            return self._handle_nav_key(event)
        return super().eventFilter(obj, event)

    def _handle_nav_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Down:
            cur = self.list_widget.currentRow()
            if cur + 1 < self.list_widget.count():
                self.list_widget.setCurrentRow(cur + 1)
            return True
        if key == Qt.Key.Key_Up:
            cur = self.list_widget.currentRow()
            if cur > 0:
                self.list_widget.setCurrentRow(cur - 1)
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._copy_selected()
            return True
        if key == Qt.Key.Key_Tab:
            self._cycle_filter(1)
            return True
        if key == Qt.Key.Key_Backtab:
            self._cycle_filter(-1)
            return True
        if key == Qt.Key.Key_Escape:
            if self.search.text():
                self.search.clear()
            else:
                self.close()
            return True
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_P:
            self._toggle_pin_selected()
            return True
        if (mods & Qt.KeyboardModifier.ControlModifier) and (mods & Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_Delete:
            self._clear_unpinned()
            return True
        if key == Qt.Key.Key_Delete or ((mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_D):
            self._delete_selected()
            return True
        if (mods & Qt.KeyboardModifier.AltModifier) and Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
            idx = key - Qt.Key.Key_1
            if idx < len(self.filtered_items):
                self._copy_item(self.filtered_items[idx])
            return True
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._handle_nav_key(event):
            return
        mods = event.modifiers()
        if (
            not self.search.hasFocus()
            and event.text()
            and event.text().isprintable()
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))
        ):
            self.search.setFocus()
            self.search.insert(event.text())
            return
        super().keyPressEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("cosmic-clip")
    win = CosmicClipWindow()
    win.show()
    win.search.setFocus()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
