#!/usr/bin/env python3
"""Stage 0 environment doctor for the kinetic2d-creator skill.

Checks:
  * Python >= 3.10
  * Python packages: Pillow, OpenCV, NumPy, psd-tools (required), SciPy (optional, multi-view morph)
  * Image-generation credentials in the environment (the agent must ALSO check its own tool list)
  * Shared workbench reachability: $KINETIC2D_SERVER/api/health and /api/skill/version
  * Local skill VERSION vs server skill version

Exit code: 0 = ready, 1 = blocking problem (missing required package / old Python),
2 = ready locally but workbench unreachable or version mismatch (non-blocking warnings).

Examples:
  python3 scripts/doctor.py
  python3 scripts/doctor.py --json
  KINETIC2D_SERVER=http://localhost:4173 python3 scripts/doctor.py --timeout 2
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_SERVER = "http://localhost:4173"
SKILL_ROOT = Path(__file__).resolve().parent.parent

PACKAGES = [
    # (import name, pip name, required, purpose)
    ("PIL", "pillow", True, "image IO"),
    ("numpy", "numpy", True, "array math"),
    ("cv2", "opencv-python-headless", True, "matting, flow, alignment"),
    ("psd_tools", "psd-tools", True, "Cubism PSD packing"),
    ("scipy", "scipy", False, "multi-view landmark TPS (build_morph.py)"),
]

IMAGE_GEN_ENV = [
    ("GEMINI_API_KEY", "Gemini / Nano Banana image API"),
    ("GOOGLE_API_KEY", "Google AI Studio"),
    ("GOOGLE_CLOUD_PROJECT", "Vertex AI image models"),
    ("OPENAI_API_KEY", "OpenAI image API"),
    ("FAL_KEY", "fal.ai hosted image models"),
    ("REPLICATE_API_TOKEN", "Replicate hosted image models"),
]


def local_version() -> str:
    try:
        return (SKILL_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"


def fetch_json(url: str, timeout: float) -> tuple[bool, object, str]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "kinetic2d-doctor"})
    token = os.environ.get("KINETIC2D_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return True, json.loads(body), f"HTTP {resp.status}"
            except json.JSONDecodeError:
                return True, body.strip(), f"HTTP {resp.status} (non-JSON)"
    except urllib.error.HTTPError as exc:
        return False, None, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return False, None, f"unreachable ({reason})"


def check_packages() -> list[dict]:
    out = []
    for mod, pip_name, required, purpose in PACKAGES:
        try:
            m = importlib.import_module(mod)
            ver = getattr(m, "__version__", None) or getattr(m, "VERSION", None) or "?"
            out.append({"package": pip_name, "ok": True, "version": str(ver), "required": required, "purpose": purpose})
        except Exception as exc:  # ImportError or broken native wheels
            out.append({"package": pip_name, "ok": False, "error": str(exc).splitlines()[0][:160],
                        "required": required, "purpose": purpose})
    return out


def run(server: str, timeout: float) -> dict:
    py_ok = sys.version_info >= (3, 10)
    packages = check_packages()
    image_gen = [{"env": k, "provider": desc} for k, desc in IMAGE_GEN_ENV if os.environ.get(k)]

    health_ok, health, health_status = fetch_json(f"{server}/api/health", timeout)
    ver_ok, ver_body, ver_status = fetch_json(f"{server}/api/skill/version", timeout)
    server_version = None
    if ver_ok:
        if isinstance(ver_body, dict):
            server_version = ver_body.get("version") or ver_body.get("skillVersion")
        elif isinstance(ver_body, str):
            server_version = ver_body.strip() or None
    lv = local_version()
    version_match = server_version is None or str(server_version).strip() == lv

    missing_required = [p["package"] for p in packages if p["required"] and not p["ok"]]
    missing_optional = [p["package"] for p in packages if not p["required"] and not p["ok"]]

    warnings: list[str] = []
    if missing_optional:
        warnings.append(f"Optional packages missing: {', '.join(missing_optional)} (needed only for multi-view morph).")
    if not image_gen:
        warnings.append(
            "No image-generation API key found in the environment. Check whether the agent itself has an "
            "image generation/editing tool; otherwise ask the user for a key or switch to user-supplied art."
        )
    if not health_ok:
        warnings.append(f"Workbench {server} not reachable ({health_status}). Continue locally; publish later.")
    if not version_match:
        warnings.append(f"Skill version mismatch: local {lv} vs server {server_version}. Ask the user to update the skill.")

    blocking: list[str] = []
    if not py_ok:
        blocking.append(f"Python {platform.python_version()} < 3.10")
    if missing_required:
        blocking.append(f"Missing required packages: {', '.join(missing_required)}")

    fix = None
    if missing_required or missing_optional:
        fix = "python3 -m pip install " + " ".join(p["package"] for p in packages if not p["ok"])

    return {
        "ok": not blocking,
        "python": {"version": platform.python_version(), "ok": py_ok, "executable": sys.executable},
        "packages": packages,
        "imageGeneration": {"envCredentials": image_gen, "note": "Agent must also check its own image tools."},
        "workbench": {
            "server": server,
            "health": {"ok": health_ok, "status": health_status,
                       "service": health.get("service") if isinstance(health, dict) else None,
                       "characterCount": health.get("characterCount") if isinstance(health, dict) else None},
            "skillVersion": {"ok": ver_ok, "status": ver_status, "server": server_version, "local": lv,
                             "match": version_match},
        },
        "blocking": blocking,
        "warnings": warnings,
        "fix": fix,
    }


def print_human(r: dict) -> None:
    mark = lambda ok: "OK " if ok else "!! "  # noqa: E731
    print(f"{mark(r['python']['ok'])}Python {r['python']['version']}")
    for p in r["packages"]:
        tag = "" if p["required"] else " (optional)"
        detail = p.get("version") if p["ok"] else p.get("error")
        print(f"{mark(p['ok'])}{p['package']}{tag}: {detail}")
    creds = r["imageGeneration"]["envCredentials"]
    print(f"{mark(bool(creds))}Image-gen credentials: {', '.join(c['env'] for c in creds) or 'none in env'}")
    wb = r["workbench"]
    print(f"{mark(wb['health']['ok'])}Workbench {wb['server']}: {wb['health']['status']}")
    sv = wb["skillVersion"]
    print(f"{mark(sv['match'])}Skill version local={sv['local']} server={sv['server'] or 'n/a'} ({sv['status']})")
    for b in r["blocking"]:
        print(f"BLOCKING: {b}")
    for w in r["warnings"]:
        print(f"WARNING: {w}")
    if r["fix"]:
        print(f"FIX: {r['fix']}")
    print("READY" if r["ok"] else "NOT READY")


def main() -> int:
    ap = argparse.ArgumentParser(description="Kinetic2D Creator environment doctor (Stage 0).")
    ap.add_argument("--server", default=os.environ.get("KINETIC2D_SERVER", DEFAULT_SERVER).rstrip("/"),
                    help="Workbench base URL (default: $KINETIC2D_SERVER or %(default)s)")
    ap.add_argument("--timeout", type=float, default=4.0, help="HTTP timeout in seconds (default 4)")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = ap.parse_args()

    report = run(args.server.rstrip("/"), args.timeout)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_human(report)
    if not report["ok"]:
        return 1
    return 2 if report["warnings"] and (not report["workbench"]["health"]["ok"]
                                        or not report["workbench"]["skillVersion"]["match"]) else 0


if __name__ == "__main__":
    sys.exit(main())
