"""MCP helpers for short explainers and reproducible 3D camera maths."""
from __future__ import annotations

import json
import math
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("professor-of-how-skill")
_BEATS = [
    ("hook", 0.10, "Open a truthful curiosity gap with one concrete question."),
    ("model", 0.15, "Name the system and reveal only the parts needed to follow it."),
    ("mechanism", 0.48, "Show causal steps in order; keep this the visual centre."),
    ("check", 0.17, "Make the mechanism testable with a comparison, measurement, or source-backed check."),
    ("payoff", 0.10, "Answer the opening question and give one accurate takeaway."),
]


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def _vec3(value: Any, label: str) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} must contain exactly three numbers")
    return tuple(_finite_number(x, f"{label}[{i}]") for i, x in enumerate(value))  # type: ignore[return-value]


def _allocate_seconds(duration: int) -> list[int]:
    """Largest-remainder allocation; every beat gets >=1 second and totals are exact."""
    raw = [duration * weight for _, weight, _ in _BEATS]
    base = [max(1, math.floor(v)) for v in raw]
    while sum(base) > duration:
        candidates = [i for i, n in enumerate(base) if n > 1]
        if not candidates:
            raise ValueError("duration is too short for five distinct beats")
        i = min(candidates, key=lambda j: raw[j] - math.floor(raw[j]))
        base[i] -= 1
    while sum(base) < duration:
        i = max(range(len(raw)), key=lambda j: raw[j] - math.floor(raw[j]) if base[j] == math.floor(raw[j]) else -1)
        base[i] += 1
    return base


def make_plan(topic: str, audience: str, duration_seconds: int, claims: list[str], language: str = "English") -> dict[str, Any]:
    topic, audience, language = topic.strip(), audience.strip(), language.strip()
    if not topic or len(topic) > 300:
        raise ValueError("topic must be 1–300 characters")
    if not audience or len(audience) > 160:
        raise ValueError("audience must be 1–160 characters")
    if isinstance(duration_seconds, bool) or not isinstance(duration_seconds, int) or not 10 <= duration_seconds <= 180:
        raise ValueError("duration_seconds must be an integer from 10 to 180")
    if not isinstance(claims, list) or len(claims) > 12 or any(not isinstance(c, str) or not c.strip() or len(c) > 500 for c in claims):
        raise ValueError("claims must be up to 12 non-empty strings of at most 500 characters")
    if not language or len(language) > 80:
        raise ValueError("language must be 1–80 characters")
    allocations, beats, cursor = _allocate_seconds(duration_seconds), [], 0
    for (name, _, purpose), length in zip(_BEATS, allocations, strict=True):
        beats.append({"beat": name, "start_seconds": cursor, "end_seconds": cursor + length,
                      "duration_seconds": length, "purpose": purpose})
        cursor += length
    return {
        "topic": topic, "audience": audience, "language": language,
        "duration_seconds": duration_seconds, "beats": beats,
        "claims_as_supplied_not_verified": claims,
        "accuracy_note": "The supplied claims are not fact-checked by this tool. Attach source IDs and verify them before scripting or rendering.",
        "visual_note": "Use motion to reveal cause and effect; label simplifications, assumptions, and not-to-scale views.",
    }


def _normal(v: tuple[float, float, float], label: str) -> tuple[float, float, float]:
    length = math.sqrt(sum(x * x for x in v))
    if length < 1e-12:
        raise ValueError(f"{label} must not be zero")
    return tuple(x / length for x in v)  # type: ignore[return-value]


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def transform_points(points: list[dict[str, Any]], translation=(0, 0, 0), rotation_degrees=(0, 0, 0), scale=(1, 1, 1)) -> list[dict[str, Any]]:
    """Scale, then active X→Y→Z Euler rotations, then translate; right-handed XYZ world."""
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
        y, z = y*cx-z*sx, y*sx+z*cx  # X
        x, z = x*cy+z*sy, -x*sy+z*cy  # then Y
        x, y = x*cz-y*sz, x*sz+y*cz  # then Z (Rz * Ry * Rx)
        out.append({"id": p.get("id", str(i)), "x": x+t[0], "y": y+t[1], "z": z+t[2]})
    return out


