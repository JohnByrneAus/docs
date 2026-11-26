"""Dark, editor-style theme and the programmatically drawn app icon."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import QApplication

ACCENT = "#4f8cff"
ACCENT_2 = "#8b5cf6"
BG = "#16181d"
SURFACE = "#1e2128"
SURFACE_2 = "#262a33"
BORDER = "#323743"
TEXT = "#e6e8ee"
MUTED = "#9aa1b2"
SUCCESS = "#3ecf8e"
WARNING = "#f5a524"
DANGER = "#f0566a"

QSS = f"""
* {{ outline: 0; }}
QWidget {{ color: {TEXT}; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; }}

#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#BrandTitle {{ font-size: 15pt; font-weight: 700; letter-spacing: 0.5px; }}
#BrandSub {{ color: {MUTED}; font-size: 9pt; }}
#Muted, QLabel[muted="true"] {{ color: {MUTED}; }}
#Hint {{ color: {MUTED}; font-size: 9pt; }}

#Panel {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
#SidePanel {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
#SectionTitle {{ font-size: 9pt; font-weight: 700; color: {MUTED};
                 letter-spacing: 1.2px; padding-top: 6px; }}

QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 7px;
               padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #5c6270; border-color: #2a2e37; }}
QPushButton#Primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2});
                       border: none; font-weight: 700; color: white; padding: 8px 20px; }}
QPushButton#Primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #6a9eff, stop:1 #9d74f9); }}
QPushButton#Primary:disabled {{ background: #2b3140; color: #6c7383; }}
QPushButton#Danger {{ border-color: {DANGER}; color: {DANGER}; }}
QPushButton#Danger:hover {{ background: rgba(240, 86, 106, 0.12); }}
QPushButton#Danger:disabled {{ border-color: #2a2e37; color: #5c6270; }}
QPushButton#Segment {{ border-radius: 0; padding: 6px 0; min-width: 44px; }}
QPushButton#Segment:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 700; }}
QPushButton#Segment[pos="first"] {{ border-top-left-radius: 7px; border-bottom-left-radius: 7px; }}
QPushButton#Segment[pos="last"] {{ border-top-right-radius: 7px; border-bottom-right-radius: 7px; }}

QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 6px 10px; }}
QToolButton:hover {{ background: {SURFACE_2}; border-color: {BORDER}; }}
QToolButton:pressed {{ background: {BORDER}; }}
QToolButton:disabled {{ color: #5c6270; }}

QComboBox, QLineEdit, QSpinBox {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px;
                                   padding: 5px 8px; selection-background-color: {ACCENT}; }}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{ border-color: #46506a; }}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER};
                               selection-background-color: {ACCENT}; padding: 4px; }}
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled {{ color: #5c6270; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4a5160; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider:disabled {{ opacity: 0.5; }}

QProgressBar {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; text-align: center;
                height: 14px; font-size: 8pt; }}
QProgressBar::chunk {{ border-radius: 5px;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2}); }}

QTreeWidget {{ background: {SURFACE}; alternate-background-color: #20232b; border: 1px solid {BORDER};
               border-radius: 10px; padding: 4px; }}
QTreeWidget::item {{ height: 34px; border: none; }}
QTreeWidget::item:selected {{ background: rgba(79, 140, 255, 0.22); color: {TEXT}; }}
QTreeWidget::item:hover:!selected {{ background: rgba(255, 255, 255, 0.03); }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
                        padding: 6px 8px; font-weight: 600; font-size: 9pt; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 16px; border: none;
                border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

QPlainTextEdit {{ background: #111317; border: none; border-radius: 8px;
                  font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
                  font-size: 9pt; color: #c5cad6; padding: 6px; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3a4050; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #4a5266; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3a4050; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 8px; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT}; }}
QMessageBox {{ background: {SURFACE}; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor(SURFACE))
    pal.setColor(QPalette.AlternateBase, QColor("#20232b"))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(SURFACE_2))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ToolTipBase, QColor(SURFACE_2))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.PlaceholderText, QColor(MUTED))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5c6270"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#5c6270"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#5c6270"))
    app.setPalette(pal)
    font = QFont()
    font.setFamilies(["Inter", "Segoe UI", "SF Pro Text", "Cantarell", "Noto Sans", "DejaVu Sans"])
    font.setPointSizeF(10)
    app.setFont(font)
    app.setStyleSheet(QSS)


def draw_logo(size: int = 256) -> QPixmap:
    """Rounded gradient tile with a pixel grid sharpening into a smooth arrow."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    grad = QLinearGradient(0, 0, s, s)
    grad.setColorAt(0, QColor(ACCENT))
    grad.setColorAt(1, QColor(ACCENT_2))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)

    # Coarse pixels in the lower-left fading out: the "low-res" source.
    cell = s * 0.09
    for i in range(3):
        for j in range(3):
            if i + j > 2:
                continue
            alpha = 220 - (i + j) * 60
            p.setBrush(QColor(255, 255, 255, alpha))
            p.drawRect(QRectF(s * 0.18 + i * (cell + s * 0.02),
                              s * 0.82 - (j + 1) * cell - j * s * 0.02, cell, cell))

    # Smooth diagonal arrow up-right: the upscale.
    pen = QPen(QColor("white"), s * 0.075, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(s * 0.42, s * 0.58), QPointF(s * 0.76, s * 0.24))
    path = QPainterPath(QPointF(s * 0.50, s * 0.24))
    path.lineTo(QPointF(s * 0.76, s * 0.24))
    path.lineTo(QPointF(s * 0.76, s * 0.50))
    p.drawPath(path)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(draw_logo(sz))
    return icon


def media_icon(kind: str, size: int = 36) -> QIcon:
    """Small film-strip (video) or landscape (image) glyph for the queue."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    color = QColor(ACCENT if kind == "video" else ACCENT_2)
    body = QRectF(s * 0.08, s * 0.2, s * 0.84, s * 0.6)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(body, s * 0.1, s * 0.1)
    p.setBrush(QColor(BG))
    if kind == "video":
        for i in range(4):
            x = body.left() + s * 0.07 + i * s * 0.2
            p.drawRect(QRectF(x, body.top() + s * 0.06, s * 0.09, s * 0.08))
            p.drawRect(QRectF(x, body.bottom() - s * 0.14, s * 0.09, s * 0.08))
    else:
        path = QPainterPath(QPointF(body.left() + s * 0.08, body.bottom() - s * 0.08))
        path.lineTo(QPointF(body.left() + s * 0.32, body.top() + s * 0.24))
        path.lineTo(QPointF(body.left() + s * 0.5, body.bottom() - s * 0.2))
        path.lineTo(QPointF(body.left() + s * 0.62, body.top() + s * 0.32))
        path.lineTo(QPointF(body.right() - s * 0.08, body.bottom() - s * 0.08))
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(QPointF(body.right() - s * 0.18, body.top() + s * 0.16), s * 0.06, s * 0.06)
    p.end()
    return QIcon(pm)


def status_color(status: str) -> QColor:
    return QColor({
        "Done": SUCCESS, "Failed": DANGER, "Cancelled": WARNING, "Processing": ACCENT,
    }.get(status, MUTED))
