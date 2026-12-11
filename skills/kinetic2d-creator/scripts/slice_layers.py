#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless"]
# ///
"""Slice pixel-locked source images into clean, tight-cropped straight-RGBA layers.

Driven by a cut plan JSON (see templates/cut_plan.example.json):

{
  "bgThreshold": 244,
  "defaults": {"pad": 4, "decontaminate": true, "feather": 1.0},
  "sources": {"base": "generated/base_neutral.png", "eyes_closed": "generated/variant_eyes_closed.png"},
  "layers": [
    {"id": "body", "source": "base", "mask": {"type": "polygon", "points": [[x, y], ...]},
     "subtract": ["layer:arm_l", {"type": "ellipse", "cx": 0, "cy": 0, "rx": 10, "ry": 10}],
     "punchCavities": true, "cavityMinArea": 64}
  ]
}

Mask types (canonical canvas pixels):
  polygon  {"points": [[x,y],...]}          rect     {"x","y","w","h"}
  ellipse  {"cx","cy","rx","ry","angle"?}   image    {"path": "masks/x.png"}   (white = keep)
  diff     {"against": "<source key>", "threshold": 18, "within": <mask>?}
           pixels where the layer source differs from another source (e.g. iris = base vs clean sclera)
  union / intersect  {"items": [<mask>, ...]}
Every mask may carry "feather": <sigma px>. Omitting "mask" keeps the whole foreground.

Per-layer options: source, mask, subtract (masks or "layer:<id>"), feather, pad (default 4),
decontaminate (white-halo removal, default true), useSourceAlpha (default true; false = mask only),
punchCavities (clear enclosed near-white blobs), cavityMinArea (default 64), cavityKeep (<mask>).

Sources with real transparency (RGBA PNG) use their own alpha; opaque sources on white are
matted with border-connected white flood fill.

Outputs layers/<id>.png, layers/_slices.json, and with --update-rig writes bbox/src into
matching rig.json layers. --preview writes export/_slice_preview.png (dark background).

Examples:
  python3 scripts/slice_layers.py --character-dir characters/mochi-cat-01 --plan characters/mochi-cat-01/cut_plan.json
  python3 scripts/slice_layers.py --character-dir ./my-char --plan ./my-char/cut_plan.json --only eye_l_iris --update-rig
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
from k2d_imaging import (  # noqa: E402
    extract_fg_alpha, load_rgb, make_rgba, on_background, punch_cavities, save_rgba, tight_crop,
)


class PlanError(ValueError):
    pass


def render_mask(spec: dict, shape: tuple[int, int], ctx: "Context") -> np.ndarray:
    h, w = shape
    t = spec.get("type")
    m = np.zeros((h, w), dtype=np.float32)
    if t == "polygon":
        pts = np.array([[round(x), round(y)] for x, y in spec["points"]], dtype=np.int32)
        cv2.fillPoly(m, [pts], 1.0, lineType=cv2.LINE_AA)
    elif t == "rect":
        x, y = int(round(spec["x"])), int(round(spec["y"]))
        m[max(0, y) : max(0, y + int(round(spec["h"]))), max(0, x) : max(0, x + int(round(spec["w"])))] = 1.0
    elif t == "ellipse":
        cv2.ellipse(m, (int(round(spec["cx"])), int(round(spec["cy"]))),
                    (int(round(spec["rx"])), int(round(spec["ry"]))), float(spec.get("angle", 0.0)),
                    0, 360, 1.0, -1, lineType=cv2.LINE_AA)
    elif t == "image":
        im = Image.open(ctx.char_dir / spec["path"]).convert("L")
        if im.size != (w, h):
            raise PlanError(f"mask image {spec['path']} is {im.size}, expected {(w, h)}")
        m = np.asarray(im, dtype=np.float32) / 255.0
    elif t == "diff":
        a = ctx.source(ctx.current_source).astype(np.float32)
        b = ctx.source(spec["against"]).astype(np.float32)
        d = np.abs(a - b).max(axis=2)
        thr = float(spec.get("threshold", 18))
        m = np.clip((d - thr * 0.5) / max(1.0, thr * 0.5), 0.0, 1.0)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        if "within" in spec:
            m *= render_mask(spec["within"], shape, ctx)
    elif t in ("union", "intersect"):
        items = [render_mask(s, shape, ctx) for s in spec["items"]]
        if not items:
            raise PlanError(f"{t} needs items")
        m = items[0]
        for it in items[1:]:
            m = np.maximum(m, it) if t == "union" else np.minimum(m, it)
    else:
        raise PlanError(f"unknown mask type: {t!r}")
    sigma = float(spec.get("feather", 0.0))
    if sigma > 0:
        m = cv2.GaussianBlur(m, (0, 0), sigma)
    return np.clip(m, 0.0, 1.0)


class Context:
    def __init__(self, char_dir: Path, plan: dict):
        self.char_dir = char_dir
        self.plan = plan
        self.bg_thresh = int(plan.get("bgThreshold", 244))
        self._rgb: dict[str, np.ndarray] = {}
        self._alpha: dict[str, np.ndarray] = {}
        self.layer_alpha: dict[str, np.ndarray] = {}
        self.current_source = ""
        self.shape: tuple[int, int] | None = None

    def _path(self, key: str) -> Path:
        srcs = self.plan.get("sources", {})
        if key not in srcs:
            raise PlanError(f"unknown source key {key!r}; declare it in plan.sources")
        return self.char_dir / srcs[key]

    def source(self, key: str) -> np.ndarray:
        if key not in self._rgb:
            p = self._path(key)
            if not p.exists():
                raise PlanError(f"source {key!r} not found: {p}")
            im = Image.open(p)
            rgb = load_rgb(p)
            if self.shape is None:
                self.shape = rgb.shape[:2]
            elif rgb.shape[:2] != self.shape:
                raise PlanError(f"source {key!r} is {rgb.shape[1]}x{rgb.shape[0]}, expected "
                                f"{self.shape[1]}x{self.shape[0]} (all sources must share the master pixel grid)")
            self._rgb[key] = rgb
            if im.mode in ("RGBA", "LA") and np.asarray(im.convert("RGBA"))[:, :, 3].min() < 255:
                self._alpha[key] = np.asarray(im.convert("RGBA"))[:, :, 3].astype(np.float32) / 255.0
        return self._rgb[key]

    def fg_alpha(self, key: str) -> np.ndarray:
        rgb = self.source(key)
        if key not in self._alpha:
            self._alpha[key] = extract_fg_alpha(rgb, self.bg_thresh)
        return self._alpha[key]


def slice_layer(spec: dict, ctx: Context, defaults: dict) -> tuple[np.ndarray, int]:
    opt = {**defaults, **spec}
    key = opt.get("source")
    if not key:
        raise PlanError(f"layer {spec.get('id')}: missing source")
    ctx.current_source = key
    rgb = ctx.source(key)
    shape = rgb.shape[:2]

    alpha = ctx.fg_alpha(key).copy() if opt.get("useSourceAlpha", True) else np.ones(shape, np.float32)
    if "mask" in opt:
        alpha *= render_mask(opt["mask"], shape, ctx)
    for sub in opt.get("subtract", []):
        if isinstance(sub, str) and sub.startswith("layer:"):
            other = sub.split(":", 1)[1]
            if other not in ctx.layer_alpha:
                raise PlanError(f"layer {spec['id']}: subtract {sub} must reference an EARLIER layer")
            sm = ctx.layer_alpha[other]
        elif isinstance(sub, dict):
            sm = render_mask(sub, shape, ctx)
        else:
            raise PlanError(f"layer {spec['id']}: bad subtract entry {sub!r}")
        alpha *= 1.0 - sm
    feather = float(opt.get("feather", 0.0))
    if feather > 0:
        # Feather only the cut edges, never soften the original art outline outward.
        alpha = np.minimum(alpha, cv2.GaussianBlur(alpha, (0, 0), feather) * 1.02)

    punched = 0
    if opt.get("punchCavities"):
        keep = render_mask(opt["cavityKeep"], shape, ctx) > 0.5 if "cavityKeep" in opt else None
        alpha, punched = punch_cavities(rgb, alpha, int(opt.get("cavityMinArea", 64)), keep=keep)

    ctx.layer_alpha[spec["id"]] = alpha
    return make_rgba(rgb, alpha, decontaminate=bool(opt.get("decontaminate", True))), punched


def main() -> int:
    ap = argparse.ArgumentParser(description="Slice pixel-locked sources into clean RGBA layers via a cut plan.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path)
    ap.add_argument("--plan", required=True, type=Path, help="Cut plan JSON")
    ap.add_argument("--only", default="", help="Comma-separated layer ids to (re)slice; earlier layers still "
                                               "compute in memory for layer: subtractions")
    ap.add_argument("--update-rig", action="store_true", help="Write bbox/src into matching rig.json layers")
    ap.add_argument("--preview", action="store_true", help="Write export/_slice_preview.png on a dark background")
    args = ap.parse_args()

    char_dir = args.character_dir
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    defaults = {"pad": 4, "decontaminate": True, "feather": 0.0, **plan.get("defaults", {})}
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    ids = [l.get("id") for l in plan.get("layers", [])]
    if len(set(ids)) != len(ids) or not all(ids):
        print(json.dumps({"ok": False, "error": "layer ids in plan must be present and unique"}))
        return 1

    ctx = Context(char_dir, plan)
    out_dir = char_dir / "layers"
    out_dir.mkdir(parents=True, exist_ok=True)
    slices_path = out_dir / "_slices.json"
    slices: dict = json.loads(slices_path.read_text(encoding="utf-8")) if slices_path.exists() else {}
    report, preview_layers = [], []
    try:
        for spec in plan["layers"]:
            rgba, punched = slice_layer(spec, ctx, defaults)
            if only and spec["id"] not in only:
                continue
            cropped = tight_crop(rgba, pad=int({**defaults, **spec}.get("pad", 4)))
            if cropped is None:
                report.append({"id": spec["id"], "ok": False, "error": "empty layer (mask selects nothing)"})
                continue
            img, bbox = cropped
            rel = f"layers/{spec['id']}.png"
            save_rgba(img, char_dir / rel)
            slices[spec["id"]] = {"src": rel, "bbox": bbox}
            report.append({"id": spec["id"], "ok": True, "bbox": bbox, "cavitiesPunched": punched})
            preview_layers.append((img, bbox))
    except PlanError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "done": report}, indent=2, ensure_ascii=False))
        return 1

    slices_path.write_text(json.dumps(slices, indent=2) + "\n", encoding="utf-8")

    updated = []
    if args.update_rig and (char_dir / "rig.json").exists():
        rig = json.loads((char_dir / "rig.json").read_text(encoding="utf-8"))
        for l in rig.get("layers", []):
            if l["id"] in slices:
                l["bbox"] = slices[l["id"]]["bbox"]
                l["src"] = slices[l["id"]]["src"]
                updated.append(l["id"])
        (char_dir / "rig.json").write_text(json.dumps(rig, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.preview and ctx.shape:
        h, w = ctx.shape
        # Dark studio background exposes white halos and trapped cavities immediately.
        canvas = on_background(np.zeros((h, w, 4), dtype=np.uint8)).astype(np.float32)
        for img, b in preview_layers:  # plan order = back to front
            x0, y0 = b["x"], b["y"]
            sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x0 + b["width"]), min(h, y0 + b["height"])
            sub = img[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0].astype(np.float32)
            a = sub[:, :, 3:4] / 255.0
            canvas[sy0:sy1, sx0:sx1] = sub[:, :, :3] * a + canvas[sy0:sy1, sx0:sx1] * (1 - a)
        (char_dir / "export").mkdir(exist_ok=True)
        Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8)).save(str(char_dir / "export" / "_slice_preview.png"))

    missing_in_rig = []
    if args.update_rig:
        missing_in_rig = [r["id"] for r in report if r.get("ok") and r["id"] not in updated]
    print(json.dumps({"ok": all(r["ok"] for r in report), "layers": report, "rigUpdated": updated,
                      "notInRig": missing_in_rig}, indent=2, ensure_ascii=False))
    return 0 if all(r["ok"] for r in report) else 1


if __name__ == "__main__":
    sys.exit(main())
