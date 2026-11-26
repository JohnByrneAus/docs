#!/usr/bin/env python3
"""Stand-in for realesrgan-ncnn-vulkan used by the tests (no GPU needed).

Accepts the same arguments SuperScale passes, records them, and resizes with ffmpeg.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def upscale(src: Path, dst: Path, scale: int) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src),
                    "-vf", f"scale=iw*{scale}:ih*{scale}:flags=bicubic",
                    "-frames:v", "1", "-update", "1", str(dst)], check=True)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-i", required=True)
    p.add_argument("-o", required=True)
    p.add_argument("-n", default="realesr-animevideov3")
    p.add_argument("-s", type=int, default=4)
    p.add_argument("-t", default="0")
    p.add_argument("-m", default="")
    p.add_argument("-g", default="")
    p.add_argument("-j", default="")
    p.add_argument("-f", default="png")
    p.add_argument("-x", action="store_true")
    a = p.parse_args()
    log = os.environ.get("FAKE_REALESRGAN_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps(sys.argv[1:]) + "\n")
    if a.n in {"realesrgan-x4plus", "realesrgan-x4plus-anime"} and a.s != 4:
        sys.stderr.write("this model only supports 4x\n")
        return 255
    src, dst = Path(a.i), Path(a.o)
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.glob("*.png")):
            upscale(f, dst / f.name, a.s)
    else:
        upscale(src, dst, a.s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
