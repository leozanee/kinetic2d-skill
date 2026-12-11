#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "psd-tools"]
# ///
"""Cubism-readiness audit for any Kinetic2D character. Scores 0..100 and writes manifest.json.

Checks (each scored equally):
  canvas_alignment      PNG size == bbox, bbox inside canvas (20px tolerance)
  rgba_alpha            every layer is an 8-bit RGBA PNG
  cubism_naming         unique ASCII Cubism IDs starting with a letter; >= --min-groups folders
  rig_structure         unique ids, single root bone, no cycles, valid boneId / binding params /
                        physics / expression / motion / quickActionIds references
  clip_masks            clipTo targets exist, are not self, and draw below the clipped layer
  edge_decontamination  bright-white ratio on semi-transparent edges (mean < 12%, worst < 35%)
  cavity_cleanup        no large pure-white enclosed blobs inside non-white layers
  seamless_composite    default layers re-composite the master (holes < 0.5%, MAE < 14); skipped
                        (passes as N/A) when no base image exists
  motion_coverage       >= 1 looping idle motion, >= 1 expression, loops start == end
  optional_assets       multiViewHead / lighting / backdropImage files exist and are consistent
  psd_integrity         export/<id>-cubism.psd layer count & canvas match rig.json

Examples:
  python3 scripts/audit_rig.py --character-dir characters/mochi-cat-01
  python3 scripts/audit_rig.py --character-dir ./my-char --strict --allow-white eye_l_white,eye_r_white
  python3 scripts/audit_rig.py --character-dir ./my-char --no-write --json-only
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # cavity check degrades gracefully
    cv2 = None

try:
    from psd_tools import PSDImage
except ImportError:
    PSDImage = None

BINDING_PROPS = {
    "tx", "ty", "rotation", "scaleX", "scaleY", "opacity", "skewX", "skewY",
    "perspectiveX", "perspectiveY", "breatheExpand", "swayBottom", "squashY", "arcBend",
}
PARAM_GROUPS = {"Head", "Eyes", "Brows", "Mouth", "Body", "Combat", "Physics"}
CUBISM_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
VIEW_KEYS = {"left", "right", "up", "down", "up_left", "up_right", "down_left", "down_right"}


def check(cid: str, label: str, passed: bool, detail: str) -> dict:
    return {"id": cid, "label": label, "passed": bool(passed), "detail": detail}


def first_existing(char_dir: Path, candidates: list[str]) -> str | None:
    for c in candidates:
        if c and (char_dir / c).exists():
            return c
    return None


def find_base_image(char_dir: Path, manifest: dict) -> str | None:
    cands = [manifest.get("baseImage", "")]
    for ext in ("png", "jpg", "jpeg", "webp"):
        cands.append(f"generated/base_neutral.{ext}")
    return first_existing(char_dir, cands)


def is_light_layer(arr: np.ndarray) -> bool:
    """True when the layer itself is predominantly white/very light (eye whites, white cloth...)."""
    opaque = arr[:, :, 3] >= 250
    if opaque.sum() < 16:
        return False
    return float(np.median(arr[:, :, :3][opaque].min(axis=1))) > 225


def default_opacity_factor(layer: dict, params: dict[str, dict]) -> float:
    """Product of the layer's opacity bindings evaluated at parameter defaults (clamped linear)."""
    f = 1.0
    for bd in layer.get("bindings", []):
        if bd.get("property") != "opacity" or bd.get("param") not in params:
            continue
        v = float(params[bd["param"]]["default"])
        i0, i1 = bd["inputRange"]
        o0, o1 = bd["outputRange"]
        t = 0.0 if i1 == i0 else min(1.0, max(0.0, (v - i0) / (i1 - i0)))
        f *= min(1.0, max(0.0, o0 + (o1 - o0) * t))
    return f


