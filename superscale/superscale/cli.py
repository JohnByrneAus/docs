"""Command-line interface, for scripting and batch jobs without the GUI."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .engine import (
    AUDIO_MODES, CODECS, MODELS, JobSettings, SuperScaleError, Upscaler, output_path_for,
    plan_for, probe,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="superscale",
        description="AI upscaling companion for Kdenlive (Real-ESRGAN). Run with no arguments for the GUI.",
    )
    p.add_argument("inputs", nargs="+", help="video or image files to upscale")
    p.add_argument("-b", "--backend", choices=["realesrgan", "lanczos"], default="realesrgan")
    p.add_argument("-m", "--model", choices=[m.id for m in MODELS], default=MODELS[0].id)
    g = p.add_mutually_exclusive_group()
    g.add_argument("-s", "--scale", type=int, choices=[2, 3, 4], default=2)
    g.add_argument("--height", type=int, default=0, help="exact output height, e.g. 2160")
    p.add_argument("-c", "--codec", choices=[c.key for c in CODECS], default="h264")
    p.add_argument("-q", "--quality", type=int, default=None, help="CRF for H.264/H.265")
    p.add_argument("--audio", choices=list(AUDIO_MODES), default="auto")
    p.add_argument("-o", "--output-dir", default="")
    p.add_argument("--tile", type=int, default=0, help="tile size (0 = auto); lower if VRAM runs out")
    p.add_argument("--gpu", default="auto", help="GPU index, e.g. 0")
    p.add_argument("--tta", action="store_true", help="test-time augmentation (slower, slightly better)")
    p.add_argument("--engine", default="", help="path to realesrgan-ncnn-vulkan")
    p.add_argument("--temp-dir", default="")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--version", action="version", version=f"SuperScale {__version__}")
    return p


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    codec = next(c for c in CODECS if c.key == args.codec)
    s = JobSettings(
        backend=args.backend, model=args.model, scale=args.scale, target_height=args.height,
        codec=args.codec, quality=args.quality if args.quality is not None else codec.default_quality,
        audio=args.audio, output_dir=args.output_dir, tile=args.tile, gpu=args.gpu, tta=args.tta,
        realesrgan_path=args.engine, temp_dir=args.temp_dir, overwrite=args.overwrite,
    )
    failures = 0
    for path in args.inputs:
        try:
            info = probe(path)
            plan = plan_for(info, s)
            out = output_path_for(info, s, plan)

            def progress(frac: float, text: str) -> None:
                sys.stderr.write(f"\r  [{'#' * int(frac * 30):<30}] {frac * 100:5.1f}%  {text:<32}")
                sys.stderr.flush()

            print(f"{info.path.name}  {info.resolution} -> {plan.out_width}x{plan.out_height}")
            Upscaler(s, progress=progress).run(info, out)
            sys.stderr.write("\n")
            print(f"  -> {out}")
        except KeyboardInterrupt:
            sys.stderr.write("\nInterrupted\n")
            return 130
        except SuperScaleError as exc:
            sys.stderr.write(f"\n  error: {exc}\n")
            failures += 1
    return 1 if failures else 0


def run() -> int:
    """Console-script entry point (`superscale-cli`)."""
    return main(sys.argv[1:])
