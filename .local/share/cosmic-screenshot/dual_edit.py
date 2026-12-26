#!/usr/bin/env python3
"""
Flameshot-Skinned Dual-Monitor Screenshot Editor (PyQt6).
Because Flameshot 15 hard-crops its GUI to a single monitor on Wayland, `Alt + Print`
captures all monitors with `grim` and opens this editor reading your exact
`~/.config/flameshot/flameshot.ini` skin (uiColor, contrastUiColor, contrastOpacity,
drawColor, drawThickness) with Flameshot's signature floating circular icon bar,
right-click color picker, scroll-wheel thickness, Enter = copy+save, Esc = cancel.
"""

import configparser
import math
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def _load_flameshot_skin() -> dict:
    """Read exact colors & stroke defaults from ~/.config/flameshot/flameshot.ini."""
    skin = {
        "ui": "#1e1b2e",
        "accent": "#c084fc",
        "draw": "#ff0000",
        "thickness": 8,
        "opacity": 188,
    }
    ini = Path.home() / ".config/flameshot/flameshot.ini"
    if ini.exists():
        cfg = configparser.ConfigParser(interpolation=None)
        try:
            cfg.read(ini, encoding="utf-8")
            if cfg.has_section("General"):
                g = cfg["General"]
                if g.get("uiColor", "").startswith("#"):
                    skin["ui"] = g["uiColor"].strip()
                if g.get("contrastUiColor", "").startswith("#"):
                    skin["accent"] = g["contrastUiColor"].strip()
                if g.get("drawColor", "").startswith("#"):
                    skin["draw"] = g["drawColor"].strip()
                if g.get("drawThickness", "").isdigit():
                    skin["thickness"] = max(2, min(32, int(g["drawThickness"])))
                if g.get("contrastOpacity", "").isdigit():
                    skin["opacity"] = max(40, min(230, int(g["contrastOpacity"])))
        except Exception:
            pass
    return skin


