"""End-to-end tests for the engine, using ffmpeg and a fake Real-ESRGAN binary."""

import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from superscale.engine import (
    Cancelled, JobSettings, MediaInfo, SuperScaleError, Upscaler, output_path_for, plan_for, probe,
)

HERE = Path(__file__).parent
pytestmark = pytest.mark.skipif(
    subprocess.run(["which", "ffmpeg"], capture_output=True).returncode != 0, reason="ffmpeg missing"
)


@pytest.fixture()
def fake_engine(tmp_path, monkeypatch):
    exe = tmp_path / "engine" / "realesrgan-ncnn-vulkan"
    exe.parent.mkdir()
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} {HERE / 'fake_realesrgan.py'} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    (exe.parent / "models").mkdir()
    log = tmp_path / "calls.log"
    monkeypatch.setenv("FAKE_REALESRGAN_LOG", str(log))
    return exe, log


@pytest.fixture()
def clip(tmp_path):
    out = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24:duration=1",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


@pytest.fixture()
def image(tmp_path):
    out = tmp_path / "still.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=64x48",
                    "-frames:v", "1", str(out)], check=True)
    return out


def _streams(path):
    data = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                                      str(path)], capture_output=True, text=True).stdout)
    return data["streams"]


def test_probe(clip, image):
    info = probe(clip)
    assert (info.kind, info.width, info.height) == ("video", 160, 90)
    assert abs(info.fps - 24) < 0.01 and info.has_audio and info.frames == 24
    img = probe(image)
    assert (img.kind, img.width, img.height, img.frames) == ("image", 64, 48, 1)


def test_plan_scale_and_target():
    info = MediaInfo(path=Path("a.mp4"), kind="video", width=1920, height=1080)
    p = plan_for(info, JobSettings(model="realesrgan-x4plus", scale=2))
    assert (p.model_scale, p.out_width, p.out_height, p.needs_resize) == (4, 3840, 2160, True)
    p = plan_for(info, JobSettings(model="realesr-animevideov3", scale=2))
    assert (p.model_scale, p.out_width, p.needs_resize) == (2, 3840, False)
    p = plan_for(info, JobSettings(model="realesr-animevideov3", target_height=1440))
    assert (p.model_scale, p.out_width, p.out_height) == (2, 2560, 1440)
    sd = MediaInfo(path=Path("a.mp4"), kind="video", width=720, height=480)
    p = plan_for(sd, JobSettings(model="realesr-animevideov3", target_height=2160))
    assert p.model_scale == 4 and p.out_height == 2160 and p.out_width % 2 == 0


def test_output_path_unique(tmp_path):
    src = tmp_path / "a.mp4"
    src.touch()
    info = MediaInfo(path=src, kind="video", width=100, height=100)
    s = JobSettings(scale=2)
    first = output_path_for(info, s)
    assert first.name == "a_superscale_2x.mp4"
    second = output_path_for(info, s, taken={first})
    assert second.name == "a_superscale_2x_2.mp4"


def test_video_ai_pipeline(clip, fake_engine, tmp_path):
    exe, log = fake_engine
    s = JobSettings(model="realesrgan-x4plus", scale=2, codec="h264", realesrgan_path=str(exe),
                    tile=256, gpu="0")
    info = probe(clip)
    out = output_path_for(info, s)
    progress = []
    Upscaler(s, progress=lambda f, t: progress.append(f)).run(info, out)
    streams = _streams(out)
    v = next(x for x in streams if x["codec_type"] == "video")
    assert (v["width"], v["height"]) == (320, 180)
    assert any(x["codec_type"] == "audio" for x in streams)
    assert int(v["nb_frames"]) == 24
    assert progress[-1] == 1.0 and progress == sorted(progress)
    args = json.loads(log.read_text().splitlines()[0])
    assert args[args.index("-n") + 1] == "realesrgan-x4plus" and args[args.index("-s") + 1] == "4"
    assert args[args.index("-t") + 1] == "256" and args[args.index("-g") + 1] == "0"


@pytest.mark.parametrize("codec", ["prores", "ffv1", "h265", "dnxhr"])
def test_codecs(clip, codec, tmp_path):
    s = JobSettings(backend="lanczos", target_height=180 if codec != "dnxhr" else 1080, codec=codec,
                    output_dir=str(tmp_path / "out"))
    info = probe(clip)
    out = Upscaler(s).run(info, output_path_for(info, s))
    v = next(x for x in _streams(out) if x["codec_type"] == "video")
    assert v["height"] == s.target_height


def test_image_ai(image, fake_engine):
    exe, _ = fake_engine
    s = JobSettings(model="realesr-animevideov3", scale=3, realesrgan_path=str(exe))
    info = probe(image)
    out = Upscaler(s).run(info, output_path_for(info, s))
    v = _streams(out)[0]
    assert (v["width"], v["height"]) == (192, 144) and out.suffix == ".png"


def test_preview(clip, fake_engine, tmp_path):
    exe, _ = fake_engine
    s = JobSettings(model="realesr-animevideov3", scale=2, realesrgan_path=str(exe))
    src, dst = Upscaler(s).preview(probe(clip), 0.5, tmp_path / "pv")
    assert _streams(src)[0]["width"] == 160 and _streams(dst)[0]["width"] == 320


def test_missing_engine(clip, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr("superscale.engine.default_tools_dir", lambda: tmp_path / "none")
    s = JobSettings(realesrgan_path=str(tmp_path / "nope"))
    with pytest.raises(SuperScaleError, match="not found"):
        Upscaler(s).run(probe(clip), tmp_path / "x.mp4")


def test_cancel(clip, fake_engine, tmp_path):
    exe, _ = fake_engine
    ev = threading.Event()
    s = JobSettings(model="realesr-animevideov3", scale=2, realesrgan_path=str(exe))

    def progress(frac, text):
        if text.startswith("Upscaling"):
            ev.set()

    with pytest.raises(Cancelled):
        Upscaler(s, progress=progress, cancel=ev).run(probe(clip), tmp_path / "x.mp4")


def test_cli(clip, tmp_path):
    r = subprocess.run([sys.executable, "-m", "superscale", str(clip), "-b", "lanczos", "--height", "180",
                        "-o", str(tmp_path / "cli")], capture_output=True, text=True,
                       cwd=HERE.parent, env={**os.environ, "PYTHONPATH": str(HERE.parent)})
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "cli" / "clip_superscale_180p.mp4").exists()