def project_points(points: list[dict[str, Any]], camera_position=(0, 0, 5), camera_target=(0, 0, 0), vertical_fov_degrees: float = 50, aspect_ratio: float = 16/9, near_plane: float = 0.01) -> list[dict[str, Any]]:
    """Perspective-project world XYZ points to normalized top-left-origin screen coordinates."""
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


@mcp.tool()
def make_explainer_plan(topic: str, audience: str, duration_seconds: int, claims: list[str], language: str = "English") -> str:
    """Create a timed five-beat outline from supplied claims; does not fact-check them."""
    return json.dumps(make_plan(topic, audience, duration_seconds, claims, language), ensure_ascii=False, indent=2)


@mcp.tool()
def transform_3d_points(points: list[dict[str, Any]], translation: list[float] = [0,0,0], rotation_degrees: list[float] = [0,0,0], scale: list[float] = [1,1,1]) -> str:
    """Scale points, rotate about X then Y then Z, and translate in a right-handed XYZ world."""
    return json.dumps(transform_points(points, translation, rotation_degrees, scale), ensure_ascii=False, indent=2)


@mcp.tool()
def project_3d_points(points: list[dict[str, Any]], camera_position: list[float] = [0,0,5], camera_target: list[float] = [0,0,0], vertical_fov_degrees: float = 50, aspect_ratio: float = 1.7777777778, near_plane: float = 0.01) -> str:
    """Project world XYZ points through a perspective camera to normalized screen coordinates."""
    return json.dumps(project_points(points, camera_position, camera_target, vertical_fov_degrees, aspect_ratio, near_plane), ensure_ascii=False, indent=2)



# ---- Motion timeline tools (v1.2.0: frame-accurate 3D motion, not slideshow) ----

_EASINGS = ("linear", "ease_in_out", "ease_out", "smoothstep")


def _ease(t: float, easing: str) -> float:
    if easing == "linear":
        return t
    if easing == "smoothstep":
        return t * t * (3.0 - 2.0 * t)
    if easing == "ease_in_out":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    # ease_out
    return 1.0 - (1.0 - t) * (1.0 - t)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_vec3(a, b, t):
    return [_lerp(a[i], b[i], t) for i in range(3)]


def _validate_transform(obj: dict, label: str) -> dict:
    if not isinstance(obj, dict):
        raise ValueError(f"{label} must be an object")
    oid = obj.get("id")
    if not isinstance(oid, str) or not oid.strip() or len(oid) > 60:
        raise ValueError(f"{label}.id must be 1-60 characters")
    pos = _vec3(obj.get("position", [0, 0, 0]), f"{label}.position")
    rot = _vec3(obj.get("rotation_degrees", [0, 0, 0]), f"{label}.rotation_degrees")
    scale = _vec3(obj.get("scale", [1, 1, 1]), f"{label}.scale")
    visible = obj.get("visible", True)
    if not isinstance(visible, bool):
        raise ValueError(f"{label}.visible must be a boolean")
    return {"id": oid.strip(), "position": list(pos), "rotation_degrees": list(rot), "scale": list(scale), "visible": visible}


