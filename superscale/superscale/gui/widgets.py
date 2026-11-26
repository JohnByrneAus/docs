"""Reusable widgets: before/after compare view, segmented control, progress cell delegate."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QWidget,
)

from . import theme


class CompareView(QWidget):
    """Split before/after viewer.

    Drag the divider to compare, scroll to zoom (around the cursor), drag elsewhere to pan,
    double-click to toggle fit / 100%.
    """

    zoomChanged = Signal(float)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumSize(320, 220)
        self.setMouseTracking(True)
        self.before: Optional[QImage] = None
        self.after: Optional[QImage] = None
        self.split = 0.5
        self.zoom = 0.0  # 0 = fit
        self.center = QPointF(0.5, 0.5)  # normalised image point at view centre
        self._drag: Optional[str] = None
        self._last = QPointF()
        self.placeholder = "Select a clip and press  Preview frame  to compare before and after."
        self.before_label = "Original"
        self.after_label = "SuperScale"

    # ------------------------------------------------------------ data

    def set_images(self, before: Optional[QImage], after: Optional[QImage]) -> None:
        self.before, self.after = before, after
        self.update()

    def clear(self, message: Optional[str] = None) -> None:
        self.before = self.after = None
        if message:
            self.placeholder = message
        self.update()

    def set_fit(self) -> None:
        self.zoom = 0.0
        self.center = QPointF(0.5, 0.5)
        self.zoomChanged.emit(self.effective_zoom())
        self.update()

    def set_actual(self) -> None:
        self.zoom = 1.0
        self.zoomChanged.emit(1.0)
        self.update()

    # ------------------------------------------------------------ geometry

    def _ref_size(self) -> QSize:
        img = self.after or self.before
        return img.size() if img else QSize(1, 1)

    def _fit_zoom(self) -> float:
        ref = self._ref_size()
        return min((self.width() - 16) / ref.width(), (self.height() - 16) / ref.height())

    def effective_zoom(self) -> float:
        return self.zoom if self.zoom > 0 else self._fit_zoom()

    def _image_rect(self) -> QRectF:
        ref = self._ref_size()
        z = self.effective_zoom()
        w, h = ref.width() * z, ref.height() * z
        if self.zoom <= 0:
            return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        cx = self.width() / 2 - self.center.x() * w
        cy = self.height() / 2 - self.center.y() * h
        # Keep the image from drifting fully out of view.
        if w <= self.width():
            cx = (self.width() - w) / 2
        else:
            cx = min(0, max(self.width() - w, cx))
        if h <= self.height():
            cy = (self.height() - h) / 2
        else:
            cy = min(0, max(self.height() - h, cy))
        return QRectF(cx, cy, w, h)

    def _divider_x(self, rect: QRectF) -> float:
        return rect.left() + rect.width() * self.split

    # ------------------------------------------------------------ painting

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0f1115"))
        if not (self.before or self.after):
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, self.placeholder)
            return
        rect = self._image_rect()
        smooth = self.effective_zoom() < 1.0
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        dx = self._divider_x(rect)
        if self.before:
            p.save()
            p.setClipRect(QRectF(rect.left(), rect.top(), dx - rect.left(), rect.height()))
            # Original is drawn at the output size with bilinear filtering, like a normal resize.
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(rect, self.before)
            p.restore()
        if self.after:
            p.save()
            p.setClipRect(QRectF(dx, rect.top(), rect.right() - dx, rect.height()))
            p.drawImage(rect, self.after)
            p.restore()
        if self.before and self.after:
            p.setPen(QPen(QColor(255, 255, 255, 230), 2))
            top, bottom = max(0.0, rect.top()), min(float(self.height()), rect.bottom())
            p.drawLine(QPointF(dx, top), QPointF(dx, bottom))
            cy = (top + bottom) / 2
            p.setBrush(QColor(theme.ACCENT))
            p.setPen(QPen(QColor("white"), 2))
            p.drawEllipse(QPointF(dx, cy), 14, 14)
            p.setPen(QPen(QColor("white"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for sign in (-1, 1):
                path = QPainterPath(QPointF(dx + sign * 3, cy - 5))
                path.lineTo(QPointF(dx + sign * 8, cy))
                path.lineTo(QPointF(dx + sign * 3, cy + 5))
                p.drawPath(path)
            self._tag(p, self.before_label, QPointF(max(rect.left(), 0) + 12, max(rect.top(), 0) + 12), left=True)
            self._tag(p, self.after_label,
                      QPointF(min(rect.right(), self.width()) - 12, max(rect.top(), 0) + 12), left=False)
        z = self.effective_zoom()
        self._tag(p, f"{z * 100:.0f}%", QPointF(12, self.height() - 34), left=True)

    def _tag(self, p: QPainter, text: str, at: QPointF, left: bool) -> None:
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(text) + 16, fm.height() + 8
        r = QRectF(at.x() if left else at.x() - w, at.y(), w, h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRoundedRect(r, 6, 6)
        p.setPen(QColor("white"))
        p.drawText(r, Qt.AlignCenter, text)

    # ------------------------------------------------------------ interaction

    def _near_divider(self, pos: QPointF) -> bool:
        if not (self.before and self.after):
            return False
        return abs(pos.x() - self._divider_x(self._image_rect())) < 14

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        self._last = pos
        if self._near_divider(pos):
            self._drag = "split"
        elif self.zoom > 0:
            self._drag = "pan"
            self.setCursor(Qt.ClosedHandCursor)
        else:
            self._drag = "split"
            self._move_split(pos)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        pos = e.position()
        if self._drag == "split":
            self._move_split(pos)
        elif self._drag == "pan":
            rect = self._image_rect()
            d = pos - self._last
            self.center = QPointF(self.center.x() - d.x() / rect.width(),
                                  self.center.y() - d.y() / rect.height())
            self._clamp_center()
            self._last = pos
            self.update()
        else:
            self.setCursor(Qt.SplitHCursor if self._near_divider(pos)
                           else (Qt.OpenHandCursor if self.zoom > 0 else Qt.ArrowCursor))

    def mouseReleaseEvent(self, _e) -> None:  # noqa: N802
        self._drag = None
        self.setCursor(Qt.ArrowCursor)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        if self.zoom > 0:
            self.set_fit()
        else:
            self._zoom_at(e.position(), 1.0)

    def wheelEvent(self, e) -> None:  # noqa: N802
        if not (self.before or self.after):
            return
        step = 1.25 if e.angleDelta().y() > 0 else 0.8
        new = max(self._fit_zoom() * 0.5, min(16.0, self.effective_zoom() * step))
        self._zoom_at(e.position(), new)

    def _zoom_at(self, pos: QPointF, new_zoom: float) -> None:
        rect = self._image_rect()
        nx = (pos.x() - rect.left()) / max(1.0, rect.width())
        ny = (pos.y() - rect.top()) / max(1.0, rect.height())
        self.zoom = new_zoom
        ref = self._ref_size()
        w, h = ref.width() * new_zoom, ref.height() * new_zoom
        # Keep the image point under the cursor fixed.
        self.center = QPointF(nx - (pos.x() - self.width() / 2) / w,
                              ny - (pos.y() - self.height() / 2) / h)
        self._clamp_center()
        self.zoomChanged.emit(new_zoom)
        self.update()

    def _clamp_center(self) -> None:
        self.center = QPointF(min(1.0, max(0.0, self.center.x())), min(1.0, max(0.0, self.center.y())))

    def _move_split(self, pos: QPointF) -> None:
        rect = self._image_rect()
        self.split = min(1.0, max(0.0, (pos.x() - rect.left()) / max(1.0, rect.width())))
        self.update()


class SegmentedControl(QWidget):
    """Row of mutually exclusive toggle buttons."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[str, object]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._values: list[object] = []
        for i, (label, value) in enumerate(options):
            b = QPushButton(label)
            b.setObjectName("Segment")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if i == 0:
                b.setProperty("pos", "first")
            elif i == len(options) - 1:
                b.setProperty("pos", "last")
            self.group.addButton(b, i)
            lay.addWidget(b)
            self._values.append(value)
        self.group.idClicked.connect(lambda i: self.changed.emit(self._values[i]))

    def value(self) -> object:
        i = self.group.checkedId()
        return self._values[i] if i >= 0 else None

    def set_value(self, value: object) -> None:
        if value in self._values:
            self.group.button(self._values.index(value)).setChecked(True)

    def set_enabled_values(self, enabled: set) -> None:
        for i, v in enumerate(self._values):
            self.group.button(i).setEnabled(v in enabled)


class ProgressDelegate(QStyledItemDelegate):
    """Paints a status pill + thin progress bar in the queue's status column."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else None
        text = opt.text
        opt.text = ""
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        status = index.data(Qt.UserRole) or text
        frac = float(index.data(Qt.UserRole + 1) or 0.0)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r: QRect = option.rect.adjusted(8, 6, -10, -6)
        color = theme.status_color(status)
        if status == "Processing":
            bar = QRectF(r.left(), r.bottom() - 4, r.width(), 4)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.BORDER))
            painter.drawRoundedRect(bar, 2, 2)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * frac, 4), 2, 2)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(QRectF(r.left(), r.top(), r.width(), r.height() - 6),
                             Qt.AlignLeft | Qt.AlignVCenter, text)
        else:
            dot = QRectF(r.left(), r.center().y() - 4, 8, 8)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(dot)
            painter.setPen(color if status in ("Done", "Failed", "Cancelled") else QColor(theme.MUTED))
            painter.drawText(QRectF(r.left() + 16, r.top(), r.width() - 16, r.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, text)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        s = super().sizeHint(option, index)
        return QSize(max(s.width(), 180), max(s.height(), 34))
