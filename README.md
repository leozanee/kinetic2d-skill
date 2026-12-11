<div align="center">

# Kinetic2D Skill (`kinetic2d-creator`)

**Turn one character illustration into a rigged, 60fps Live2D-style 2.5D model through an interactive AI agent workflow.**

**English** | [简体中文](./README_zh.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Companion Workbench](https://img.shields.io/badge/Workbench-kinetic2d--studio-amber.svg)](https://github.com/leozanee/kinetic2d-studio)
[![Skill Spec](https://img.shields.io/badge/Agent_Skills-v1.0.0-emerald.svg)](./skills/kinetic2d-creator/SKILL.md)

[![Kinetic2D Demo Preview](https://raw.githubusercontent.com/leozanee/kinetic2d-studio/main/docs/media/showcase-preview.webp)](https://github.com/leozanee/kinetic2d-studio/releases/download/v1.0.0/kinetic2d-showcase-promo.mp4)

*▶ Click the preview above to watch the full 28s 1080p60 showcase with audio ([direct MP4](https://github.com/leozanee/kinetic2d-studio/releases/download/v1.0.0/kinetic2d-showcase-promo.mp4)).*
*Companion interactive WebGL workbench: **[leozanee/kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio)**.*

</div>

---

## What Is This?

`kinetic2d-creator` is a self-contained **AI Agent Skill** (compatible with Claude Code, Antigravity, Cursor, Codex, and the `skills` CLI) that turns any character image or concept — **humanoid, chibi, mascot blob, quadruped/pet, mecha, or floating brand mascot** — into:

- **Pixel-locked layered RGBA PNGs** (straight alpha, de-haloed edges, cavity cleaned, 4px bleed)
- **A complete `rig.json`** (bones, subdivided mesh bindings, spring physics, expressions, AEIOU visemes, looping motions)
- **A 100/100 audited, Live2D Cubism-compatible grouped PSD** (`export/<id>-cubism.psd`)
- **Optional 2.5D upgrades**: 9-grid optical-flow head/body turn (`head_morph.json`), tangent-space normal-map lighting, and calibrated depth-of-field bokeh
- **One-command publish** straight to [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) for real-time 60fps preview and transparent **Animated WebP / APNG / GIF / Sprite Sheet / Live `<iframe>`** export

Instead of blindly dumping everything in one shot, the skill enforces a **5-stage interactive co-creation loop** with human checkpoints and automated alignment/rig/visual QA gates.

> **Why it works:** Instead of naively cutting out parts of a single illustration (which leaves empty holes behind hair and limbs), the workflow uses pixel-locked image editing (designed for **Nano Banana 3** / Gemini image models, or user-supplied passes) to synthesize occluded underlayers, expressions, visemes, multi-view turns, and normal/depth maps on the exact same pixel grid (< 2 px drift), then automates slicing, rigging, PSD packing, and auditing with deterministic Python scripts.

---

## Install

### Option 1: `skills` CLI (Recommended)

```bash
npx skills add leozanee/kinetic2d-skill
```

### Option 2: Claude Code / Cursor / Antigravity / Codex (Manual Clone)

```bash
git clone https://github.com/leozanee/kinetic2d-skill.git

# Claude Code (global)
cp -r kinetic2d-skill/skills/kinetic2d-creator ~/.claude/skills/

# Antigravity (global)
cp -r kinetic2d-skill/skills/kinetic2d-creator ~/.gemini/config/skills/

# Or project-local (any agent reading .claude/skills/)
mkdir -p .claude/skills && cp -r kinetic2d-skill/skills/kinetic2d-creator .claude/skills/
```

### Option 3: Download Pre-Packaged Zip

Grab `kinetic2d-creator-skill.zip` from [Releases](https://github.com/leozanee/kinetic2d-skill/releases/latest) and import it directly into your agent client.

---

## Prerequisites

- **Python 3.10+** — install dependencies once, or run scripts directly via `uv run` (all scripts include [PEP 723](https://peps.python.org/pep-0723/) inline metadata):
  ```bash
  pip install pillow opencv-python-headless numpy psd-tools scipy
  ```
- **Image Generation / Editing Model** — Nano Banana 3 (Gemini image editing) via your agent's image tool or API key. You can also supply your own pixel-locked passes manually.
- **Companion Workbench (Recommended)** — Run [leozanee/kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio) locally on `http://localhost:4173` (or point `KINETIC2D_SERVER` to your self-hosted instance).

Run the built-in environment doctor anytime:

```bash
python3 skills/kinetic2d-creator/scripts/doctor.py
```

---

## Usage

Once installed, give your AI agent a character image and say something like:

> *"Turn this character into a Live2D-style 2.5D animated asset for transparent stickers and web embed."*
> *"让这个角色动起来，做一套可导透明动图和 Cubism PSD 的 2.5D 资产。"*

The agent will guide you through **5 structured stages**:

| Stage | Goal | Checkpoint / Gate |
|---|---|---|
| **Stage 0 · Doctor** | Silent check of Python deps, image-gen capability, and workbench reachability | Auto-runs `scripts/doctor.py` |
| **Stage 1 · Brief & Morphology** | Classifies morphology (`humanoid`, `chibi`, `mascot-blob`, `quadruped`, `mecha`, `floating-object`), asks ≤ 3 targeted questions with smart defaults | You approve `brief.md` |
| **Stage 2 · Pixel-Locked Art** | Generates clean white-bg canonical master first, then pixel-locked underlayers, expressions, AEIOU visemes, action poses, and optional multi-view / normal / depth passes | `align_check.py` enforces anchor MAE < 3.0 & < 1px drift + contact-sheet review |
| **Stage 3 · Slice, Rig & PSD** | Proposes a plain-language motion blueprint, slices straight-RGBA de-haloed layers, writes `rig.json`, builds optional morph/lighting packs, packs Cubism PSD | `audit_rig.py --strict` targets **100/100** |
| **Stage 4 · Publish & Visual QA** | Uploads character bundle via `publish.py` to Kinetic2D Studio and checks 5 failure modes (seam gaps, white halos, mid-turn ghosting, joint tearing, turned-head bokeh blur) | Visual QA pass in live WebGL |
| **Stage 5 · Export Handoff** | Guides export to Transparent WebP, APNG, GIF, Sprite Sheet, Live Embed `<iframe>`, or Cubism PSD | Delivery summary |

---

## Included Reference Docs & CLI Scripts

```text
skills/kinetic2d-creator/
├── SKILL.md                               # 5-stage interactive agent procedure
├── VERSION                                # 1.0.0
├── references/
│   ├── 10-pixel-locked-art.md             # Prompt patterns for master, underlayers, multi-view, normal & depth
│   ├── 20-morphology-archetypes.md        # Layer/bone/mesh/physics recipes for 6 character morphologies
│   ├── 30-rig-contract.md                 # Full rig.json, manifest.json & head_morph.json schema
│   └── 40-visual-qa-and-pitfalls.md       # Symptom -> root cause -> fix catalog
├── scripts/
│   ├── doctor.py                          # Environment & workbench health check
│   ├── align_check.py                     # Anchor-region MAE & subpixel drift verifier
│   ├── slice_layers.py                    # De-halo, cavity cleanup, 4px bleed RGBA layer slicer
│   ├── build_morph.py                     # Multi-view optical-flow shared-mesh morph builder
│   ├── build_lighting.py                  # Tangent normal map, specular mask & calibrated depth builder
│   ├── pack_cubism_psd.py                 # Grouped Live2D Cubism-ready PSD packer
│   ├── audit_rig.py                       # 11-check 0..100 readiness scorer & manifest updater
│   ├── publish.py                         # Zip & publish to Kinetic2D Studio (or --dry-run)
│   └── k2d_imaging.py                     # Shared matting & de-contamination helpers
└── templates/
    ├── brief.template.md
    ├── cut_plan.example.json
    ├── rig.skeleton.humanoid.json
    └── rig.skeleton.mascot.json
```

All scripts support `--help` and `uv run scripts/<name>.py`.

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `KINETIC2D_SERVER` | `http://localhost:4173` | Target [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) URL for `doctor.py` and `publish.py` |
| `KINETIC2D_TOKEN` | *(unset)* | Optional Bearer token if your self-hosted studio is behind auth |

---

## About the Showcase Demo

The showcase preview at the top demonstrates a full 38-layer character produced with this workflow and rendered in [Kinetic2D Studio](https://github.com/leozanee/kinetic2d-studio) (using Nano Banana 3 for pixel-locked passes). Because the original illustration in the video is third-party artwork, its source files are **not** redistributed here — bring any character image of your own, or try the built-in procedural mascot **Kino** in [kinetic2d-studio](https://github.com/leozanee/kinetic2d-studio).

---

## License

[MIT](./LICENSE) © 2026 leozanee. Live2D® and Cubism® are registered trademarks of Live2D Inc.; this project is an independent open-source toolset that outputs Cubism-compatible layered PSDs.
