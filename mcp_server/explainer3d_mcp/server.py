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


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