def audit(char_dir: Path, min_groups: int, allow_white: set[str]) -> dict:
    rig = json.loads((char_dir / "rig.json").read_text(encoding="utf-8"))
    old_manifest: dict = {}
    if (char_dir / "manifest.json").exists():
        try:
            old_manifest = json.loads((char_dir / "manifest.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old_manifest = {}

    char_id = rig["characterId"]
    cw, ch = int(rig["canvas"]["width"]), int(rig["canvas"]["height"])
    layers: list[dict] = rig.get("layers", [])
    bones: list[dict] = rig.get("bones", [])
    params = {p["id"]: p for p in rig.get("parameters", [])}
    checks: list[dict] = []

    # ---- per-layer image pass -------------------------------------------------
    dim_err, rgba_err = [], []
    fringe: dict[str, float] = {}
    cavities: dict[str, int] = {}
    images: dict[str, np.ndarray] = {}
    cavity_min = max(48, int(400 * (cw * ch) / (1536 * 2048)))
    for l in layers:
        p = char_dir / l["src"]
        if not p.exists():
            dim_err.append(f"missing:{l['id']}")
            continue
        im = Image.open(p)
        if im.mode != "RGBA" or p.suffix.lower() != ".png":
            rgba_err.append(f"{l['id']}({im.mode}{'' if p.suffix.lower() == '.png' else ',' + p.suffix})")
        arr = np.asarray(im.convert("RGBA"))
        images[l["id"]] = arr
        h, w = arr.shape[:2]
        b = l["bbox"]
        if w != int(round(b["width"])) or h != int(round(b["height"])):
            dim_err.append(f"{l['id']}:{w}x{h}!={b['width']}x{b['height']}")
        if b["x"] < -20 or b["y"] < -20 or b["x"] + w > cw + 20 or b["y"] + h > ch + 20:
            dim_err.append(f"out-of-canvas:{l['id']}")

        light = is_light_layer(arr) or l["id"] in allow_white
        alpha = arr[:, :, 3]
        edge = (alpha > 8) & (alpha < 210)
        if not light and int(edge.sum()) > 20:
            rgb = arr[:, :, :3][edge]
            fringe[l["id"]] = float(np.all(rgb > 242, axis=1).mean())
        if not light and cv2 is not None:
            white = (alpha >= 250) & np.all(arr[:, :, :3] >= 248, axis=2)
            if white.sum() >= cavity_min:
                n, _, stats, _ = cv2.connectedComponentsWithStats(white.astype(np.uint8), connectivity=4)
                big = int(sum(1 for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= cavity_min))
                if big:
                    cavities[l["id"]] = big

    checks.append(check("canvas_alignment", "Canvas & BBox Pixel Registration", not dim_err,
                        f"All {len(layers)} layers registered on the {cw}x{ch} canvas." if not dim_err
                        else f"{len(dim_err)} issue(s): {', '.join(dim_err[:6])}"))
    checks.append(check("rgba_alpha", "8-bit Straight RGBA PNG Layers", not rgba_err and bool(layers),
                        f"All {len(layers)} layers are RGBA PNG." if not rgba_err
                        else f"Not RGBA PNG: {', '.join(rgba_err[:6])}"))

    # ---- naming ---------------------------------------------------------------
    cids = [l.get("cubismId", "") for l in layers]
    dup = sorted({c for c in cids if cids.count(c) > 1})
    bad = [c or "<empty>" for c in cids if not (c and c.isascii() and CUBISM_ID_RE.match(c))]
    groups = sorted({l.get("group", "") for l in layers if l.get("group")})
    naming_ok = not dup and not bad and len(groups) >= min_groups
    detail = f"{len(layers)} unique ASCII Cubism IDs in {len(groups)} folder groups."
    if not naming_ok:
        detail = "; ".join(x for x in [
            f"duplicates: {', '.join(dup[:5])}" if dup else "",
            f"invalid: {', '.join(bad[:5])}" if bad else "",
            f"only {len(groups)} groups (< {min_groups})" if len(groups) < min_groups else "",
        ] if x)
    checks.append(check("cubism_naming", "Cubism ID & Folder Hierarchy", naming_ok, detail))

    # ---- structure ------------------------------------------------------------
    errs: list[str] = []
    layer_ids = [l["id"] for l in layers]
    if len(set(layer_ids)) != len(layer_ids):
        errs.append("duplicate layer ids")
    bone_map = {b["id"]: b for b in bones}
    if len(bone_map) != len(bones):
        errs.append("duplicate bone ids")
    roots = [b["id"] for b in bones if b.get("parentId") is None]
    if len(roots) != 1:
        errs.append(f"{len(roots)} root bones (need exactly 1)")
    for b in bones:
        seen, cur = set(), b
        while cur and cur.get("parentId") is not None:
            if cur["id"] in seen:
                errs.append(f"bone cycle at {b['id']}")
                break
            seen.add(cur["id"])
            parent = bone_map.get(cur["parentId"])
            if parent is None:
                errs.append(f"bone {cur['id']} has unknown parent {cur['parentId']}")
                break
            cur = parent
    for l in layers:
        if l.get("boneId") not in bone_map:
            errs.append(f"layer {l['id']} -> unknown bone {l.get('boneId')}")
        if not (isinstance(l.get("meshGrid"), list) and len(l["meshGrid"]) == 2 and min(l["meshGrid"]) >= 1):
            errs.append(f"layer {l['id']} invalid meshGrid")
    for owner in list(bones) + list(layers):
        for bd in owner.get("bindings", []):
            if bd.get("param") not in params:
                errs.append(f"{owner['id']}: binding param {bd.get('param')} undeclared")
            if bd.get("property") not in BINDING_PROPS:
                errs.append(f"{owner['id']}: unknown property {bd.get('property')}")
            if len(bd.get("inputRange", [])) != 2 or len(bd.get("outputRange", [])) != 2:
                errs.append(f"{owner['id']}: ranges must have 2 values")
    for p in params.values():
        if p.get("group") not in PARAM_GROUPS:
            errs.append(f"param {p['id']} group {p.get('group')} not in {sorted(PARAM_GROUPS)}")
        if not (p["min"] <= p["default"] <= p["max"]):
            errs.append(f"param {p['id']} default outside [min,max]")
    for ph in rig.get("physics", []):
        for ip in ph.get("inputParams", []):
            if ip["param"] not in params:
                errs.append(f"physics {ph['id']}: input {ip['param']} undeclared")
        if ph.get("outputParam") not in params:
            errs.append(f"physics {ph['id']}: output {ph.get('outputParam')} undeclared")
    outputs = {ph.get("outputParam") for ph in rig.get("physics", [])}
    for ph in rig.get("physics", []):
        for ip in ph.get("inputParams", []):
            if ip["param"] in outputs:
                errs.append(f"physics {ph['id']}: input {ip['param']} is another rule's output (feedback loop)")
    for e in rig.get("expressions", []):
        errs += [f"expression {e['id']}: param {k} undeclared" for k in e.get("params", {}) if k not in params]
    for m in rig.get("motions", []):
        for kf in m.get("keyframes", []):
            errs += [f"motion {m['id']}: param {k} undeclared" for k in kf.get("params", {}) if k not in params]
    action_ids = {m["id"] for m in rig.get("motions", [])} | {e["id"] for e in rig.get("expressions", [])}
    for q in rig.get("quickActionIds", []) or []:
        if q not in action_ids:
            errs.append(f"quickActionIds: {q} is not a motion/expression id")
    has_b = any(l.get("stanceGroup") == "guard" for l in layers)
    if has_b and not rig.get("variantToggle"):
        errs.append("layers use the B variant slot but rig.variantToggle is missing")
    errs = list(dict.fromkeys(errs))
    checks.append(check("rig_structure", "Bone Hierarchy & Reference Integrity", not errs,
                        f"{len(bones)} bones, {len(params)} parameters, all references resolve." if not errs
                        else f"{len(errs)} issue(s): {'; '.join(errs[:5])}"))

    # ---- clip masks -----------------------------------------------------------
    by_id = {l["id"]: l for l in layers}
    clipped = [l for l in layers if l.get("clipTo")]
    clip_err = []
    for l in clipped:
        t = by_id.get(l["clipTo"])
        if t is None:
            clip_err.append(f"{l['id']}->{l['clipTo']} (missing)")
        elif t["id"] == l["id"]:
            clip_err.append(f"{l['id']} clips itself")
        elif t["zIndex"] >= l["zIndex"]:
            clip_err.append(f"{l['id']}->{t['id']} (mask must draw below)")
    checks.append(check("clip_masks", "Alpha Clipping Masks", not clip_err,
                        ("No clipping masks declared (N/A for this design)." if not clipped else
                         f"{len(clipped)} valid: " + ", ".join(f"{l['id']}->{l['clipTo']}" for l in clipped[:6]))
                        if not clip_err else f"Invalid: {', '.join(clip_err[:6])}"))

    # ---- edges & cavities -----------------------------------------------------
    mean_f = float(np.mean(list(fringe.values()))) if fringe else 0.0
    worst = sorted(fringe.items(), key=lambda kv: -kv[1])[:3]
    edge_ok = mean_f < 0.12 and (not worst or worst[0][1] < 0.35)
    checks.append(check("edge_decontamination", "Alpha Edge White-Halo Decontamination", edge_ok,
                        f"Mean bright-edge ratio {mean_f * 100:.2f}% (< 12%); worst: "
                        + (", ".join(f"{k} {v * 100:.1f}%" for k, v in worst) or "n/a")))
    checks.append(check("cavity_cleanup", "Enclosed White Cavity Cleanup", not cavities,
                        "No trapped white background blobs found." if not cavities
                        else "Pure-white enclosed blobs (punchCavities or --allow-white if intentional): "
                        + ", ".join(f"{k}({v})" for k, v in list(cavities.items())[:6])))

    # ---- seamless composite ---------------------------------------------------
    base_rel = find_base_image(char_dir, old_manifest)
    if base_rel is None:
        checks.append(check("seamless_composite", "Seamless Default Re-Composite", True,
                            "N/A: no generated/base_neutral.* master found to compare against."))
    else:
        base_im = Image.open(char_dir / base_rel).convert("RGB")
        if base_im.size != (cw, ch):
            checks.append(check("seamless_composite", "Seamless Default Re-Composite", False,
                                f"Base image {base_im.size[0]}x{base_im.size[1]} != canvas {cw}x{ch}."))
        else:
            base = np.asarray(base_im, dtype=np.float32)
            comp_rgb = np.full((ch, cw, 3), 255.0, dtype=np.float32)
            comp_a = np.zeros((ch, cw), dtype=np.float32)
            canvas_alpha: dict[str, np.ndarray] = {}

            def place(lid: str) -> tuple[np.ndarray, np.ndarray] | None:
                l = by_id[lid]
                arr = images.get(lid)
                if arr is None:
                    return None
                a_full = np.zeros((ch, cw), dtype=np.float32)
                rgb_full = np.zeros((ch, cw, 3), dtype=np.float32)
                x0, y0 = int(round(l["bbox"]["x"])), int(round(l["bbox"]["y"]))
                h, w = arr.shape[:2]
                sx0, sy0 = max(0, x0), max(0, y0)
                sx1, sy1 = min(cw, x0 + w), min(ch, y0 + h)
                if sx1 <= sx0 or sy1 <= sy0:
                    return None
                sub = arr[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0].astype(np.float32)
                a_full[sy0:sy1, sx0:sx1] = sub[:, :, 3] / 255.0
                rgb_full[sy0:sy1, sx0:sx1] = sub[:, :, :3]
                return rgb_full, a_full

            clip_targets = {l["clipTo"] for l in clipped}
            for l in sorted(layers, key=lambda x: x["zIndex"]):
                visible = l.get("defaultVisible", True) and l.get("stanceGroup") != "guard"
                if not visible and l["id"] not in clip_targets:
                    continue
                placed = place(l["id"])
                if placed is None:
                    continue
                rgb_l, a_l = placed
                if l["id"] in clip_targets:
                    canvas_alpha[l["id"]] = a_l
                if not visible:
                    continue
                a = a_l * float(l.get("defaultOpacity", 1.0)) * default_opacity_factor(l, params)
                if not a.any():
                    continue
                if l.get("clipTo") and l["clipTo"] in canvas_alpha:
                    a = a * canvas_alpha[l["clipTo"]]
                mode = l.get("blendMode", "normal")
                if mode == "multiply":
                    src = comp_rgb * rgb_l / 255.0
                elif mode == "screen":
                    src = 255.0 - (255.0 - comp_rgb) * (255.0 - rgb_l) / 255.0
                else:
                    src = rgb_l
                comp_rgb = src * a[:, :, None] + comp_rgb * (1.0 - a[:, :, None])
                comp_a = a + comp_a * (1.0 - a)

            fg = base.min(axis=2) < 236
            if cv2 is not None:
                fg = cv2.erode(fg.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            n_fg = int(fg.sum())
            holes = float(((comp_a < 0.5) & fg).sum()) / max(1, n_fg)
            mae = float(np.abs(comp_rgb - base).mean(axis=2)[fg].mean()) if n_fg else 0.0
            ok = holes < 0.005 and mae < 14.0
            checks.append(check("seamless_composite", "Seamless Default Re-Composite", ok,
                                f"vs {base_rel}: coverage holes {holes * 100:.2f}% (< 0.5%), MAE {mae:.2f} (< 14)."))
            if ok is False or holes > 0:
                preview = (np.clip(comp_rgb, 0, 255)).astype(np.uint8)
                (char_dir / "export").mkdir(exist_ok=True)
                Image.fromarray(preview).save(str(char_dir / "export" / f"{char_id}-recomposite-check.png"))

    # ---- motions --------------------------------------------------------------
    motions = rig.get("motions", [])
    idle_loops = [m for m in motions if m.get("loop") and m.get("category") == "idle"]
    loop_err = []
    for m in motions:
        kfs = sorted(m.get("keyframes", []), key=lambda k: k["time"])
        if m.get("loop") and len(kfs) >= 2:
            a, b = kfs[0]["params"], kfs[-1]["params"]
            if set(a) != set(b) or any(abs(a[k] - b[k]) > 1e-6 for k in a):
                loop_err.append(m["id"])
        if any(k["time"] < 0 or k["time"] > m.get("duration", 0) + 1e-6 for k in kfs):
            loop_err.append(f"{m['id']}(time>duration)")
    n_expr = len(rig.get("expressions", []))
    mot_ok = bool(idle_loops) and n_expr >= 1 and not loop_err
    checks.append(check("motion_coverage", "Idle Loop, Expressions & Seamless Loops", mot_ok,
                        f"{len(idle_loops)} idle loop(s), {len(motions)} motions, {n_expr} expressions"
                        + (f"; loop start != end: {', '.join(loop_err[:5])}" if loop_err else "; loops seamless.")))

    # ---- optional assets ------------------------------------------------------
    opt_err, opt_found = [], []
    mv = rig.get("multiViewHead")
    if mv:
        opt_found.append("multiViewHead")
        mp = char_dir / mv
        if not mp.exists():
            opt_err.append(f"{mv} missing")
        else:
            hm = json.loads(mp.read_text(encoding="utf-8"))
            cols, rows = hm.get("meshGrid", [0, 0])
            need = (cols + 1) * (rows + 1) * 2
            if hm.get("boneId") not in bone_map:
                opt_err.append(f"head_morph boneId {hm.get('boneId')} unknown")
            if not (char_dir / hm.get("frontSrc", "")).exists():
                opt_err.append("head_morph frontSrc missing")
            for vk, v in (hm.get("views") or {}).items():
                if vk not in VIEW_KEYS:
                    opt_err.append(f"unknown view key {vk}")
                if not (char_dir / v.get("src", "")).exists():
                    opt_err.append(f"view {vk} src missing")
                for fk in ("fwdFlow", "revFlow"):
                    if len(v.get(fk, [])) != need:
                        opt_err.append(f"view {vk} {fk} len {len(v.get(fk, []))} != {need}")
            baked, overlay = set(hm.get("bakedLayers", [])), set(hm.get("overlayLayers", []))
            unknown = (baked | overlay) - set(layer_ids)
            if unknown:
                opt_err.append(f"head_morph unknown layer ids: {', '.join(sorted(unknown)[:4])}")
            if baked & overlay:
                opt_err.append("bakedLayers and overlayLayers overlap")
    lighting = rig.get("lighting") or {}
    for key, rel in lighting.items():
        if not rel:
            continue
        opt_found.append(f"lighting.{key}")
        lp = char_dir / rel
        if not lp.exists():
            opt_err.append(f"{rel} missing")
        else:
            with Image.open(lp) as li:
                if li.size != (cw, ch):
                    opt_err.append(f"{rel} {li.size[0]}x{li.size[1]} != canvas")
    if lighting and not lighting.get("normalMap"):
        opt_err.append("lighting.normalMap required when lighting is declared")
    if rig.get("backdropImage"):
        opt_found.append("backdropImage")
        if not (char_dir / rig["backdropImage"]).exists():
            opt_err.append(f"{rig['backdropImage']} missing")
    checks.append(check("optional_assets", "Optional Multi-View / Lighting / Backdrop Assets", not opt_err,
                        ("None declared (N/A)." if not opt_found else f"Verified: {', '.join(opt_found)}.")
                        if not opt_err else f"{len(opt_err)} issue(s): {'; '.join(opt_err[:5])}"))

    # ---- PSD ------------------------------------------------------------------
    psd_path = char_dir / "export" / f"{char_id}-cubism.psd"
    psd_meta = None
    if not psd_path.exists():
        checks.append(check("psd_integrity", "Layered Cubism PSD Integrity", False,
                            "PSD not exported yet: run scripts/pack_cubism_psd.py."))
    elif PSDImage is None:
        checks.append(check("psd_integrity", "Layered Cubism PSD Integrity", False, "psd-tools not installed."))
    else:
        try:
            psd = PSDImage.open(str(psd_path))
            px = sum(1 for d in psd.descendants() if not d.is_group())
            grp = sum(1 for d in psd if d.is_group())
            ok = px == len(layers) and psd.width == cw and psd.height == ch
            psd_meta = {"path": f"export/{char_id}-cubism.psd", "fileSizeBytes": psd_path.stat().st_size,
                        "layerCount": px, "groupCount": grp, "canvas": {"width": psd.width, "height": psd.height},
                        "verified": ok}
            checks.append(check("psd_integrity", "Layered Cubism PSD Integrity", ok,
                                f"{px} layers in {grp} groups ({psd_meta['fileSizeBytes'] / 1048576:.2f} MB)." if ok
                                else f"PSD has {px} layers / {psd.width}x{psd.height}; rig has {len(layers)} / {cw}x{ch}. Re-pack."))
        except Exception as exc:  # corrupted PSD
            checks.append(check("psd_integrity", "Layered Cubism PSD Integrity", False, f"Failed to read PSD: {exc}"))

    passed = sum(1 for c in checks if c["passed"])
    score = int(round(100 * passed / max(1, len(checks))))

    morphology = old_manifest.get("morphology")
    session = char_dir / ".kinetic2d" / "session.json"
    if session.exists():
        try:
            morphology = json.loads(session.read_text(encoding="utf-8")).get("morphology", morphology)
        except json.JSONDecodeError:
            pass
    ref_cands = [old_manifest.get("referenceImage", "")]
    if (char_dir / "reference").is_dir():
        ref_cands += [f"reference/{p.name}" for p in sorted((char_dir / "reference").iterdir())
                      if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    ref = first_existing(char_dir, ref_cands)
    base_rel = base_rel or ref or (layers[0]["src"] if layers else "")
    manifest = {
        "characterId": char_id,
        "name": rig.get("name", char_id),
        "subtitle": rig.get("subtitle", old_manifest.get("subtitle", "Kinetic2D 2.5D Rigged Character")),
        "createdAt": old_manifest.get("createdAt") or dt.datetime.now(dt.timezone.utc).isoformat(),
        "thumbnail": first_existing(char_dir, [old_manifest.get("thumbnail", "")]) or base_rel,
        "referenceImage": ref or base_rel,
        "baseImage": base_rel,
        "rigFile": "rig.json",
        **({"morphology": morphology} if morphology else {}),
        "psdExport": psd_meta,
        "cubismAudit": {"score": score, "status": "ready" if score >= 85 else "needs_attention", "checks": checks},
    }
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit a Kinetic2D character and write manifest.json (score 0..100).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path, help="Character folder containing rig.json")
    ap.add_argument("--min-groups", type=int, default=3, help="Minimum Cubism folder groups (default 3)")
    ap.add_argument("--allow-white", default="", help="Comma-separated layer ids that are intentionally white")
    ap.add_argument("--no-write", action="store_true", help="Do not write manifest.json")
    ap.add_argument("--strict", action="store_true", help="Exit 1 unless the score is 100")
    ap.add_argument("--json-only", action="store_true", help="Print only the manifest JSON (no summary on stderr)")
    args = ap.parse_args()

    if not (args.character_dir / "rig.json").exists():
        print(json.dumps({"ok": False, "error": f"rig.json not found in {args.character_dir}"}))
        return 1
    allow = {s.strip() for s in args.allow_white.split(",") if s.strip()}
    manifest = audit(args.character_dir, args.min_groups, allow)
    if not args.no_write:
        (args.character_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    a = manifest["cubismAudit"]
    if not args.json_only:
        print(f"\nCubism audit: {a['score']}/100 ({a['status']})", file=sys.stderr)
        for c in a["checks"]:
            print(f"  [{'PASS' if c['passed'] else 'FAIL'}] {c['id']}: {c['detail']}", file=sys.stderr)
    return 1 if args.strict and a["score"] < 100 else 0


if __name__ == "__main__":
    sys.exit(main())
