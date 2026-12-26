#!/usr/bin/env python3
"""
Flameshot-style Dual-Monitor Screenshot Editor (PyQt6, zero extra dependencies).
Used by `Alt + Print` so you can view & annotate ALL monitors combined at full native
resolution (e.g. 3286x1080) and press Enter to copy+save or Esc to cancel.
"""

import json
import math
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


def _load_accent() -> Tuple[str, str, str]:
    pal = Path.home() / ".cache/cosmic-wallpicker/palette.json"
    if pal.exists():
        try:
            c = json.loads(pal.read_text(encoding="utf-8"))
            return (
                c.get("surface", "#181822"),
                c.get("surface_container_high", "#313244"),
                c.get("primary", "#c084fc"),
            )
        except Exception:
            pass
    return "#181822", "#313244", "#c084fc"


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
        pen = QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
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
        pen = QPen(hcol, max(18.0, thick * 3.5), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        painter.drawPath(path)

    elif tool == "rect":
        p1, p2 = op["p1"], op["p2"]
        pen = QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(p1, p2).normalized())

    elif tool == "arrow":
        p1, p2 = op["p1"], op["p2"]
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        dist = math.hypot(dx, dy)
        if dist < 4:
            return
        pen = QPen(col, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(p1, p2)
        angle = math.atan2(dy, dx)
        head = max(14.0, thick * 3.4)
        a1 = QPointF(p2.x() - head * math.cos(angle - 0.45), p2.y() - head * math.sin(angle - 0.45))
        a2 = QPointF(p2.x() - head * math.cos(angle + 0.45), p2.y() - head * math.sin(angle + 0.45))
        painter.setBrush(col)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([p2, a1, a2]))


class DualCanvas(QWidget):
    def __init__(self, image: QImage, accent: str, parent=None):
        super().__init__(parent)
        self.base_img = image
        self.accent = QColor(accent)
        self.tool = "arrow"
        self.color = QColor("#ff2a2a")
        self.thickness = 6
        self.ops: List[dict] = []
        self.active_op: Optional[dict] = None
        self.crop_rect: Optional[QRectF] = None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _display_rect(self) -> QRectF:
        pad = 14.0
        aw = max(10.0, self.width() - pad * 2)
        ah = max(10.0, self.height() - pad * 2)
        iw, ih = float(self.base_img.width()), float(self.base_img.height())
        sc = min(aw / iw, ah / ih)
        dw, dh = iw * sc, ih * sc
        return QRectF((self.width() - dw) / 2.0, (self.height() - dh) / 2.0, dw, dh)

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

    def undo(self) -> None:
        if self.ops:
            last = self.ops.pop()
            if last.get("tool") == "crop":
                self.crop_rect = None
                for op in reversed(self.ops):
                    if op.get("tool") == "crop":
                        self.crop_rect = QRectF(op["p1"], op["p2"]).normalized()
                        break
            self.update()

    def mousePressEvent(self, ev: QMouseEvent) -> None:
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
        else:
            self.ops.append(op)
        self.update()

    def paintEvent(self, ev) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dr = self._display_rect()

        comp = self._render_composite()
        painter.drawPixmap(dr.toRect(), QPixmap.fromImage(comp))

        # Active selection border (full image or cropped region)
        active_crop = None
        if self.active_op and self.active_op["tool"] == "crop":
            active_crop = QRectF(self.active_op["p1"], self.active_op["p2"]).normalized()
        elif self.crop_rect:
            active_crop = self.crop_rect

        if active_crop:
            sx = dr.width() / max(1.0, float(self.base_img.width()))
            sy = dr.height() / max(1.0, float(self.base_img.height()))
            sel_disp = QRectF(
                dr.left() + active_crop.left() * sx,
                dr.top() + active_crop.top() * sy,
                active_crop.width() * sx,
                active_crop.height() * sy,
            )
            # Dim outside crop
            dim = QColor(0, 0, 0, 140)
            painter.fillRect(QRectF(dr.left(), dr.top(), dr.width(), sel_disp.top() - dr.top()), dim)
            painter.fillRect(QRectF(dr.left(), sel_disp.bottom(), dr.width(), dr.bottom() - sel_disp.bottom()), dim)
            painter.fillRect(QRectF(dr.left(), sel_disp.top(), sel_disp.left() - dr.left(), sel_disp.height()), dim)
            painter.fillRect(QRectF(sel_disp.right(), sel_disp.top(), dr.right() - sel_disp.right(), sel_disp.height()), dim)
            painter.setPen(QPen(self.accent, 2.0))
            painter.drawRect(sel_disp)
        else:
            painter.setPen(QPen(self.accent, 2.0))
            painter.drawRect(dr)


