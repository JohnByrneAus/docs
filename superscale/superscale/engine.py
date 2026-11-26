"""Processing engine: probing, Real-ESRGAN / Lanczos upscaling and re-encoding.

The engine has no GUI dependency so it can be driven from the GUI, the CLI or tests.

Video pipeline (Real-ESRGAN backend):
    1. extract  - ffmpeg decodes the clip to numbered PNG frames
    2. upscale  - realesrgan-ncnn-vulkan upscales the whole frame folder on the GPU
    3. encode   - ffmpeg re-encodes the frames (optionally resized to an exact target)
                  and muxes the original audio back in

The Lanczos backend is a fast, non-AI ffmpeg resize; it needs no GPU and is useful
for quick drafts or comparisons.
"""

from __future__ import annotations

import json
import math
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Optional

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".mpg",
    ".mpeg", ".wmv", ".flv", ".3gp", ".mxf", ".ts", ".vob",
}

# --------------------------------------------------------------------------- models


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    scales: tuple[int, ...]
    description: str


MODELS: list[Model] = [
    Model(
        "realesrgan-x4plus",
        "Real-ESRGAN x4plus (live action)",
        (4,),
        "Best general model for camera footage and photos. Slowest, highest detail.",
    ),
    Model(
        "realesr-animevideov3",
        "Real-ESR AnimeVideo v3 (fast)",
        (2, 3, 4),
        "Small, fast video model with native 2x/3x/4x. Ideal for animation, "
        "screen recordings and quick passes on live action.",
    ),
    Model(
        "realesrgan-x4plus-anime",
        "Real-ESRGAN x4plus Anime",
        (4,),
        "Tuned for illustrations and anime stills. Strong line restoration.",
    ),
]
MODELS_BY_ID = {m.id: m for m in MODELS}

# --------------------------------------------------------------------------- codecs


@dataclass(frozen=True)
class Codec:
    key: str
    label: str
    container: str
    encoder: str
    args: tuple[str, ...]
    quality_flag: Optional[str] = None  # e.g. "-crf"; None = no quality control
    default_quality: int = 18
    quality_range: tuple[int, int] = (0, 51)
    note: str = ""