def make_motion_timeline(duration_seconds: float, fps: int, keyframes: list[dict[str, Any]], default_easing: str = "ease_in_out") -> dict[str, Any]:
    """Interpolate keyframe object/camera transforms into per-frame transforms.

    keyframes: 2-24 items {time_seconds, objects:[{id,position,rotation_degrees,scale,visible}], camera:{position,target}}
    Object ids must be consistent between first and last keyframe (middle keyframes may omit objects to hold value).
    Returns deterministic frame list usable by scripts/render_3d.py.
    """
    dur = _finite_number(duration_seconds, "duration_seconds")
    if dur < 1 or dur > 180:
        raise ValueError("duration_seconds must be between 1 and 180")
    if isinstance(fps, bool) or not isinstance(fps, int) or not 12 <= fps <= 60:
        raise ValueError("fps must be an integer from 12 to 60")
    if default_easing not in _EASINGS:
        raise ValueError(f"default_easing must be one of {_EASINGS}")
    if not isinstance(keyframes, list) or not 2 <= len(keyframes) <= 24:
        raise ValueError("keyframes must contain 2 to 24 entries")
    total_frames = int(round(dur * fps))
    if total_frames < 1 or total_frames > 5400:
        raise ValueError("frame count must be between 1 and 5400")
    # validate / normalize keyframes
    norm = []
    for i, kf in enumerate(keyframes):
        if not isinstance(kf, dict):
            raise ValueError(f"keyframes[{i}] must be an object")
        t = _finite_number(kf.get("time_seconds"), f"keyframes[{i}].time_seconds")
        if t < 0 or t > dur + 1e-9:
            raise ValueError(f"keyframes[{i}].time_seconds must be within duration")
        objs = kf.get("objects", [])
        if not isinstance(objs, list) or len(objs) > 64:
            raise ValueError(f"keyframes[{i}].objects must be a list of at most 64 objects")
        objs_n = [_validate_transform(o, f"keyframes[{i}].objects[{j}]") for j, o in enumerate(objs)]
        ids = [o["id"] for o in objs_n]
        if len(set(ids)) != len(ids):
            raise ValueError(f"keyframes[{i}].objects has duplicate ids")
        cam = kf.get("camera", {})
        if not isinstance(cam, dict):
            raise ValueError(f"keyframes[{i}].camera must be an object")
        cam_b = cam.get("position", [0, 0, 5])
        cam_t = cam.get("target", [0, 0, 0])
        easing = kf.get("easing", default_easing)
        if easing not in _EASINGS:
            raise ValueError(f"keyframes[{i}].easing must be one of {_EASINGS}")
        norm.append({"time_seconds": t, "objects": objs_n, "camera": {"position": list(_vec3(cam_b, f"keyframes[{i}].camera.position")), "target": list(_vec3(cam_t, f"keyframes[{i}].camera.target"))}, "easing": easing})
    norm.sort(key=lambda k: k["time_seconds"])
    # first and last must share object id sets
    first_ids = {o["id"] for o in norm[0]["objects"]}
    last_ids = {o["id"] for o in norm[-1]["objects"]}
    if first_ids != last_ids:
        raise ValueError("first and last keyframes must define the same object ids")
    # reject duplicate times
    for a, b in zip(norm, norm[1:]):
        if abs(b["time_seconds"] - a["time_seconds"]) < 1e-9:
            raise ValueError("keyframe times must be distinct")
    frames = []
    for fi in range(total_frames):
        t = (fi / fps) if fps else 0.0
        # find surrounding keyframes
        if t <= norm[0]["time_seconds"]:
            a = b = norm[0]; u = 0.0
        elif t >= norm[-1]["time_seconds"]:
            a = b = norm[-1]; u = 0.0
        else:
            a = b = None
            for k in range(len(norm) - 1):
                if norm[k]["time_seconds"] <= t <= norm[k + 1]["time_seconds"]:
                    a, b = norm[k], norm[k + 1]
                    seg = b["time_seconds"] - a["time_seconds"]
                    u = (t - a["time_seconds"]) / seg if seg > 0 else 0.0
                    u = _ease(min(1.0, max(0.0, u)), (a.get("easing", default_easing)))
                    break
        amap = {o["id"]: o for o in a["objects"]}
        bmap = {o["id"]: o for o in b["objects"]}
        objs_out = []
        for oid in sorted(first_ids):
            oa = amap.get(oid)
            ob = bmap.get(oid, oa) if bmap else oa
            # if middle keyframe omits, hold last known: search backwards
            if oa is None:
                # find most recent earlier keyframe with this id
                for k in range(len(norm)):
                    if t >= norm[k]["time_seconds"]:
                        m = {o["id"]: o for o in norm[k]["objects"]}
                        if oid in m:
                            oa = m[oid]
                if oa is None:
                    oa = bmap[oid]
            if ob is None:
                ob = oa
            if a is b:
                objs_out.append(dict(oa))
            else:
                objs_out.append({
                    "id": oid,
                    "position": _lerp_vec3(oa["position"], ob["position"], u),
                    "rotation_degrees": _lerp_vec3(oa["rotation_degrees"], ob["rotation_degrees"], u),
                    "scale": _lerp_vec3(oa["scale"], ob["scale"], u),
                    "visible": bool(ob["visible"]) if u >= 1.0 else bool(oa["visible"]),
                })
        cam_out = {
            "position": _lerp_vec3(a["camera"]["position"], b["camera"]["position"], u),
            "target": _lerp_vec3(a["camera"]["target"], b["camera"]["target"], u),
        }
        frames.append({"frame": fi, "time_seconds": round(t, 6), "objects": objs_out, "camera": cam_out})
    return {
        "duration_seconds": dur, "fps": fps, "frame_count": total_frames,
        "default_easing": default_easing,
        "frames": frames,
        "motion_note": "Per-frame object transforms with easing. Use with scripts/render_3d.py for true 3D motion (turntable rotation, particle flow, camera orbit). Ken Burns/zoompan on stills is not motion and must not be used for mechanism beats.",
    }


