"""Regression checks for the v1.3 CPU visual treatment."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("render_3d", REPO / "scripts" / "render_3d.py")
assert SPEC and SPEC.loader
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


def test_cinematic_background_is_not_flat():
    scene = {
        "background": [6, 6, 12],
        "background_gradient": {
            "top": [5, 5, 10], "bottom": [34, 14, 10],
            "glow": [228, 90, 23], "glow_strength": 120,
        },
    }
    img = renderer._graded_background(scene, 160, 240)
    assert img.getpixel((80, 0)) != img.getpixel((80, 239))
    assert img.getpixel((80, 170)) != img.getpixel((0, 170))


def test_caption_highlight_uses_yellow_accent():
    img = Image.new("RGB", (480, 260), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    renderer._draw_caption(draw, {"text": "The water starts spinning", "highlight": "spinning"}, 480, 260)
    raw = img.tobytes()
    yellow_pixels = sum(1 for i in range(0, len(raw), 3) if raw[i] > 220 and 150 < raw[i + 1] < 240 and raw[i + 2] < 100)
    assert yellow_pixels > 20


def test_animated_wave_changes_between_times():
    scene = {
        "background": [8, 8, 14],
        "camera": {"vertical_fov_degrees": 50},
        "objects": [{"id": "wave", "type": "wave", "size": [1.5, 0.08, 0], "color": [255, 220, 90]}],
    }
    tr = {"id": "wave", "position": [0, 0, 0], "rotation_degrees": [0, 0, 0], "scale": [1, 1, 1], "visible": True}
    camera = {"position": [0, 0, 5], "target": [0, 0, 0]}
    a = renderer._render_frame(scene, {"wave": tr}, camera, 360, 640, 0.0, None)
    b = renderer._render_frame(scene, {"wave": tr}, camera, 360, 640, 1.0, None)
    from PIL import ImageChops
    assert ImageChops.difference(a, b).getbbox() is not None
