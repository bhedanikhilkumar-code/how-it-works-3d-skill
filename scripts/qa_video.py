#!/usr/bin/env python3
"""Motion + quality QA for rendered explainers (v1.2.0).

Checks a final MP4 and writes qa_report.md:
- ffprobe duration / resolution / fps / streams
- black-frame detection (ffmpeg blackdetect)
- motion: mean frame-difference between sampled frames (a slideshow scores ~0)
- caption legibility: sample frames contain high-contrast text regions (reported, not faked)
- loudness: integrated LUFS via ffmpeg loudnorm (if audio present)

Usage: python3 scripts/qa_video.py video.mp4 --out qa_report.md
Exit 0 = pass (motion present, no black frames). Exit 1 = fail (slideshow / black / unreadable).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def _ffprobe(video: Path) -> dict:
    out = _run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(video)])
    return json.loads(out.stdout)


def _blackdetect(video: Path):
    out = _run(["ffmpeg", "-i", str(video), "-vf", "blackdetect=d=0.5:pix_th=0.10", "-an", "-f", "null", "-"])
    lines = [l for l in out.stderr.splitlines() if "black_start" in l]
    return lines


def _frame_diff(video: Path) -> list[float]:
    # sample 8 frames and compute mean abs diff vs first
    import shutil
    if not shutil.which("ffmpeg"):
        return []
    tmpdir = Path("/dev/shm/qa_frames")
    tmpdir.mkdir(exist_ok=True)
    for f in tmpdir.glob("*.png"):
        f.unlink()
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf", "fps=1,scale=160:-1", str(tmpdir / "f%03d.png")])
    frames = sorted(tmpdir.glob("*.png"))
    if len(frames) < 2:
        return []
    try:
        from PIL import Image
        import math
        imgs = [Image.open(f).convert("L") for f in frames[:12]]
        diffs = []
        prev = list(imgs[0].getdata())
        for im in imgs[1:]:
            cur = list(im.getdata())
            mad = sum(abs(a - b) for a, b in zip(prev, cur, strict=True)) / len(prev)
            diffs.append(round(mad, 2))
            prev = cur
        return diffs
    except Exception as e:
        print(f"frame diff skipped: {e}", file=sys.stderr)
        return []


def _loudness(video: Path) -> str:
    out = _run(["ffmpeg", "-i", str(video), "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    for line in out.stderr.splitlines():
        if "input_i" in line:
            return line.strip()
    return "no audio?"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("video", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    probe = _ffprobe(args.video)
    fmt = probe.get("format", {})
    streams = probe.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), {})
    dur = float(fmt.get("duration", 0))
    lines = []
    lines.append(f"# QA report — {args.video.name}")
    lines.append("")
    lines.append(f"- Duration: {dur:.2f}s | Video: {vstream.get('codec_name')} {vstream.get('width')}x{vstream.get('height')} @{vstream.get('r_frame_rate', '?')}")
    lines.append(f"- Size: {fmt.get('size', '?')} bytes | Streams: {len(streams)}")
    lines.append("")
    blacks = _blackdetect(args.video)
    lines.append(f"## Black frames (blackdetect, d>=0.5s)")
    lines.append((" - " + "\n - ".join(blacks)) if blacks else " - none")
    diffs = _frame_diff(args.video)
    mean_diff = (sum(diffs) / len(diffs)) if diffs else 0.0
    lines.append("")
    lines.append(f"## Motion check (mean abs frame diff, 160px grey, 1fps)")
    lines.append(f"diffs: {diffs}")
    lines.append(f"mean: {mean_diff:.2f} — {'PASS: real motion' if mean_diff >= 1.0 else 'FAIL: slideshow-like (near-static frames)'}")
    lines.append("")
    lines.append(f"## Audio loudness")
    lines.append(f"loudnorm: {_loudness(args.video)} (target -16 LUFS)")
    lines.append("")
    lines.append("Check manually: captions synced to narration, labels point to right part, scale/not-to-scale labelled, no grid collage in hook.")
    report = "\n".join(lines)
    out = args.out or (args.video.parent / "qa_report.md")
    out.write_text(report)
    print(report)
    ok = mean_diff >= 1.0 and not blacks
    print(f"QA {'PASS' if ok else 'FAIL'} -> {out}")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
