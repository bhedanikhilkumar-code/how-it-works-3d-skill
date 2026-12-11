#!/usr/bin/env python3
"""Narration synthesis for explainers (v1.2.0).

Primary: edge-tts (online neural voices, incl. Hindi + Hinglish-friendly).
Fallback: piper-tts offline neural (needs a voice .onnx).
Never silently ship with no narration: exits non-zero if both fail and says why.

Usage:
  uv run --with edge-tts scripts/tts.py --lang en --in narration.txt --out narration.mp3
  uv run --with edge-tts scripts/tts.py --lang hi --in narration_hi.txt --out narration_hi.mp3
  python3 scripts/tts.py --piper scripts/tts.py ... (offline)
Loudness target -16 LUFS via ffmpeg loudnorm after synthesis.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

VOICES = {
    "en-IN": "en-IN-NeerjaNeural",
    "en-US": "en-US-AriaNeural",
    "hi-IN": "hi-IN-SwaraNeural",
    "hinglish": "hi-IN-SwaraNeural",  # Hindi voice reading Hinglish script
    "gu-IN": "gu-IN-JigneshNeural",
}


def _have(cmd):
    return shutil.which(cmd) is not None


def _edge(lang, text: str, out: Path, rate: str = "+0%"):
    try:
        import edge_tts
    except ImportError:
        return False, "edge_tts not installed (use: uv run --with edge-tts scripts/tts.py ...)"
    import asyncio
    voice = VOICES.get(lang)
    if not voice:
        return False, f"unknown --lang {lang!r}; choices: {sorted(VOICES)}"
    try:
        async def _run():
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            await communicate.save(str(out))
        asyncio.run(_run())
        return out.exists() and out.stat().st_size > 1000, ""
    except Exception as e:
        return False, f"edge-tts failed: {e}"


def _piper(text: str, out_wav: Path, voice_onnx: Path | None):
    if not _have("piper"):
        return False, "piper binary not found and no --piper-voice given"
    cmd = ["piper", "--output_file", str(out_wav)]
    if voice_onnx:
        cmd += ["--model", str(voice_onnx)]
    try:
        proc = subprocess.run(cmd, input=text.encode(), capture_output=True, timeout=120)
        return proc.returncode == 0 and out_wav.exists(), proc.stderr.decode(errors="ignore")[-500:]
    except Exception as e:
        return False, str(e)


def _loudnorm(src: Path, dst: Path):
    if not _have("ffmpeg"):
        return False
    cmd = ["ffmpeg", "-y", "-i", str(src), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "1", str(dst)]
    return subprocess.run(cmd, capture_output=True).returncode == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lang", default="en-IN", help="en-IN, en-US, hi-IN, hinglish, gu-IN")
    ap.add_argument("--in", dest="inp", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--rate", default="+0%", help="edge-tts rate, e.g. +10%%")
    ap.add_argument("--piper-voice", type=Path, default=None)
    ap.add_argument("--no-loudnorm", action="store_true")
    args = ap.parse_args()

    text = args.inp.read_text(encoding="utf-8").strip()
    if not text:
        print("Narration file is empty", file=sys.stderr)
        raise SystemExit(1)
    # edge first
    ok, err = _edge(args.lang, text, args.out, args.rate)
    if not ok:
        print(f"edge-tts unavailable ({err}); trying piper offline...", file=sys.stderr)
        wav = args.out.with_suffix(".wav")
        ok2, err2 = _piper(text, wav, args.piper_voice)
        if not ok2:
            print(f"TTS failed. edge: {err} | piper: {err2}", file=sys.stderr)
            print("Fix: install edge-tts or provide --piper-voice. Do not ship a silent video.", file=sys.stderr)
            raise SystemExit(1)
        ok, err = True, ""
        src = wav
    else:
        src = args.out
    if not args.no_loudnorm:
        norm = args.out.with_name(args.out.stem + "_loud.mp3")
        if _loudnorm(src, norm):
            norm.replace(args.out)
            for f in (src,):
                if f != args.out and f.exists():
                    f.unlink(missing_ok=True)
    print(f"Narration {src} -> {args.out} ({args.out.stat().st_size} bytes, lang={args.lang})")


if __name__ == "__main__":
    main()