def _make_tool_icon(kind: str, fg: str = "#ffffff") -> QIcon:
    """Draw crisp vector icons matching Flameshot's minimalist circular tool icons."""
    pm = QPixmap(22, 22)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    col = QColor(fg)
    pen = QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if kind == "pen":
        path = QPainterPath(QPointF(4, 17))
        path.cubicTo(QPointF(7, 8), QPointF(13, 16), QPointF(18, 5))
        p.drawPath(path)
    elif kind == "line":
        p.drawLine(QPointF(4, 18), QPointF(18, 4))
    elif kind == "arrow":
        p.drawLine(QPointF(4, 18), QPointF(17, 5))
        p.drawLine(QPointF(17, 5), QPointF(10, 5))
        p.drawLine(QPointF(17, 5), QPointF(17, 12))
    elif kind == "rect":
        p.drawRect(QRectF(4, 5, 14, 12))
    elif kind == "ellipse":
        p.drawEllipse(QRectF(4, 5, 14, 12))
    elif kind == "highlight":
        p.setPen(QPen(col, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(4, 14), QPointF(18, 8))
    elif kind == "blur":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        for r in range(3):
            for c in range(3):
                if (r + c) % 2 == 0:
                    p.drawRect(QRectF(4 + c * 4.7, 4 + r * 4.7, 4.0, 4.0))
    elif kind == "crop":
        p.drawLine(QPointF(6, 3), QPointF(6, 16))
        p.drawLine(QPointF(6, 16), QPointF(19, 16))
        p.drawLine(QPointF(3, 6), QPointF(16, 6))
        p.drawLine(QPointF(16, 6), QPointF(16, 19))
    elif kind == "undo":
        p.drawArc(QRectF(5, 7, 12, 10), 0, 180 * 16)
        p.drawLine(QPointF(5, 11), QPointF(5, 6))
        p.drawLine(QPointF(5, 11), QPointF(10, 11))
    elif kind == "save":
        p.drawLine(QPointF(4, 12), QPointF(9, 17))
        p.drawLine(QPointF(9, 17), QPointF(18, 5))
    elif kind == "cancel":
        p.drawLine(QPointF(5, 5), QPointF(17, 17))
        p.drawLine(QPointF(17, 5), QPointF(5, 17))

    p.end()
    return QIcon(pm)


def _pixelate_rect(img: QImage, rect: QRectF, block: int = 12) -> None:
    r = rect.normalized().toAlignedRect().intersected(img.rect())
    if r.width() < 4 or r.height() < 4:
        return
    sub = img.copy(r)
    sw = max(1, r.width() // block)
    sh = max(1, r.height() // block)
    tiny = sub.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    pix = tiny.scaled(r.width(), r.height(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    p = QPainter(img)
    p.drawImage(r.topLeft(), pix)
    p.end()


def _draw_op(painter: QPainter, op: dict) -> None:
    tool = op["tool"]
    col = QColor(op["color"])
    thick = float(op["thickness"])

    if tool == "pen":
        pts: List[QPointF] = op["points"]
        if len(pts) < 2:
            return
        painter.setPen(QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        painter.drawPath(path)

    elif tool == "highlight":
        pts = op["points"]
        if len(pts) < 2:
            return
        hcol = QColor(col)
        hcol.setAlpha(95)
        painter.setPen(QPen(hcol, max(18.0, thick * 3.2), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        painter.drawPath(path)

    elif tool == "line":
        painter.setPen(QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(op["p1"], op["p2"])

    elif tool == "rect":
        painter.setPen(QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(op["p1"], op["p2"]).normalized())

    elif tool == "ellipse":
        painter.setPen(QPen(col, thick, Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(op["p1"], op["p2"]).normalized())

    elif tool == "arrow":
        p1, p2 = op["p1"], op["p2"]
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        if math.hypot(dx, dy) < 4:
            return
        painter.setPen(QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(p1, p2)
        angle = math.atan2(dy, dx)
        head = max(14.0, thick * 3.2)
        a1 = QPointF(p2.x() - head * math.cos(angle - 0.45), p2.y() - head * math.sin(angle - 0.45))
        a2 = QPointF(p2.x() - head * math.cos(angle + 0.45), p2.y() - head * math.sin(angle + 0.45))
        painter.setBrush(col)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([p2, a1, a2]))


class FlameshotDualEditor(QWidget):
    """Frameless fullscreen overlay matching Flameshot's exact color skin & circular tool buttons."""

    def __init__(self, src_path: Path, out_path: Path):
        super().__init__()
        self.out_path = out_path
        self.accepted = False
        self.skin = _load_flameshot_skin()

        self.base_img = QImage(str(src_path))
        if self.base_img.isNull():
            sys.exit(1)

        self.tool = "arrow"
        self.color = QColor(self.skin["draw"])
        self.thickness = int(self.skin["thickness"])
        self.ops: List[dict] = []
        self.active_op: Optional[dict] = None
        self.crop_rect: Optional[QRectF] = None

        self.setWindowTitle("Flameshot — All Monitors")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._build_floating_bar()
        self._set_tool("arrow")
        self.showFullScreen()

    def _build_floating_bar(self) -> None:
        ui = self.skin["ui"]
        accent = self.skin["accent"]

        # Floating Flameshot-style circular icon dock along bottom center
        self.dock = QFrame(self)
        self.dock.setStyleSheet("QFrame { background: transparent; border: none; }")
        lay = QHBoxLayout(self.dock)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.tool_btns = {}
        tools = [
            ("pen", "Pencil (P)"),
            ("line", "Line (L)"),
            ("arrow", "Arrow (A)"),
            ("rect", "Rectangle (R)"),
            ("ellipse", "Circle (O)"),
            ("highlight", "Marker (H)"),
            ("blur", "Pixelate / Blur (B)"),
            ("crop", "Crop (C)"),
        ]
        for tid, tip in tools:
            b = QPushButton(self.dock)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(38, 38)
            b.setIcon(_make_tool_icon(tid, "#f4f4f8"))
            b.setIconSize(QSize(20, 20))
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, t=tid: self._set_tool(t))
            lay.addWidget(b)
            self.tool_btns[tid] = b

        # Circular color swatch button (also right-click anywhere like Flameshot!)
        self.col_btn = QPushButton(self.dock)
        self.col_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.col_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.col_btn.setFixedSize(38, 38)
        self.col_btn.setToolTip("Draw Color (or Right-Click anywhere) · Scroll = Thickness")
        self.col_btn.clicked.connect(self._pick_color_dialog)
        lay.addWidget(self.col_btn)

        # Undo
        undo_b = self._mk_circle_btn("undo", "Undo (Ctrl+Z)", ui, accent)
        undo_b.clicked.connect(self._undo)
        lay.addWidget(undo_b)

        # Copy & Save (Enter)
        save_b = self._mk_circle_btn("save", "Copy & Save (Enter)", accent, "#ffffff", dark_icon=True)
        save_b.clicked.connect(self._accept_and_save)
        lay.addWidget(save_b)

        # Cancel (Esc)
        cancel_b = self._mk_circle_btn("cancel", "Cancel (Esc)", ui, "#f38ba8")
        cancel_b.clicked.connect(self.close)
        lay.addWidget(cancel_b)

        # Compact floating size/thickness badge (Flameshot-style top-left of selection)
        self.badge = QLabel(self)
        self.badge.setStyleSheet(
            f"background-color: {ui}; color: #f4f4f8; border: 1.5px solid {accent}; "
            f"border-radius: 8px; padding: 4px 10px; font-size: 11.5px; font-weight: 600;"
        )
        self._update_color_btn()
        self._update_badge()

    def _mk_circle_btn(self, icon_kind: str, tip: str, bg: str, hover: str, dark_icon: bool = False) -> QPushButton:
        b = QPushButton(self.dock)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFixedSize(38, 38)
        b.setIcon(_make_tool_icon(icon_kind, "#11111b" if dark_icon else "#f4f4f8"))
        b.setIconSize(QSize(20, 20))
        b.setToolTip(tip)
        b.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: 1.5px solid {self.skin['accent']}; border-radius: 19px; }}"
            f"QPushButton:hover {{ background-color: {hover}; }}"
        )
        return b

    def _set_tool(self, tid: str) -> None:
        self.tool = tid
        ui = self.skin["ui"]
        accent = self.skin["accent"]
        for k, b in self.tool_btns.items():
            if k == tid:
                b.setIcon(_make_tool_icon(k, "#11111b"))
                b.setStyleSheet(
                    f"QPushButton {{ background-color: {accent}; border: 2px solid #ffffff; border-radius: 19px; }}"
                )
            else:
                b.setIcon(_make_tool_icon(k, "#f4f4f8"))
                b.setStyleSheet(
                    f"QPushButton {{ background-color: {ui}; border: 1.5px solid {accent}; border-radius: 19px; }}"
                    f"QPushButton:hover {{ background-color: {accent}; }}"
                )

    def _update_color_btn(self) -> None:
        hx = self.color.name()
        self.col_btn.setStyleSheet(
            f"QPushButton {{ background-color: {hx}; border: 2.5px solid {self.skin['accent']}; border-radius: 19px; }}"
            f"QPushButton:hover {{ border-color: #ffffff; }}"
        )

    def _update_badge(self) -> None:
        if self.crop_rect:
            w, h = int(self.crop_rect.width()), int(self.crop_rect.height())
        else:
            w, h = self.base_img.width(), self.base_img.height()
        self.badge.setText(f"{w} × {h}  ·  {self.thickness}px")
        self.badge.adjustSize()

    def _display_rect(self) -> QRectF:
        pad_x = 34.0
        pad_top = 42.0
        pad_bot = 74.0
        aw = max(10.0, self.width() - pad_x * 2)
        ah = max(10.0, self.height() - pad_top - pad_bot)
        iw, ih = float(self.base_img.width()), float(self.base_img.height())
        sc = min(aw / iw, ah / ih)
        dw, dh = iw * sc, ih * sc
        return QRectF((self.width() - dw) / 2.0, pad_top + (ah - dh) / 2.0, dw, dh)

    def _position_chrome(self) -> None:
        dr = self._display_rect()
        self.dock.adjustSize()
        dx = int((self.width() - self.dock.width()) / 2)
        dy = min(self.height() - self.dock.height() - 16, int(dr.bottom() + 14))
        self.dock.move(dx, dy)
        self.badge.move(int(dr.left()), max(8, int(dr.top() - self.badge.height() - 8)))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._position_chrome()

    def _to_img(self, pt: QPointF) -> QPointF:
        dr = self._display_rect()
        sx = self.base_img.width() / max(1.0, dr.width())
        sy = self.base_img.height() / max(1.0, dr.height())
        x = max(0.0, min(float(self.base_img.width()), (pt.x() - dr.left()) * sx))
        y = max(0.0, min(float(self.base_img.height()), (pt.y() - dr.top()) * sy))
        return QPointF(x, y)

    def _render_composite(self) -> QImage:
        out = self.base_img.copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        all_ops = list(self.ops) + ([self.active_op] if self.active_op else [])
        for op in all_ops:
            if op["tool"] == "blur":
                p.end()
                _pixelate_rect(out, QRectF(op["p1"], op["p2"]))
                p = QPainter(out)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            elif op["tool"] != "crop":
                _draw_op(p, op)
        p.end()
        return out

    def export_final(self) -> QImage:
        out = self._render_composite()
        if self.crop_rect:
            r = self.crop_rect.normalized().toAlignedRect().intersected(out.rect())
            if r.width() >= 8 and r.height() >= 8:
                return out.copy(r)
        return out

    def _undo(self) -> None:
        if self.ops:
            last = self.ops.pop()
            if last.get("tool") == "crop":
                self.crop_rect = None
                for op in reversed(self.ops):
                    if op.get("tool") == "crop":
                        self.crop_rect = QRectF(op["p1"], op["p2"]).normalized()
                        break
            self._update_badge()
            self.update()

    def _pick_color_dialog(self) -> None:
        c = QColorDialog.getColor(self.color, self, "Annotation Color")
        if c.isValid():
            self.color = c
            self._update_color_btn()

    def _open_quick_colors(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {self.skin['ui']}; color: #f4f4f8; "
            f"border: 1.5px solid {self.skin['accent']}; border-radius: 10px; padding: 6px; }}"
            f"QMenu::item {{ padding: 5px 14px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background-color: {self.skin['accent']}; color: #11111b; }}"
        )
        swatches = [
            ("Red", "#ff0000"),
            ("Yellow", "#f9e2af"),
            ("Green", "#a6e3a1"),
            ("Cyan", "#89dceb"),
            ("Purple", "#c084fc"),
            ("White", "#ffffff"),
            ("Black", "#11111b"),
        ]
        for label, hx in swatches:
            pm = QPixmap(14, 14)
            pm.fill(QColor(hx))
            act = menu.addAction(QIcon(pm), label)
            act.triggered.connect(lambda _c=False, h=hx: (setattr(self, "color", QColor(h)), self._update_color_btn()))
        menu.addSeparator()
        more = menu.addAction("Custom Color…")
        more.triggered.connect(self._pick_color_dialog)
        menu.exec(self.mapToGlobal(pos))

    def wheelEvent(self, ev: QWheelEvent) -> None:
        delta = 1 if ev.angleDelta().y() > 0 else -1
        self.thickness = max(2, min(32, self.thickness + delta))
        self._update_badge()

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        if ev.button() == Qt.MouseButton.RightButton:
            self._open_quick_colors(ev.position().toPoint())
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pt = self._to_img(ev.position())
        if self.tool in ("pen", "highlight"):
            self.active_op = {"tool": self.tool, "color": self.color.name(), "thickness": self.thickness, "points": [pt]}
        else:
            self.active_op = {"tool": self.tool, "color": self.color.name(), "thickness": self.thickness, "p1": pt, "p2": pt}
        self.update()

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        if not self.active_op:
            return
        pt = self._to_img(ev.position())
        if self.active_op["tool"] in ("pen", "highlight"):
            self.active_op["points"].append(pt)
        else:
            self.active_op["p2"] = pt
        self.update()

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        if not self.active_op:
            return
        op = self.active_op
        self.active_op = None
        if op["tool"] == "crop":
            r = QRectF(op["p1"], op["p2"]).normalized()
            if r.width() >= 10 and r.height() >= 10:
                self.crop_rect = r
                self.ops.append(op)
                self._update_badge()
        else:
            self.ops.append(op)
        self.update()

    def paintEvent(self, ev) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Flameshot contrastOpacity dimmed overlay
        painter.fillRect(self.rect(), QColor(12, 10, 20, int(self.skin["opacity"])))

        dr = self._display_rect()
        comp = self._render_composite()
        painter.drawPixmap(dr.toRect(), QPixmap.fromImage(comp))

        accent = QColor(self.skin["accent"])
        active_crop = None
        if self.active_op and self.active_op["tool"] == "crop":
            active_crop = QRectF(self.active_op["p1"], self.active_op["p2"]).normalized()
        elif self.crop_rect:
            active_crop = self.crop_rect

        if active_crop:
            sx = dr.width() / max(1.0, float(self.base_img.width()))
            sy = dr.height() / max(1.0, float(self.base_img.height()))
            sel = QRectF(
                dr.left() + active_crop.left() * sx,
                dr.top() + active_crop.top() * sy,
                active_crop.width() * sx,
                active_crop.height() * sy,
            )
            dim = QColor(12, 10, 20, int(self.skin["opacity"]))
            painter.fillRect(QRectF(dr.left(), dr.top(), dr.width(), sel.top() - dr.top()), dim)
            painter.fillRect(QRectF(dr.left(), sel.bottom(), dr.width(), dr.bottom() - sel.bottom()), dim)
            painter.fillRect(QRectF(dr.left(), sel.top(), sel.left() - dr.left(), sel.height()), dim)
            painter.fillRect(QRectF(sel.right(), sel.top(), dr.right() - sel.right(), sel.height()), dim)
            border_rect = sel
        else:
            border_rect = dr

        # Flameshot's signature purple selection frame + corner dots
        painter.setPen(QPen(accent, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(border_rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        for cx, cy in (
            (border_rect.left(), border_rect.top()),
            (border_rect.right(), border_rect.top()),
            (border_rect.left(), border_rect.bottom()),
            (border_rect.right(), border_rect.bottom()),
        ):
            painter.drawEllipse(QPointF(cx, cy), 4.5, 4.5)

    def _accept_and_save(self) -> None:
        final = self.export_final()
        if final.save(str(self.out_path), "PNG"):
            self.accepted = True
        self.close()

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        k = ev.key()
        mods = ev.modifiers()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept_and_save()
        elif k == Qt.Key.Key_Escape:
            self.accepted = False
            self.close()
        elif (mods & Qt.KeyboardModifier.ControlModifier) and k == Qt.Key.Key_Z:
            self._undo()
        elif (mods & Qt.KeyboardModifier.ControlModifier) and k == Qt.Key.Key_C:
            self._accept_and_save()
        elif k == Qt.Key.Key_P:
            self._set_tool("pen")
        elif k == Qt.Key.Key_L:
            self._set_tool("line")
        elif k == Qt.Key.Key_A:
            self._set_tool("arrow")
        elif k == Qt.Key.Key_R:
            self._set_tool("rect")
        elif k == Qt.Key.Key_O:
            self._set_tool("ellipse")
        elif k == Qt.Key.Key_H:
            self._set_tool("highlight")
        elif k == Qt.Key.Key_B:
            self._set_tool("blur")
        elif k == Qt.Key.Key_C:
            self._set_tool("crop")
        else:
            super().keyPressEvent(ev)


def main() -> int:
    if len(sys.argv) < 3:
        return 1
    app = QApplication(sys.argv)
    win = FlameshotDualEditor(Path(sys.argv[1]), Path(sys.argv[2]))
    app.exec()
    return 0 if win.accepted else 2


if __name__ == "__main__":
    raise SystemExit(main())
