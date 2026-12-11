#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy"]
# ///
"""Pixel-lock verification: anchor-region drift of every variant vs the base master.

For each variant image:
  1. size must equal the base;
  2. global translation is measured with phase correlation on the anchor region
     (|shift| >= --max-shift px  -> FAIL);
  3. anchor-region MAE (0..255) is measured on character pixels outside the
     regions the variant is allowed to change (MAE >= --threshold -> FAIL).

"Allowed change" regions come from --regions (JSON) and/or --exclude.
regions.json maps variant file stems (fnmatch patterns allowed) to [x, y, w, h] boxes
in canonical canvas pixels. "*" applies to every variant:

    {"*": [], "variant_eyes_closed": [[600, 520, 360, 120]], "viseme_*": [[660, 700, 220, 140]]}

Prints a JSON table to stdout (and a human table to stderr). Exit 1 if any variant fails.

Examples:
  python3 scripts/align_check.py --base generated/base_neutral.png generated/variant_*.png
  python3 scripts/align_check.py --base generated/base_neutral.png generated/*.png \\
      --regions generated/regions.json --contact-sheet generated/_contact_sheet.png
  python3 scripts/align_check.py --base base.png v1.png --exclude v1:100,200,50,40
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def load_rgb(path: Path) -> np.ndarray:
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return np.asarray(im.convert("RGB"), dtype=np.float32)


def parse_box(text: str) -> list[int]:
    vals = [int(round(float(v))) for v in text.split(",")]
    if len(vals) != 4:
        raise argparse.ArgumentTypeError(f"box must be x,y,w,h: {text}")
    return vals


def boxes_for(stem: str, regions: dict[str, list], extra: dict[str, list]) -> list[list[int]]:
    out: list[list[int]] = []
    for key, boxes in regions.items():
        if key == "*" or key == stem or fnmatch.fnmatch(stem, key):
            out.extend(boxes)
    out.extend(extra.get(stem, []))
    return out


def dilate(mask: np.ndarray, r: int) -> np.ndarray:
    """Cheap square dilation without OpenCV."""
    if r <= 0:
        return mask
    m = mask.copy()
    for axis in (0, 1):
        acc = m.copy()
        for s in range(1, r + 1):
            acc |= np.roll(m, s, axis=axis) | np.roll(m, -s, axis=axis)
        m = acc
    return m


def phase_shift(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Sub-pixel translation (dx, dy) that moves `a` onto `b`."""
    h, w = a.shape
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    fa = np.fft.fft2((a - a.mean()) * win)
    fb = np.fft.fft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    r /= np.maximum(np.abs(r), 1e-9)
    corr = np.abs(np.fft.ifft2(r))
    py, px = np.unravel_index(int(np.argmax(corr)), corr.shape)

    def sub(c_m: float, c0: float, c_p: float) -> float:
        d = c_m - 2 * c0 + c_p
        return 0.0 if abs(d) < 1e-12 else 0.5 * (c_m - c_p) / d

    dy = py + sub(corr[(py - 1) % h, px], corr[py, px], corr[(py + 1) % h, px])
    dx = px + sub(corr[py, (px - 1) % w], corr[py, px], corr[py, (px + 1) % w])
    if dy > h / 2:
        dy -= h
    if dx > w / 2:
        dx -= w
    return float(dx), float(dy)


