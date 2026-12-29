#!/usr/bin/env python3
"""Araç teklifindeki TusCore topolojisinden Open-RMF harita ve filo ayar dosyası üretir.

Girdi : kayıtlı teklif (JSON), Gazebo .world dosyası, filoya katılacak robot adları
Çıktı : <out>/tusmec_depo.building.yaml  (Open-RMF rota ağı kaynağı, koordinat: metre)
        <out>/tusmec_config.yaml          (filo adaptörü ayarı)

Rota ağı, .world içindeki çarpışmalı nesnelere (raf, kolon, duvar, paketleme alanı) göre
denetlenir. Robot gövdesi sığmayan yollar çıkarılır ve rapor yazılır; çünkü Gazebo'da robot
bu nesnelere gerçekten çarpar.

Kullanım:
    python3 scripts/rmf/make_rmf_map.py --quote kayitli_teklif.json \
        --world tusmec_warehouse_balanced.world --robots tusmec_heavy_15,tusmec_light_03 --out rmf_depo

Sonra Open-RMF aracıyla rota ağı üretilir:
    ros2 run rmf_building_map_tools building_map_generator nav rmf_depo/tusmec_depo.building.yaml rmf_depo/nav
"""
import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

LEVEL = "L1"
FLEET = "tusmec"
# Ağır robot 1.2 x 0.85 m; yerinde dönerken köşegen yarıçapı ~0.74 m. Dönüş sırasında
# rafa sürtmesin diye pay eklendi. (0.55 ile robot raf kenarına çarpmıştı.)
CLEARANCE_M = 0.85
NUDGE_MAX_M = 0.6    # çakışan noktayı en fazla bu kadar kaydırıp serbest yer aranır
CHARGER_NODE = "N_CHG"


