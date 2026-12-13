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


def _edge_colors(samples, selected, weights):
    """Nearby solid colors, with less influence from distant or noisy samples."""
    w = selected * weights
    count = w.sum(axis=1, keepdims=True)
    w /= np.maximum(count, 1e-6)
    center = np.einsum("ij,ijk->ik", w, samples)
    diff = samples - center[:, None, :]
    spread = np.einsum("ij,ijk,ijk->i", w, diff, diff)
    # One stray sample should have little influence. Three coherent samples
    # are useful even on a broad edge where all of them are several pixels away.
    support = np.minimum(np.count_nonzero(w, axis=1).astype(np.float32) / 3, 1)
    return center, spread, support


def _unmix(colors, opacity, samples, sample_alpha, weights):
    # At a photographed edge C is approximately a*F + (1-a)*B. Saving C
    # unmodified with a soft alpha would blend the old background in again.
    fg, fg_var, fg_support = _edge_colors(samples, sample_alpha >= 252, weights)
    bg, bg_var, bg_support = _edge_colors(samples, sample_alpha <= 3, weights)
    direction = fg - bg
    contrast = np.sum(direction * direction, axis=1)
    projection = np.sum((colors - bg) * direction, axis=1) / np.maximum(contrast, 1e-6)
    coverage = np.clip(projection, 0, 1)
    residual = colors - (bg + coverage[:, None] * direction)

    # Skip weak color boundaries, inconsistent neighborhoods, and pixels
    # whose color is unrelated to either side (e.g. a different-colored hair).
    confidence = fg_support * bg_support
    confidence *= contrast / (contrast + 4 * (fg_var + bg_var) + 0.004)
    confidence *= np.clip((contrast - 0.003) / 0.012, 0, 1)
    confidence *= np.clip((0.35 - np.abs(coverage - opacity)) / 0.25, 0, 1)
    confidence *= np.clip(1 - np.sum(residual * residual, axis=1) / (0.006 + 0.018 * contrast), 0, 1)

    # Keep local texture. Correct along the color difference only, with a
    # strict upper bound near the opaque core. The neural mask never changes.
    amount = confidence * np.minimum(1 - coverage, 1.25 * (1 - opacity))
    corrected = colors + np.clip(amount[:, None] * direction, -0.45, 0.45)
    return np.rint(255 * np.clip(corrected, 0, 1)).astype(np.uint8)


def finish_edges(image, alpha):
    """Remove color fringes without cutting into the subject or changing opacity."""
    result = image.copy()
    result.putalpha(alpha)
    width, height = image.size
    radius = min(20, max(6, round(5 * max(width, height) / SIZE)))
    # Sample in eight directions at several distances on both sides of the edge.
    distances = sorted({1, 2, (radius + 1) // 2, radius})
    offsets = np.array([(dy * r, dx * r) for r in distances
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx])
    weights = (1 / np.sqrt(1 + (offsets ** 2).sum(axis=1))).astype(np.float32)
    for y in range(0, height, TILE):
        for x in range(0, width, TILE):
            right, bottom = min(width, x + TILE), min(height, y + TILE)
            rect = (x, y, right, bottom)
            a = np.asarray(alpha.crop(rect))
            rows, cols = np.nonzero((a > 0) & (a < 255))
            if not rows.size:
                continue
            x0, y0 = max(0, x - radius), max(0, y - radius)
            area = (x0, y0, min(width, right + radius), min(height, bottom + radius))
            source = np.asarray(image.crop(area))
            mask = np.asarray(alpha.crop(area))
            # A pre-existing transparent PNG already has straight foreground RGB.
            # Do not estimate colors from its invisible or translucent pixels.
            opaque = source[:, :, 3] == 255
            usable = opaque[rows + y - y0, cols + x - x0]
            rows, cols = rows[usable], cols[usable]
            if not rows.size or not np.any(mask <= 3) or not np.any(mask >= 252):
                continue
            tile = np.array(result.crop(rect))
            # Bound peak memory even on large images with many soft pixels.
            for start in range(0, rows.size, 4096):
                i, j = rows[start:start+4096], cols[start:start+4096]
                sy = i[:, None] + y - y0 + offsets[:, 0]
                sx = j[:, None] + x - x0 + offsets[:, 1]
                inside = (sy >= 0) & (sx >= 0) & (sy < mask.shape[0]) & (sx < mask.shape[1])
                np.clip(sy, 0, mask.shape[0] - 1, out=sy)
                np.clip(sx, 0, mask.shape[1] - 1, out=sx)
                valid_weights = weights * (inside & opaque[sy, sx])
                tile[i, j, :3] = _unmix(
                    tile[i, j, :3].astype(np.float32) / 255, a[i, j].astype(np.float32) / 255,
                    source[sy, sx, :3].astype(np.float32) / 255, mask[sy, sx], valid_weights)
            result.paste(Image.fromarray(tile), (x, y))
    return result


def remove(image_bytes):
    with _inference:
        with Image.open(BytesIO(image_bytes)) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
        image = finish_edges(image, refine(image, predict(image)))
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
