"""Qt application bootstrap."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from .. import __app_name__, __version__
from . import theme
from .main_window import MainWindow


def run(argv: list[str] | None = None, files: list[str] | None = None) -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv if argv is not None else sys.argv[:1])
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__app_name__)
    app.setDesktopFileName("superscale")
    theme.apply_theme(app)
    app.setWindowIcon(theme.app_icon())
    win = MainWindow()
    win.show()
    if files:
        win._add_paths(files)
    return app.exec()


def main() -> int:
    """GUI entry point. File arguments (e.g. from 'Open with SuperScale') are queued."""
    return run(files=[a for a in sys.argv[1:] if not a.startswith("-")])


if __name__ == "__main__":
    sys.exit(main())