def load_topology(path: str, variant: str) -> dict:
    """Kayıtlı teklif ({'quote': {...}}), teklif ya da tek varyant JSON'unu kabul eder."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    quote = data.get("quote", data)
    if "layouts" in quote:
        for lay in quote["layouts"]:
            if lay["variant_name"] == variant:
                return lay["tuscore_topology"]
        raise ValueError(f"'{variant}' varyantı yok; var olanlar: {[l['variant_name'] for l in quote['layouts']]}")
    if "nodes" in quote and "edges" in quote:
        return quote
    raise ValueError("JSON içinde tuscore_topology bulunamadı.")


def read_obstacles(world_path: str) -> List[Tuple[str, float, float, float, float]]:
    """Çarpışması olan sabit kutuları okur: (ad, merkez x, merkez y, boy x, boy y). Robotlar hariç."""
    root = ET.parse(world_path).getroot()
    out = []
    for model in root.iter("model"):
        name = model.get("name", "")
        if name.startswith("tusmec_") or name == "ground_plane":
            continue
        static = model.find("static")
        if static is None or (static.text or "").strip() != "true":
            continue
        pose = model.find("pose")
        px, py = (float(v) for v in pose.text.split()[:2]) if pose is not None else (0.0, 0.0)
        for box in model.iter("box"):
            size = box.find("size")
            if size is None:
                continue
            sx, sy, sz = (float(v) for v in size.text.split())
            parent_col = any(box in col.iter("box") for col in model.iter("collision"))
            if parent_col and sz >= 0.3:
                out.append((name, px, py, sx, sy))
                break
    return out


def blocked_by(x: float, y: float, obstacles, clearance: float) -> Optional[str]:
    for name, cx, cy, sx, sy in obstacles:
        if abs(x - cx) <= sx / 2 + clearance and abs(y - cy) <= sy / 2 + clearance:
            return name
    return None


def nudge(x: float, y: float, obstacles, clearance: float, max_shift: float = NUDGE_MAX_M):
    """Çakışan noktaya en yakın serbest yeri arar (5 cm adımla). Bulamazsa None."""
    steps = int(round(max_shift / 0.05))
    cands = sorted(
        ((i * 0.05, j * 0.05) for i in range(-steps, steps + 1) for j in range(-steps, steps + 1)),
        key=lambda d: math.hypot(*d),
    )
    for dx, dy in cands:
        if math.hypot(dx, dy) > max_shift:
            break
        if blocked_by(x + dx, y + dy, obstacles, clearance) is None:
            return round(x + dx, 3), round(y + dy, 3)
    return None


def segment_blocker(p1, p2, obstacles, clearance: float) -> Optional[str]:
    length = math.dist(p1, p2)
    steps = max(1, int(length / 0.1))
    for i in range(steps + 1):
        t = i / steps
        hit = blocked_by(p1[0] + (p2[0] - p1[0]) * t, p1[1] + (p2[1] - p1[1]) * t, obstacles, clearance)
        if hit:
            return hit
    return None


def read_start_pose(world_path: str, robot: str) -> Tuple[float, float]:
    for model in ET.parse(world_path).getroot().iter("model"):
        if model.get("name") == robot:
            v = [float(p) for p in model.find("pose").text.split()]
            return v[0], v[1]
    raise ValueError(f"{world_path} içinde '{robot}' bulunamadı.")


def pick_robots(world_path: str, exit_xy: Tuple[float, float]) -> List[str]:
    """Çıkışa (N_CHG) en yakın ağır ve en yakın hafif robotu seçer.

    Şarj alanında robotlar sıkı park edilir; arkadakiler öndekilerin arasından geçmek zorunda kalıp
    takılır. İlk robotu adıyla seçmek (ör. light_01) tam bu yüzden yanlıştı.
    """
    best = {}
    for model in ET.parse(world_path).getroot().iter("model"):
        name = model.get("name", "")
        for kind in ("heavy", "light"):
            if name.startswith(f"tusmec_{kind}_"):
                v = [float(t) for t in model.find("pose").text.split()]
                d = math.hypot(v[0] - exit_xy[0], v[1] - exit_xy[1])
                if kind not in best or d < best[kind][0]:
                    best[kind] = (d, name)
    missing = [k for k in ("heavy", "light") if k not in best]
    if missing:
        raise ValueError(f"{world_path} içinde şu tür robot yok: {missing}")
    return [best["heavy"][1], best["light"][1]]


def lane_params() -> dict:
    return {
        "bidirectional": [4, True],
        "demo_mock_floor_name": [1, ""],
        "demo_mock_lift_name": [1, ""],
        "graph_idx": [2, 0],
        "mutex": [1, ""],
        "orientation": [1, ""],
        "speed_limit": [3, 0],
    }


def build(topology: dict, world: str, robots: List[str], clearance: float):
    obstacles = read_obstacles(world)
    nodes = {n["id"]: (float(n["x"]), float(n["y"])) for n in topology["nodes"]}
    report: List[str] = []

    free = {}
    for nid, (x, y) in nodes.items():
        hit = blocked_by(x, y, obstacles, clearance)
        if hit:
            moved = nudge(x, y, obstacles, clearance + 0.1)  # +10 cm ek pay
            if moved:
                report.append(f"Nokta kaydırıldı: {nid} ({x:.2f}, {y:.2f}) -> ({moved[0]:.2f}, {moved[1]:.2f}) ({hit}'a çok yakındı)")
                free[nid] = moved
            else:
                report.append(f"Nokta çıkarıldı: {nid} ({x:.2f}, {y:.2f}) -> {hit} ile çakışıyor")
        else:
            free[nid] = (x, y)

    edges: List[Tuple[str, str]] = []
    for e in topology["edges"]:
        a, b = e["from"], e["to"]
        if a not in free or b not in free:
            continue
        hit = segment_blocker(free[a], free[b], obstacles, clearance)
        if hit:
            report.append(f"Yol çıkarıldı: {a} <-> {b} -> {hit} ile çakışıyor")
        else:
            edges.append((a, b))

    if CHARGER_NODE not in free:
        raise ValueError(f"{CHARGER_NODE} noktası serbest değil; robotlar rota ağına bağlanamaz.")

    # Her robotun başlangıç noktası için park/şarj noktası ve şarj bölgesine bir yol ekle
    robot_vertices: Dict[str, Tuple[float, float]] = {}
    for r in robots:
        pos = read_start_pose(world, r)
        vid = f"{r}_charger"
        robot_vertices[vid] = pos
        hit = segment_blocker(pos, free[CHARGER_NODE], obstacles, clearance)
        if hit:
            report.append(f"UYARI: {r} başlangıcından {CHARGER_NODE} noktasına giden yol {hit} ile çakışıyor")
        free[vid] = pos
        edges.append((vid, CHARGER_NODE))

    # Şarj noktasından ulaşılabilen kısmı tut
    adj: Dict[str, set] = {k: set() for k in free}
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    seen, stack = set(), [CHARGER_NODE]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(adj[cur] - seen)
    lost = sorted(set(free) - seen)
    if lost:
        report.append(f"Ulaşılamayan noktalar çıkarıldı ({len(lost)}): {', '.join(lost)}")
    names = [k for k in free if k in seen]
    edges = [(a, b) for a, b in edges if a in seen and b in seen]

    idx = {n: i for i, n in enumerate(names)}
    vertices = []
    for n in names:
        x, y = free[n]
        if n in robot_vertices:
            params = {"is_charger": [4, True], "is_holding_point": [4, True], "is_parking_spot": [4, True]}
            vertices.append([round(x, 3), round(y, 3), 0, n, params])
        else:
            vertices.append([round(x, 3), round(y, 3), 0, n])
    lanes = [[idx[a], idx[b], lane_params()] for a, b in edges]

    building = {
        "name": "tusmec_depo",
        "coordinate_system": "cartesian_meters",
        "reference_level_name": LEVEL,
        "levels": {LEVEL: {"elevation": 0, "vertices": vertices, "lanes": lanes}},
        "lifts": {},
    }
    summary = f"{len(vertices)} nokta, {len(lanes)} yol (çift yönlü); {len(obstacles)} çarpışmalı nesne denetlendi."
    return building, report, summary


def fleet_config(robots: List[str]) -> dict:
    return {
        "rmf_fleet": {
            "name": FLEET,
            "limits": {"linear": [0.8, 0.5], "angular": [1.0, 1.0]},
            # Open-RMF robotu daire sayar. Ağır robot 1.2 x 0.85 m, dönerken köşegen yarıçapı ~0.74 m;
            # 0.5 verilince robotlar olduğundan küçük sanılıp birbirine çok yaklaştırılıyordu.
            "profile": {"footprint": 0.75, "vicinity": 1.0},
            "reversible": False,
            "battery_system": {"voltage": 12.0, "capacity": 24.0, "charging_current": 5.0},
            "mechanical_system": {"mass": 55.0, "moment_of_inertia": 10.0, "friction_coefficient": 0.22},
            "ambient_system": {"power": 20.0},
            "tool_system": {"power": 0.0},
            "recharge_threshold": 0.10,
            "recharge_soc": 1.0,
            "publish_fleet_state": 10.0,
            "account_for_battery_drain": False,
            "task_capabilities": {"loop": True, "delivery": False, "clean": False},
            "finishing_request": "park",
            "robots": {r: {"charger": f"{r}_charger"} for r in robots},
        },
        "fleet_manager": {
            "ip": "127.0.0.1",
            "port": 7001,
            "user": "some_user",
            "password": "some_password",
            "reference_coordinates": {
                "rmf": [[0.0, 0.0], [1.0, 1.0], [2.0, 2.0], [3.0, 3.0]],
                "robot": [[0.0, 0.0], [1.0, 1.0], [2.0, 2.0], [3.0, 3.0]],
            },
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Teklif topolojisinden Open-RMF harita ve filo ayarı üretir")
    p.add_argument("--quote", required=True, help="kayıtlı teklif JSON'u (backend/data/saved_quotes/*.json)")
    p.add_argument("--world", required=True, help="aynı teklifin Gazebo .world dosyası")
    p.add_argument("--variant", default="balanced")
    p.add_argument("--robots", default="auto", help="robot adları (virgülle) ya da auto: çıkışa en yakın ağır+hafif robot")
    p.add_argument("--out", default="rmf_depo")
    p.add_argument("--clearance", type=float, default=CLEARANCE_M, help="robot yarı genişliği + pay (m)")
    args = p.parse_args(argv)

    topology = load_topology(args.quote, args.variant)
    if args.robots == "auto":
        exit_node = next(n for n in topology["nodes"] if n["id"] == "N_CHG")
        robots = pick_robots(args.world, (exit_node["x"], exit_node["y"]))
        print(f"Seçilen robotlar (çıkışa en yakın): {', '.join(robots)}")
    else:
        robots = [r.strip() for r in args.robots.split(",") if r.strip()]
    building, report, summary = build(topology, args.world, robots, args.clearance)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tusmec_depo.building.yaml").write_text(yaml.safe_dump(building, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (out / "tusmec_config.yaml").write_text(yaml.safe_dump(fleet_config(robots), sort_keys=False), encoding="utf-8")
    (out / "robots.txt").write_text(",".join(robots), encoding="utf-8")
    print(summary)
    for line in report:
        print(" -", line)
    print(f"Yazıldı: {out}/tusmec_depo.building.yaml ve {out}/tusmec_config.yaml")
    return 0


if __name__ == "__main__":
    sys.exit(main())