import pytest

from explainer3d_mcp.server import make_plan, project_points, transform_points


def test_plan_has_exact_duration_and_unverified_claim_note():
    plan = make_plan("How a pump moves water", "new learners", 37, ["Supplied claim"])
    assert sum(beat["duration_seconds"] for beat in plan["beats"]) == 37
    assert plan["beats"][0]["beat"] == "hook" and plan["beats"][-1]["beat"] == "payoff"
    assert plan["claims_as_supplied_not_verified"] == ["Supplied claim"]
    assert plan["accuracy_note"].startswith("The supplied claims are not fact-checked")


@pytest.mark.parametrize("duration", [9, 181, True])
def test_plan_rejects_invalid_duration(duration):
    with pytest.raises(ValueError, match="duration_seconds"):
        make_plan("Topic", "audience", duration, [])


def test_plan_rejects_empty_or_oversized_claims():
    with pytest.raises(ValueError, match="claims"):
        make_plan("Topic", "audience", 30, [" "])
    with pytest.raises(ValueError, match="claims"):
        make_plan("Topic", "audience", 30, ["x" * 501])


def test_transform_applies_scale_rotate_then_translate():
    result = transform_points([{"id": "p", "x": 1, "y": 0, "z": 0}], translation=[2,3,4], rotation_degrees=[0,0,90], scale=[2,1,1])[0]
    assert result["id"] == "p"
    assert result["x"] == pytest.approx(2)
    assert result["y"] == pytest.approx(5)
    assert result["z"] == pytest.approx(4)


def test_project_center_and_horizontal_offset():
    result = project_points([{"id":"center","x":0,"y":0,"z":0},{"id":"right","x":1,"y":0,"z":0}], camera_position=[0,0,5], camera_target=[0,0,0], vertical_fov_degrees=90, aspect_ratio=1)
    assert result[0]["visible"] is True
    assert result[0]["x"] == pytest.approx(0.5) and result[0]["y"] == pytest.approx(0.5)
    assert result[1]["x"] > result[0]["x"]


def test_project_marks_behind_and_offscreen_points():
    result = project_points([{"id":"behind","x":0,"y":0,"z":6},{"id":"far_right","x":100,"y":0,"z":0}], camera_position=[0,0,5], camera_target=[0,0,0], vertical_fov_degrees=60, aspect_ratio=1)
    assert result[0]["visible"] is False and result[0]["reason"] == "behind_or_too_near"
    assert result[1]["visible"] is False and result[1]["x"] > 1


def test_rejects_bad_vector_and_point_count():
    with pytest.raises(ValueError, match="exactly three"):
        transform_points([], translation=[1,2])
    with pytest.raises(ValueError, match="500"):
        project_points([{"x":0,"y":0,"z":0}] * 501)


def test_vertical_camera_uses_fallback_up_vector():
    result = project_points([{"x":0,"y":0,"z":0}], camera_position=[0,5,0], camera_target=[0,0,0])
    assert result[0]["visible"] is True

def test_motion_timeline_interpolates_midpoint_with_linear_easing():
    from explainer3d_mcp.server import make_motion_timeline
    kfs = [
        {"time_seconds": 0, "objects": [{"id": "plate", "position": [-1, 0, 0], "rotation_degrees": [0, 0, 0], "scale": [1, 1, 1]}], "camera": {"position": [0, 0, 5], "target": [0, 0, 0]}, "easing": "linear"},
        {"time_seconds": 2, "objects": [{"id": "plate", "position": [1, 0, 0], "rotation_degrees": [0, 180, 0], "scale": [1, 1, 1]}], "camera": {"position": [0, 0, 5], "target": [0, 0, 0]}},
    ]
    tl = make_motion_timeline(2.0, 12, kfs, "linear")
    assert tl["frame_count"] == 24
    mid = tl["frames"][12]
    assert mid["time_seconds"] == pytest.approx(1.0)
    obj = [o for o in mid["objects"] if o["id"] == "plate"][0]
    assert obj["position"][0] == pytest.approx(0.0)
    assert obj["rotation_degrees"][1] == pytest.approx(90.0)


def test_motion_timeline_rejects_mismatched_ids_and_bad_fps():
    from explainer3d_mcp.server import make_motion_timeline
    with pytest.raises(ValueError, match="same object ids"):
        make_motion_timeline(2, 12, [
            {"time_seconds": 0, "objects": [{"id": "a"}], "camera": {}},
            {"time_seconds": 2, "objects": [{"id": "b"}], "camera": {}},
        ])
    with pytest.raises(ValueError, match="fps"):
        make_motion_timeline(2, 99, [
            {"time_seconds": 0, "objects": [{"id": "a"}], "camera": {}},
            {"time_seconds": 2, "objects": [{"id": "a"}], "camera": {}},
        ])


def test_frame_manifest_projects_screen_coords():
    from explainer3d_mcp.server import make_frame_manifest
    scene = {
        "duration_seconds": 1.0,
        "keyframes": [
            {"time_seconds": 0, "objects": [{"id": "c", "position": [0, 0, 0]}], "camera": {"position": [0, 0, 5], "target": [0, 0, 0]}},
            {"time_seconds": 1, "objects": [{"id": "c", "position": [1, 0, 0]}], "camera": {"position": [0, 0, 5], "target": [0, 0, 0]}},
        ],
        "camera": {"vertical_fov_degrees": 90, "aspect_ratio": 1.0},
        "width": 100, "height": 100,
    }
    m = make_frame_manifest(scene, fps=12)
    assert m["frame_count"] == 12
    f0 = m["frames"][0]["screen"][0]
    assert f0["visible"] is True and f0["x"] == pytest.approx(0.5)
    flast = m["frames"][-1]["screen"][0]
    assert flast["x"] > 0.5