def downsample(gray: np.ndarray, max_side: int = 1024) -> tuple[np.ndarray, float]:
    h, w = gray.shape
    f = max(1, int(np.ceil(max(h, w) / max_side)))
    if f == 1:
        return gray, 1.0
    hh, ww = (h // f) * f, (w // f) * f
    return gray[:hh, :ww].reshape(hh // f, f, ww // f, f).mean(axis=(1, 3)), float(f)


def check_variant(base: np.ndarray, fg: np.ndarray, path: Path, boxes: list[list[int]],
                  threshold: float, max_shift: float) -> tuple[dict, np.ndarray | None, np.ndarray | None]:
    var = load_rgb(path)
    row: dict = {"variant": path.name, "allowedRegions": boxes}
    if var.shape != base.shape:
        row.update(status="FAIL", reason=f"size {var.shape[1]}x{var.shape[0]} != base {base.shape[1]}x{base.shape[0]}",
                   mae=None, shift=None)
        return row, None, None

    h, w = base.shape[:2]
    anchor = np.ones((h, w), dtype=bool)
    for x, y, bw, bh in boxes:
        anchor[max(0, y) : max(0, y + bh), max(0, x) : max(0, x + bw)] = False
    scope = anchor & fg
    n = int(scope.sum())

    # Replace allowed-change regions with base pixels so they do not bias the shift estimate.
    var_anchor = np.where(anchor[:, :, None], var, base)
    g_base, f = downsample(base.mean(axis=2))
    g_var, _ = downsample(var_anchor.mean(axis=2))
    dx, dy = phase_shift(g_base, g_var)
    dx, dy = dx * f, dy * f
    shift_mag = float(np.hypot(dx, dy))

    diff = np.abs(var - base).mean(axis=2)
    mae = float(diff[scope].mean()) if n else 0.0
    p99 = float(np.percentile(diff[scope], 99)) if n else 0.0

    reasons = []
    if n == 0:
        reasons.append("no anchor pixels (allowed regions cover the whole character)")
    if mae >= threshold:
        reasons.append(f"anchor MAE {mae:.2f} >= {threshold}")
    if shift_mag >= max_shift:
        reasons.append(f"shift {shift_mag:.2f}px >= {max_shift}px")
    row.update(
        status="FAIL" if reasons else "PASS",
        reason="; ".join(reasons) or "ok",
        mae=round(mae, 3),
        p99=round(p99, 2),
        shift={"dx": round(dx, 2), "dy": round(dy, 2), "magnitude": round(shift_mag, 2)},
        suggestedIntegerShift={"dx": -int(round(dx)), "dy": -int(round(dy))} if shift_mag >= max_shift else None,
        anchorPixels=n,
    )
    heat = np.zeros((h, w, 3), dtype=np.float32)
    amp = np.clip(diff * 8.0, 0, 255)
    heat[..., 0] = np.where(anchor, amp, amp * 0.25)
    heat[..., 1] = np.where(anchor, amp * 0.35, amp * 0.25)
    heat[..., 2] = np.where(anchor, 0, amp * 0.6)
    return row, var, heat


def contact_sheet(base: np.ndarray, entries: list[tuple[dict, np.ndarray | None, np.ndarray | None]],
                  out: Path, thumb_h: int = 320) -> None:
    h, w = base.shape[:2]
    tw = max(1, int(round(w * thumb_h / h)))

    def thumb(arr: np.ndarray) -> Image.Image:
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).resize((tw, thumb_h), Image.Resampling.LANCZOS)

    cols = 3  # variant | heat | (base for reference in first row)
    rows = max(1, len(entries))
    pad, label_h = 8, 22
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (thumb_h + label_h + pad) + pad), (18, 22, 32))
    draw = ImageDraw.Draw(sheet)
    base_t = thumb(base)
    for i, (row, var, heat) in enumerate(entries):
        y = pad + i * (thumb_h + label_h + pad)
        color = (16, 185, 129) if row["status"] == "PASS" else (239, 68, 68)
        mae = row.get("mae")
        label = f"{row['status']}  {row['variant']}  MAE={mae if mae is not None else '-'}"
        draw.text((pad, y), label[:120], fill=color)
        y += label_h
        sheet.paste(base_t, (pad, y))
        if var is not None:
            sheet.paste(thumb(var), (pad * 2 + tw, y))
        if heat is not None:
            sheet.paste(thumb(heat), (pad * 3 + tw * 2, y))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out))


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify pixel-locked variants against the base master (anchor MAE + drift).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--base", required=True, type=Path, help="Base master image (e.g. generated/base_neutral.png)")
    ap.add_argument("variants", nargs="+", type=Path, help="Variant images to check (base itself is skipped)")
    ap.add_argument("--regions", type=Path, help="JSON of allowed-change boxes per variant stem")
    ap.add_argument("--exclude", action="append", default=[], metavar="STEM:x,y,w,h",
                    help="Extra allowed-change box for one variant stem (repeatable)")
    ap.add_argument("--threshold", type=float, default=3.0, help="Max anchor MAE 0..255 (default 3.0)")
    ap.add_argument("--max-shift", type=float, default=1.0, help="Max global drift in px (default 1.0)")
    ap.add_argument("--scope", choices=["foreground", "all"], default="foreground",
                    help="Measure MAE on character pixels only (default) or the whole canvas")
    ap.add_argument("--contact-sheet", type=Path, help="Write a PNG contact sheet (base | variant | anchor diff x8)")
    ap.add_argument("--quiet", action="store_true", help="Do not print the human table to stderr")
    args = ap.parse_args()

    base = load_rgb(args.base)
    if args.scope == "foreground":
        fg = dilate(base.min(axis=2) < 244, 6)
    else:
        fg = np.ones(base.shape[:2], dtype=bool)

    regions: dict[str, list] = {}
    if args.regions:
        regions = json.loads(args.regions.read_text(encoding="utf-8"))
    extra: dict[str, list] = {}
    for item in args.exclude:
        stem, _, box = item.partition(":")
        extra.setdefault(stem, []).append(parse_box(box))

    base_resolved = args.base.resolve()
    entries = []
    for p in args.variants:
        if p.resolve() == base_resolved or p.name.startswith("_"):
            continue
        if not p.exists():
            entries.append(({"variant": p.name, "status": "FAIL", "reason": "file not found", "mae": None}, None, None))
            continue
        entries.append(check_variant(base, fg, p, boxes_for(p.stem, regions, extra), args.threshold, args.max_shift))

    results = [e[0] for e in entries]
    report = {
        "base": str(args.base),
        "threshold": args.threshold,
        "maxShiftPx": args.max_shift,
        "allPass": all(r["status"] == "PASS" for r in results),
        "results": results,
    }
    if args.contact_sheet:
        contact_sheet(base, entries, args.contact_sheet)
        report["contactSheet"] = str(args.contact_sheet)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not args.quiet:
        print(f"\n{'STATUS':6}  {'MAE':>7}  {'SHIFT':>7}  VARIANT / REASON", file=sys.stderr)
        for r in results:
            mae = f"{r['mae']:.2f}" if r.get("mae") is not None else "-"
            sh = f"{r['shift']['magnitude']:.2f}" if r.get("shift") else "-"
            print(f"{r['status']:6}  {mae:>7}  {sh:>7}  {r['variant']}  ({r['reason']})", file=sys.stderr)
    return 0 if report["allPass"] else 1


if __name__ == "__main__":
    sys.exit(main())
