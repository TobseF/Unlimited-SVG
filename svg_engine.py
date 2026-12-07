"""Model logic for the UI: loading, streaming inference and SVG post-processing.

Preprocessing and generation parameters match infer_hf.py.
"""

import re
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

MODEL_ID = "baidu/Unlimited-SVG"
# Pinned revision: the model ships its own Python code (trust_remote_code),
# so changes on Hugging Face must not be executed without review.
REVISION = "b639846504cd82058351bd2db65da17c4a848b6c"

TAG = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|"
    r"<(/?)([A-Za-z_][\w:.-]*)(?:[^<>\"'/]|\"[^\"]*\"|'[^']*'|/(?!>))*(/?)>",
    re.DOTALL,
)


def close_partial_svg(text):
    """Turns an incomplete SVG stream into a renderable document."""
    start = text.find("<svg")
    if start < 0:
        return None
    text = text[start:]
    stack, end = [], 0
    for match in TAG.finditer(text):
        # A comment that is still open must not contribute tags.
        if "<!--" in text[end:match.start()]:
            break
        end = match.end()
        closing, name, self_closing = match.groups()
        if name is None or self_closing:
            continue
        if not closing:
            stack.append(name)
        elif name in stack:
            while stack.pop() != name:
                pass
            if not stack:
                return text[:end]  # root closed: complete
    if not stack:
        return None
    return text[:end] + "".join(f"</{name}>" for name in reversed(stack))


def crop_to_aspect(svg, size):
    """Removes the padding added when the image was padded to a square."""
    root = re.search(r"<svg\b[^>]*>", svg)
    if not root or not size:
        return svg
    tag = root.group()
    box = re.search(r"\sviewBox\s*=\s*[\"']([^\"']+)[\"']", tag)
    if not box:
        return svg
    try:
        x, y, w, h = (float(v) for v in re.split(r"[\s,]+", box.group(1).strip()))
    except ValueError:
        return svg
    if abs(w - h) > 1e-6:  # only crop the square canvas
        return svg
    width, height = size
    if width >= height:
        new_h = w * height / width
        y, h = y + (h - new_h) / 2, new_h
    else:
        new_w = h * width / height
        x, w = x + (w - new_w) / 2, new_w
    cleaned = re.sub(r"\s(?:viewBox|width|height)\s*=\s*(\"[^\"]*\"|'[^']*')", "", tag[:-1])
    new_tag = f'{cleaned} width="{width}" height="{height}" viewBox="{x:g} {y:g} {w:g} {h:g}">'
    return svg[: root.start()] + new_tag + svg[root.end():]


def flatten_alpha(image):
    """Composite transparent pixels onto white so they do not turn black."""
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    white = Image.new("RGB", rgba.size, (255, 255, 255))
    white.paste(rgba, mask=rgba.getchannel("A"))
    return white


class Engine:
    def __init__(self):
        self.model = None
        self.tokenizer = None

    def load(self):
        import torch
        from huggingface_hub import snapshot_download
        from safetensors import safe_open
        from safetensors.torch import load_file
        from transformers import AutoModel, AutoTokenizer

        if not torch.cuda.is_available():
            raise RuntimeError("No CUDA-capable GPU found.")
        try:
            path = snapshot_download(MODEL_ID, revision=REVISION, local_files_only=True)
            if not list(Path(path).glob("model*.safetensors")):
                raise FileNotFoundError
        except Exception:
            path = snapshot_download(MODEL_ID, revision=REVISION)

        self.tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
        options = {"low_cpu_mem_usage": True}
        weights = list(Path(path).glob("model*.safetensors"))
        if len(weights) == 1:
            with safe_open(weights[0], framework="pt", device="cpu") as shard:
                metadata = shard.metadata()
            if metadata is None:
                options = {"low_cpu_mem_usage": False, "state_dict": load_file(weights[0])}
        self.model = AutoModel.from_pretrained(
            path, trust_remote_code=True, use_safetensors=True,
            torch_dtype=torch.bfloat16, attn_implementation="eager", **options,
        ).eval().cuda()

    def generate(self, image_path, temperature, max_tokens, on_text, stop: threading.Event):
        """Generates the SVG; on_text(text_chunk, token_count) is called continuously."""
        import torch
        from transformers import StoppingCriteria, StoppingCriteriaList, TextStreamer

        class Streamer(TextStreamer):
            tokens = 0
            parts = []

            def put(self, value):
                if not (self.skip_prompt and self.next_tokens_are_prompt):
                    self.tokens += value.numel()
                super().put(value)

            def on_finalized_text(self, text, stream_end=False):
                self.parts.append(text)
                on_text(text, self.tokens)

        class Stop(StoppingCriteria):
            def __call__(self, input_ids, scores, **kwargs):
                return stop.is_set()

        streamer = Streamer(self.tokenizer, skip_prompt=True, skip_special_tokens=True)
        streamer.parts = []
        original = self.model.generate

        def patched(*args, **kwargs):
            kwargs.pop("temperature", None)
            kwargs.update(
                max_new_tokens=max_tokens, no_repeat_ngram_size=0, repetition_penalty=1,
                do_sample=temperature > 0, streamer=streamer,
                stopping_criteria=StoppingCriteriaList([Stop()]),
            )
            if temperature > 0:
                kwargs["temperature"] = temperature
            return original(*args, **kwargs)

        with TemporaryDirectory() as directory:
            prepared = Path(directory) / "input.png"
            with Image.open(image_path) as image:
                ImageOps.pad(
                    flatten_alpha(ImageOps.exif_transpose(image)), (2048, 2048),
                    method=Image.Resampling.BICUBIC, color=(127, 127, 127),
                ).save(prepared)
            self.model.generate = patched
            try:
                with torch.inference_mode():
                    self.model.infer(
                        self.tokenizer, prompt="<image> SVG:", image_file=str(prepared),
                        output_path=directory, base_size=2048, image_size=2048,
                        crop_mode=False, eval_mode=True,
                    )
            finally:
                del self.model.generate  # fall back to the class method again
                torch.cuda.empty_cache()
        return "".join(streamer.parts), streamer.tokens
