# SuperScale

SuperScale is a free, open-source answer to DaVinci Resolve Studio's **Super Scale** feature, built as a companion app for **Kdenlive**. You give it a clip or an image, it upscales it with the [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) AI model on your GPU, and it writes a new file that you can drop straight into your Kdenlive project.

![SuperScale main window](docs/screenshot.png)

## Features

- **Batch queue.** Drag in files or whole folders. Each item shows its input and output resolution, length, live progress, ETA and how long it took.
- **Before/after preview.** Pick any frame and upscale just that frame. Drag the split divider to compare, scroll to zoom, double-click for 100%. Use it to choose a model before a long render.
- **Three Real-ESRGAN models.**
  - *x4plus*: live action and photos.
  - *AnimeVideo v3*: fast, with native 2×/3×/4×.
  - *x4plus Anime*: illustrations.
- **Output size as a factor or a target.** Pick 2×, 3× or 4×, or a target height: 1080p, 1440p or 4K. When the model's native scale overshoots the target, SuperScale resamples down to the exact size with Lanczos.
- **Formats Kdenlive likes.**

  | Format | Container | Best for |
  | --- | --- | --- |
  | H.264 (CRF) | MP4 | Delivery |
  | H.265 10-bit (CRF) | MP4 | Smaller 4K delivery files |
  | ProRes 422 HQ | MOV | Editing (smooth scrubbing) |
  | DNxHR HQ | MOV | Editing |
  | FFV1 lossless | MKV | Archive masters |

- **Audio and frame rate kept.** The original audio is copied, or re-encoded only when the container needs it. Frame rate is unchanged, so the upscaled clip lines up with the source.
- **One-click engine install.** SuperScale downloads the official portable Real-ESRGAN build (about 47 MB). Works on any Vulkan GPU: NVIDIA, AMD or Intel.
- **GPU controls.** GPU selection (including multi-GPU), tile size for cards with little VRAM, and TTA mode.
- **Lanczos backend.** A fast non-AI resize for drafts, or for machines without a GPU.
- **Command-line tool.** The same engine is available as `superscale-cli` for scripts.

## Requirements

- Python 3.9 or newer
- [FFmpeg](https://ffmpeg.org) 5.1 or newer, with `ffmpeg` and `ffprobe` on your `PATH`
- A Vulkan-capable GPU for the AI backend (the Lanczos backend needs no GPU)

## Install and run

```bash
cd superscale
```

```bash
python3 -m venv .venv && . .venv/bin/activate
```

```bash
pip install .
```

```bash
superscale
```

You can also run it from the source tree without installing: `pip install PySide6`, then `python -m superscale`.

On first launch, click **Download engine** in the *Real-ESRGAN engine* section. SuperScale installs it here:

| OS | Install location |
| --- | --- |
| Linux | `~/.local/share/SuperScale/realesrgan` |
| Windows | `%LOCALAPPDATA%\SuperScale\realesrgan` |
| macOS | `~/Library/Application Support/SuperScale/realesrgan` |

If you already have `realesrgan-ncnn-vulkan`, click **Locate…** and choose it. You can also set the `SUPERSCALE_REALESRGAN` environment variable to its path, or just have it on your `PATH`.

**Linux "Open with" menu:** copy `superscale.desktop` to `~/.local/share/applications/`. Your file manager will then offer **Open with SuperScale**, and the files you open are added to the queue.

## Using it with Kdenlive

1. **Trim first.** AI upscaling processes every frame, so only upscale the part of a clip you actually use.
2. Add the clip, choose a model and an output size, then press **Preview frame** to check the result.
3. Choose **ProRes 422 HQ** or **DNxHR HQ** if you will keep editing. Choose H.264/H.265 for final files.
4. Press **Start upscaling**. Files are saved next to the originals as `name_superscale_2x.mov`. You can set another folder or suffix in the side panel.
5. In Kdenlive, right-click the original clip in the Project Bin and choose **Replace Clip…**, then pick the SuperScale file. Every use of the clip on the timeline is swapped.
6. Set the project profile to the new resolution so the extra detail survives the final render.

## Command line

```bash
superscale-cli clip.mp4 --height 2160 -m realesr-animevideov3 -c prores
```

```bash
superscale-cli *.png -s 4 -o upscaled/
```

Run `superscale-cli --help` for every option. Without installing, use `python -m superscale <files> [options]`.

## How it works

For video with the AI backend, SuperScale runs three steps:

1. **Extract:** FFmpeg decodes the clip to lossless PNG frames in a temporary folder.
2. **Upscale:** `realesrgan-ncnn-vulkan` upscales the whole folder on the GPU.
3. **Encode:** FFmpeg encodes the frames, resizing to the exact target if needed, and copies the original audio back in.

Temporary frames need a lot of disk space: roughly 15–30 GB per minute of 1080p at 2×. SuperScale checks free space before it starts. You can point the temporary folder at a fast, large drive in the side panel. The temporary files are deleted afterwards unless you tick **Keep temporary frames**.

Variable-frame-rate sources (such as phone recordings) are rebuilt at their average frame rate.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest
```

The tests use FFmpeg and a stand-in Real-ESRGAN script (`tests/fake_realesrgan.py`), so they run without a GPU.

Code layout:

| File | Contents |
| --- | --- |
| `superscale/engine.py` | Probing, planning, the pipeline. No GUI code. |
| `superscale/downloader.py` | Real-ESRGAN engine installer |
| `superscale/cli.py` | Command-line interface |
| `superscale/gui/` | PySide6 interface: main window, before/after compare widget, worker threads, theme |

## Credits

- Real-ESRGAN by Xintao Wang et al. (BSD-3-Clause). SuperScale uses the [ncnn-vulkan build](https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan).
- [FFmpeg](https://ffmpeg.org) for decoding and encoding.
- [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/) for the interface.
