"""Open-RMF harita üreticisi ve köprü yol izleyicisi: ROS gerekmeden denenir."""
import math
import sys
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "rmf"))

import make_rmf_map as mm  # noqa: E402
import rmf_gz_bridge as br  # noqa: E402

WORLD = """<sdf version="1.9"><world name="w">
<model name="rack"><static>true</static><pose>10 5 1 0 0 0</pose><link name="l">
<collision name="c"><geometry><box><size>2 4 2</size></box></geometry></collision></link></model>
<model name="floor_mark"><static>true</static><pose>0 0 0 0 0 0</pose><link name="l">
<visual name="v"><geometry><box><size>5 5 0.005</size></box></geometry></visual></link></model>
<model name="r1"><pose>1 1 0.005 0 0 0</pose></model>
</world></sdf>"""

TOPO = {
    "nodes": [
        {"id": "N_CHG", "x": 3.0, "y": 1.0},
        {"id": "N_A", "x": 6.0, "y": 1.0},
        {"id": "N_B", "x": 10.0, "y": 5.0},   # rafın içinde
        {"id": "N_C", "x": 14.0, "y": 5.0},   # rafın arkasında, yalnız raftan geçen yolla bağlı
    ],
    "edges": [
        {"from": "N_CHG", "to": "N_A"},
        {"from": "N_A", "to": "N_B"},
        {"from": "N_A", "to": "N_C"},
    ],
}


def test_map_generator_drops_blocked_and_unreachable(tmp_path):
    world = tmp_path / "w.world"
    world.write_text(WORLD, encoding="utf-8")
    building, report, _ = mm.build(TOPO, str(world), ["r1"], 0.55)
    names = [v[3] for v in building["levels"]["L1"]["vertices"]]
    assert "N_B" not in names, "rafın içindeki nokta çıkarılmalı"
    assert "N_C" not in names, "raftan geçmeden ulaşılamayan nokta çıkarılmalı"
    assert "r1_charger" in names and "N_CHG" in names and "N_A" in names
    assert any("N_B" in line for line in report)
    assert building["coordinate_system"] == "cartesian_meters"
    # yaml olarak geri okunabilir ve yol indeksleri geçerli
    loaded = yaml.safe_load(yaml.safe_dump(building))
    n = len(loaded["levels"]["L1"]["vertices"])
    assert all(0 <= a < n and 0 <= b < n for a, b, _ in loaded["levels"]["L1"]["lanes"])


def test_fleet_config_lists_robots_and_chargers():
    cfg = mm.fleet_config(["a", "b"])
    assert cfg["rmf_fleet"]["robots"]["a"]["charger"] == "a_charger"
    assert cfg["rmf_fleet"]["reversible"] is False


def _drive(runner, pose, seconds=120.0, dt=0.05):
    x, y, yaw = pose
    for _ in range(int(seconds / dt)):
        v, w = runner.step((x, y, yaw))
        if not runner.moving:
            return True, (x, y)
        yaw += w * dt
        x += v * math.cos(yaw) * dt
        y += v * math.sin(yaw) * dt
    return False, (x, y)


def test_runner_follows_multi_waypoint_path_and_goes_idle():
    r = br.RobotRunner("r1")
    r.set_path("7", [(0.0, 0.0), (0.0, 5.0), (3.0, 5.0)], (0.0, 0.0, 0.0))
    assert r.moving and r.task_id == "7" and len(r.waypoints) == 2  # ilk nokta (kendisi) atlanır
    ok, (x, y) = _drive(r, (0.0, 0.0, 0.0))
    assert ok and math.dist((x, y), (3.0, 5.0)) < 0.3
    assert not r.moving


def test_runner_stop_request_is_idle_immediately():
    r = br.RobotRunner("r1")
    r.set_path("9", [(2.0, 2.0), (2.0, 2.0)], (2.0, 2.0, 0.0))
    assert not r.moving and r.task_id == "9"
    assert r.step((2.0, 2.0, 0.0)) == (0.0, 0.0)


