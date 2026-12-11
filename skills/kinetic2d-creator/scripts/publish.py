#!/usr/bin/env python3
"""Zip a finished character folder and publish it to the shared Kinetic2D Studio workbench.

Bundle contents (paths relative to the character dir):
  rig.json, manifest.json, brief.md
  layers/  multiview/  lighting/  backdrop/  reference/  export/
  generated/ only with --include-generated (raw AI passes are usually large scratch)
Always excluded: .kinetic2d/, hidden files, __pycache__, *.tmp, *.log, files > --max-file-mb.

Upload: POST ${KINETIC2D_SERVER:-http://localhost:4173}/api/characters/import
        Content-Type: application/zip, X-Character-Id: <id>
        (Authorization: Bearer $KINETIC2D_TOKEN when set)

Prints the live share URL and the transparent embed URL. If the server response
contains `url` / `shareUrl` / `embedUrl`, those are used verbatim.

Examples:
  python3 scripts/publish.py --character-dir characters/mochi-cat-01
  python3 scripts/publish.py --character-dir ./my-char --dry-run --out /tmp/my-char.zip
  python3 scripts/publish.py --character-dir ./my-char --server http://localhost:4173 --force
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DEFAULT_SERVER = "http://localhost:4173"
ROOT_FILES = ["rig.json", "manifest.json", "brief.md"]
DIRS = ["layers", "multiview", "lighting", "backdrop", "reference", "export"]
SKIP_SUFFIXES = {".tmp", ".log", ".pyc"}


def collect(char_dir: Path, include_generated: bool, max_file_mb: float) -> tuple[list[Path], list[str]]:
    files, skipped = [], []
    for name in ROOT_FILES:
        p = char_dir / name
        if p.is_file():
            files.append(p)
    for d in DIRS + (["generated"] if include_generated else []):
        base = char_dir / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(char_dir).parts
            if any(part.startswith(".") or part == "__pycache__" for part in rel_parts) or p.suffix in SKIP_SUFFIXES:
                continue
            if p.stat().st_size > max_file_mb * 1048576:
                skipped.append(f"{p.relative_to(char_dir).as_posix()} ({p.stat().st_size / 1048576:.1f} MB)")
                continue
            files.append(p)
    return files, skipped


def build_zip(char_dir: Path, files: list[Path]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in files:
            arc = p.relative_to(char_dir).as_posix()
            # PNG/PSD are already compressed; store them to save CPU time.
            ctype = zipfile.ZIP_STORED if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".psd") else zipfile.ZIP_DEFLATED
            zf.write(p, arc, compress_type=ctype)
    return buf.getvalue()


def preflight(char_dir: Path) -> tuple[dict, list[str]]:
    problems = []
    rig = json.loads((char_dir / "rig.json").read_text(encoding="utf-8"))
    for l in rig.get("layers", []):
        if not (char_dir / l["src"]).exists():
            problems.append(f"missing layer file {l['src']}")
    man_p = char_dir / "manifest.json"
    if not man_p.exists():
        problems.append("manifest.json missing (run scripts/audit_rig.py)")
    else:
        man = json.loads(man_p.read_text(encoding="utf-8"))
        score = (man.get("cubismAudit") or {}).get("score", 0)
        if man.get("characterId") != rig.get("characterId"):
            problems.append("manifest.characterId != rig.characterId (re-run audit_rig.py)")
        if score < 100:
            problems.append(f"audit score {score}/100 (target 100; see manifest.json checks)")
    return rig, problems


def post_zip(server: str, char_id: str, payload: bytes, timeout: float) -> tuple[int, object]:
    url = f"{server}/api/characters/import?id={urllib.parse.quote(char_id)}"
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Content-Type": "application/zip",
        "X-Character-Id": char_id,
        "Accept": "application/json",
        "User-Agent": "kinetic2d-publish",
    })
    token = os.environ.get("KINETIC2D_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = exc.code
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, body[:2000]


def main() -> int:
    ap = argparse.ArgumentParser(description="Zip a character folder and publish it to the Kinetic2D workbench.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--character-dir", required=True, type=Path, help="Character folder containing rig.json")
    ap.add_argument("--server", default=os.environ.get("KINETIC2D_SERVER", DEFAULT_SERVER),
                    help="Workbench base URL (default: $KINETIC2D_SERVER or %(default)s)")
    ap.add_argument("--include-generated", action="store_true", help="Also ship generated/ (raw AI passes)")
    ap.add_argument("--max-file-mb", type=float, default=60.0, help="Skip single files larger than this (default 60)")
    ap.add_argument("--out", type=Path, help="Also write the zip to this path")
    ap.add_argument("--dry-run", action="store_true", help="Build the zip but do not upload")
    ap.add_argument("--force", action="store_true", help="Upload even if preflight finds problems")
    ap.add_argument("--timeout", type=float, default=120.0, help="Upload timeout in seconds (default 120)")
    args = ap.parse_args()

    char_dir = args.character_dir.resolve()
    server = args.server.rstrip("/")
    if not (char_dir / "rig.json").exists():
        print(json.dumps({"ok": False, "error": f"rig.json not found in {char_dir}"}))
        return 1

    rig, problems = preflight(char_dir)
    char_id = rig["characterId"]
    files, skipped = collect(char_dir, args.include_generated, args.max_file_mb)
    payload = build_zip(char_dir, files)
    size_mb = len(payload) / 1048576

    for p in problems:
        print(f"PREFLIGHT: {p}", file=sys.stderr)
    for s in skipped:
        print(f"SKIPPED (too large): {s}", file=sys.stderr)
    print(f"Bundle: {len(files)} files, {size_mb:.2f} MB", file=sys.stderr)

    out_path = args.out
    if args.dry_run and out_path is None:
        out_path = char_dir.parent / f"{char_id}.kinetic2d.zip"
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(payload)

    q = urllib.parse.quote(char_id)
    share = f"{server}/?char={q}"
    embed = f"{server}/?char={q}&embed=1&bg=transparent"
    result: dict = {"characterId": char_id, "files": len(files), "zipBytes": len(payload),
                    "zipPath": str(out_path) if out_path else None, "preflight": problems, "skipped": skipped}

    if args.dry_run:
        result.update(ok=True, uploaded=False, shareUrl=share, embedUrl=embed,
                      note="Dry run: upload the zip manually via the workbench import, or re-run without --dry-run.")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if problems and not args.force:
        result.update(ok=False, uploaded=False,
                      error="Preflight problems found; fix them or pass --force to upload anyway.")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1

    try:
        status, body = post_zip(server, char_id, payload, args.timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        fallback = char_dir.parent / f"{char_id}.kinetic2d.zip"
        fallback.write_bytes(payload)
        result.update(ok=False, uploaded=False, zipPath=str(fallback),
                      error=f"Workbench unreachable at {server}: {getattr(exc, 'reason', exc)}")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1

    ok = 200 <= status < 300 and not (isinstance(body, dict) and body.get("ok") is False)
    if isinstance(body, dict):
        returned_id = body.get("characterId") or char_id
        q = urllib.parse.quote(returned_id)
        share = body.get("shareUrl") or body.get("url") or f"{server}/?char={q}"
        embed = body.get("embedUrl") or f"{server}/?char={q}&embed=1&bg=transparent"
        if share.startswith("/"):
            share = server + share
        if embed.startswith("/"):
            embed = server + embed
    result.update(ok=ok, uploaded=ok, httpStatus=status, response=body, shareUrl=share, embedUrl=embed,
                  iframe=f'<iframe src="{embed}" width="480" height="640" style="border:0;background:transparent" '
                         f'allowtransparency="true" loading="lazy"></iframe>')
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if ok:
        print(f"\nLive:  {share}\nEmbed: {embed}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