CODECS: list[Codec] = [
    Codec("h264", "H.264 / MP4", "mp4", "libx264",
          ("-c:v", "libx264", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart"),
          "-crf", 16, (0, 51), "Universal delivery format. Lower CRF = higher quality."),
    Codec("h265", "H.265 / HEVC MP4", "mp4", "libx265",
          ("-c:v", "libx265", "-preset", "slow", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
           "-movflags", "+faststart"),
          "-crf", 18, (0, 51), "Smaller files at 4K, 10-bit. Heavier to edit."),
    Codec("prores", "ProRes 422 HQ / MOV", "mov", "prores_ks",
          ("-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", "-pix_fmt", "yuv422p10le"),
          note="Edit-friendly intermediate. Smooth scrubbing in Kdenlive; large files."),
    Codec("dnxhr", "DNxHR HQ / MOV", "mov", "dnxhd",
          ("-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"),
          note="Edit-friendly intermediate, alternative to ProRes."),
    Codec("ffv1", "FFV1 lossless / MKV", "mkv", "ffv1",
          ("-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "16", "-pix_fmt", "yuv444p10le"),
          note="Mathematically lossless archive master. Very large files."),
]
CODECS_BY_KEY = {c.key: c for c in CODECS}

AUDIO_MODES = {"auto": "Keep original (re-encode only if needed)", "aac": "Re-encode to AAC 320k",
               "none": "Remove audio"}

# Audio codecs each container can take as a straight stream copy.
_AUDIO_COPY_OK = {
    "mp4": {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac"},
    "mov": {"aac", "mp3", "ac3", "alac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"},
    "mkv": None,  # Matroska takes anything
}

# --------------------------------------------------------------------------- errors


class SuperScaleError(RuntimeError):
    pass


class Cancelled(SuperScaleError):
    pass


# --------------------------------------------------------------------------- tools


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise SuperScaleError(
            f"'{name}' was not found. Install FFmpeg and make sure it is on your PATH."
        )
    return found


def ffmpeg_path() -> str:
    return _tool("ffmpeg")


def ffprobe_path() -> str:
    return _tool("ffprobe")


_ENCODER_CACHE: Optional[set[str]] = None


def available_encoders() -> set[str]:
    """Names of the video/audio encoders the local ffmpeg build supports."""
    global _ENCODER_CACHE
    if _ENCODER_CACHE is None:
        try:
            out = subprocess.run([ffmpeg_path(), "-hide_banner", "-encoders"],
                                 capture_output=True, text=True, timeout=20).stdout
        except (SuperScaleError, OSError, subprocess.SubprocessError):
            return set()
        encs = set()
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] in "VAS":
                encs.add(parts[1])
        _ENCODER_CACHE = encs
    return _ENCODER_CACHE


def realesrgan_binary_name() -> str:
    return "realesrgan-ncnn-vulkan.exe" if os.name == "nt" else "realesrgan-ncnn-vulkan"


def default_tools_dir() -> Path:
    """Per-user folder where SuperScale installs the Real-ESRGAN engine."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif platform.system() == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "SuperScale" / "realesrgan"


def find_realesrgan(configured: str | os.PathLike | None = None) -> Optional[Path]:
    """Locate realesrgan-ncnn-vulkan: configured path, user tools dir, then PATH."""
    candidates: list[Path] = []
    if configured:
        p = Path(configured).expanduser()
        candidates.append(p / realesrgan_binary_name() if p.is_dir() else p)
    env = os.environ.get("SUPERSCALE_REALESRGAN")
    if env:
        candidates.append(Path(env))
    candidates.append(default_tools_dir() / realesrgan_binary_name())
    on_path = shutil.which("realesrgan-ncnn-vulkan")
    if on_path:
        candidates.append(Path(on_path))
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c
    return None


# --------------------------------------------------------------------------- probing


@dataclass
class MediaInfo:
    path: Path
    kind: str  # "video" | "image"
    width: int
    height: int
    fps: float = 0.0
    fps_expr: str = ""
    duration: float = 0.0
    frames: int = 1
    vcodec: str = ""
    has_audio: bool = False
    audio_codec: str = ""

    @property
    def resolution(self) -> str:
        return f"{self.width}×{self.height}"


def _parse_rate(expr: str) -> float:
    try:
        if "/" in expr:
            n, d = expr.split("/", 1)
            return float(n) / float(d) if float(d) else 0.0
        return float(expr)
    except (ValueError, ZeroDivisionError):
        return 0.0


def media_kind(path: Path) -> Optional[str]:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    return None


def probe(path: str | os.PathLike) -> MediaInfo:
    path = Path(path)
    if not path.is_file():
        raise SuperScaleError(f"File not found: {path}")
    cmd = [ffprobe_path(), "-v", "error", "-print_format", "json",
           "-show_streams", "-show_format", str(path)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise SuperScaleError(f"Could not read {path.name}: {res.stderr.strip() or 'ffprobe failed'}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise SuperScaleError(f"{path.name} contains no video or image stream.")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    kind = media_kind(path) or "video"
    fmt = data.get("format", {})
    duration = float(video.get("duration") or fmt.get("duration") or 0.0)
    fps_expr = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    fps = _parse_rate(fps_expr)
    if fps <= 0:
        fps_expr = video.get("r_frame_rate") or "25/1"
        fps = _parse_rate(fps_expr) or 25.0
    frames = int(video.get("nb_frames") or 0)
    if kind == "image":
        frames, duration = 1, 0.0
    elif frames <= 0:
        frames = max(1, round(duration * fps))

    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    # Respect rotation metadata from phones (ffmpeg auto-rotates on decode).
    rotation = 0
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(sd["rotation"])
    rotation = int(video.get("tags", {}).get("rotate", rotation) or 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width

    return MediaInfo(
        path=path, kind=kind, width=width, height=height, fps=fps, fps_expr=fps_expr,
        duration=duration, frames=frames, vcodec=video.get("codec_name", ""),
        has_audio=audio is not None, audio_codec=(audio or {}).get("codec_name", ""),
    )


# --------------------------------------------------------------------------- settings


@dataclass
class JobSettings:
    backend: str = "realesrgan"  # "realesrgan" | "lanczos"
    model: str = "realesrgan-x4plus"
    scale: int = 2  # requested factor when target_height == 0
    target_height: int = 0  # 0 = use scale; otherwise exact output height
    codec: str = "h264"
    quality: int = 16
    audio: str = "auto"
    tile: int = 0  # 0 = auto
    gpu: str = "auto"  # "auto" or a GPU index such as "0" / "0,1"
    threads: str = "1:2:2"
    tta: bool = False
    output_dir: str = ""  # "" = next to the source file
    suffix: str = "_superscale"
    overwrite: bool = False
    keep_temp: bool = False
    temp_dir: str = ""
    realesrgan_path: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "JobSettings":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Plan:
    """What a job will actually do, resolved from settings + media info."""

    model_scale: int  # factor the AI model runs at (1 for lanczos)
    out_width: int
    out_height: int
    needs_resize: bool  # model output differs from the final size


def _even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def plan_for(info: MediaInfo, s: JobSettings) -> Plan:
    if s.target_height > 0:
        out_h = s.target_height
        out_w = info.width * out_h / max(1, info.height)
        factor = out_h / max(1, info.height)
    else:
        factor = float(s.scale)
        out_w, out_h = info.width * factor, info.height * factor

    if info.kind == "video":
        out_w, out_h = _even(out_w), _even(out_h)
    else:
        out_w, out_h = max(1, round(out_w)), max(1, round(out_h))

    if s.backend == "lanczos":
        return Plan(1, out_w, out_h, True)

    model = MODELS_BY_ID.get(s.model) or MODELS[0]
    wanted = max(1, math.ceil(factor - 1e-6))
    native = next((x for x in sorted(model.scales) if x >= wanted), max(model.scales))
    needs_resize = (info.width * native, info.height * native) != (out_w, out_h)
    return Plan(native, out_w, out_h, needs_resize)


def output_path_for(info: MediaInfo, s: JobSettings, plan: Optional[Plan] = None,
                    taken: Optional[set[Path]] = None) -> Path:
    """Output file for a job. `taken` holds paths already claimed by other queued jobs."""
    plan = plan or plan_for(info, s)
    folder = Path(s.output_dir).expanduser() if s.output_dir else info.path.parent
    tag = f"{plan.out_height}p" if s.target_height else f"{s.scale}x"
    stem = f"{info.path.stem}{s.suffix}_{tag}"
    if info.kind == "image":
        ext = ".png"
    else:
        ext = "." + CODECS_BY_KEY.get(s.codec, CODECS[0]).container
    out = folder / f"{stem}{ext}"
    taken = taken or set()
    n = 2
    while out in taken or (not s.overwrite and out.exists()) or out == info.path:
        out = folder / f"{stem}_{n}{ext}"
        n += 1
    return out


# --------------------------------------------------------------------------- runner

ProgressCb = Callable[[float, str], None]
LogCb = Callable[[str], None]


class _Proc:
    """Runs a subprocess with cancellation, logging stderr to a file."""

    def __init__(self, cancel: threading.Event, log: LogCb):
        self.cancel = cancel
        self.log = log

    def run(self, cmd: list[str], *, stdout_line: Optional[Callable[[str], None]] = None,
            poll: Optional[Callable[[], None]] = None, cwd: Optional[str] = None) -> None:
        self.log("$ " + " ".join(_quote(c) for c in cmd))
        with tempfile.TemporaryFile(mode="w+b") as err:
            kwargs: dict = {}
            if os.name == "nt":
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE if stdout_line else subprocess.DEVNULL,
                stderr=err, stdin=subprocess.DEVNULL, cwd=cwd, **kwargs,
            )
            reader = None
            if stdout_line:
                def _read() -> None:
                    assert proc.stdout is not None
                    for raw in iter(proc.stdout.readline, b""):
                        stdout_line(raw.decode("utf-8", "replace").strip())
                reader = threading.Thread(target=_read, daemon=True)
                reader.start()
            try:
                while proc.poll() is None:
                    if self.cancel.is_set():
                        _terminate(proc)
                        raise Cancelled("Cancelled by user")
                    if poll:
                        poll()
                    time.sleep(0.2)
            finally:
                if proc.poll() is None:
                    _terminate(proc)
            if reader:
                reader.join(timeout=2)
            if poll:
                poll()
            if proc.returncode != 0:
                err.seek(0)
                tail = err.read().decode("utf-8", "replace").strip().splitlines()[-15:]
                detail = "\n".join(tail)
                self.log(detail)
                raise SuperScaleError(
                    f"{Path(cmd[0]).name} failed (exit code {proc.returncode}).\n{detail}"
                )


def _terminate(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    except OSError:
        pass


def _quote(arg: str) -> str:
    return f'"{arg}"' if (" " in arg or not arg) else arg


class Upscaler:
    """Runs one job. Call from a worker thread; set `cancel` to abort."""

    def __init__(self, settings: JobSettings, *, progress: Optional[ProgressCb] = None,
                 log: Optional[LogCb] = None, cancel: Optional[threading.Event] = None):
        self.s = settings
        self._progress_cb = progress or (lambda f, t: None)
        self._last_frac = 0.0
        self.log = log or (lambda m: None)
        self.cancel = cancel or threading.Event()
        self.proc = _Proc(self.cancel, self.log)

    def progress(self, frac: float, text: str) -> None:
        """Report progress, never moving backwards across stage boundaries."""
        self._last_frac = max(self._last_frac, min(1.0, round(frac, 6)))
        self._progress_cb(self._last_frac, text)

    # ------------------------------------------------------------ public

    def realesrgan(self) -> Path:
        exe = find_realesrgan(self.s.realesrgan_path)
        if exe is None:
            raise SuperScaleError(
                "Real-ESRGAN engine not found. Use Settings → Engine → "
                "'Download Real-ESRGAN', or choose the realesrgan-ncnn-vulkan binary, "
                "or switch the backend to Lanczos."
            )
        return exe

    def run(self, info: MediaInfo, out_path: Path) -> Path:
        plan = plan_for(info, self.s)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.log(f"{info.path.name}: {info.resolution} → {plan.out_width}×{plan.out_height} "
                 f"({self.s.backend}{'' if self.s.backend == 'lanczos' else ', ' + self.s.model + f' x{plan.model_scale}'})")
        if info.kind == "image":
            self._run_image(info, plan, out_path)
        elif self.s.backend == "lanczos":
            self._run_video_lanczos(info, plan, out_path)
        else:
            self._run_video_ai(info, plan, out_path)
        self.progress(1.0, "Done")
        self.log(f"Wrote {out_path}")
        return out_path

    def preview(self, info: MediaInfo, at_seconds: float, workdir: Path) -> tuple[Path, Path]:
        """Upscale a single frame. Returns (original_png, upscaled_png)."""
        plan = plan_for(info, self.s)
        workdir.mkdir(parents=True, exist_ok=True)
        src = workdir / "preview_src.png"
        dst = workdir / "preview_out.png"
        for p in (src, dst):
            if p.exists():
                p.unlink()
        cmd = [ffmpeg_path(), "-hide_banner", "-y", "-v", "error"]
        if info.kind == "video":
            cmd += ["-ss", f"{max(0.0, at_seconds):.3f}"]
        cmd += ["-i", str(info.path), "-frames:v", "1", "-update", "1", str(src)]
        self.proc.run(cmd)
        if not src.exists():
            raise SuperScaleError("Could not extract a preview frame at that position.")
        frame_info = MediaInfo(path=src, kind="image", width=info.width, height=info.height)
        self._run_image(frame_info, plan, dst, report=False)
        return src, dst

    # ------------------------------------------------------------ images

    def _run_image(self, info: MediaInfo, plan: Plan, out_path: Path, report: bool = True) -> None:
        if self.s.backend == "lanczos":
            self._resize_image(info.path, plan, out_path)
            return
        with tempfile.TemporaryDirectory(prefix="superscale_", dir=self._temp_root()) as tmp:
            raw = Path(tmp) / "ai.png"
            if report:
                self.progress(0.05, "Upscaling")
            self.proc.run(self._ncnn_cmd(info.path, raw, plan.model_scale))
            if not raw.exists():
                raise SuperScaleError("Real-ESRGAN produced no output.")
            if plan.needs_resize:
                self._resize_image(raw, plan, out_path)
            else:
                shutil.move(str(raw), out_path)

    def _resize_image(self, src: Path, plan: Plan, out_path: Path) -> None:
        self.proc.run([ffmpeg_path(), "-hide_banner", "-y", "-v", "error", "-i", str(src),
                       "-vf", f"scale={plan.out_width}:{plan.out_height}:flags=lanczos",
                       "-frames:v", "1", "-update", "1", str(out_path)])

    # ------------------------------------------------------------ video

    def _temp_root(self) -> Optional[str]:
        if self.s.temp_dir:
            Path(self.s.temp_dir).expanduser().mkdir(parents=True, exist_ok=True)
            return str(Path(self.s.temp_dir).expanduser())
        return None

    def _ffmpeg_progress(self, total_frames: int, start: float, span: float, label: str):
        def handle(line: str) -> None:
            if line.startswith("frame="):
                try:
                    done = int(line.split("=", 1)[1])
                except ValueError:
                    return
                frac = min(1.0, done / max(1, total_frames))
                self.progress(start + span * frac, f"{label} {done}/{total_frames}")
        return handle

    def _run_video_lanczos(self, info: MediaInfo, plan: Plan, out_path: Path) -> None:
        cmd = [ffmpeg_path(), "-hide_banner", "-y", "-v", "error", "-nostats",
               "-progress", "pipe:1", "-i", str(info.path),
               "-map", "0:v:0", "-vf", f"scale={plan.out_width}:{plan.out_height}:flags=lanczos"]
        cmd += self._video_codec_args()
        cmd += self._audio_args(info, input_index=0)
        cmd += [str(out_path)]
        self.progress(0.0, "Resizing")
        self.proc.run(cmd, stdout_line=self._ffmpeg_progress(info.frames, 0.0, 1.0, "Resizing"))

    def _run_video_ai(self, info: MediaInfo, plan: Plan, out_path: Path) -> None:
        exe = self.realesrgan()  # fail fast before extracting frames
        tmp = Path(tempfile.mkdtemp(prefix="superscale_", dir=self._temp_root()))
        try:
            src_dir, up_dir = tmp / "src", tmp / "up"
            src_dir.mkdir()
            up_dir.mkdir()
            self._check_disk(info, plan, tmp)

            # 1. extract (0-10%)
            self.progress(0.0, "Extracting frames")
            self.proc.run(
                [ffmpeg_path(), "-hide_banner", "-y", "-v", "error", "-nostats",
                 "-progress", "pipe:1", "-i", str(info.path), "-map", "0:v:0",
                 "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
                 "-compression_level", "1", str(src_dir / "%08d.png")],
                stdout_line=self._ffmpeg_progress(info.frames, 0.0, 0.10, "Extracting frames"),
            )
            n_frames = len(list(src_dir.glob("*.png")))
            if n_frames == 0:
                raise SuperScaleError("No frames could be decoded from the clip.")
            self.log(f"Extracted {n_frames} frames")

            # 2. upscale (10-90%)
            last = [-1]

            def poll() -> None:
                done = sum(1 for _ in up_dir.glob("*.png"))
                if done != last[0]:
                    last[0] = done
                    self.progress(0.10 + 0.80 * done / n_frames, f"Upscaling {done}/{n_frames}")

            self.progress(0.10, f"Upscaling 0/{n_frames}")
            self.proc.run(self._ncnn_cmd(src_dir, up_dir, plan.model_scale, exe=exe), poll=poll)
            produced = sum(1 for _ in up_dir.glob("*.png"))
            if produced < n_frames:
                raise SuperScaleError(
                    f"Real-ESRGAN produced {produced} of {n_frames} frames. "
                    "Try a smaller tile size or check the log for GPU errors."
                )
            if not self.s.keep_temp:
                shutil.rmtree(src_dir, ignore_errors=True)

            # 3. encode (90-100%)
            cmd = [ffmpeg_path(), "-hide_banner", "-y", "-v", "error", "-nostats",
                   "-progress", "pipe:1", "-framerate", info.fps_expr or f"{info.fps}",
                   "-i", str(up_dir / "%08d.png"), "-i", str(info.path), "-map", "0:v:0"]
            vf = []
            if plan.needs_resize:
                vf.append(f"scale={plan.out_width}:{plan.out_height}:flags=lanczos")
            vf.append("setsar=1")
            cmd += ["-vf", ",".join(vf)]
            cmd += self._video_codec_args()
            cmd += self._audio_args(info, input_index=1)
            cmd += ["-shortest", str(out_path)] if info.has_audio and self.s.audio != "none" else [str(out_path)]
            self.progress(0.90, "Encoding")
            self.proc.run(cmd, stdout_line=self._ffmpeg_progress(n_frames, 0.90, 0.10, "Encoding"))
        finally:
            if self.s.keep_temp:
                self.log(f"Kept temporary frames in {tmp}")
            else:
                shutil.rmtree(tmp, ignore_errors=True)

    def _check_disk(self, info: MediaInfo, plan: Plan, where: Path) -> None:
        # Rough PNG size estimate: ~1.5 bytes/pixel at fast compression.
        need = info.frames * (info.width * info.height
                              + plan.model_scale ** 2 * info.width * info.height) * 1.5
        free = shutil.disk_usage(where).free
        self.log(f"Temporary space needed ≈ {need / 1e9:.1f} GB (free: {free / 1e9:.1f} GB)")
        if need > free:
            raise SuperScaleError(
                f"Not enough disk space for temporary frames: about {need / 1e9:.1f} GB needed, "
                f"{free / 1e9:.1f} GB free. Choose another temp folder in Settings or trim the clip."
            )

    def _ncnn_cmd(self, src: Path, dst: Path, scale: int, exe: Optional[Path] = None) -> list[str]:
        exe = exe or self.realesrgan()
        model = self.s.model if self.s.model in MODELS_BY_ID else MODELS[0].id
        cmd = [str(exe), "-i", str(src), "-o", str(dst), "-n", model, "-s", str(scale),
               "-f", "png", "-t", str(self.s.tile or 0)]
        models_dir = exe.parent / "models"
        if models_dir.is_dir():
            cmd += ["-m", str(models_dir)]
        if self.s.gpu and self.s.gpu != "auto":
            cmd += ["-g", self.s.gpu]
        if self.s.threads:
            cmd += ["-j", self.s.threads]
        if self.s.tta:
            cmd.append("-x")
        return cmd

    def _video_codec_args(self) -> list[str]:
        codec = CODECS_BY_KEY.get(self.s.codec, CODECS[0])
        args = list(codec.args)
        if codec.quality_flag:
            lo, hi = codec.quality_range
            args += [codec.quality_flag, str(min(hi, max(lo, int(self.s.quality))))]
        return args

    def _audio_args(self, info: MediaInfo, input_index: int) -> list[str]:
        if not info.has_audio or self.s.audio == "none":
            return ["-an"]
        args = ["-map", f"{input_index}:a:0?"]
        container = CODECS_BY_KEY.get(self.s.codec, CODECS[0]).container
        ok = _AUDIO_COPY_OK.get(container)
        if self.s.audio == "auto" and (ok is None or info.audio_codec in ok):
            return args + ["-c:a", "copy"]
        return args + ["-c:a", "aac", "-b:a", "320k"]


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


__all__ = [
    "MODELS", "MODELS_BY_ID", "CODECS", "CODECS_BY_KEY", "AUDIO_MODES", "MediaInfo",
    "JobSettings", "Plan", "Upscaler", "SuperScaleError", "Cancelled", "probe",
    "plan_for", "output_path_for", "find_realesrgan", "default_tools_dir",
    "available_encoders", "media_kind", "format_duration",
]