def test_nudge_moves_point_away_from_rack_edge():
    """Raf kenarına 0.75 m yakın nokta, dönüş payı için 1.0 m'ye kaydırılır."""
    from make_rmf_map import blocked_by, nudge, CLEARANCE_M

    rack = [("zone_storage_034", 22.0, 25.0, 2.0, 48.0)]  # x: 21..23
    assert blocked_by(20.25, 25.0, rack, CLEARANCE_M) is not None
    moved = nudge(20.25, 25.0, rack, CLEARANCE_M + 0.1)
    assert moved is not None
    assert blocked_by(moved[0], moved[1], rack, CLEARANCE_M) is None
    assert moved[0] <= 20.05


def test_world_name_and_yaw(tmp_path):
    import math
    from rmf_gz_bridge import quat_to_yaw, read_world_name

    world = tmp_path / "w.world"
    world.write_text('<sdf version="1.9"><world name="depo_x"></world></sdf>', encoding="utf-8")
    assert read_world_name(str(world)) == "depo_x"
    assert abs(quat_to_yaw(0, 0, 0, 1)) < 1e-9
    assert abs(quat_to_yaw(0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)) - math.pi / 2) < 1e-9


def test_match_poses_tracks_robots_without_names():
    from rmf_gz_bridge import match_poses

    last = {"a": (10.0, 40.0, 0.0), "b": (13.0, 40.0, 0.0)}
    # sıra karışık, araya bir bağlantı (link) konumu girmiş
    poses = [(13.05, 40.02, 0.1), (0.0, 0.0, 0.0), (10.02, 40.0, 0.2)]
    out = match_poses(last, poses)
    assert out["a"] == poses[2] and out["b"] == poses[0]
    # çok uzaklaşan (gate dışı) konum eşleşmez
    assert match_poses({"a": (10.0, 40.0, 0.0)}, [(15.0, 40.0, 0.0)]) == {}


def test_fleet_footprint_covers_heavy_robot():
    """Open-RMF'e verilen robot yarıçapı, ağır robotun dönüş yarıçapından (~0.74 m) küçük olamaz."""
    from make_rmf_map import fleet_config

    prof = fleet_config(["a"])["rmf_fleet"]["profile"]
    assert prof["footprint"] >= 0.74
    assert prof["vicinity"] > prof["footprint"]


def test_pick_robots_chooses_robots_nearest_exit(tmp_path):
    from make_rmf_map import pick_robots

    def model(name, x, y):
        return f'<model name="{name}"><pose>{x} {y} 0 0 0 0</pose></model>'

    world = tmp_path / "w.world"
    world.write_text(
        "<sdf><world name='w'>"
        + model("tusmec_light_01", 10.75, 40.5) + model("tusmec_light_03", 15.95, 40.5)
        + model("tusmec_heavy_24", 18.55, 40.5) + model("tusmec_heavy_25", 10.75, 42.1)
        + "</world></sdf>",
        encoding="utf-8",
    )
    assert pick_robots(str(world), (20.0, 44.5)) == ["tusmec_heavy_24", "tusmec_light_03"]


def test_final_yaw_is_aligned_in_place_then_idle():
    r = br.RobotRunner("r1")
    r.set_path("1", [(0.0, 0.0), (3.0, 0.0)], (0.0, 0.0, 0.0), final_yaw=math.pi / 2)
    pose = [0.0, 0.0, 0.0]
    for _ in range(2000):
        v, w = r.step(tuple(pose))
        pose[2] = math.atan2(math.sin(pose[2] + w * 0.05), math.cos(pose[2] + w * 0.05))
        pose[0] += v * math.cos(pose[2]) * 0.05
        pose[1] += v * math.sin(pose[2]) * 0.05
        if not r.moving:
            break
    assert not r.moving
    assert abs(pose[2] - math.pi / 2) < br.YAW_TOLERANCE + 0.05
    assert math.dist(pose[:2], (3.0, 0.0)) < 0.3


