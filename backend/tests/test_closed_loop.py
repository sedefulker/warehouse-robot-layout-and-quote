"""Kapalı döngü denetleyicisinin saf hesap kısmı: Gazebo/ROS gerekmeden denenir."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import gazebo_closed_loop_demo as cl  # noqa: E402


def _simulate(start_pose, goal, seconds=120.0, dt=0.05, drift=0.0):
    """Tek tekerlekli (unicycle) modelle denetleyiciyi dener; hedefe ulaşıp ulaşmadığını döndürür."""
    x, y, yaw = start_pose
    for step in range(int(seconds / dt)):
        v, w, dist = cl.compute_cmd((x, y, yaw), goal)
        if dist < cl.GOAL_TOLERANCE:
            return True, step * dt, (x, y)
        yaw += (w + drift) * dt
        x += v * math.cos(yaw) * dt
        y += v * math.sin(yaw) * dt
    return False, seconds, (x, y)


def test_controller_reaches_goals_from_any_heading():
    for yaw in (0.0, math.pi / 2, math.pi, -math.pi / 2, 2.5):
        ok, _, _ = _simulate((18.55, 40.5, yaw), (18.55, 46.0))
        assert ok, f"yaw={yaw} ile hedefe ulaşılamadı"


def test_controller_tolerates_small_heading_drift():
    ok, _, _ = _simulate((10.0, 10.0, 0.0), (15.0, 13.0), drift=0.02)
    assert ok


def test_rotates_in_place_when_goal_is_behind():
    v, w, _ = cl.compute_cmd((0.0, 0.0, 0.0), (-5.0, 0.0))
    assert v == 0.0 and w != 0.0


def test_speed_limits_respected():
    v, w, _ = cl.compute_cmd((0.0, 0.0, 0.0), (100.0, 1.0))
    assert 0.0 <= v <= cl.MAX_LINEAR and abs(w) <= cl.MAX_ANGULAR


def test_odom_to_world_adds_start_pose():
    x, y, yaw = cl.odom_to_world((10.0, 40.0, math.pi / 2), (1.0, 0.0, 0.0))
    assert math.isclose(x, 10.0, abs_tol=1e-9) and math.isclose(y, 41.0, abs_tol=1e-9)
    assert math.isclose(yaw, math.pi / 2, abs_tol=1e-9)


def test_reads_start_pose_and_goals_from_world_file(tmp_path):
    world = tmp_path / "w.world"
    world.write_text(
        '<sdf><world name="w"><model name="r1"><pose>1.5 2.5 0.005 0 0 0.3</pose></model></world></sdf>',
        encoding="utf-8",
    )
    assert cl.read_start_pose(str(world), "r1") == (1.5, 2.5, 0.3)
    assert cl.parse_goals("1,2;3.5,4") == [(1.0, 2.0), (3.5, 4.0)]