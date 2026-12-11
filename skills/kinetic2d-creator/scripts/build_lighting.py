#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless"]
# ///
"""Post-process AI-generated normal / depth maps into workbench-ready lighting assets.

Outputs (canvas-aligned, same size as rig.json canvas) into <character-dir>/lighting/:
  normal_map.png     unit-normalized OpenGL tangent-space normals (R=+X right, G=+Y up, B=+Z viewer);
                     outside the silhouette blends to flat (128,128,255) so sampling never leaks junk
  specular_mask.png  R = gloss (uniform --gloss, or --gloss-mask), G = effect sheen (pixel diff between
                     --sheen-variant and the base, e.g. a wet/sparkle variant), B = rim (from normal curvature)
  depth_base.png     calibrated depth for the default pose: white = near, exactly 0 outside the silhouette,
                     median depth inside --focus-box mapped to --focus-depth
  depth_guard.png    same for the alternate (B) pose when --depth-b is given (slot name kept for the engine)

Examples:
  python3 scripts/build_lighting.py --character-dir ./my-char --normal generated/normal_map_raw.png \\
      --depth generated/depth_raw.png --focus-box 640,160,260,220 --update-rig
  python3 scripts/build_lighting.py --character-dir ./my-char --normal generated/normal_raw.png \\
      --gloss 0.3 --sheen-variant generated/variant_sparkle.png
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k2d_imaging import extract_fg_alpha, load_rgb  # noqa: E402


def parse_box(s: str) -> tuple[int, int, int, int]:
    v = [int(round(float(x))) for x in s.split(",")]
    if len(v) != 4:
        raise argparse.ArgumentTypeError("box must be X,Y,W,H")
    return v[0], v[1], v[2], v[3]


def find_base(char_dir: Path) -> Path | None:
    for ext in ("png", "jpg", "jpeg", "webp"):
        p = char_dir / f"generated/base_neutral.{ext}"
        if p.exists():
            return p
    return None


def load_sized(path: Path, size: tuple[int, int], gray: bool = False) -> np.ndarray:
    im = Image.open(path).convert("L" if gray else "RGB")
    if im.size != size:
        print(f"WARNING: {path.name} is {im.size}, resizing to {size} (regenerate at canvas size if possible)",
              file=sys.stderr)
        im = im.resize(size, Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.float32) / 255.0


def calibrate_depth(raw: np.ndarray, fg: np.ndarray, focus: tuple[int, int, int, int] | None,
                    focus_depth: float, max_depth: float) -> np.ndarray:
    if focus:
        x, y, w, h = focus
        region = raw[y : y + h, x : x + w][fg[y : y + h, x : x + w] > 0.5]
    else:
        region = raw[fg > 0.5]
    med = float(np.median(region)) if region.size else 0.5
    cal = np.clip(raw * (focus_depth / max(0.25, med)), 0.0, max_depth)
    cal = cv2.GaussianBlur(cal, (5, 5), 1.0)
    # Hard zero outside the silhouette: never blend depth over alpha edges (avoids bokeh halos).
    cal *= (fg > 0.12).astype(np.float32)
    return np.clip(np.round(cal * 255.0), 0, 255).astype(np.uint8)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build normal/specular/depth lighting maps for the workbench.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path)
    ap.add_argument("--normal", required=True, help="Raw normal map (relative to character dir)")
    ap.add_argument("--depth", help="Raw depth map for the default pose (white = near)")
    ap.add_argument("--depth-b", help="Raw depth map for the alternate (B) pose")
    ap.add_argument("--base", help="Silhouette source for the default pose (default generated/base_neutral.*)")
    ap.add_argument("--base-b", help="Silhouette source for the B pose (default: --base)")
    ap.add_argument("--focus-box", type=parse_box, help="X,Y,W,H region whose median depth = --focus-depth")
    ap.add_argument("--focus-depth", type=float, default=0.76, help="Calibrated focus depth 0..1 (default 0.76)")
    ap.add_argument("--max-depth", type=float, default=0.90, help="Depth ceiling 0..1 (default 0.90)")
    ap.add_argument("--gloss", type=float, default=0.45, help="Uniform gloss 0..1 when no --gloss-mask")
    ap.add_argument("--gloss-mask", help="Grayscale gloss mask (white = glossy)")
    ap.add_argument("--sheen-variant", help="Variant image whose brightening vs base marks effect sheen (G)")
    ap.add_argument("--update-rig", action="store_true", help="Write rig.json lighting paths")
    args = ap.parse_args()

    cd = args.character_dir
    base_path = cd / args.base if args.base else find_base(cd)
    if base_path is None or not base_path.exists():
        print(json.dumps({"ok": False, "error": "base image not found; pass --base"}))
        return 1
    base = load_rgb(base_path)
    h, w = base.shape[:2]
    if (cd / "rig.json").exists():
        cv_ = json.loads((cd / "rig.json").read_text(encoding="utf-8"))["canvas"]
        if (cv_["width"], cv_["height"]) != (w, h):
            print(json.dumps({"ok": False, "error": f"base {w}x{h} != rig canvas {cv_['width']}x{cv_['height']}"}))
            return 1
    fg = extract_fg_alpha(base)
    out = cd / "lighting"
    out.mkdir(parents=True, exist_ok=True)
    result: dict = {}

    # 1. Normal map
    n = load_sized(cd / args.normal, (w, h)) * 2.0 - 1.0
    n[:, :, 2] = np.maximum(n[:, :, 2], 0.15)
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-5)
    flat = np.zeros_like(n)
    flat[:, :, 2] = 1.0
    n = n * fg[:, :, None] + flat * (1.0 - fg[:, :, None])
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-5)
    Image.fromarray(np.clip(np.round((n * 0.5 + 0.5) * 255), 0, 255).astype(np.uint8), "RGB").save(
        str(out / "normal_map.png"))
    result["normalMap"] = "lighting/normal_map.png"

    # 2. Specular mask
    if args.gloss_mask:
        gloss = load_sized(cd / args.gloss_mask, (w, h), gray=True)
    else:
        gloss = np.full((h, w), float(np.clip(args.gloss, 0, 1)), dtype=np.float32)
    gloss *= fg
    sheen = np.zeros((h, w), dtype=np.float32)
    if args.sheen_variant:
        var = load_sized(cd / args.sheen_variant, (w, h)) * 255.0
        b = base.astype(np.float32)
        diff = np.abs(var - b).mean(axis=2)
        bright = var.mean(axis=2) - b.mean(axis=2)
        sheen = np.clip((diff - 10) / 28, 0, 1) * np.clip((bright + 12) / 26, 0, 1)
        sheen = cv2.GaussianBlur(sheen, (3, 3), 0.6) * fg
    rim = np.clip((1.0 - n[:, :, 2]) * 1.8, 0, 1) * fg
    spec = np.dstack([gloss, sheen, rim])
    Image.fromarray(np.clip(np.round(spec * 255), 0, 255).astype(np.uint8), "RGB").save(str(out / "specular_mask.png"))
    result["specularMask"] = "lighting/specular_mask.png"

    # 3. Depth maps
    if args.depth:
        d = calibrate_depth(load_sized(cd / args.depth, (w, h), gray=True), fg, args.focus_box,
                            args.focus_depth, args.max_depth)
        Image.fromarray(d, "L").convert("RGB").save(str(out / "depth_base.png"))
        result["depthMapBase"] = "lighting/depth_base.png"
    if args.depth_b:
        fg_b = fg
        if args.base_b:
            fg_b = extract_fg_alpha(load_rgb(cd / args.base_b))
        d = calibrate_depth(load_sized(cd / args.depth_b, (w, h), gray=True), fg_b, args.focus_box,
                            args.focus_depth, 1.0)
        Image.fromarray(d, "L").convert("RGB").save(str(out / "depth_guard.png"))
        result["depthMapGuard"] = "lighting/depth_guard.png"

    if args.update_rig and (cd / "rig.json").exists():
        rig = json.loads((cd / "rig.json").read_text(encoding="utf-8"))
        rig["lighting"] = {**(rig.get("lighting") or {}), **result}
        (cd / "rig.json").write_text(json.dumps(rig, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "lighting": result, "canvas": [w, h]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