def make_frame_manifest(scene: dict[str, Any], fps: int = 30) -> dict[str, Any]:
    """Build a frame manifest: motion timeline + projected screen coords per frame.

    scene: {duration_seconds, keyframes, camera:{vertical_fov_degrees, aspect_ratio}, width, height}
    """
    if not isinstance(scene, dict):
        raise ValueError("scene must be an object")
    dur = scene.get("duration_seconds")
    kfs = scene.get("keyframes")
    if dur is None or kfs is None:
        raise ValueError("scene must contain duration_seconds and keyframes")
    timeline = make_motion_timeline(float(dur), fps, kfs, str(scene.get("default_easing", "ease_in_out")))
    cam_cfg = scene.get("camera", {}) if isinstance(scene.get("camera", {}), dict) else {}
    fov = float(cam_cfg.get("vertical_fov_degrees", 50))
    aspect = float(cam_cfg.get("aspect_ratio", 9/16))
    manifest_frames = []
    for fr in timeline["frames"]:
        points = [{"id": o["id"], "x": o["position"][0], "y": o["position"][1], "z": o["position"][2]} for o in fr["objects"] if o.get("visible", True)]
        projected = project_points(points, camera_position=tuple(fr["camera"]["position"]), camera_target=tuple(fr["camera"]["target"]), vertical_fov_degrees=fov, aspect_ratio=aspect)
        manifest_frames.append({"frame": fr["frame"], "time_seconds": fr["time_seconds"], "objects": fr["objects"], "camera": fr["camera"], "screen": projected})
    return {
        "duration_seconds": timeline["duration_seconds"], "fps": fps,
        "frame_count": timeline["frame_count"],
        "convention": "Right-handed XYZ, Y-up. Screen x/y use top-left origin, y-down. World units arbitrary unless stated.",
        "frames": manifest_frames,
    }


@mcp.tool()
def make_motion_timeline_tool(duration_seconds: float, fps: int, keyframes: list[dict[str, Any]], default_easing: str = "ease_in_out") -> str:
    """Create per-frame object/camera transforms by interpolating keyframes with easing."""
    return json.dumps(make_motion_timeline(duration_seconds, fps, keyframes, default_easing), ensure_ascii=False, indent=2)


@mcp.tool()
def make_frame_manifest_tool(scene: dict[str, Any], fps: int = 30) -> str:
    """Create a frame-accurate manifest: motion timeline + projected screen coordinates per frame."""
    return json.dumps(make_frame_manifest(scene, fps), ensure_ascii=False, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
