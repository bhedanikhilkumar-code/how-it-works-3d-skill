#!/usr/bin/env python3
"""Frame-accurate 3D explainer renderer (v1.3.0, POH-style look).

Renders per-frame 3D object transforms (NOT Ken Burns / zoompan on stills) using
only the standard library + Pillow. Meant for CPU-only machines: no GPU, no
Blender, no three.js download. Objects are true 3D primitives projected with
the same right-handed Y-up perspective maths as the MCP tools
(transform_3d_points / project_3d_points).

v1.3.0 visual upgrade (from the v1.2-vs-POH match audit):
- Cinematic background: dark vertical gradient + warm orange glow (like the
  POH bulletproof-jacket reference), no grid.
- Glossy spheres: layered radial shading + specular highlight + rim light.
- Boxes: painter-sorted faces shaded by depth, dark edges; "cutaway" boxes
  drop the nearest face so the interior is visible.
- Callouts: large uppercase labels in dark rounded boxes with leader lines
  and anchor dots (scene["callouts"]), active in a time window.
- Captions: big bold white words on a dark plate, key word in yellow
  (scene caption "highlight"), POH caption template.
- Animated EM waves: object type "wave" (sine polyline, phase advances with t).
- Dipole arrows: object type "line" draws a thick line with arrowhead.

Scene JSON format (see examples/microwave-scene.json):
{
  "title": "...",
  "width": 1080, "height": 1920, "fps": 30, "duration_seconds": 26,
  "background": [8, 12, 24],                      # fallback flat colour
  "background_gradient": {"top": [6, 6, 12], "bottom": [26, 12, 10],
                          "glow": [228, 90, 23], "glow_strength": 110},
  "camera": {"vertical_fov_degrees": 50, "aspect_ratio": 0.5625},
  "objects": [
    {"id": "oven", "type": "box", "size": [3.4,2.8,2.8], "color": [52,64,98],
     "cutaway": true}
  ],
  "keyframes": [
    {"time_seconds": 0,
     "objects": [{"id": "oven", "position": [0,0,0], "rotation_degrees": [0,25,0],
                  "scale": [1,1,1]}],
     "camera": {"position": [0, 1.2, 7], "target": [0, 0, 0]}}
  ],
  "callouts": [
    {"object": "oven", "text": "CAVITY", "side": "left",
     "start": 0, "end": 9.5, "offset": [0, 2.2, 0]}
  ],
  "captions": [{"start": 0, "end": 4.5, "text": "No fire. Still boiling?",
                "highlight": "boiling"}]
}

Output: MP4 video-only (H.264). Mux narration with ffmpeg -i video.mp4 -i audio.wav.
Captions can be burned from scene["captions"] or an external .srt via --srt.
Deterministic: same scene + same fps always yields identical frames.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
# Self-contained math (mirrors mcp_server so renderer runs with plain python3 + Pillow).
def _finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def _vec3(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} must contain exactly three numbers")
    return tuple(_finite_number(x, f"{label}[{i}]") for i, x in enumerate(value))


def _normal(v, label):
    length = math.sqrt(sum(x * x for x in v))
    if length < 1e-12:
        raise ValueError(f"{label} must not be zero")
    return tuple(x / length for x in v)


def _cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def transform_points(points, translation=(0, 0, 0), rotation_degrees=(0, 0, 0), scale=(1, 1, 1)):
    if not isinstance(points, list) or len(points) > 500:
        raise ValueError("points must be a list of at most 500 points")
    t, r, s = _vec3(translation, "translation"), _vec3(rotation_degrees, "rotation_degrees"), _vec3(scale, "scale")
    rx, ry, rz = (math.radians(x) for x in r)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    out = []
    for i, p in enumerate(points):
        if not isinstance(p, dict):
            raise ValueError(f"points[{i}] must be an object with x, y, z")
        x, y, z = (_finite_number(p.get(axis), f"points[{i}].{axis}") for axis in ("x", "y", "z"))
        x, y, z = x*s[0], y*s[1], z*s[2]
        y, z = y*cx-z*sx, y*sx+z*cx
        x, z = x*cy+z*sy, -x*sy+z*cy
        x, y = x*cz-y*sz, x*sz+y*cz
        out.append({"id": p.get("id", str(i)), "x": x+t[0], "y": y+t[1], "z": z+t[2]})
    return out


def project_points(points, camera_position=(0, 0, 5), camera_target=(0, 0, 0), vertical_fov_degrees=50, aspect_ratio=16/9, near_plane=0.01):
    if not isinstance(points, list) or len(points) > 500:
        raise ValueError("points must be a list of at most 500 points")
    pos, target = _vec3(camera_position, "camera_position"), _vec3(camera_target, "camera_target")
    forward = _normal(tuple(target[i]-pos[i] for i in range(3)), "camera direction")
    world_up = (0.0, 1.0, 0.0)
    right_raw = _cross(forward, world_up)
    if math.sqrt(sum(x*x for x in right_raw)) < 1e-9:
        right_raw = _cross(forward, (0.0, 0.0, 1.0))
    right = _normal(right_raw, "camera right")
    up = _normal(_cross(right, forward), "camera up")
    fov, aspect, near = (_finite_number(vertical_fov_degrees, "vertical_fov_degrees"),
                         _finite_number(aspect_ratio, "aspect_ratio"), _finite_number(near_plane, "near_plane"))
    if not 1 <= fov < 179:
        raise ValueError("vertical_fov_degrees must be between 1 and 179")
    if aspect <= 0 or near <= 0:
        raise ValueError("aspect_ratio and near_plane must be positive")
    tan_half, out = math.tan(math.radians(fov)/2), []
    for i, p in enumerate(points):
        if not isinstance(p, dict):
            raise ValueError(f"points[{i}] must be an object with x, y, z")
        world = tuple(_finite_number(p.get(axis), f"points[{i}].{axis}") for axis in ("x", "y", "z"))
        rel = tuple(world[j]-pos[j] for j in range(3))
        depth = _dot(rel, forward)
        if depth <= near:
            out.append({"id": p.get("id", str(i)), "visible": False, "reason": "behind_or_too_near", "depth": depth})
            continue
        ndc_x = _dot(rel, right)/(depth*tan_half*aspect)
        ndc_y = _dot(rel, up)/(depth*tan_half)
        out.append({"id": p.get("id", str(i)), "visible": abs(ndc_x) <= 1 and abs(ndc_y) <= 1,
                    "x": (ndc_x+1)/2, "y": (1-ndc_y)/2, "depth": depth})
    return out


def _ease(t, easing):
    if easing == "linear":
        return t
    if easing == "smoothstep":
        return t * t * (3.0 - 2.0 * t)
    if easing == "ease_in_out":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    return 1.0 - (1.0 - t) * (1.0 - t)


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp_vec3(a, b, t):
    return [_lerp(a[i], b[i], t) for i in range(3)]


def make_motion_timeline(duration_seconds, fps, keyframes, default_easing="ease_in_out"):
    dur = _finite_number(duration_seconds, "duration_seconds")
    if dur < 1 or dur > 180:
        raise ValueError("duration_seconds must be between 1 and 180")
    if isinstance(fps, bool) or not isinstance(fps, int) or not 12 <= fps <= 60:
        raise ValueError("fps must be an integer from 12 to 60")
    if default_easing not in ("linear", "ease_in_out", "ease_out", "smoothstep"):
        raise ValueError("bad default_easing")
    if not isinstance(keyframes, list) or not 2 <= len(keyframes) <= 24:
        raise ValueError("keyframes must contain 2 to 24 entries")
    total_frames = int(round(dur * fps))
    norm = []
    for i, kf in enumerate(keyframes):
        t = _finite_number(kf.get("time_seconds"), f"keyframes[{i}].time_seconds")
        objs = kf.get("objects", [])
        objs_n = []
        for j, o in enumerate(objs):
            objs_n.append({"id": o["id"], "position": list(_vec3(o.get("position", [0,0,0]), f"keyframes[{i}].objects[{j}].position")), "rotation_degrees": list(_vec3(o.get("rotation_degrees", [0,0,0]), f"keyframes[{i}].objects[{j}].rotation_degrees")), "scale": list(_vec3(o.get("scale", [1,1,1]), f"keyframes[{i}].objects[{j}].scale")), "visible": bool(o.get("visible", True))})
        cam = kf.get("camera", {})
        norm.append({"time_seconds": t, "objects": objs_n, "camera": {"position": list(_vec3(cam.get("position", [0,0,5]), f"keyframes[{i}].camera.position")), "target": list(_vec3(cam.get("target", [0,0,0]), f"keyframes[{i}].camera.target"))}, "easing": kf.get("easing", default_easing)})
    norm.sort(key=lambda k: k["time_seconds"])
    first_ids = {o["id"] for o in norm[0]["objects"]}
    if first_ids != {o["id"] for o in norm[-1]["objects"]}:
        raise ValueError("first and last keyframes must define the same object ids")
    frames = []
    for fi in range(total_frames):
        t = fi / fps
        if t <= norm[0]["time_seconds"]:
            a = b = norm[0]; u = 0.0
        elif t >= norm[-1]["time_seconds"]:
            a = b = norm[-1]; u = 0.0
        else:
            a = b = None; u = 0.0
            for k in range(len(norm) - 1):
                if norm[k]["time_seconds"] <= t <= norm[k+1]["time_seconds"]:
                    a, b = norm[k], norm[k+1]
                    seg = b["time_seconds"] - a["time_seconds"]
                    u = (t - a["time_seconds"]) / seg if seg > 0 else 0.0
                    u = _ease(min(1.0, max(0.0, u)), a.get("easing", default_easing))
                    break
        amap = {o["id"]: o for o in a["objects"]}
        bmap = {o["id"]: o for o in b["objects"]}
        objs_out = []
        for oid in sorted(first_ids):
            oa = amap.get(oid)
            if oa is None:
                oa = bmap.get(oid)
            ob = bmap.get(oid, oa)
            if a is b:
                objs_out.append(dict(oa))
            else:
                objs_out.append({"id": oid, "position": _lerp_vec3(oa["position"], ob["position"], u), "rotation_degrees": _lerp_vec3(oa["rotation_degrees"], ob["rotation_degrees"], u), "scale": _lerp_vec3(oa["scale"], ob["scale"], u), "visible": bool(ob["visible"]) if u >= 1.0 else bool(oa["visible"])})
        cam_out = {"position": _lerp_vec3(a["camera"]["position"], b["camera"]["position"], u), "target": _lerp_vec3(a["camera"]["target"], b["camera"]["target"], u)}
        frames.append({"frame": fi, "time_seconds": t, "objects": objs_out, "camera": cam_out})
    return {"duration_seconds": dur, "fps": fps, "frame_count": total_frames, "frames": frames}



def _font(size: int, bold: bool = True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        try:
            return ImageFont.truetype(c, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _shade(color, factor):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def _box_corners(size):
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    pts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                pts.append({"x": sx * hx, "y": sy * hy, "z": sz * hz})
    return pts


_FACES = [
    (0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4),
    (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5),
]


def _project_world(pts, cam_pos, cam_tgt, fov, aspect, W, H):
    proj = project_points(
        [{"id": p.get("id", "p"), "x": p["x"], "y": p["y"], "z": p["z"]} for p in pts],
        camera_position=tuple(cam_pos), camera_target=tuple(cam_tgt),
        vertical_fov_degrees=fov, aspect_ratio=aspect,
    )
    out = []
    for p, pr in zip(pts, proj, strict=True):
        if not pr.get("visible"):
            out.append(None)
        else:
            out.append((pr["x"] * W, pr["y"] * H, pr.get("depth", 0)))
    return out


_bg_cache: dict = {}


def _graded_background(scene, W, H):
    """Cinematic dark gradient + warm glow (POH-style). Cached per (W,H)."""
    key = (W, H, json.dumps(scene.get("background_gradient", {}), sort_keys=True),
           json.dumps(scene.get("background", [])))
    if key in _bg_cache:
        return _bg_cache[key]
    grad = scene.get("background_gradient")
    base = scene.get("background", [8, 12, 24])
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    if grad:
        top = tuple(grad.get("top", base))
        bottom = tuple(grad.get("bottom", base))
        glow = tuple(grad.get("glow", (228, 90, 23)))
        strength = float(grad.get("glow_strength", 100))
        # vertical gradient
        for y in range(H):
            f = y / max(1, H - 1)
            c = tuple(int(top[i] + (bottom[i] - top[i]) * f) for i in range(3))
            draw.line([(0, y), (W, y)], fill=c)
        # radial warm glow low-center
        gx, gy = W * 0.5, H * 0.72
        max_r = W * 1.1
        steps = 24
        for i in range(steps, 0, -1):
            r = max_r * i / steps
            f = strength * (1.0 - i / steps)
            c = tuple(max(bottom[j], min(255, int(bottom[j] + (glow[j] - bottom[j]) * f / 255.0))) for j in range(3))
            draw.ellipse([gx - r, gy - r * 0.8, gx + r, gy + r * 0.8], fill=c)
    else:
        draw.rectangle([0, 0, W, H], fill=tuple(base))
    _bg_cache[key] = img
    return img


def _draw_glossy_sphere(draw, cx, cy, r, color):
    """Layered radial shading + specular highlight: reads as a glossy 3D ball."""
    r = max(3.0, float(r))
    # dark rim
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_shade(color, 0.55))
    # body gradient: concentric ellipses from dark (bottom-right) to light
    layers = 8
    for i in range(layers, 0, -1):
        f = i / layers
        # sphere luminance: brightest toward upper-left
        shade = 0.62 + 0.55 * (1.0 - f)
        rr = r * f
        offx, offy = -r * 0.14 * (1 - f), -r * 0.14 * (1 - f)
        draw.ellipse([cx + offx - rr, cy + offy - rr, cx + offx + rr, cy + offy + rr],
                     fill=_shade(color, min(1.9, shade)))
    # specular highlight (soft) + hot spot
    hr = r * 0.30
    hx, hy = cx - r * 0.32, cy - r * 0.34
    draw.ellipse([hx - hr, hy - hr * 0.7, hx + hr, hy + hr * 0.5], fill=_shade(color, 2.0))
    sr = r * 0.14
    draw.ellipse([hx - sr, hy - sr, hx + sr, hy + sr], fill=(255, 255, 255))


def _pixel_radius(_spec_r_world, tr, draw_offset_axis, camera, fov, aspect, W, H, cx, cy):
    off = transform_points([draw_offset_axis], translation=tr["position"],
                           rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
    op = _project_world([off], camera["position"], camera["target"], fov, aspect, W, H)[0]
    return max(4.0, abs(op[0] - cx)) if op else 12.0


def _draw_caption(draw, cap, W, H):
    """POH caption template: bold white words, key word yellow, dark plate."""
    text = cap.get("text", "").strip()
    if not text:
        return
    highlight = (cap.get("highlight") or "").strip().lower()
    font = _font(max(28, W // 17), bold=True)  # ~64px at 1080 wide
    # wrap by pixel width
    max_w = W * 0.92
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) > max_w and cur:
            lines.append(cur); cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    lines = lines[:3]
    lh = font.size + 14
    block_h = lh * len(lines) + 28
    base_y = H - block_h - int(H * 0.035)
    plate = [W * 0.04, base_y, W * 0.96, base_y + block_h]
    try:
        draw.rounded_rectangle(plate, radius=18, fill=(5, 5, 8))
    except Exception:
        draw.rectangle(plate, fill=(5, 5, 8))
    y = base_y + 14
    for ln in lines:
        lw = draw.textlength(ln, font=font)
        x = (W - lw) / 2
        if highlight and highlight in ln.lower():
            # find highlighted word span
            low = ln.lower()
            pos = low.find(highlight)
            before = ln[:pos]
            word = ln[pos:pos + len(highlight)]
            after = ln[pos + len(highlight):]
            bx = x
            if before:
                draw.text((bx, y), before, fill=(255, 255, 255), font=font, anchor="lt")
                bx += draw.textlength(before, font=font)
            draw.text((bx, y), word, fill=(255, 210, 63), font=font, anchor="lt")
            bx += draw.textlength(word, font=font)
            if after:
                draw.text((bx, y), after, fill=(255, 255, 255), font=font, anchor="lt")
        else:
            draw.text((x, y), ln, fill=(255, 255, 255), font=font, anchor="lt")
        y += lh


def _draw_callout(draw, callout, anchor_px, W, H):
    """Large uppercase label box + leader line + anchor dot (POH template)."""
    text = str(callout.get("text", "")).upper()
    if not text or anchor_px is None:
        return
    ax, ay = anchor_px
    font = _font(max(24, W // 34), bold=True)  # ~32px at 1080
    tw = draw.textlength(text, font=font)
    pad_x, pad_y = 20, 12
    box_w, box_h = tw + pad_x * 2, font.size + pad_y * 2
    side = str(callout.get("side", "left")).lower()
    margin = W * 0.05
    if side == "right":
        bx = W - margin - box_w
    elif side == "top":
        bx = (W - box_w) / 2
    else:
        bx = margin
    # vertical: keep near anchor height, clamped
    by = min(max(ay - box_h / 2, H * 0.05), H * 0.62)
    if side == "top":
        by = H * 0.06
    edge_x = bx + box_w if side == "left" else bx
    edge_y = by + box_h / 2
    # leader line + dot
    draw.line([(edge_x, edge_y), (ax, ay)], fill=(255, 255, 255), width=max(2, W // 300))
    dr = max(5, W // 150)
    draw.ellipse([ax - dr, ay - dr, ax + dr, ay + dr], fill=(255, 210, 63), outline=(255, 255, 255))
    try:
        draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=12, fill=(10, 10, 16))
        draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=12, outline=(255, 255, 255), width=2)
    except Exception:
        draw.rectangle([bx, by, bx + box_w, by + box_h], fill=(10, 10, 16), outline=(255, 255, 255))
    draw.text((bx + box_w / 2, by + box_h / 2), text, fill=(255, 255, 255),
              font=font, anchor="mm")


def _render_frame(scene, frame_obj_map, camera, W, H, t, caption):
    img = _graded_background(scene, W, H).copy()
    draw = ImageDraw.Draw(img, "RGB")
    fov = float(scene.get("camera", {}).get("vertical_fov_degrees", 50))
    aspect = W / float(H)
    edge = (38, 40, 52)

    # sort drawable objects back-to-front by projected depth (painter)
    drawables = []
    anchors = {}
    for spec in scene["objects"]:
        oid = spec["id"]
        tr = frame_obj_map.get(oid)
        if tr is None or not tr.get("visible", True):
            continue
        size = spec.get("size", [1, 1, 1])
        color = tuple(spec.get("color", [200, 200, 200]))
        otype = spec.get("type", "sphere")
        if otype == "box":
            local = _box_corners(size)
        elif otype == "wave":
            local = [{"x": -size[0] / 2, "y": 0, "z": 0, "id": oid + "_a"},
                     {"x": size[0] / 2, "y": 0, "z": 0, "id": oid + "_b"}]
        elif otype == "line":
            local = [{"x": -size[0] / 2, "y": 0, "z": 0, "id": oid + "_a"},
                     {"x": size[0] / 2, "y": 0, "z": 0, "id": oid + "_b"}]
        else:
            local = [{"x": 0, "y": 0, "z": 0, "id": oid}]
        world = list(transform_points(local, translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"]))
        centre = transform_points([{"x": 0, "y": 0, "z": 0}], translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
        cp = project_points([centre], camera_position=tuple(camera["position"]), camera_target=tuple(camera["target"]), vertical_fov_degrees=fov, aspect_ratio=aspect)
        depth = cp[0].get("depth", 999) if cp else 999
        drawables.append((-depth, spec, tr, world, color))

    drawables.sort(key=lambda d: d[0])
    for _, spec, tr, world, color in drawables:
        oid = spec["id"]
        otype = spec.get("type", "sphere")
        size = spec.get("size", [1, 1, 1])
        proj = _project_world(world, camera["position"], camera["target"], fov, aspect, W, H)
        if otype == "box":
            # painter-sort faces by centroid depth; shade closer = brighter
            faces = []
            for fi, face in enumerate(_FACES):
                poly = [proj[i] for i in face]
                if any(p is None for p in poly):
                    continue
                cx = sum(p[0] for p in poly) / 4
                cy = sum(p[1] for p in poly) / 4
                cz = sum(p[2] for p in poly) / 4
                faces.append((cz, fi, [(p[0], p[1]) for p in poly], (cx, cy)))
            faces.sort(key=lambda f: -f[0])  # far first
            cutaway = bool(spec.get("cutaway"))
            nearest = min(faces, key=lambda f: f[0])[0] if faces else None
            for cz, fi, pts2, (cx, cy) in faces:
                if cutaway and nearest is not None and cz == nearest:
                    # front face: edges only, interior visible (cutaway)
                    draw.polygon(pts2, outline=_shade(color, 1.4), width=max(2, W // 400))
                else:
                    # depth-based shading: nearest brightest
                    span = (max(f[0] for f in faces) - min(f[0] for f in faces)) or 1.0
                    closeness = (max(f[0] for f in faces) - cz) / span
                    shade = 0.55 + 0.65 * closeness
                    draw.polygon(pts2, fill=_shade(color, shade), outline=edge)
            xs = [p[0] for p in proj if p]; ys = [p[1] for p in proj if p]
            if xs and ys:
                anchors[oid] = (sum(xs) / len(xs), sum(ys) / len(ys))
        elif otype == "wave":
            if len(proj) >= 2 and proj[0] is not None and proj[1] is not None:
                (x0, y0, _), (x1, y1, _) = proj[0], proj[1]
                amp = float(size[1]) * 22 * (W / 1080.0)
                wlen = float(size[0]) * 2.2  # waves per unit
                phase = t * 6.0
                n = 42
                px, py = [], []
                for i in range(n + 1):
                    f = i / n
                    xx = x0 + (x1 - x0) * f
                    yy = y0 + (y1 - y0) * f
                    # perpendicular offset
                    dx, dy = x1 - x0, y1 - y0
                    L = math.hypot(dx, dy) or 1.0
                    nx, ny = -dy / L, dx / L
                    s = math.sin(f * math.pi * 2 * wlen + phase) * amp * math.sin(math.pi * f)
                    px.append(xx + nx * s); py.append(yy + ny * s)
                draw.line(list(zip(px, py)), fill=color, width=max(3, W // 240))
                anchors[oid] = ((x0 + x1) / 2, (y0 + y1) / 2)
        elif otype == "line":
            if len(proj) >= 2 and proj[0] is not None and proj[1] is not None:
                draw.line([(proj[0][0], proj[0][1]), (proj[1][0], proj[1][1])], fill=color, width=max(4, W // 160))
                _arrow(draw, proj[0], proj[1], color, W)
                anchors[oid] = ((proj[0][0] + proj[1][0]) / 2, (proj[0][1] + proj[1][1]) / 2)
        elif otype == "disk":
            if proj and proj[0] is not None:
                cx, cy, _ = proj[0]
                r_world = size[0] * tr["scale"][0]
                off = transform_points([{"x": r_world, "y": 0, "z": 0}], translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
                op = _project_world([off], camera["position"], camera["target"], fov, aspect, W, H)[0]
                r_px = max(4.0, abs(op[0] - cx)) if op else 12.0
                # squash by Y rotation so a spinning turntable reads as a disk
                squash = abs(math.cos(math.radians(tr["rotation_degrees"][1]))) * 0.75 + 0.25
                _draw_glossy_sphere(draw, cx, cy, r_px, color)
                # flatten highlight to suggest a flat disk top
                draw.ellipse([cx - r_px * squash, cy - r_px * squash, cx + r_px * squash, cy + r_px * squash],
                             outline=_shade(color, 1.8))
                anchors[oid] = (cx, cy)
        else:  # sphere / point / cylinder -> glossy ball
            if proj and proj[0] is not None:
                cx, cy, _ = proj[0]
                r_world = size[0] * tr["scale"][0]
                r_px = _pixel_radius(r_world, tr, {"x": r_world, "y": 0, "z": 0}, camera, fov, aspect, W, H, cx, cy)
                _draw_glossy_sphere(draw, cx, cy, r_px, color)
                anchors[oid] = (cx, cy)

    # callouts (POH label template) — active by time window
    for co in scene.get("callouts", []):
        if not (float(co.get("start", 0)) <= t < float(co.get("end", 1e9))):
            continue
        oid = co.get("object")
        if oid in anchors:
            _draw_callout(draw, co, anchors[oid], W, H)

    if caption:
        _draw_caption(draw, caption, W, H)
    return img


def _arrow(draw, a, b, color, W):
    ax, ay, _ = a; bx, by, _ = b
    ang = math.atan2(by - ay, bx - ax)
    L = max(10, W // 45)
    for d in (2.6, -2.6):
        ex, ey = bx + L * math.cos(ang + d), by + L * math.sin(ang + d)
        draw.line([(bx, by), (ex, ey)], fill=color, width=max(3, W // 240))


def _parse_srt(path: Path):
    caps = []
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    blocks = text.replace("\r\n", "\n").split("\n\n")
    for b in blocks:
        lines = b.strip().splitlines()
        if len(lines) < 3:
            continue
        timing = lines[1]
        if "-->" not in timing:
            continue
        start_s, end_s = [x.strip() for x in timing.split("-->")]
        def _to_sec(s):
            s = s.replace(",", ".")
            parts = s.split(":")
            if len(parts) == 3:
                h, m, sec = int(parts[0]), int(parts[1]), float(parts[2])
            elif len(parts) == 2:
                h, m, sec = 0, int(parts[0]), float(parts[1])
            else:
                h, m, sec = 0, 0, float(parts[0])
            return h * 3600 + m * 60 + sec
        try:
            caps.append({"start": _to_sec(start_s), "end": _to_sec(end_s), "text": " ".join(lines[2:]).strip()})
        except Exception:
            continue
    return caps


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("scene", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--srt", type=Path, default=None)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--fps", type=int, default=None)
    args = ap.parse_args()

    scene = json.loads(args.scene.read_text())
    W = int(args.width or scene.get("width", 720))
    H = int(args.height or scene.get("height", 1280))
    fps = int(args.fps or scene.get("fps", 30))
    dur = float(scene["duration_seconds"])
    if args.srt:
        captions = _parse_srt(args.srt)
    else:
        captions = scene.get("captions", [])

    timeline = make_motion_timeline(dur, fps, scene["keyframes"], str(scene.get("default_easing", "ease_in_out")))
    cmd = [
        "ffmpeg", "-y", "-f", "image2pipe", "-framerate", str(fps), "-vcodec", "png", "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), "-an",
        str(args.output),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for fr in timeline["frames"]:
            t = fr["time_seconds"]
            omap = {o["id"]: o for o in fr["objects"]}
            cap = None
            for c in captions:
                if c["start"] <= t < c["end"]:
                    cap = c
                    break
            img = _render_frame(scene, omap, fr["camera"], W, H, t, cap)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            proc.stdin.write(buf.getvalue())
    finally:
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="ignore")[-2000:]
        rc = proc.wait()
        if rc != 0:
            print(f"ffmpeg failed rc={rc}\n{err}", file=sys.stderr)
            raise SystemExit(1)
    print(f"Rendered {timeline['frame_count']} frames @ {fps}fps {W}x{H} -> {args.output}")
    print("Manifest: motion is per-frame object transforms (turntable/particles/camera). Not Ken Burns.")


if __name__ == "__main__":
    main()
