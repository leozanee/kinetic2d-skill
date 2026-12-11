#!/usr/bin/env python3
"""Shared imaging helpers for the kinetic2d-creator scripts.

Not a CLI. Imported by slice_layers.py, build_morph.py and build_lighting.py
(scripts run as `python3 scripts/<name>.py`, so this sibling module is importable).

All images are handled as numpy arrays in RGB(A) channel order, uint8.
Alpha values passed between helpers are float32 in 0..1.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def load_rgb(path: Path | str) -> np.ndarray:
    """Load any image as HxWx3 uint8 RGB. Transparent pixels are composited onto white."""
    im = Image.open(path)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return np.asarray(im.convert("RGB"), dtype=np.uint8).copy()


def load_rgba(path: Path | str) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGBA"), dtype=np.uint8).copy()


def save_rgba(rgba: np.ndarray, path: Path | str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, mode="RGBA").save(str(path), optimize=True)


def extract_fg_alpha(rgb: np.ndarray, bg_thresh: int = 244) -> np.ndarray:
    """Soft [0,1] foreground alpha for art on a pure white background.

    Only white regions connected to the image border count as background, so
    enclosed white regions (eye whites, teeth, white clothing, but also trapped
    background cavities) stay opaque. Use `punch_cavities` for the latter.
    """
    is_white = np.all(rgb > bg_thresh, axis=2)
    _, labels = cv2.connectedComponents(is_white.astype(np.uint8), connectivity=4)
    border = np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]]))
    border = border[border != 0]
    hard_bg = np.isin(labels, border) & is_white
    hard_fg = ~hard_bg

    fg_u8 = hard_fg.astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    eroded = cv2.erode(fg_u8, kernel)
    dilated = cv2.dilate(fg_u8, kernel)
    band = (dilated > 0) & (eroded == 0)

    alpha = fg_u8.astype(np.float32)
    min_ch = rgb.min(axis=2).astype(np.float32)
    est = np.clip((252.0 - min_ch) / 68.0, 0.0, 1.0)
    alpha[band] = np.where(hard_fg[band], np.maximum(est[band], 0.35), est[band] * 0.85)
    alpha[hard_bg & ~band] = 0.0
    smooth = cv2.GaussianBlur(alpha, (3, 3), 0.65)
    alpha[band] = smooth[band]
    return np.clip(alpha, 0.0, 1.0)


def decontaminate_white(rgb: np.ndarray, alpha: np.ndarray, opaque_at: float = 0.92) -> np.ndarray:
    """Remove white-background contamination from semi-transparent edge pixels.

    Unmixes the foreground color from white, blends it with the nearest fully
    opaque color, and fills fully transparent pixels with the nearest opaque
    color (clean bleed for texture filtering). Returns straight (non-premultiplied) RGB.
    """
    src = rgb.astype(np.float32)
    opaque = (alpha >= opaque_at).astype(np.uint8)
    if opaque.sum() == 0:
        return rgb.copy()
    _, labels = cv2.distanceTransformWithLabels(1 - opaque, cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
    oy, ox = np.where(opaque > 0)
    # DIST_LABEL_PIXEL labels zero pixels in row-major scan order, matching np.where order.
    idx = np.clip(labels - 1, 0, len(oy) - 1)
    nearest = src[oy[idx], ox[idx]]
    a3 = alpha[:, :, None]
    unmixed = np.clip((src - (1.0 - a3) * 255.0) / np.maximum(a3, 0.08), 0.0, 255.0)
    w_near = np.clip((opaque_at - alpha) / 0.85, 0.0, 1.0)[:, :, None] * 0.65 + 0.25
    blended = nearest * w_near + unmixed * (1.0 - w_near)
    out = src.copy()
    edge = (alpha > 0.01) & (alpha < opaque_at)
    out[edge] = blended[edge]
    clear = alpha <= 0.01
    out[clear] = nearest[clear]
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def punch_cavities(
    rgb: np.ndarray,
    alpha: np.ndarray,
    min_area: int = 64,
    white_thresh: int = 246,
    keep: np.ndarray | None = None,
) -> tuple[np.ndarray, int]:
    """Make enclosed near-white regions (trapped background) transparent.

    Returns (new_alpha, punched_component_count). `keep` is an optional bool
    mask of regions that must never be punched (e.g. eye whites).
    """
    white = np.all(rgb >= white_thresh, axis=2) & (alpha > 0.5)
    if keep is not None:
        white &= ~keep
    n, labels, stats, _ = cv2.connectedComponentsWithStats(white.astype(np.uint8), connectivity=4)
    out = alpha.copy()
    punched = 0
    hole = np.zeros(alpha.shape, dtype=np.uint8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            hole[labels == i] = 1
            punched += 1
    if punched:
        # Grow by 1px and soften so the anti-aliased rim of the cavity also clears.
        grown = cv2.dilate(hole, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        soft = cv2.GaussianBlur(grown.astype(np.float32), (3, 3), 0.7)
        rim_est = np.clip((252.0 - rgb.min(axis=2).astype(np.float32)) / 68.0, 0.0, 1.0)
        out = np.where(hole > 0, 0.0, np.where(soft > 0, np.minimum(out, np.maximum(rim_est, 1.0 - soft)), out))
    return out.astype(np.float32), punched


def make_rgba(rgb: np.ndarray, alpha: np.ndarray, decontaminate: bool = True) -> np.ndarray:
    a = np.clip(alpha, 0.0, 1.0)
    color = decontaminate_white(rgb, a) if decontaminate else rgb
    a_u8 = np.clip(np.round(a * 255.0), 0, 255).astype(np.uint8)
    return np.dstack([color, a_u8])


def tight_crop(rgba: np.ndarray, pad: int = 4, alpha_floor: int = 1) -> tuple[np.ndarray, dict] | None:
    """Crop to the non-empty alpha bbox plus `pad` px of transparent bleed.

    Returns (cropped_rgba, bbox) with bbox in the input (canonical) coordinates,
    or None when the layer is empty. The bbox may extend past the canvas edge;
    that region is filled with transparent pixels.
    """
    ys, xs = np.where(rgba[:, :, 3] >= alpha_floor)
    if len(xs) == 0:
        return None
    x0, x1 = int(xs.min()) - pad, int(xs.max()) + 1 + pad
    y0, y1 = int(ys.min()) - pad, int(ys.max()) + 1 + pad
    h, w = rgba.shape[:2]
    out = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    out[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0] = rgba[sy0:sy1, sx0:sx1]
    return out, {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def on_background(rgba: np.ndarray, color: tuple[int, int, int] = (18, 22, 32)) -> np.ndarray:
    """Composite straight RGBA over a flat color (dark by default, exposes halos)."""
    a = rgba[:, :, 3:4].astype(np.float32) / 255.0
    bg = np.empty(rgba.shape[:2] + (3,), dtype=np.float32)
    bg[:] = color
    return np.clip(rgba[:, :, :3].astype(np.float32) * a + bg * (1.0 - a), 0, 255).astype(np.uint8)
