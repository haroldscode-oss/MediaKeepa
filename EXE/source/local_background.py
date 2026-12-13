"""Desktop-only BiRefNet Lite inference and edge-aware alpha refinement."""
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import threading

import numpy as np
from PIL import Image, ImageChops, ImageOps

from prepare import BACKGROUND_MODEL, FILES, valid


SIZE = 1024
TILE = 512
# The server accepts parallel uploads. Do not allocate multiple model workspaces.
_inference = threading.Lock()


@lru_cache(maxsize=1)
def background_model():
    import onnxruntime as ort

    path = Path(__file__).with_name(BACKGROUND_MODEL)
    if not valid(path, FILES["Background"][1]):
        raise RuntimeError("Run MediaKeepa Setup again to restore the background model.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 2)
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    if (session.get_inputs()[0].shape != [1, 3, SIZE, SIZE] or
            session.get_outputs()[0].shape != [1, 1, SIZE, SIZE]):
        raise RuntimeError("Unexpected BiRefNet model. Please run MediaKeepa Setup again.")
    return session


def predict(image):
    """Return foreground probabilities, without stretching weak noise to full opacity."""
    session = background_model()
    rgb = image.convert("RGB")
    if image.mode == "RGBA":
        # Invisible RGB pixels can contain a stale matte from another editor.
        rgb.paste((128, 128, 128), mask=ImageOps.invert(image.getchannel("A")))
    small = rgb.resize((SIZE, SIZE), Image.Resampling.BILINEAR)
    pixels = np.asarray(small, dtype=np.float32) / 255.0
    pixels -= np.array([0.485, 0.456, 0.406], dtype=np.float32)
    pixels /= np.array([0.229, 0.224, 0.225], dtype=np.float32)
    tensor = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])
    logits = session.run(None, {session.get_inputs()[0].name: tensor})[0][0, 0]
    if not np.isfinite(logits).all():
        raise RuntimeError("Could not determine the subject in this image.")
    return 1 / (1 + np.exp(-np.clip(logits, -40, 40)))


def _mean(values, radius):
    """Separable square average with replicated borders."""
    side = 2 * radius + 1
    padded = np.pad(values, ((0, 0), (radius + 1, radius)), mode="edge")
    sums = np.cumsum(padded, axis=1, dtype=np.float32)
    rows = (sums[:, side:] - sums[:, :-side]) / side
    padded = np.pad(rows, ((radius + 1, radius), (0, 0)), mode="edge")
    sums = np.cumsum(padded, axis=0, dtype=np.float32)
    return (sums[side:] - sums[:-side]) / side


def protect_foreground(probability):
    # Strengthen uncertain patches inside solid subjects, but leave actual gaps,
    # fine hair, and boundary pixels alone. Never grow a silhouette by dilation.
    support = _mean((probability > 0.65).astype(np.float32), 6)
    interior = np.clip((support - 0.75) / 0.15, 0, 1)
    confidence = np.clip((probability - 0.35) / 0.40, 0, 1)
    return probability + (1 - probability) * interior * confidence


def _guide(rgb, alpha, radius):
    """Fit the mask to local color boundaries using a regularized linear filter."""
    mean_alpha = _mean(alpha, radius)
    variance = np.zeros_like(alpha)
    channels = []
    for channel in range(3):
        color = rgb[:, :, channel].astype(np.float32) / 255.0
        mean = _mean(color, radius)
        variance += np.maximum(_mean(color * color, radius) - mean * mean, 0)
        covariance = _mean(color * alpha, radius) - mean * mean_alpha
        channels.append((color, mean, covariance))

    # Normalize by total color variance so an edge shared by R/G/B is counted once.
    scale = 1 / (variance + 0.002)
    intercept = mean_alpha.copy()
    guided = np.zeros_like(alpha)
    for color, mean, covariance in channels:
        slope = covariance * scale
        intercept -= slope * mean
        guided += _mean(slope, radius) * color
    guided += _mean(intercept, radius)

    # Only correct soft pixels where the photo has a usable edge. Bound the
    # adjustment so unrelated texture cannot erase strands or fill small gaps.
    weight = np.clip(variance / 0.012, 0, 1) * np.clip(6 * np.minimum(alpha, 1 - alpha), 0, 1)
    adjustment = np.clip(guided - alpha, -0.24, 0.24)
    return np.clip(alpha + weight * adjustment, 0, 1)


def refine(image, probability):
    """Resolve edges at the EXIF-corrected source size with bounded working memory."""
    alpha = Image.fromarray(np.rint(255 * protect_foreground(probability)).astype(np.uint8))
    alpha = alpha.resize(image.size, Image.Resampling.LANCZOS)
    width, height = image.size
    radius = max(2, min(10, round(1.5 * max(width, height) / SIZE)))
    # Two local averaging passes need two radii of overlap. Read the original
    # mask for every tile, never a previous tile's already-refined values.
    pad = 2 * radius
    result = alpha.copy()
    for y in range(0, height, TILE):
        for x in range(0, width, TILE):
            right, bottom = min(width, x + TILE), min(height, y + TILE)
            x0, y0 = max(0, x - pad), max(0, y - pad)
            rect = (x0, y0, min(width, right + pad), min(height, bottom + pad))
            tile = np.asarray(alpha.crop(rect))
            if not np.any((tile > 0) & (tile < 255)):
                continue
            colors = np.asarray(image.crop(rect))
            guided = _guide(colors, tile.astype(np.float32) / 255.0, radius)
            core = guided[y - y0:bottom - y0, x - x0:right - x0]
            result.paste(Image.fromarray(np.rint(255 * core).astype(np.uint8)), (x, y))
    if image.mode == "RGBA":
        # Source transparency is a ceiling, not a second copy of the mask.
        result = ImageChops.darker(result, image.getchannel("A"))
    return result


def remove(image_bytes):
    with _inference:
        with Image.open(BytesIO(image_bytes)) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
        image.putalpha(refine(image, predict(image)))
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
