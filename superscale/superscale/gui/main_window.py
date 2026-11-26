"""SuperScale main window."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget,
    QStyle, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import __app_name__, __version__, downloader
from ..engine import (
    AUDIO_MODES, CODECS, CODECS_BY_KEY, MODELS, MODELS_BY_ID, IMAGE_EXTS, VIDEO_EXTS, JobSettings,
    MediaInfo, available_encoders, default_tools_dir, find_realesrgan, format_duration,
    media_kind, output_path_for, plan_for,
)
from . import theme
from .widgets import CompareView, ProgressDelegate, SegmentedControl
from .workers import DownloadWorker, Job, PreviewWorker, ProbeWorker, QueueWorker

COL_FILE, COL_INPUT, COL_LENGTH, COL_OUTPUT, COL_STATUS = range(5)
SIZE_OPTIONS: list[tuple[str, tuple[str, int]]] = [
    ("2×", ("scale", 2)), ("3×", ("scale", 3)), ("4×", ("scale", 4)),
    ("1080p", ("height", 1080)), ("1440p", ("height", 1440)), ("4K", ("height", 2160)),
]
MEDIA_FILTER = "Media ({})".format(" ".join(f"*{e}" for e in sorted(VIDEO_EXTS | IMAGE_EXTS)))


def _section(title: str) -> QLabel:
    lbl = QLabel(title.upper())
    lbl.setObjectName("SectionTitle")
    return lbl


def _hint(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("Hint")
    lbl.setWordWrap(True)
    return lbl


def _crf_label(codec_key: str, q: int) -> str:
    if codec_key == "h264":
        desc = "visually lossless" if q <= 17 else "high" if q <= 21 else "medium" if q <= 26 else "low"
    else:
        desc = "visually lossless" if q <= 19 else "high" if q <= 23 else "medium" if q <= 28 else "low"
    return f"CRF {q} · {desc}"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(__app_name__)
        self.setWindowIcon(theme.app_icon())
        self.setAcceptDrops(True)
        self.resize(1360, 860)
        self.setMinimumSize(1040, 680)

        self.qsettings = QSettings(__app_name__, __app_name__)
        self.settings = self._load_settings()
        self.jobs: list[Job] = []
        self.queue_worker: Optional[QueueWorker] = None
        self.preview_worker: Optional[PreviewWorker] = None
        self.download_worker: Optional[DownloadWorker] = None
        self._probe_workers: list[ProbeWorker] = []
        self._preview_dir = Path(tempfile.mkdtemp(prefix="superscale_preview_"))
        self._preview_job: Optional[Job] = None
        self._run_total = 0
        self._run_done = 0
        self._job_started_at = 0.0
        self._encoders = available_encoders()

        self._build_ui()
        self._apply_settings_to_ui()
        self._refresh_engine_status()
        self._refresh_queue_view()
        self._restore_geometry()
        self._log(f"{__app_name__} {__version__} ready. FFmpeg: {shutil.which('ffmpeg') or 'NOT FOUND'}")
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            QTimer.singleShot(300, lambda: QMessageBox.warning(
                self, "FFmpeg not found",
                "SuperScale needs FFmpeg (ffmpeg and ffprobe) on your PATH to read and write video.\n\n"
                "Install it from your package manager or https://ffmpeg.org, then restart SuperScale."))

    # ================================================================== UI construction

    def _build_ui(self) -> None:
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())

        body = QSplitter(Qt.Horizontal)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(1)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(16, 14, 12, 12)
        lv.setSpacing(0)
        self.v_split = QSplitter(Qt.Vertical)
        self.v_split.setChildrenCollapsible(False)
        self.v_split.addWidget(self._build_queue())
        self.v_split.addWidget(self._build_tabs())
        self.v_split.setStretchFactor(0, 2)
        self.v_split.setStretchFactor(1, 3)
        self.v_split.setSizes([300, 480])
        lv.addWidget(self.v_split)
        body.addWidget(left)

        side = self._build_side_panel()
        body.addWidget(side)
        body.setStretchFactor(0, 1)
        body.setStretchFactor(1, 0)
        body.setSizes([1000, 360])
        self.h_split = body
        outer.addWidget(body, 1)
        self.setCentralWidget(root)
        self._build_status_bar()
        self._build_shortcuts()

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(68)
        h = QHBoxLayout(header)
        h.setContentsMargins(18, 10, 18, 10)
        h.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(theme.draw_logo(80).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        h.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel(__app_name__)
        t.setObjectName("BrandTitle")
        sub = QLabel("AI upscaling companion for Kdenlive · Real-ESRGAN")
        sub.setObjectName("BrandSub")
        titles.addWidget(t)
        titles.addWidget(sub)
        h.addLayout(titles)
        h.addStretch(1)

        self.engine_chip = QLabel()
        self.engine_chip.setObjectName("Muted")
        h.addWidget(self.engine_chip)
        h.addSpacing(8)

        self.btn_add = QPushButton("  Add files")
        self.btn_add.setIcon(self.style().standardIcon(QStyle.SP_FileIcon))
        self.btn_add.setToolTip("Add video clips or images (Ctrl+O)")
        self.btn_add.clicked.connect(self._add_files_dialog)
        self.btn_add_folder = QPushButton("  Add folder")
        self.btn_add_folder.setIcon(self.style().standardIcon(QStyle.SP_DirIcon))
        self.btn_add_folder.clicked.connect(self._add_folder_dialog)
        h.addWidget(self.btn_add)
        h.addWidget(self.btn_add_folder)
        h.addSpacing(8)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setObjectName("Danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_queue)
        self.btn_start = QPushButton("Start upscaling")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setToolTip("Process every clip that is not done yet (Ctrl+Enter)")
        self.btn_start.clicked.connect(self._start_queue)
        h.addWidget(self.btn_stop)
        h.addWidget(self.btn_start)

        more = QToolButton()
        more.setText("⋯")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        menu.addAction("Open engine folder", lambda: self._open_folder(default_tools_dir()))
        menu.addAction("Kdenlive workflow tips", self._show_tips)
        menu.addSeparator()
        menu.addAction(f"About {__app_name__}", self._show_about)
        more.setMenu(menu)
        h.addWidget(more)
        return header

    def _build_queue(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumHeight(250)
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 8)
        v.setSpacing(8)

        bar = QHBoxLayout()
        title = QLabel("Queue")
        title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        self.queue_count = QLabel()
        self.queue_count.setObjectName("Muted")
        bar.addWidget(title)
        bar.addWidget(self.queue_count)
        bar.addStretch(1)
        self.btn_remove = QToolButton()
        self.btn_remove.setText("Remove")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear_done = QToolButton()
        self.btn_clear_done.setText("Clear finished")
        self.btn_clear_done.clicked.connect(self._clear_finished)
        self.btn_clear = QToolButton()
        self.btn_clear.setText("Clear all")
        self.btn_clear.clicked.connect(self._clear_all)
        self.btn_open_out = QToolButton()
        self.btn_open_out.setText("Open output folder")
        self.btn_open_out.clicked.connect(self._open_output_folder)
        for b in (self.btn_remove, self.btn_clear_done, self.btn_clear, self.btn_open_out):
            b.setCursor(Qt.PointingHandCursor)
            bar.addWidget(b)
        v.addLayout(bar)

        self.queue_stack = QStackedWidget()
        # Empty state
        empty = QFrame()
        empty.setObjectName("Panel")
        ev = QVBoxLayout(empty)
        ev.setAlignment(Qt.AlignCenter)
        ev.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(theme.draw_logo(128).scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        icon.setAlignment(Qt.AlignCenter)
        big = QLabel("Drop clips or images here")
        big.setAlignment(Qt.AlignCenter)
        big.setStyleSheet("font-size: 14pt; font-weight: 600;")
        small = _hint("MP4, MOV, MKV, AVI, WebM, PNG, JPG and more. Upscaled files are written next to "
                      "the originals, ready to drag into your Kdenlive project bin.")
        small.setAlignment(Qt.AlignCenter)
        small.setFixedWidth(520)
        small.setMinimumHeight(small.heightForWidth(520))
        pick = QPushButton("Browse files…")
        pick.setCursor(Qt.PointingHandCursor)
        pick.clicked.connect(self._add_files_dialog)
        pick.setFixedWidth(160)
        ev.addWidget(icon)
        ev.addWidget(big)
        ev.addWidget(small, 0, Qt.AlignCenter)
        ev.addSpacing(4)
        ev.addWidget(pick, 0, Qt.AlignCenter)
        self.queue_stack.addWidget(empty)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["File", "Input", "Length", "Output", "Status"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setItemDelegateForColumn(COL_STATUS, ProgressDelegate(self.tree))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(COL_FILE, QHeaderView.Stretch)
        for c in (COL_INPUT, COL_LENGTH, COL_OUTPUT):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(COL_STATUS, QHeaderView.Fixed)
        hdr.resizeSection(COL_STATUS, 230)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._queue_menu)
        self.tree.itemSelectionChanged.connect(self._on_selection)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.queue_stack.addWidget(self.tree)
        v.addWidget(self.queue_stack, 1)
        return panel

    def _build_tabs(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)

        # Preview tab
        prev = QWidget()
        pv = QVBoxLayout(prev)
        pv.setContentsMargins(10, 10, 10, 10)
        pv.setSpacing(8)
        self.compare = CompareView()
        self.compare.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        pv.addWidget(self.compare, 1)

        ctl = QHBoxLayout()
        ctl.setSpacing(10)
        self.time_slider = QSlider(Qt.Horizontal)
        self.time_slider.setEnabled(False)
        self.time_slider.valueChanged.connect(self._on_time_changed)
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setObjectName("Muted")
        self.time_label.setMinimumWidth(96)
        self.btn_preview = QPushButton("Preview frame")
        self.btn_preview.setEnabled(False)
        self.btn_preview.setToolTip("Upscale the frame at the slider position with the current settings (Ctrl+P)")
        self.btn_preview.clicked.connect(self._run_preview)
        self.btn_fit = QToolButton()
        self.btn_fit.setText("Fit")
        self.btn_fit.clicked.connect(self.compare.set_fit)
        self.btn_100 = QToolButton()
        self.btn_100.setText("100%")
        self.btn_100.clicked.connect(self.compare.set_actual)
        ctl.addWidget(QLabel("Frame"))
        ctl.addWidget(self.time_slider, 1)
        ctl.addWidget(self.time_label)
        ctl.addWidget(self.btn_fit)
        ctl.addWidget(self.btn_100)
        ctl.addWidget(self.btn_preview)
        pv.addLayout(ctl)
        self.preview_info = _hint("Drag the divider to compare · scroll to zoom · "
                                  "drag to pan · double-click for 100%")
        pv.addWidget(self.preview_info)
        self.tabs.addTab(prev, "Preview")

        # Log tab
        logw = QWidget()
        lv = QVBoxLayout(logw)
        lv.setContentsMargins(10, 10, 10, 10)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        lv.addWidget(self.log_view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        copy = QToolButton()
        copy.setText("Copy log")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        clear = QToolButton()
        clear.setText("Clear log")
        clear.clicked.connect(self.log_view.clear)
        row.addWidget(copy)
        row.addWidget(clear)
        lv.addLayout(row)
        self.tabs.addTab(logw, "Log")
        return self.tabs

    def _build_side_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(340)
        scroll.setMaximumWidth(440)
        panel = QFrame()
        panel.setObjectName("SidePanel")
        scroll.setWidget(panel)
        self.side_panel = panel
        v = QVBoxLayout(panel)
        v.setContentsMargins(18, 14, 18, 18)
        v.setSpacing(8)

        # ---------------------------------------------------------- upscale
        v.addWidget(_section("Upscale"))
        v.addWidget(QLabel("Backend"))
        self.cb_backend = QComboBox()
        self.cb_backend.addItem("Real-ESRGAN (AI, GPU)", "realesrgan")
        self.cb_backend.addItem("Lanczos (fast, no AI)", "lanczos")
        self.cb_backend.currentIndexChanged.connect(self._on_settings_changed)
        v.addWidget(self.cb_backend)

        self.model_box = QWidget()
        mb = QVBoxLayout(self.model_box)
        mb.setContentsMargins(0, 4, 0, 0)
        mb.setSpacing(6)
        mb.addWidget(QLabel("Model"))
        self.cb_model = QComboBox()
        for m in MODELS:
            self.cb_model.addItem(m.label, m.id)
        self.cb_model.currentIndexChanged.connect(self._on_settings_changed)
        mb.addWidget(self.cb_model)
        self.model_desc = _hint()
        mb.addWidget(self.model_desc)
        v.addWidget(self.model_box)

        v.addSpacing(4)
        v.addWidget(QLabel("Output size"))
        self.seg_size = SegmentedControl(SIZE_OPTIONS)
        self.seg_size.changed.connect(lambda _v: self._on_settings_changed())
        v.addWidget(self.seg_size)
        self.plan_label = _hint()
        v.addWidget(self.plan_label)

        # ---------------------------------------------------------- output
        v.addSpacing(10)
        v.addWidget(_section("Output"))
        v.addWidget(QLabel("Format"))
        self.cb_codec = QComboBox()
        for c in CODECS:
            self.cb_codec.addItem(c.label, c.key)
            if self._encoders and c.encoder not in self._encoders:
                idx = self.cb_codec.count() - 1
                self.cb_codec.model().item(idx).setEnabled(False)
                self.cb_codec.setItemText(idx, f"{c.label} (encoder missing)")
        self.cb_codec.currentIndexChanged.connect(self._on_codec_changed)
        v.addWidget(self.cb_codec)
        self.codec_note = _hint()
        v.addWidget(self.codec_note)

        self.quality_box = QWidget()
        qb = QVBoxLayout(self.quality_box)
        qb.setContentsMargins(0, 2, 0, 0)
        qb.setSpacing(4)
        qrow = QHBoxLayout()
        qrow.addWidget(QLabel("Quality"))
        qrow.addStretch(1)
        self.quality_value = QLabel()
        self.quality_value.setObjectName("Muted")
        qrow.addWidget(self.quality_value)
        qb.addLayout(qrow)
        self.sl_quality = QSlider(Qt.Horizontal)
        self.sl_quality.setInvertedAppearance(True)
        self.sl_quality.setInvertedControls(True)
        self.sl_quality.valueChanged.connect(self._on_quality_changed)
        qb.addWidget(self.sl_quality)
        v.addWidget(self.quality_box)

        v.addWidget(QLabel("Audio"))
        self.cb_audio = QComboBox()
        for k, label in AUDIO_MODES.items():
            self.cb_audio.addItem(label, k)
        self.cb_audio.currentIndexChanged.connect(self._on_settings_changed)
        v.addWidget(self.cb_audio)

        v.addWidget(QLabel("Save to"))
        orow = QHBoxLayout()
        orow.setSpacing(6)
        self.le_outdir = QLineEdit()
        self.le_outdir.setPlaceholderText("Same folder as each source")
        self.le_outdir.editingFinished.connect(self._on_settings_changed)
        b_out = QPushButton("…")
        b_out.setFixedWidth(36)
        b_out.setStyleSheet("padding: 0;")
        b_out.setToolTip("Choose output folder")
        b_out.clicked.connect(self._choose_outdir)
        orow.addWidget(self.le_outdir, 1)
        orow.addWidget(b_out)
        v.addLayout(orow)

        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.addWidget(QLabel("File suffix"), 0, 0)
        self.le_suffix = QLineEdit()
        self.le_suffix.setPlaceholderText("_superscale")
        self.le_suffix.editingFinished.connect(self._on_settings_changed)
        g.addWidget(self.le_suffix, 0, 1)
        v.addLayout(g)
        self.chk_overwrite = QCheckBox("Overwrite existing files")
        self.chk_overwrite.toggled.connect(self._on_settings_changed)
        v.addWidget(self.chk_overwrite)

        # ---------------------------------------------------------- engine
        v.addSpacing(10)
        v.addWidget(_section("Real-ESRGAN engine"))
        self.engine_status = _hint()
        v.addWidget(self.engine_status)
        erow = QHBoxLayout()
        self.btn_download = QPushButton("Download engine")
        self.btn_download.setToolTip(f"Download the official portable build (~47 MB) from\n{downloader.package_url()}")
        self.btn_download.clicked.connect(self._download_engine)
        b_locate = QPushButton("Locate…")
        b_locate.clicked.connect(self._locate_engine)
        erow.addWidget(self.btn_download, 1)
        erow.addWidget(b_locate)
        v.addLayout(erow)
        self.dl_progress = QProgressBar()
        self.dl_progress.setVisible(False)
        v.addWidget(self.dl_progress)

        adv = QGridLayout()
        adv.setHorizontalSpacing(10)
        adv.setVerticalSpacing(8)
        adv.addWidget(QLabel("GPU"), 0, 0)
        self.cb_gpu = QComboBox()
        self.cb_gpu.setEditable(True)
        for g_ in ("auto", "0", "1", "2", "0,1"):
            self.cb_gpu.addItem(g_)
        self.cb_gpu.setToolTip("GPU index used by Real-ESRGAN. 'auto' picks the default device; "
                               "'0,1' splits work across two GPUs.")
        self.cb_gpu.currentTextChanged.connect(self._on_settings_changed)
        adv.addWidget(self.cb_gpu, 0, 1)
        adv.addWidget(QLabel("Tile size"), 1, 0)
        self.cb_tile = QComboBox()
        for label, val in (("Auto", 0), ("512", 512), ("256", 256), ("128", 128), ("64", 64)):
            self.cb_tile.addItem(label, val)
        self.cb_tile.setToolTip("Lower this if you get out-of-memory errors on GPUs with little VRAM.")
        self.cb_tile.currentIndexChanged.connect(self._on_settings_changed)
        adv.addWidget(self.cb_tile, 1, 1)
        adv.setColumnStretch(1, 1)
        v.addLayout(adv)
        self.chk_tta = QCheckBox("TTA mode (8× slower, slightly cleaner)")
        self.chk_tta.toggled.connect(self._on_settings_changed)
        v.addWidget(self.chk_tta)

        v.addWidget(QLabel("Temporary frames folder"))
        trow = QHBoxLayout()
        trow.setSpacing(6)
        self.le_temp = QLineEdit()
        self.le_temp.setPlaceholderText("System temp folder")
        self.le_temp.setToolTip("Video frames are stored here while processing. Pick a fast drive with "
                                "plenty of space: 1 minute of 1080p needs roughly 15–30 GB.")
        self.le_temp.editingFinished.connect(self._on_settings_changed)
        b_temp = QPushButton("…")
        b_temp.setFixedWidth(36)
        b_temp.setStyleSheet("padding: 0;")
        b_temp.setToolTip("Choose temporary folder")
        b_temp.clicked.connect(self._choose_temp)
        trow.addWidget(self.le_temp, 1)
        trow.addWidget(b_temp)
        v.addLayout(trow)
        self.chk_keep = QCheckBox("Keep temporary frames (debugging)")
        self.chk_keep.toggled.connect(self._on_settings_changed)
        v.addWidget(self.chk_keep)

        v.addStretch(1)
        reset = QToolButton()
        reset.setText("Reset to defaults")
        reset.clicked.connect(self._reset_settings)
        v.addWidget(reset, 0, Qt.AlignLeft)
        return scroll

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_text = QLabel("Ready")
        self.status_text.setContentsMargins(10, 0, 0, 0)
        sb.addWidget(self.status_text, 1)
        self.overall = QProgressBar()
        self.overall.setFixedWidth(260)
        self.overall.setFormat("%p%")
        self.overall.setVisible(False)
        sb.addPermanentWidget(self.overall)

    def _build_shortcuts(self) -> None:
        QShortcut(QKeySequence.Open, self, self._add_files_dialog)
        QShortcut(QKeySequence("Ctrl+Return"), self, self._start_queue)
        QShortcut(QKeySequence(Qt.Key_Delete), self.tree, self._remove_selected)
        QShortcut(QKeySequence("Ctrl+P"), self, self._run_preview)
        act = QAction(self)
        act.setShortcut(QKeySequence.Quit)
        act.triggered.connect(self.close)
        self.addAction(act)

    # ================================================================== settings

    def _load_settings(self) -> JobSettings:
        raw = self.qsettings.value("job", "")
        try:
            return JobSettings.from_dict(json.loads(raw)) if raw else JobSettings()
        except (ValueError, TypeError):
            return JobSettings()

    def _save_settings(self) -> None:
        self.qsettings.setValue("job", json.dumps(self.settings.to_dict()))

    def _restore_geometry(self) -> None:
        geo = self.qsettings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        for key, split in (("h_split", self.h_split), ("v_split", self.v_split)):
            st = self.qsettings.value(key)
            if st is not None:
                split.restoreState(st)

    def _apply_settings_to_ui(self) -> None:
        s = self.settings
        widgets = (self.cb_backend, self.cb_model, self.cb_codec, self.sl_quality, self.cb_audio,
                   self.le_outdir, self.le_suffix, self.chk_overwrite, self.cb_gpu, self.cb_tile,
                   self.chk_tta, self.le_temp, self.chk_keep, self.seg_size)
        for w in widgets:
            w.blockSignals(True)
        try:
            self.cb_backend.setCurrentIndex(max(0, self.cb_backend.findData(s.backend)))
            self.cb_model.setCurrentIndex(max(0, self.cb_model.findData(s.model)))
            idx = self.cb_codec.findData(s.codec)
            if idx < 0 or not self.cb_codec.model().item(idx).isEnabled():
                idx = 0
            self.cb_codec.setCurrentIndex(idx)
            self.cb_audio.setCurrentIndex(max(0, self.cb_audio.findData(s.audio)))
            self.le_outdir.setText(s.output_dir)
            self.le_suffix.setText(s.suffix)
            self.chk_overwrite.setChecked(s.overwrite)
            self.cb_gpu.setCurrentText(s.gpu or "auto")
            self.cb_tile.setCurrentIndex(max(0, self.cb_tile.findData(s.tile)))
            self.chk_tta.setChecked(s.tta)
            self.le_temp.setText(s.temp_dir)
            self.chk_keep.setChecked(s.keep_temp)
            self.seg_size.set_value(("height", s.target_height) if s.target_height else ("scale", s.scale))
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._sync_quality_widget(keep_value=s.quality)
        self._refresh_dependent_ui()

    def _read_ui_settings(self) -> None:
        s = self.settings
        s.backend = self.cb_backend.currentData()
        s.model = self.cb_model.currentData()
        size = self.seg_size.value() or ("scale", 2)
        if size[0] == "scale":
            s.scale, s.target_height = int(size[1]), 0
        else:
            s.target_height = int(size[1])
        s.codec = self.cb_codec.currentData()
        s.quality = self.sl_quality.value()
        s.audio = self.cb_audio.currentData()
        s.output_dir = self.le_outdir.text().strip()
        s.suffix = self.le_suffix.text().strip() or "_superscale"
        s.overwrite = self.chk_overwrite.isChecked()
        s.gpu = self.cb_gpu.currentText().strip() or "auto"
        s.tile = int(self.cb_tile.currentData() or 0)
        s.tta = self.chk_tta.isChecked()
        s.temp_dir = self.le_temp.text().strip()
        s.keep_temp = self.chk_keep.isChecked()

    def _on_settings_changed(self, *_args) -> None:
        self._read_ui_settings()
        self._save_settings()
        self._refresh_dependent_ui()
        self._refresh_queue_view()

    def _on_codec_changed(self, *_args) -> None:
        self._sync_quality_widget()
        self._on_settings_changed()

    def _on_quality_changed(self, value: int) -> None:
        self.quality_value.setText(_crf_label(self.cb_codec.currentData(), value))
        self.settings.quality = value
        self._save_settings()

    def _sync_quality_widget(self, keep_value: Optional[int] = None) -> None:
        codec = CODECS_BY_KEY[self.cb_codec.currentData()]
        self.quality_box.setVisible(codec.quality_flag is not None)
        self.codec_note.setText(codec.note)
        if codec.quality_flag:
            self.sl_quality.blockSignals(True)
            self.sl_quality.setRange(10, 32)
            self.sl_quality.setValue(keep_value if keep_value else codec.default_quality)
            self.sl_quality.blockSignals(False)
            self.quality_value.setText(_crf_label(codec.key, self.sl_quality.value()))

    def _refresh_dependent_ui(self) -> None:
        s = self.settings
        ai = s.backend == "realesrgan"
        self.model_box.setVisible(ai)
        model = MODELS_BY_ID.get(s.model, MODELS[0])
        self.model_desc.setText(model.description)
        self._update_plan_label()

    def _update_plan_label(self) -> None:
        job = self._current_job()
        s = self.settings
        if job is None:
            if s.target_height:
                txt = f"Output height {s.target_height}px, width follows the source aspect ratio."
            else:
                txt = f"Each dimension is multiplied by {s.scale}."
            if s.backend == "realesrgan":
                model = MODELS_BY_ID.get(s.model, MODELS[0])
                if s.target_height == 0 and s.scale not in model.scales:
                    txt += f" The model runs at {max(model.scales)}×, then Lanczos resamples down."
            self.plan_label.setText(txt)
            return
        plan = plan_for(job.info, s)
        txt = f"{job.info.path.name}: {job.info.resolution} → {plan.out_width}×{plan.out_height}"
        if s.backend == "realesrgan":
            txt += f"  ·  model {plan.model_scale}×"
            if plan.needs_resize:
                txt += " + Lanczos fit"
        if s.target_height and plan.out_height <= job.info.height:
            txt += "  ·  ⚠ target is not larger than the source"
        self.plan_label.setText(txt)

    def _reset_settings(self) -> None:
        keep_engine = self.settings.realesrgan_path
        self.settings = JobSettings(realesrgan_path=keep_engine)
        self._save_settings()
        self._apply_settings_to_ui()
        self._refresh_queue_view()

    # ================================================================== engine

    def _refresh_engine_status(self) -> None:
        exe = find_realesrgan(self.settings.realesrgan_path)
        if exe:
            self.engine_status.setText(f"✔ Ready: {exe}")
            self.engine_status.setStyleSheet(f"color: {theme.SUCCESS};")
            self.engine_chip.setText("● Real-ESRGAN ready")
            self.engine_chip.setStyleSheet(f"color: {theme.SUCCESS};")
            self.btn_download.setText("Re-download engine")
        else:
            self.engine_status.setText("Engine not installed. Download the official portable build, or "
                                       "locate an existing realesrgan-ncnn-vulkan binary. Needs a "
                                       "Vulkan-capable GPU (NVIDIA, AMD or Intel).")
            self.engine_status.setStyleSheet(f"color: {theme.WARNING};")
            self.engine_chip.setText("● Real-ESRGAN not installed")
            self.engine_chip.setStyleSheet(f"color: {theme.WARNING};")
            self.btn_download.setText("Download engine (~47 MB)")

    def _download_engine(self) -> None:
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel.set()
            return
        self.download_worker = DownloadWorker(self)
        self.download_worker.progress.connect(self._on_download_progress)
        self.download_worker.finished_ok.connect(self._on_download_done)
        self.download_worker.failed.connect(self._on_download_failed)
        self.dl_progress.setVisible(True)
        self.dl_progress.setRange(0, 0)
        self.btn_download.setText("Cancel download")
        self._log(f"Downloading Real-ESRGAN from {downloader.package_url()}")
        self.download_worker.start()

    def _on_download_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.dl_progress.setRange(0, 1000)
            self.dl_progress.setValue(int(done * 1000 / total))
            self.dl_progress.setFormat(f"{done / 1e6:.1f} / {total / 1e6:.1f} MB")

    def _on_download_done(self, path: str) -> None:
        self.dl_progress.setVisible(False)
        self.settings.realesrgan_path = ""
        self._save_settings()
        self._log(f"Real-ESRGAN installed: {path}")
        self._refresh_engine_status()
        self.status_text.setText("Real-ESRGAN engine installed")

    def _on_download_failed(self, msg: str) -> None:
        self.dl_progress.setVisible(False)
        self._log(f"ERROR: {msg}")
        self._refresh_engine_status()
        if "cancelled" not in msg.lower():
            QMessageBox.warning(self, "Download failed",
                                f"{msg}\n\nYou can also download it manually from\n{downloader.package_url()}\n"
                                "and use Locate… to point SuperScale at the unzipped binary.")

    def _locate_engine(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate realesrgan-ncnn-vulkan")
        if not path:
            return
        if not os.access(path, os.X_OK):
            QMessageBox.warning(self, "Not executable", "That file is not an executable program.")
            return
        self.settings.realesrgan_path = path
        self._save_settings()
        self._refresh_engine_status()

    # ================================================================== queue

    def _current_job(self) -> Optional[Job]:
        items = self.tree.selectedItems()
        if items:
            idx = self.tree.indexOfTopLevelItem(items[0])
            if 0 <= idx < len(self.jobs):
                return self.jobs[idx]
        return None

    def _add_paths(self, paths: list[str]) -> None:
        files: list[str] = []
        known = {str(j.info.path.resolve()) for j in self.jobs}
        for p in paths:
            path = Path(p)
            if path.is_dir():
                for f in sorted(path.rglob("*")):
                    if f.is_file() and media_kind(f):
                        files.append(str(f))
            elif path.is_file():
                files.append(str(path))
        files = [f for f in files if str(Path(f).resolve()) not in known]
        if not files:
            return
        self.status_text.setText(f"Reading {len(files)} file(s)…")
        worker = ProbeWorker(files, self)
        worker.probed.connect(self._on_probed)
        worker.failed.connect(lambda p, m: self._log(f"Skipped {Path(p).name}: {m}"))
        worker.finished.connect(lambda w=worker: self._probe_done(w))
        self._probe_workers.append(worker)
        worker.start()

    def _probe_done(self, worker: ProbeWorker) -> None:
        if worker in self._probe_workers:
            self._probe_workers.remove(worker)
        if not self._probe_workers:
            self.status_text.setText("Ready")

    def _on_probed(self, info: MediaInfo) -> None:
        if any(j.info.path.resolve() == info.path.resolve() for j in self.jobs):
            return
        self.jobs.append(Job(info=info))
        item = QTreeWidgetItem()
        self.tree.addTopLevelItem(item)
        self._refresh_queue_view()
        if len(self.jobs) == 1:
            self.tree.setCurrentItem(item)

    def _refresh_queue_view(self) -> None:
        self.queue_stack.setCurrentIndex(1 if self.jobs else 0)
        file_icon = theme.media_icon("image")
        vid_icon = theme.media_icon("video")
        for i, job in enumerate(self.jobs):
            item = self.tree.topLevelItem(i)
            if item is None:
                continue
            info = job.info
            item.setText(COL_FILE, info.path.name)
            item.setToolTip(COL_FILE, str(info.path))
            item.setIcon(COL_FILE, vid_icon if info.kind == "video" else file_icon)
            fps = f" · {info.fps:.3g} fps" if info.kind == "video" else ""
            item.setText(COL_INPUT, f"{info.resolution}{fps}")
            item.setText(COL_LENGTH, format_duration(info.duration) if info.kind == "video" else "image")
            if info.kind == "video":
                item.setToolTip(COL_LENGTH, f"{info.frames} frames")
            plan = plan_for(info, self.settings)
            fmt = "PNG" if info.kind == "image" else CODECS_BY_KEY[self.settings.codec].container.upper()
            item.setText(COL_OUTPUT, f"{plan.out_width}×{plan.out_height} · {fmt}")
            if job.output:
                item.setToolTip(COL_OUTPUT, str(job.output))
            self._paint_status(item, job)
        n = len(self.jobs)
        done = sum(1 for j in self.jobs if j.status == "Done")
        self.queue_count.setText(f"{n} item{'s' if n != 1 else ''}" + (f" · {done} done" if done else ""))
        running = bool(self.queue_worker and self.queue_worker.isRunning())
        self.btn_start.setEnabled(not running and any(j.status != "Done" for j in self.jobs))
        self.btn_stop.setEnabled(running)
        for b in (self.btn_clear, self.btn_remove):
            b.setEnabled(not running and n > 0)
        self.btn_clear_done.setEnabled(any(j.status == "Done" for j in self.jobs))
        self._update_plan_label()

    def _paint_status(self, item: QTreeWidgetItem, job: Job) -> None:
        if job.status == "Processing":
            text = f"{job.stage or 'Working'}  {job.progress * 100:.0f}%"
        elif job.status == "Failed":
            text = "Failed"
            item.setToolTip(COL_STATUS, job.error)
        elif job.status == "Done":
            text = f"Done in {format_duration(job.elapsed)}" if job.elapsed else "Done"
            item.setToolTip(COL_STATUS, str(job.output or ""))
        else:
            text = job.status
        item.setText(COL_STATUS, text)
        item.setData(COL_STATUS, Qt.UserRole, job.status)
        item.setData(COL_STATUS, Qt.UserRole + 1, job.progress)

    def _remove_selected(self) -> None:
        if self.queue_worker and self.queue_worker.isRunning():
            return
        rows = sorted({self.tree.indexOfTopLevelItem(i) for i in self.tree.selectedItems()}, reverse=True)
        for r in rows:
            self.tree.takeTopLevelItem(r)
            del self.jobs[r]
        self._refresh_queue_view()
        self._on_selection()

    def _clear_finished(self) -> None:
        for r in reversed(range(len(self.jobs))):
            if self.jobs[r].status == "Done" and not (self.queue_worker and self.queue_worker.isRunning()):
                self.tree.takeTopLevelItem(r)
                del self.jobs[r]
        self._refresh_queue_view()
        self._on_selection()

    def _clear_all(self) -> None:
        if self.queue_worker and self.queue_worker.isRunning():
            return
        self.tree.clear()
        self.jobs.clear()
        self._refresh_queue_view()
        self._on_selection()

    def _queue_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        idx = self.tree.indexOfTopLevelItem(item)
        job = self.jobs[idx]
        running = bool(self.queue_worker and self.queue_worker.isRunning())
        menu = QMenu(self)
        menu.addAction("Preview frame", self._run_preview)
        if job.output and job.output.exists():
            menu.addAction("Open result", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(job.output))))
            menu.addAction("Show result in folder", lambda: self._open_folder(job.output.parent))
        menu.addAction("Show source in folder", lambda: self._open_folder(job.info.path.parent))
        if job.status in ("Done", "Failed", "Cancelled") and not running:
            menu.addAction("Process again", lambda: self._requeue(idx))
        if job.status == "Failed":
            menu.addAction("Show error", lambda: QMessageBox.warning(self, "Error", job.error))
        menu.addSeparator()
        rm = menu.addAction("Remove", self._remove_selected)
        rm.setEnabled(not running)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _requeue(self, idx: int) -> None:
        job = self.jobs[idx]
        job.status, job.progress, job.stage, job.error, job.output, job.elapsed = "Queued", 0.0, "", "", None, 0.0
        self._refresh_queue_view()

    def _on_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        job = self.jobs[self.tree.indexOfTopLevelItem(item)]
        if job.output and job.output.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(job.output)))
        else:
            self._run_preview()

    def _open_output_folder(self) -> None:
        job = self._current_job() or (self.jobs[0] if self.jobs else None)
        if job and job.output:
            self._open_folder(job.output.parent)
        elif self.settings.output_dir:
            self._open_folder(Path(self.settings.output_dir).expanduser())
        elif job:
            self._open_folder(job.info.path.parent)

    @staticmethod
    def _open_folder(path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ================================================================== processing

    def _start_queue(self) -> None:
        if self.queue_worker and self.queue_worker.isRunning():
            return
        self._read_ui_settings()
        pending = [(i, j) for i, j in enumerate(self.jobs) if j.status != "Done"]
        if not pending:
            return
        needs_ai = self.settings.backend == "realesrgan"
        if needs_ai and not find_realesrgan(self.settings.realesrgan_path):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Real-ESRGAN not installed")
            box.setText("The Real-ESRGAN engine is not installed yet.")
            box.setInformativeText("Download the official portable build now (~47 MB), "
                                   "or run this batch with the non-AI Lanczos backend.")
            dl = box.addButton("Download engine", QMessageBox.AcceptRole)
            lz = box.addButton("Use Lanczos", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is dl:
                self._download_engine()
                return
            if box.clickedButton() is not lz:
                return
            self.cb_backend.setCurrentIndex(self.cb_backend.findData("lanczos"))
            self._read_ui_settings()

        taken: set[Path] = set()
        work = []
        for i, job in pending:
            out = output_path_for(job.info, self.settings, taken=taken)
            taken.add(out)
            job.status, job.progress, job.stage, job.error, job.output = "Queued", 0.0, "", "", None
            work.append((i, job.info, out))

        snapshot = JobSettings.from_dict(self.settings.to_dict())
        self.queue_worker = QueueWorker(work, snapshot, self)
        self.queue_worker.jobStarted.connect(self._on_job_started)
        self.queue_worker.jobProgress.connect(self._on_job_progress)
        self.queue_worker.jobFinished.connect(self._on_job_finished)
        self.queue_worker.log.connect(self._log)
        self.queue_worker.finished.connect(self._on_queue_finished)
        self._run_total, self._run_done = len(work), 0
        self.overall.setRange(0, 1000)
        self.overall.setValue(0)
        self.overall.setVisible(True)
        self.side_panel.setEnabled(False)
        self.btn_preview.setEnabled(False)
        self._log(f"Starting batch of {len(work)} item(s) with {snapshot.backend}")
        self.queue_worker.start()
        self._refresh_queue_view()

    def _stop_queue(self) -> None:
        if self.queue_worker and self.queue_worker.isRunning():
            self.queue_worker.stop()
            self.status_text.setText("Stopping…")
            self.btn_stop.setEnabled(False)

    def _on_job_started(self, idx: int) -> None:
        job = self.jobs[idx]
        job.status, job.progress, job.stage = "Processing", 0.0, "Starting"
        self._job_started_at = time.monotonic()
        self._refresh_row(idx)

    def _on_job_progress(self, idx: int, frac: float, stage: str, eta: float) -> None:
        if idx >= len(self.jobs):
            return
        job = self.jobs[idx]
        job.progress, job.stage = frac, stage
        self._refresh_row(idx)
        overall = (self._run_done + frac) / max(1, self._run_total)
        self.overall.setValue(int(overall * 1000))
        eta_txt = f"  ·  ETA {format_duration(eta)}" if eta >= 0 else ""
        self.status_text.setText(f"Item {self._run_done + 1} of {self._run_total}  ·  "
                                 f"{job.info.path.name}  ·  {stage}{eta_txt}")

    def _on_job_finished(self, idx: int, status: str, out: str, err: str) -> None:
        job = self.jobs[idx]
        job.status, job.error = status, err
        job.output = Path(out) if out else None
        job.progress = 1.0 if status == "Done" else 0.0
        job.elapsed = time.monotonic() - self._job_started_at
        self._run_done += 1
        self.overall.setValue(int(self._run_done * 1000 / max(1, self._run_total)))
        self._refresh_row(idx)

    def _on_queue_finished(self) -> None:
        self.side_panel.setEnabled(True)
        self.overall.setVisible(False)
        done = sum(1 for j in self.jobs if j.status == "Done")
        failed = [j for j in self.jobs if j.status == "Failed"]
        cancelled = self.queue_worker.cancel_all.is_set() if self.queue_worker else False
        for j in self.jobs:
            if j.status in ("Queued", "Processing") and cancelled:
                j.status = "Cancelled"
        self.queue_worker = None
        msg = f"Finished: {done} done" + (f", {len(failed)} failed" if failed else "") + \
              (" (stopped)" if cancelled else "")
        self.status_text.setText(msg)
        self._log(msg)
        self._refresh_queue_view()
        self._on_selection()
        QApplication.alert(self)
        if failed and not cancelled:
            QMessageBox.warning(self, "Some items failed",
                                "\n\n".join(f"{j.info.path.name}:\n{j.error}" for j in failed[:3]) +
                                ("\n\n…see the Log tab for details." if len(failed) > 3 else ""))

    def _refresh_row(self, idx: int) -> None:
        item = self.tree.topLevelItem(idx)
        if item:
            self._paint_status(item, self.jobs[idx])
            if self.jobs[idx].output:
                item.setToolTip(COL_OUTPUT, str(self.jobs[idx].output))
        n = len(self.jobs)
        done = sum(1 for j in self.jobs if j.status == "Done")
        self.queue_count.setText(f"{n} item{'s' if n != 1 else ''}" + (f" · {done} done" if done else ""))

    # ================================================================== preview

    def _on_selection(self) -> None:
        job = self._current_job()
        self._update_plan_label()
        running = bool(self.queue_worker and self.queue_worker.isRunning())
        self.btn_preview.setEnabled(job is not None and not running)
        if job is None:
            self.time_slider.setEnabled(False)
            self.compare.clear("Select a clip and press  Preview frame  to compare before and after.")
            self._preview_job = None
            return
        if job is self._preview_job:
            return
        self._preview_job = job
        self.compare.clear(f"{job.info.path.name}\n\nPress  Preview frame  (Ctrl+P) to upscale a frame "
                           "with the current settings.")
        is_video = job.info.kind == "video" and job.info.duration > 0
        self.time_slider.blockSignals(True)
        self.time_slider.setEnabled(is_video)
        self.time_slider.setRange(0, int(job.info.duration * 1000) if is_video else 0)
        self.time_slider.setValue(int(job.info.duration * 1000 * 0.25) if is_video else 0)
        self.time_slider.blockSignals(False)
        self._on_time_changed(self.time_slider.value())

    def _on_time_changed(self, ms: int) -> None:
        job = self._current_job()
        total = job.info.duration if job else 0
        self.time_label.setText(f"{format_duration(ms / 1000)} / {format_duration(total)}")

    def _run_preview(self) -> None:
        job = self._current_job()
        if job is None or (self.queue_worker and self.queue_worker.isRunning()):
            return
        if self.preview_worker and self.preview_worker.isRunning():
            return
        self._read_ui_settings()
        s = JobSettings.from_dict(self.settings.to_dict())
        if s.backend == "realesrgan" and not find_realesrgan(s.realesrgan_path):
            self._log("Real-ESRGAN not installed — previewing with Lanczos instead.")
            s.backend = "lanczos"
        self.tabs.setCurrentIndex(0)
        self.btn_preview.setEnabled(False)
        self.btn_preview.setText("Rendering…")
        self.compare.clear("Rendering preview…")
        at = self.time_slider.value() / 1000.0
        self.preview_worker = PreviewWorker(job.info, at, s, self._preview_dir, self)
        self.preview_worker.ready.connect(lambda a, b, be=s.backend: self._on_preview_ready(a, b, be))
        self.preview_worker.failed.connect(self._on_preview_failed)
        self.preview_worker.log.connect(self._log)
        self.preview_worker.finished.connect(self._on_preview_finished)
        self.preview_worker.start()

    def _on_preview_ready(self, src: str, dst: str, backend: str) -> None:
        before, after = QImage(src), QImage(dst)
        self.compare.after_label = "SuperScale AI" if backend == "realesrgan" else "Lanczos"
        self.compare.set_images(before, after)
        self.compare.set_fit()
        self.preview_info.setText(
            f"Original {before.width()}×{before.height()} (bilinear)  vs  "
            f"{self.compare.after_label} {after.width()}×{after.height()}   ·   "
            "drag the divider · scroll to zoom · double-click for 100%")

    def _on_preview_failed(self, msg: str) -> None:
        self.compare.clear("Preview failed — see the Log tab.")
        self._log(f"ERROR: preview failed: {msg}")

    def _on_preview_finished(self) -> None:
        self.btn_preview.setText("Preview frame")
        self.btn_preview.setEnabled(self._current_job() is not None and
                                    not (self.queue_worker and self.queue_worker.isRunning()))

    # ================================================================== misc

    def _log(self, text: str) -> None:
        for line in str(text).splitlines() or [""]:
            self.log_view.appendPlainText(line)

    def _add_files_dialog(self) -> None:
        start = self.qsettings.value("last_dir", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(self, "Add clips or images", start,
                                                f"{MEDIA_FILTER};;All files (*)")
        if files:
            self.qsettings.setValue("last_dir", str(Path(files[0]).parent))
            self._add_paths(files)

    def _add_folder_dialog(self) -> None:
        start = self.qsettings.value("last_dir", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Add every clip in a folder", start)
        if folder:
            self.qsettings.setValue("last_dir", folder)
            self._add_paths([folder])

    def _choose_outdir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output folder", self.le_outdir.text() or str(Path.home()))
        if folder:
            self.le_outdir.setText(folder)
            self._on_settings_changed()

    def _choose_temp(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Temporary frames folder",
                                                  self.le_temp.text() or tempfile.gettempdir())
        if folder:
            self.le_temp.setText(folder)
            self._on_settings_changed()

    def _show_about(self) -> None:
        QMessageBox.about(
            self, f"About {__app_name__}",
            f"<h3>{__app_name__} {__version__}</h3>"
            "<p>AI video and image upscaling companion for Kdenlive — an open-source take on "
            "DaVinci Resolve's Super Scale.</p>"
            "<p>Upscaling by <a href='https://github.com/xinntao/Real-ESRGAN'>Real-ESRGAN</a> "
            "(BSD-3-Clause, ncnn-vulkan build). Decoding and encoding by "
            "<a href='https://ffmpeg.org'>FFmpeg</a>.</p>")

    def _show_tips(self) -> None:
        QMessageBox.information(
            self, "Kdenlive workflow tips",
            "• Trim first. Upscaling is slow, so render only the part of a clip you use "
            "(in Kdenlive: select a zone and use Extract Zone / Render Selected Zone).\n\n"
            "• For editing, choose ProRes 422 HQ or DNxHR HQ: they scrub smoothly on the "
            "timeline. Use H.264/H.265 for final delivery files.\n\n"
            "• Upscaled clips keep the original frame rate and audio, so they line up with the "
            "source. In Kdenlive, right-click the original clip in the Project Bin → Replace "
            "Clip… and pick the SuperScale file to swap it everywhere on the timeline.\n\n"
            "• Set your Kdenlive project profile to the new resolution (e.g. 3840×2160) "
            "so the upscaled detail is kept on render.\n\n"
            "• Use Preview frame to compare models before committing to a long render.")

    # ================================================================== Qt events

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self._add_paths(paths)

    def closeEvent(self, e) -> None:  # noqa: N802
        if self.queue_worker and self.queue_worker.isRunning():
            r = QMessageBox.question(self, "Upscaling in progress",
                                     "A batch is still running. Stop it and quit?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
            self.queue_worker.stop()
            self.queue_worker.wait(10000)
        for w in (self.preview_worker, self.download_worker):
            if w and w.isRunning():
                w.cancel.set()
                w.wait(5000)
        for w in list(self._probe_workers):
            w.wait(5000)
        self.qsettings.setValue("geometry", self.saveGeometry())
        self.qsettings.setValue("h_split", self.h_split.saveState())
        self.qsettings.setValue("v_split", self.v_split.saveState())
        self._save_settings()
        shutil.rmtree(self._preview_dir, ignore_errors=True)
        super().closeEvent(e)
