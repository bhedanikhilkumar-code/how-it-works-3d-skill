#!/usr/bin/env python3
"""Frame-accurate 3D explainer renderer (v1.2.0).

Renders per-frame 3D object transforms (NOT Ken Burns / zoompan on stills) using
only the standard library + Pillow. Meant for CPU-only machines: no GPU, no
Blender, no three.js download. Objects are true 3D primitives projected with
the same right-handed Y-up perspective maths as the MCP tools
(transform_3d_points / project_3d_points).

Scene JSON format (see examples/microwave-scene.json):
{
  "title": "...",
  "width": 720, "height": 1280, "fps": 30, "duration_seconds": 24,
  "background": [8, 12, 24],
  "camera": {"vertical_fov_degrees": 50, "aspect_ratio": 0.5625},
  "objects": [
    {"id": "oven", "type": "box", "size": [3.4, 2.8, 2.8], "color": [60,70,100], "label": "cavity"}
  ],
  "keyframes": [
    {"time_seconds": 0, "objects": [{"id": "oven", "position": [0,0,0], "rotation_degrees": [0,25,0], "scale": [1,1,1]}],
     "camera": {"position": [0, 1.2, 7], "target": [0, 0, 0]}},
    {"time_seconds": 24, "objects": [...], "camera": {...}}
  ],
  "captions": [{"start": 0, "end": 4, "text": "..."}]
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


def _render_frame(scene, frame_obj_map, camera, W, H, t, caption_text):
    bg = scene.get("background", [8, 12, 24])
    img = Image.new("RGB", (W, H), tuple(bg))
    draw = ImageDraw.Draw(img, "RGB")
    fov = float(scene.get("camera", {}).get("vertical_fov_degrees", 50))
    aspect = W / float(H)
    # stable bg grid
    grid_color = _shade(bg, 1.25)
    for gy in range(0, H, max(32, H // 20)):
        draw.line([(0, gy), (W, gy)], fill=grid_color, width=1)

    # sort drawable objects back-to-front by projected depth (painter)
    drawables = []
    for spec in scene["objects"]:
        oid = spec["id"]
        tr = frame_obj_map.get(oid)
        if tr is None or not tr.get("visible", True):
            continue
        size = spec.get("size", [1, 1, 1])
        color = tuple(spec.get("color", [200, 200, 200]))
        otype = spec.get("type", "sphere")
        # local geometry points
        if otype == "box":
            local = _box_corners(size)
        elif otype in ("sphere", "point", "cylinder", "disk"):
            local = [{"x": 0, "y": 0, "z": 0, "id": oid}]
        elif otype == "line":
            # line endpoints along local X
            local = [{"x": -size[0] / 2, "y": 0, "z": 0, "id": oid + "_a"}, {"x": size[0] / 2, "y": 0, "z": 0, "id": oid + "_b"}]
        else:
            local = [{"x": 0, "y": 0, "z": 0, "id": oid}]
        world = list(transform_points(local, translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"]))
        # depth sort key: centre depth
        centre = transform_points([{"x": 0, "y": 0, "z": 0}], translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
        cp = project_points([centre], camera_position=tuple(camera["position"]), camera_target=tuple(camera["target"]), vertical_fov_degrees=fov, aspect_ratio=aspect)
        depth = cp[0].get("depth", 999) if cp else 999
        drawables.append((-depth, spec, tr, world, color))

    drawables.sort(key=lambda d: d[0])
    for _, spec, tr, world, color in drawables:
        otype = spec.get("type", "sphere")
        # project world pts
        proj = _project_world(world, camera["position"], camera["target"], fov, aspect, W, H)
        if otype == "box":
            # draw faces back-to-front (approx: draw all, outline)
            for face in _FACES:
                poly = [proj[i] for i in face]
                if any(p is None for p in poly):
                    continue
                pts2 = [(p[0], p[1]) for p in poly]
                # fake facing: alternate shade by face index
                idx = _FACES.index(face)
                shade = 0.55 + 0.45 * (idx % 4) / 3.0
                draw.polygon(pts2, fill=_shade(color, shade), outline=(255, 255, 255))
            cx, cy, _ = proj[0] if proj[0] else (W / 2, H / 2, 0)
            # label at centre-ish (average)
            xs = [p[0] for p in proj if p]; ys = [p[1] for p in proj if p]
            if xs and ys:
                lx, ly = sum(xs) / len(xs), sum(ys) / len(ys)
                label = spec.get("label", spec["id"])
                f = _font(max(12, W // 40))
                draw.text((lx, ly), label, fill=(255, 255, 255), font=f, anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
        elif otype == "line":
            if len(proj) >= 2 and proj[0] is not None and proj[1] is not None:
                draw.line([(proj[0][0], proj[0][1]), (proj[1][0], proj[1][1])], fill=color, width=max(3, W // 180))
                # arrow head
                _arrow(draw, proj[0], proj[1], color, W)
        elif otype == "disk":
            if proj and proj[0] is not None:
                cx, cy, _ = proj[0]
                r_world = spec.get("size", [1, 1, 1])[0] * tr["scale"][0]
                # crude pixel radius: world->pixel via projection of centre + offset
                off = transform_points([{"x": r_world, "y": 0, "z": 0}], translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
                op = _project_world([off], camera["position"], camera["target"], fov, aspect, W, H)[0]
                r_px = abs(op[0] - cx) if op else 20
                draw.ellipse([cx - r_px, cy - r_px, cx + r_px, cy + r_px], fill=color, outline=(255, 255, 255))
        else:  # sphere / point / cylinder rendered as shaded disk
            if proj and proj[0] is not None:
                cx, cy, _ = proj[0]
                r_world = spec.get("size", [0.4, 0.4, 0.4])[0] * tr["scale"][0]
                off = transform_points([{"x": r_world, "y": 0, "z": 0}], translation=tr["position"], rotation_degrees=tr["rotation_degrees"], scale=tr["scale"])[0]
                op = _project_world([off], camera["position"], camera["target"], fov, aspect, W, H)[0]
                r_px = max(4, abs(op[0] - cx) if op else 12)
                draw.ellipse([cx - r_px, cy - r_px, cx + r_px, cy + r_px], fill=color, outline=(255, 255, 255))
                # highlight
                hr = r_px * 0.45
                draw.ellipse([cx - hr, cy - hr * 1.4, cx + hr * 0.2, cy - hr * 0.2], fill=_shade(color, 1.6))
                label = spec.get("label")
                if label:
                    f = _font(max(11, W // 48))
                    draw.text((cx, cy - r_px - 14), label, fill=(255, 255, 255), font=f, anchor="mb", stroke_width=2, stroke_fill=(0, 0, 0))

    # caption bar
    if caption_text:
        font = _font(max(16, W // 28), bold=True)
        # wrap
        words = caption_text.split()
        lines, cur = [], ""
        for w in words:
            test = (cur + " " + w).strip()
            # approx width
            if len(test) > 34 and cur:
                lines.append(cur); cur = w
            else:
                cur = test
        if cur:
            lines.append(cur)
        bar_h = max(90, H // 10)
        draw.rectangle([0, H - bar_h, W, H], fill=(0, 0, 0))
        y = H - bar_h + 10
        for ln in lines[:3]:
            draw.text((W / 2, y), ln, fill=(255, 255, 255), font=font, anchor="mt", stroke_width=2, stroke_fill=(0, 0, 0))
            y += font.size + 6
    return img


def _arrow(draw, a, b, color, W):
    ax, ay, _ = a; bx, by, _ = b
    ang = math.atan2(by - ay, bx - ax)
    L = max(10, W // 45)
    for d in (2.6, -2.6):
        ex, ey = bx + L * math.cos(ang + d), by + L * math.sin(ang + d)
        draw.line([(bx, by), (ex, ey)], fill=color, width=3)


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
            # HH:MM:SS,mmm or MM:SS.mmm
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
    # ffmpeg video-only encode from PNG pipe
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
            cap = ""
            for c in captions:
                if c["start"] <= t < c["end"]:
                    cap = c["text"]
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
