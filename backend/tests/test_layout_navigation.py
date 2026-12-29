"""Yerleşim aracının yol ağı, gerçek geometride AMR için sürülebilir olmalı.

Önceden raflar duvara 1 m kalacak şekilde çiziliyor, kolonlar koridorların ortasına düşüyordu;
bu yüzden yol ağının büyük kısmı robot için kullanılamıyordu (Gazebo'da çarpışma).
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
HALF_WIDTH_M = 0.425      # ağır robot genişliği 0.85 m
LANE_MARGIN_M = 0.15      # düz giderken kenarlara bırakılan en az pay


@pytest.fixture(scope="module")
def quotes():
    return [client.post("/api/v1/generate-quote", json=p).json() for p in client.get("/api/v1/presets").json()]


def _solid_boxes(layout):
    """Çarpışmalı bloklar: raf ve kolon (x, y, genişlik, yükseklik) — sol-alt köşe + boyut."""
    return [(z["x"], z["y"], z["width"], z["height"]) for z in layout["zones"] if z["zone_type"] in ("storage", "column")]


def _dist_to_box(px, py, box):
    x, y, w, h = box
    dx = max(x - px, 0.0, px - (x + w))
    dy = max(y - py, 0.0, py - (y + h))
    return math.hypot(dx, dy)


def _clearance(layout, px, py, bounds):
    walls = min(px, py, bounds["length_x"] - px, bounds["width_y"] - py)
    boxes = [_dist_to_box(px, py, b) for b in _solid_boxes(layout)]
    return min([walls] + boxes)


def test_all_lanes_are_drivable_for_heavy_robot(quotes):
    for q in quotes:
        for lay in q["layouts"]:
            topo = lay["tuscore_topology"]
            bounds = topo["warehouse_bounds_m"]
            pos = {n["id"]: (n["x"], n["y"]) for n in topo["nodes"]}
            bad = []
            for e in topo["edges"]:
                a, b = pos[e["from"]], pos[e["to"]]
                steps = max(1, int(math.dist(a, b) / 0.1))
                worst = min(
                    _clearance(lay, a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps, bounds)
                    for i in range(steps + 1)
                )
                if worst < HALF_WIDTH_M + LANE_MARGIN_M:
                    bad.append((e["from"], e["to"], round(worst, 2)))
            # Bir kolon hâlâ bir koridor ortasına düşerse bu test yakalar
            assert not bad, f"{q['inputs']['project_name']} / {lay['variant_name']}: {bad[:5]}"


def test_end_aisles_wide_enough_to_turn(quotes):
    """Rafların uçlarında dönmeye yetecek (>= 1.7 m) koridor kalmalı."""
    for q in quotes:
        for lay in q["layouts"]:
            width_y = lay["tuscore_topology"]["warehouse_bounds_m"]["width_y"]
            racks = [z for z in lay["zones"] if z["zone_type"] == "storage"]
            top = min(z["y"] for z in racks)
            bottom = width_y - max(z["y"] + z["height"] for z in racks)
            assert top >= 1.7 and bottom >= 1.7, (lay["variant_name"], top, bottom)


def test_main_corridor_is_centered(quotes):
    """Ana koridor noktaları, paketleme alanı ile ilk raf arasının ortasında olmalı."""
    for q in quotes:
        for lay in q["layouts"]:
            zones = lay["zones"]
            first_rack_x = min(z["x"] for z in zones if z["zone_type"] == "storage")
            pack = next(z for z in zones if z["zone_type"] == "packing")
            center = (pack["x"] + pack["width"] + first_rack_x) / 2.0
            hw = next(n for n in lay["tuscore_topology"]["nodes"] if n["id"] == "N_HW_MID")
            assert abs(hw["x"] - center) < 0.01, (lay["variant_name"], hw["x"], center)