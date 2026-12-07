# Unlimited-SVG Desktop UI – Guide

A native desktop app (PySide6) that turns images into SVG and shows the result
**live while the model is still drawing**. Tested on Windows 11 with an
NVIDIA RTX 4070 Ti SUPER (16 GB).

<p align="center">
  <img src="assets/ui/live-preview.gif" width="100%" alt="Unlimited-SVG desktop UI drawing an SVG live" />
</p>

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (x86-64) |
| GPU | NVIDIA with bfloat16 support (RTX 30xx or newer), about 3 GB of free VRAM |
| Disk | about 6.7 GB for the model in the Hugging Face cache, plus about 5 GB for the environment |
| Tools | [uv](https://docs.astral.sh/uv/) and a current NVIDIA driver |

## Setup

Run these in the repository root.

```powershell
uv venv .venv-svg-hf --python 3.12
```

```powershell
uv pip install --python .venv-svg-hf\Scripts\python.exe torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
```

```powershell
uv pip install --python .venv-svg-hf\Scripts\python.exe transformers==4.46.3 tokenizers==0.20.3 safetensors==0.8.0 pillow==13.0.0 einops==0.8.2 addict==2.4.0 easydict==1.14 accelerate==1.16.0 requests==2.34.2 huggingface_hub==0.36.0 matplotlib tqdm PySide6==6.12.1
```

The model is downloaded into the Hugging Face cache on the first start.

## Starting the UI

Double-click `start_ui.bat`, or run in the repository root:

```powershell
python svg_ui.py
```

Open an image right away:

```powershell
python svg_ui.py assets\logo.png
```

You don't need to activate the environment: if you start the UI with another
Python, it restarts itself with `.venv-svg-hf`.

## Using it

- **Open an image:** drag it into the window, click the left pane or press `Ctrl+O`.
  Generation starts immediately (turn off "Start immediately" to adjust settings first).
- **Shortcuts:** `Ctrl+Enter` generates, `Esc` stops, `Ctrl+S` saves.
- **Output:** complete results are saved automatically to `outputs\<image name>.svg`.
  An existing file with the same name is overwritten.
- **Temperature:** 0–0.3 for logos, diagrams, CAD and text; 0.5–0.8 for photos
  (avoids repetition loops).
- **Max tokens:** upper limit for the SVG length. Complex images can need
  more than 10,000 tokens.
- **Crop to image aspect:** the model works on a square canvas. This option
  removes the padding so the SVG has the aspect ratio of the original.
- **Stop:** keeps the partial SVG, which you can still copy or save.

## Language

The UI is in English and switches to German automatically on a German system.
To force a language, set `UNLIMITED_SVG_LANG`:

```powershell
$env:UNLIMITED_SVG_LANG = "en"; python svg_ui.py
```

## Performance

On an RTX 4070 Ti SUPER the model decodes about 25–30 tokens per second.
A logo of about 1,900 tokens takes a bit over a minute; detailed images with
10,000+ tokens take several minutes.

## Command line only

The original script writes `output.svg` and `output.txt` to the current folder:

```powershell
.\.venv-svg-hf\Scripts\python.exe infer_hf.py assets\logo.png
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `No module named 'transformers'` | Start with `python svg_ui.py` from the repository root or with `start_ui.bat`, not with another script. |
| "Not enough GPU memory" | Close other GPU programs (LM Studio, games, other models) and try again. |
| "Token limit reached" | Raise "Max tokens" or the temperature; at temperature 0, photos can get stuck in loops. |
| Crash while loading the model | `torch` and `transformers` must be imported before PySide6. `svg_ui.py` already does this; keep the order if you change the imports. |

## Files

| File | Purpose |
|---|---|
| `svg_ui.py` | The desktop UI |
| `svg_engine.py` | Model loading, streaming inference, live closing of partial SVGs |
| `start_ui.bat` | Double-click launcher |
| `assets/ui/` | Screenshots for the README |

The vLLM path from the main README requires Linux and is not used by the UI.
