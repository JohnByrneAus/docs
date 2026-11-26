"""Downloads and installs the official portable Real-ESRGAN ncnn-vulkan build."""

from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from .engine import Cancelled, SuperScaleError, default_tools_dir, realesrgan_binary_name

RELEASE = "v0.2.5.0"
BUILD = "20220424"
BASE_URL = f"https://github.com/xinntao/Real-ESRGAN/releases/download/{RELEASE}"


def package_url() -> str:
    system = platform.system()
    if system == "Windows":
        name = "windows"
    elif system == "Darwin":
        name = "macos"
    else:
        name = "ubuntu"
    return f"{BASE_URL}/realesrgan-ncnn-vulkan-{BUILD}-{name}.zip"


def install(dest: Optional[Path] = None, *, progress: Optional[Callable[[int, int], None]] = None,
            cancel: Optional[threading.Event] = None) -> Path:
    """Download the engine zip and unpack the binary + models into `dest`.

    Returns the path of the installed binary.
    """
    dest = Path(dest or default_tools_dir())
    cancel = cancel or threading.Event()
    url = package_url()
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="superscale_dl_") as tmp:
        zpath = Path(tmp) / "engine.zip"
        req = urllib.request.Request(url, headers={"User-Agent": "SuperScale"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp, open(zpath, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    if cancel.is_set():
                        raise Cancelled("Download cancelled")
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except OSError as exc:
            raise SuperScaleError(f"Download failed: {exc}") from exc

        try:
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(Path(tmp) / "x")
        except zipfile.BadZipFile as exc:
            raise SuperScaleError("Downloaded file is not a valid zip archive.") from exc

        root = Path(tmp) / "x"
        binary = next(root.rglob(realesrgan_binary_name()), None)
        if binary is None:
            raise SuperScaleError("The downloaded package did not contain the Real-ESRGAN binary.")
        src_dir = binary.parent
        for item in src_dir.iterdir():
            if item.suffix.lower() in {".jpg", ".png", ".mp4"}:
                continue  # sample media shipped in the zip
            target = dest / item.name
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            shutil.move(str(item), target)

    installed = dest / realesrgan_binary_name()
    if os.name != "nt":
        installed.chmod(installed.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if platform.system() == "Darwin":
        # Clear the quarantine flag so Gatekeeper does not block the unsigned binary.
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(dest)],
                       capture_output=True, check=False)
    return installed
