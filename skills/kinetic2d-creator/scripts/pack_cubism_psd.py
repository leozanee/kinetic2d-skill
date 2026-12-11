#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "psd-tools"]
# ///
"""Pack every rig.json layer into a grouped, Live2D Cubism-ready layered PSD.

Reads <character-dir>/rig.json and layers/*.png, writes
<character-dir>/export/<characterId>-cubism.psd, re-opens it with psd-tools to
verify layer count & canvas size, and (optionally) renders a composite check PNG.

  * Layers are stacked bottom-to-top by zIndex (matches the renderer's draw order).
  * Folders follow each layer's `group`; folders are ordered by their lowest zIndex.
  * PSD layer names are the Cubism IDs (`cubismId`, falling back to `id`).
  * Visibility, opacity and blend mode come from defaultVisible / defaultOpacity / blendMode.

Prints the psdExport JSON block used by manifest.json. Exit 1 on failure.

Examples:
  python3 scripts/pack_cubism_psd.py --character-dir characters/mochi-cat-01
  python3 scripts/pack_cubism_psd.py --character-dir ./my-char --out /tmp/my-char.psd --no-composite
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

from PIL import Image

try:
    from psd_tools import PSDImage
    from psd_tools.api.layers import Group, PixelLayer
    from psd_tools.constants import BlendMode, Compression
except ImportError:  # pragma: no cover - reported to the user
    print("psd-tools is required: python3 -m pip install psd-tools", file=sys.stderr)
    raise

BLEND_MODES = {"normal": BlendMode.NORMAL, "multiply": BlendMode.MULTIPLY, "screen": BlendMode.SCREEN}


def pack(character_dir: Path, out_path: Path | None = None, composite: bool = True) -> dict:
    rig_path = character_dir / "rig.json"
    if not rig_path.exists():
        raise FileNotFoundError(f"rig.json not found at {rig_path}")
    rig = json.loads(rig_path.read_text(encoding="utf-8"))
    char_id = rig["characterId"]
    width, height = int(rig["canvas"]["width"]), int(rig["canvas"]["height"])

    layers = sorted(rig["layers"], key=lambda l: l["zIndex"])
    missing = [l["src"] for l in layers if not (character_dir / l["src"]).exists()]
    if missing:
        raise FileNotFoundError(f"Missing layer PNGs: {', '.join(missing[:8])}{' ...' if len(missing) > 8 else ''}")

    groups: OrderedDict[str, list[dict]] = OrderedDict()
    for layer in layers:
        groups.setdefault(layer.get("group") or "Ungrouped", []).append(layer)
    ordered = sorted(groups.items(), key=lambda kv: min(l["zIndex"] for l in kv[1]))

    psd = PSDImage.new(mode="RGBA", size=(width, height), color=(0, 0, 0, 0), depth=8)
    total = 0
    resized: list[str] = []
    for group_name, group_layers in ordered:
        folder = Group.new(psd, name=group_name, open_folder=True)
        folder.visible = True  # artists should see every folder; layer visibility carries the defaults
        for ldef in group_layers:
            img = Image.open(character_dir / ldef["src"]).convert("RGBA")
            bbox = ldef["bbox"]
            bw, bh = int(round(bbox["width"])), int(round(bbox["height"]))
            if img.size != (bw, bh):
                resized.append(ldef["id"])
                img = img.resize((bw, bh), Image.Resampling.LANCZOS)
            pl = PixelLayer.frompil(
                img, folder, name=ldef.get("cubismId") or ldef["id"],
                top=int(round(bbox["y"])), left=int(round(bbox["x"])), compression=Compression.RLE,
            )
            pl.visible = bool(ldef.get("defaultVisible", True))
            pl.opacity = max(0, min(255, int(round(float(ldef.get("defaultOpacity", 1.0)) * 255))))
            pl.blend_mode = BLEND_MODES.get(ldef.get("blendMode", "normal"), BlendMode.NORMAL)
            total += 1

    export_dir = character_dir / "export"
    export_dir.mkdir(parents=True, exist_ok=True)
    out = out_path or export_dir / f"{char_id}-cubism.psd"
    out.parent.mkdir(parents=True, exist_ok=True)
    psd.save(str(out))

    reopened = PSDImage.open(str(out))
    group_count = sum(1 for l in reopened if l.is_group())
    pixel_count = sum(1 for l in reopened.descendants() if not l.is_group())
    if composite:
        comp = reopened.composite()
        if comp is not None:
            comp.save(str(export_dir / f"{char_id}-psd-composite-check.png"))

    try:
        rel = out.resolve().relative_to(character_dir.resolve()).as_posix()
    except ValueError:
        rel = str(out)
    return {
        "path": rel,
        "fileSizeBytes": out.stat().st_size,
        "layerCount": pixel_count,
        "groupCount": group_count,
        "canvas": {"width": reopened.width, "height": reopened.height},
        "verified": pixel_count == total and reopened.width == width and reopened.height == height,
        "resizedLayers": resized,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pack rig.json layers into a grouped Live2D Cubism PSD.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path, help="Character folder containing rig.json")
    ap.add_argument("--out", type=Path, help="Output PSD path (default: export/<characterId>-cubism.psd)")
    ap.add_argument("--no-composite", action="store_true", help="Skip rendering the composite check PNG")
    args = ap.parse_args()
    try:
        info = pack(args.character_dir, args.out, composite=not args.no_composite)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if info["resizedLayers"]:
        print(f"WARNING: PNG size != bbox, resized: {', '.join(info['resizedLayers'])}", file=sys.stderr)
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0 if info["verified"] else 1


if __name__ == "__main__":
    sys.exit(main())
