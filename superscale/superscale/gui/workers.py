"""Background threads so the UI never blocks on ffmpeg / Real-ESRGAN."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal

from .. import downloader
from ..engine import Cancelled, JobSettings, MediaInfo, SuperScaleError, Upscaler, probe


@dataclass
class Job:
    info: MediaInfo
    status: str = "Queued"  # Queued | Processing | Done | Failed | Cancelled
    progress: float = 0.0
    stage: str = ""
    output: Optional[Path] = None
    error: str = ""
    elapsed: float = 0.0


class ProbeWorker(QThread):
    probed = Signal(object)  # MediaInfo
    failed = Signal(str, str)  # path, message

    def __init__(self, paths: list[str], parent=None):
        super().__init__(parent)
        self.paths = paths

    def run(self) -> None:
        for p in self.paths:
            try:
                self.probed.emit(probe(p))
            except SuperScaleError as exc:
                self.failed.emit(p, str(exc))
            except Exception as exc:  # noqa: BLE001 - surface anything to the user
                self.failed.emit(p, f"Unexpected error: {exc}")


class QueueWorker(QThread):
    """Processes jobs one after another."""

    jobStarted = Signal(int)
    jobProgress = Signal(int, float, str, float)  # index, fraction, stage, eta seconds (-1 unknown)
    jobFinished = Signal(int, str, str, str)  # index, status, output path, error
    log = Signal(str)

    def __init__(self, jobs: list[tuple[int, MediaInfo, Path]], settings: JobSettings, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.settings = settings
        self.cancel_all = threading.Event()
        self._cancel_current = threading.Event()

    def stop(self) -> None:
        self.cancel_all.set()
        self._cancel_current.set()

    def run(self) -> None:
        for index, info, out in self.jobs:
            if self.cancel_all.is_set():
                break
            self._cancel_current.clear()
            self.jobStarted.emit(index)
            start = time.monotonic()
            last_emit = [0.0]

            def progress(frac: float, stage: str, _i=index, _t0=start) -> None:
                now = time.monotonic()
                if now - last_emit[0] < 0.1 and frac < 1.0:
                    return
                last_emit[0] = now
                elapsed = now - _t0
                eta = elapsed * (1 - frac) / frac if frac > 0.02 and elapsed > 3 else -1.0
                self.jobProgress.emit(_i, frac, stage, eta)

            up = Upscaler(self.settings, progress=progress, log=self.log.emit,
                          cancel=self._cancel_current)
            try:
                up.run(info, out)
                self.jobFinished.emit(index, "Done", str(out), "")
            except Cancelled:
                _remove_partial(out)
                self.jobFinished.emit(index, "Cancelled", "", "Cancelled by user")
            except SuperScaleError as exc:
                _remove_partial(out)
                self.log.emit(f"ERROR: {exc}")
                self.jobFinished.emit(index, "Failed", "", str(exc))
            except Exception as exc:  # noqa: BLE001
                _remove_partial(out)
                self.log.emit(f"ERROR: unexpected failure: {exc!r}")
                self.jobFinished.emit(index, "Failed", "", f"Unexpected error: {exc}")


def _remove_partial(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


class PreviewWorker(QThread):
    ready = Signal(str, str)  # original png, upscaled png
    failed = Signal(str)
    log = Signal(str)

    def __init__(self, info: MediaInfo, at: float, settings: JobSettings, workdir: Path, parent=None):
        super().__init__(parent)
        self.info, self.at, self.settings, self.workdir = info, at, settings, workdir
        self.cancel = threading.Event()

    def run(self) -> None:
        try:
            up = Upscaler(self.settings, log=self.log.emit, cancel=self.cancel)
            src, dst = up.preview(self.info, self.at, self.workdir)
            self.ready.emit(str(src), str(dst))
        except Cancelled:
            pass
        except SuperScaleError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"Unexpected error: {exc}")


class DownloadWorker(QThread):
    progress = Signal(int, int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()

    def run(self) -> None:
        try:
            path = downloader.install(progress=self.progress.emit, cancel=self.cancel)
            self.finished_ok.emit(str(path))
        except Cancelled:
            self.failed.emit("Download cancelled.")
        except SuperScaleError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"Unexpected error: {exc}")