def test_stop_request_does_not_trigger_alignment():
    r = br.RobotRunner("r1")
    r.set_path("2", [(2.0, 2.0)], (2.0, 2.0, 0.0), final_yaw=1.5)
    assert not r.moving


def test_alignment_gives_up_after_timeout():
    r = br.RobotRunner("r1")
    r.set_path("3", [(1.0, 0.0)], (0.0, 0.0, 0.0), final_yaw=3.0)
    for _ in range(int(br.ALIGN_TIMEOUT_S * br.CONTROL_HZ) + 400):
        r.step((1.0, 0.0, 0.0))      # robot hiç dönmüyor (takılı)
        if not r.moving:
            break
    assert not r.moving


def test_safety_factor_stops_for_robot_ahead_only():
    me = (0.0, 0.0, 0.0)                                 # +x yönüne bakıyor
    L, H = br.LIGHT_RADIUS, br.HEAVY_RADIUS
    assert br.safety_factor(me, L, [(1.2, 0.0, H)]) == 0.0      # temas mesafesinde, önde
    assert br.safety_factor(me, L, [(6.0, 0.0, H)]) == 1.0      # uzak
    assert 0.0 < br.safety_factor(me, L, [(2.0, 0.0, H)]) < 1.0  # yavaşlama bandı
    assert br.safety_factor(me, L, [(-1.3, 0.0, H)]) == 1.0     # arkada, engel değil
    assert br.safety_factor(me, L, [(0.0, 2.5, H)]) == 1.0      # yanda, değme mesafesinde değil
    assert br.safety_factor(me, L, []) == 1.0


def test_safety_distance_depends_on_robot_sizes():
    """Park etmiş ağır robotun 1.83 m yanından hafif robot geçebilmeli (şarj yolu geometrisi)."""
    me = (0.0, 0.0, 0.0)
    L, H = br.LIGHT_RADIUS, br.HEAVY_RADIUS
    assert br.safety_factor(me, L, [(1.3, 1.3, H)]) > 0.0      # d=1.84: serbest ya da yavaş, durmaz
    assert br.safety_factor(me, H, [(1.5, 0.0, H)]) == 0.0     # iki ağır robot 1.5 m'de dur


def test_patient_robot_creeps_but_never_touches():
    me = (0.0, 0.0, 0.0)
    L, H = br.LIGHT_RADIUS, br.HEAVY_RADIUS
    other = [(1.4, 0.0, H)]                                    # stop=1.46: normalde durur
    assert br.safety_factor(me, L, other) == 0.0
    f = br.safety_factor(me, L, other, patient=True)
    assert 0.0 < f <= br.CREEP_FACTOR                          # sabırlıysa sürünür
    assert br.safety_factor(me, L, [(L + H, 0.0, H)], patient=True) == 0.0   # değme mesafesinde yine durur


def test_safety_brake_scales_speed_and_counts_blocked_ticks():
    r = br.RobotRunner("r1")
    r.set_path("4", [(0.0, 0.0), (10.0, 0.0)], (0.0, 0.0, 0.0))
    v, _ = r.step((0.0, 0.0, 0.0), safety=0.0)
    assert v == 0.0 and r.blocked_ticks == 1 and r.moving
    v2, _ = r.step((0.0, 0.0, 0.0), safety=1.0)
    assert v2 > 0 and r.blocked_ticks == 0


def test_charger_stop_uses_start_yaw_not_rmf_yaw():
    """Köprüdeki kural: son nokta başlangıç konumuna yakınsa yönelim başlangıçtaki yön olur (kodda on_path)."""
    src = (SCRIPTS / "rmf" / "rmf_gz_bridge.py").read_text(encoding="utf-8")
    assert "self.start[msg.robot_name][2]" in src