class DualEditorWindow(QWidget):
    def __init__(self, src_path: Path, out_path: Path):
        super().__init__()
        self.out_path = out_path
        self.accepted = False
        bg, high, accent = _load_accent()

        img = QImage(str(src_path))
        if img.isNull():
            sys.exit(1)

        self.setWindowTitle("Screenshot Editor — All Monitors")
        self.setStyleSheet(
            f"""
            QWidget {{ background-color: {bg}; color: #e6e8f5; font-size: 12px; }}
            QPushButton {{
                background-color: {high}; color: #e6e8f5; border: 1px solid rgba(255,255,255,0.14);
                border-radius: 10px; padding: 6px 12px; font-weight: 600;
            }}
            QPushButton:hover {{ border-color: {accent}; }}
            QPushButton[active="true"] {{ background-color: {accent}; color: #11111b; border-color: {accent}; }}
            QSpinBox {{
                background-color: {high}; color: #e6e8f5; border: 1px solid rgba(255,255,255,0.14);
                border-radius: 8px; padding: 3px 6px;
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Flameshot-inspired top toolbar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.canvas = DualCanvas(img, accent)
        self.tool_btns = {}
        tools = [
            ("arrow", "↗ Arrow (A)"),
            ("rect", "▭ Box (R)"),
            ("pen", "✎ Pen (P)"),
            ("highlight", "🖍 Highlight (H)"),
            ("blur", "▦ Blur (B)"),
            ("crop", "✂ Crop (C)"),
        ]
        for tid, lbl in tools:
            b = QPushButton(lbl)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, t=tid: self._set_tool(t))
            bar.addWidget(b)
            self.tool_btns[tid] = b

        self.col_btn = QPushButton("Color")
        self.col_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.col_btn.clicked.connect(self._pick_color)
        bar.addWidget(self.col_btn)

        self.thick_sb = QSpinBox()
        self.thick_sb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.thick_sb.setRange(2, 24)
        self.thick_sb.setValue(6)
        self.thick_sb.setSuffix(" px")
        self.thick_sb.valueChanged.connect(lambda v: setattr(self.canvas, "thickness", v))
        bar.addWidget(self.thick_sb)

        undo_btn = QPushButton("↶ Undo")
        undo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        undo_btn.clicked.connect(self.canvas.undo)
        bar.addWidget(undo_btn)

        bar.addStretch(1)

        info = QLabel(f"All Monitors · {img.width()}×{img.height()} · Enter = Copy & Save · Esc = Cancel")
        info.setStyleSheet("color: #a6adc8; font-size: 11.5px;")
        bar.addWidget(info)

        save_btn = QPushButton("✓ Copy & Save (Enter)")
        save_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        save_btn.setStyleSheet(f"QPushButton {{ background-color: {accent}; color: #11111b; border: none; border-radius: 10px; padding: 6px 14px; font-weight: 700; }}")
        save_btn.clicked.connect(self._accept_and_save)
        bar.addWidget(save_btn)

        root.addLayout(bar)
        root.addWidget(self.canvas, stretch=1)

        self._set_tool("arrow")
        self._update_color_btn()

        scr = QApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRectF(0, 0, 1920, 1080).toRect()
        self.resize(int(geo.width() * 0.88), int(geo.height() * 0.78))
        self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def _set_tool(self, tid: str) -> None:
        self.canvas.tool = tid
        for k, b in self.tool_btns.items():
            b.setProperty("active", "true" if k == tid else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self.canvas.color, self, "Annotation Color")
        if c.isValid():
            self.canvas.color = c
            self._update_color_btn()

    def _update_color_btn(self) -> None:
        hx = self.canvas.color.name()
        self.col_btn.setStyleSheet(
            f"QPushButton {{ background-color: {hx}; color: #11111b; border: 2px solid #ffffff; border-radius: 10px; padding: 6px 12px; font-weight: 700; }}"
        )

    def _accept_and_save(self) -> None:
        final = self.canvas.export_final()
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
            self.canvas.undo()
        elif (mods & Qt.KeyboardModifier.ControlModifier) and k == Qt.Key.Key_C:
            self._accept_and_save()
        elif k == Qt.Key.Key_A:
            self._set_tool("arrow")
        elif k == Qt.Key.Key_R:
            self._set_tool("rect")
        elif k == Qt.Key.Key_P:
            self._set_tool("pen")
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
    win = DualEditorWindow(Path(sys.argv[1]), Path(sys.argv[2]))
    win.show()
    app.exec()
    return 0 if win.accepted else 2


if __name__ == "__main__":
    raise SystemExit(main())
