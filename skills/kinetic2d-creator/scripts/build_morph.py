#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless", "scipy"]
# ///
"""Build a multi-view optical-flow morph bundle (multiview/head_morph.json) for any character.

Works for a head turn, a body turn, or any region carried by one bone. All views share one
canonical region box (--bbox). For each non-front view it computes:
  fwdFlow  front -> view displacement, sampled on the (cols+1) x (rows+1) mesh vertices
  revFlow  view  -> front displacement
The workbench warps every view onto the SAME shared vertex positions and samples each view at
pre-mapped UVs, then blends sequentially, so mid-turn frames never ghost or turn see-through.

Flow estimation:
  * with --landmarks (recommended) and SciPy: thin-plate-spline prior from matching landmarks
    + clamped DIS optical-flow residual (locks eyes/nose/outline exactly);
  * without landmarks: DIS optical flow only (fine for small turns on simple shapes).

Inputs per view are either full-canvas images (cropped to --bbox) or bbox-sized RGBA cutouts.
Opaque images on white are matted automatically. Optional --masks JSON gives a polygon per view
(local bbox coords) to cut the region off the rest of the body (e.g. along the neck/base line).

landmarks.json (local bbox coords, same count & order in every view):
  {"front": [[x, y], ...], "left": [[x, y], ...], "right": [...], "up": [...], "down": [...]}

Examples:
  python3 scripts/build_morph.py --character-dir ./my-char --bbox 600,80,420,520 \\
      --views front=generated/base_neutral.png,left=generated/view_left.png,right=generated/view_right.png \\
      --landmarks ./my-char/multiview/landmarks.json --baked face_base,hair_front --overlay eye_l,eye_r,mouth \\
      --update-rig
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
from k2d_imaging import decontaminate_white, extract_fg_alpha, load_rgb, on_background  # noqa: E402

VIEW_KEYS = ["left", "right", "up", "down", "up_left", "up_right", "down_left", "down_right"]


def parse_bbox(s: str) -> tuple[int, int, int, int]:
    v = [int(round(float(x))) for x in s.split(",")]
    if len(v) != 4 or v[2] <= 0 or v[3] <= 0:
        raise argparse.ArgumentTypeError("bbox must be X,Y,W,H with positive size")
    return v[0], v[1], v[2], v[3]


def parse_grid(s: str) -> tuple[int, int]:
    c, r = s.lower().split("x")
    return int(c), int(r)


def load_view(path: Path, bbox: tuple[int, int, int, int], poly: list | None, bg_thresh: int) -> np.ndarray:
    x0, y0, bw, bh = bbox
    im = Image.open(path)
    has_alpha = im.mode in ("RGBA", "LA") and np.asarray(im.convert("RGBA"))[:, :, 3].min() < 255
    if im.size == (bw, bh):
        local_rgba = np.asarray(im.convert("RGBA"))
        rgb = local_rgba[:, :, :3].copy()
        alpha = local_rgba[:, :, 3].astype(np.float32) / 255.0 if has_alpha else extract_fg_alpha(rgb, bg_thresh)
    else:
        full_rgb = load_rgb(path)
        if has_alpha:
            full_a = np.asarray(im.convert("RGBA"))[:, :, 3].astype(np.float32) / 255.0
        else:
            full_a = extract_fg_alpha(full_rgb, bg_thresh)
        h, w = full_rgb.shape[:2]
        if x0 < 0 or y0 < 0 or x0 + bw > w or y0 + bh > h:
            raise ValueError(f"bbox {bbox} exceeds image {w}x{h} for {path}")
        rgb = full_rgb[y0 : y0 + bh, x0 : x0 + bw].copy()
        alpha = full_a[y0 : y0 + bh, x0 : x0 + bw].copy()
    if poly:
        m = np.zeros((bh, bw), dtype=np.float32)
        cv2.fillPoly(m, [np.array(poly, dtype=np.int32)], 1.0, lineType=cv2.LINE_AA)
        alpha *= cv2.GaussianBlur(m, (3, 3), 0.75)
    color = rgb if has_alpha else decontaminate_white(rgb, alpha)
    return np.dstack([color, np.clip(np.round(alpha * 255), 0, 255).astype(np.uint8)])


def to_gray(rgba: np.ndarray) -> np.ndarray:
    a = rgba[:, :, 3:4].astype(np.float32) / 255.0
    rgb = rgba[:, :, :3].astype(np.float32) * a + 32.0 * (1.0 - a)
    return cv2.cvtColor(np.clip(rgb, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)


def dis_flow(src_gray: np.ndarray, dst_gray: np.ndarray) -> np.ndarray:
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(1)
    dis.setPatchSize(10)
    dis.setPatchStride(3)
    dis.setGradientDescentIterations(24)
    dis.setVariationalRefinementIterations(6)
    return dis.calc(src_gray, dst_gray, None).astype(np.float32)


def compute_flow(src: np.ndarray, dst: np.ndarray, lm_src: list | None, lm_dst: list | None,
                 max_flow: float, residual_clamp: float) -> np.ndarray:
    """Displacement field in src coords: pixel p in src moves to p + flow(p) in dst."""
    h, w = src.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    if lm_src and lm_dst:
        from scipy.interpolate import RBFInterpolator  # imported lazily: optional dependency

        corners = [(0.0, 0.0), (w - 1.0, 0.0), (0.0, h - 1.0), (w - 1.0, h - 1.0)]
        ps = np.array([tuple(p) for p in lm_src] + corners, dtype=np.float64)
        pd = np.array([tuple(p) for p in lm_dst] + corners, dtype=np.float64)
        disp = pd - ps
        grid = np.stack([xx.ravel(), yy.ravel()], axis=1).astype(np.float64)

        def tps(pts: np.ndarray, vals: np.ndarray) -> np.ndarray:
            return RBFInterpolator(pts, vals, kernel="thin_plate_spline", smoothing=4.0)(grid).reshape(h, w).astype(np.float32)

        base_fx, base_fy = tps(ps, disp[:, 0]), tps(ps, disp[:, 1])
        inv_fx, inv_fy = tps(pd, -disp[:, 0]), tps(pd, -disp[:, 1])
        warped = cv2.remap(src, xx + inv_fx, yy + inv_fy, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        res = np.clip(dis_flow(to_gray(warped), to_gray(dst)), -residual_clamp, residual_clamp)
        res[:, :, 0] = cv2.GaussianBlur(res[:, :, 0], (9, 9), 2.2)
        res[:, :, 1] = cv2.GaussianBlur(res[:, :, 1], (9, 9), 2.2)
        # Residual lives in dst coords; pull it back to src coords at p + base(p).
        rx = cv2.remap(res[:, :, 0], xx + base_fx, yy + base_fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        ry = cv2.remap(res[:, :, 1], xx + base_fx, yy + base_fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        flow = np.dstack([base_fx + rx, base_fy + ry])
    else:
        flow = dis_flow(to_gray(src), to_gray(dst))
        flow[:, :, 0] = cv2.GaussianBlur(flow[:, :, 0], (15, 15), 4.0)
        flow[:, :, 1] = cv2.GaussianBlur(flow[:, :, 1], (15, 15), 4.0)

    flow[:, :, 0] = cv2.GaussianBlur(flow[:, :, 0], (5, 5), 1.2)
    flow[:, :, 1] = cv2.GaussianBlur(flow[:, :, 1], (5, 5), 1.2)
    return np.clip(flow, -max_flow, max_flow)


def sample_grid(flow: np.ndarray, cols: int, rows: int) -> list[float]:
    h, w = flow.shape[:2]
    out: list[float] = []
    for r in range(rows + 1):
        py = min(h - 1, int(round(r / rows * (h - 1))))
        for c in range(cols + 1):
            px = min(w - 1, int(round(c / cols * (w - 1))))
            out += [round(float(flow[py, px, 0]), 2), round(float(flow[py, px, 1]), 2)]
    return out


def warp(rgba: np.ndarray, flow: np.ndarray, t: float) -> np.ndarray:
    h, w = rgba.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(rgba, xx - t * flow[:, :, 0], yy - t * flow[:, :, 1], cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))


def main() -> int:
    ap = argparse.ArgumentParser(description="Build multiview/head_morph.json (multi-view optical-flow morph).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path)
    ap.add_argument("--bbox", required=True, type=parse_bbox, help="Shared region X,Y,W,H in canvas px")
    ap.add_argument("--views", required=True,
                    help="Comma list name=path (relative to character dir); must include front. "
                         f"Names: front,{','.join(VIEW_KEYS)}")
    ap.add_argument("--landmarks", type=Path, help="landmarks.json (local bbox coords, same order per view)")
    ap.add_argument("--masks", type=Path, help="JSON {view: [[x,y],...]} polygon cut per view (local coords)")
    ap.add_argument("--grid", type=parse_grid, default=(22, 26), help="Mesh cols x rows (default 22x26)")
    ap.add_argument("--bone", default="head", help="Bone id carrying the morph (default head)")
    ap.add_argument("--baked", default="", help="Comma layer ids baked into the view images (hidden while morphing)")
    ap.add_argument("--overlay", default="", help="Comma layer ids drawn live on top and moved with the morph")
    ap.add_argument("--max-flow", type=float, default=52.0, help="Clamp displacement in px (default 52)")
    ap.add_argument("--residual-clamp", type=float, default=7.0, help="Clamp DIS residual in px (default 7)")
    ap.add_argument("--bg-threshold", type=int, default=244)
    ap.add_argument("--prefix", default="head", help="Output file prefix (default head -> head_left.png)")
    ap.add_argument("--update-rig", action="store_true", help="Set rig.json multiViewHead to the bundle path")
    args = ap.parse_args()

    char_dir = args.character_dir
    views: dict[str, Path] = {}
    for item in args.views.split(","):
        name, _, rel = item.partition("=")
        name = name.strip()
        if name != "front" and name not in VIEW_KEYS:
            print(json.dumps({"ok": False, "error": f"unknown view name {name!r}"}))
            return 1
        views[name] = char_dir / rel.strip()
    if "front" not in views or len(views) < 2:
        print(json.dumps({"ok": False, "error": "need front plus at least one other view"}))
        return 1
    missing = [str(p) for p in views.values() if not p.exists()]
    if missing:
        print(json.dumps({"ok": False, "error": f"missing view images: {missing}"}))
        return 1

    landmarks = json.loads(args.landmarks.read_text(encoding="utf-8")) if args.landmarks else {}
    masks = json.loads(args.masks.read_text(encoding="utf-8")) if args.masks else {}
    if landmarks:
        try:
            import scipy  # noqa: F401
        except ImportError:
            print("WARNING: SciPy missing, ignoring landmarks (pip install scipy)", file=sys.stderr)
            landmarks = {}
        n = {k: len(v) for k, v in landmarks.items()}
        if len(set(n.values())) > 1:
            print(json.dumps({"ok": False, "error": f"landmark counts differ per view: {n}"}))
            return 1

    out_dir = char_dir / "multiview"
    out_dir.mkdir(parents=True, exist_ok=True)
    cols, rows = args.grid
    cut = {name: load_view(p, args.bbox, masks.get(name), args.bg_threshold) for name, p in views.items()}
    for name, rgba in cut.items():
        Image.fromarray(rgba, mode="RGBA").save(str(out_dir / f"{args.prefix}_{name}.png"))

    front = cut["front"]
    data: dict = {}
    verify_rows = []
    stats = {}
    for name, target in cut.items():
        if name == "front":
            continue
        lf, lt = landmarks.get("front"), landmarks.get(name)
        fwd = compute_flow(front, target, lf, lt, args.max_flow, args.residual_clamp)
        rev = compute_flow(target, front, lt, lf, args.max_flow, args.residual_clamp)
        data[name] = {"src": f"multiview/{args.prefix}_{name}.png",
                      "fwdFlow": sample_grid(fwd, cols, rows), "revFlow": sample_grid(rev, cols, rows)}
        mid = (warp(front, fwd, 0.5).astype(np.float32) * 0.5 + warp(target, rev, 0.5).astype(np.float32) * 0.5)
        mid = np.clip(mid, 0, 255).astype(np.uint8)
        # Round-trip error: front warped fully toward target vs target (lower = better correspondence).
        err = float(np.abs(to_gray(warp(front, fwd, 1.0)).astype(np.float32) - to_gray(target)).mean())
        stats[name] = {"roundTripGrayMAE": round(err, 2), "maxFlowPx": round(float(np.abs(fwd).max()), 1),
                       "landmarks": bool(lf and lt)}
        verify_rows.append(np.hstack([on_background(front), on_background(mid), on_background(target)]))

    sheet_path = char_dir / "export" / f"_{args.prefix}_morph_verify.png"
    sheet_path.parent.mkdir(exist_ok=True)
    Image.fromarray(np.vstack(verify_rows)).save(str(sheet_path))

    x0, y0, bw, bh = args.bbox
    bundle = {
        "version": "1.0",
        "boneId": args.bone,
        "bbox": {"x": x0, "y": y0, "width": bw, "height": bh},
        "meshGrid": [cols, rows],
        "frontSrc": f"multiview/{args.prefix}_front.png",
        "views": data,
        "bakedLayers": [s.strip() for s in args.baked.split(",") if s.strip()],
        "overlayLayers": [s.strip() for s in args.overlay.split(",") if s.strip()],
    }
    if set(bundle["bakedLayers"]) & set(bundle["overlayLayers"]):
        print(json.dumps({"ok": False, "error": "--baked and --overlay must not overlap"}))
        return 1
    bundle_path = out_dir / f"{args.prefix}_morph.json"
    bundle_path.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")

    rel = bundle_path.relative_to(char_dir).as_posix()
    if args.update_rig and (char_dir / "rig.json").exists():
        rig = json.loads((char_dir / "rig.json").read_text(encoding="utf-8"))
        rig["multiViewHead"] = rel
        (char_dir / "rig.json").write_text(json.dumps(rig, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "bundle": rel, "sizeKB": round(bundle_path.stat().st_size / 1024, 1),
                      "grid": [cols, rows], "views": stats, "verifySheet": str(sheet_path)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
