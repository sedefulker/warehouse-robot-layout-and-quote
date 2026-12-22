import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ezdxf
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(scope="module")
def presets():
    return client.get("/api/v1/presets").json()


@pytest.fixture(scope="module")
def quotes(presets):
    return [client.post("/api/v1/generate-quote", json=p).json() for p in presets]


def test_three_presets(presets):
    assert len(presets) == 3


def test_targets_met_and_balanced_has_no_capacity_warning(quotes):
    for q in quotes:
        assert q["simulation"]["is_target_met"], q["inputs"]["project_name"]
        # Ana (balanced) varyant kapasite uyarısı vermemeli. high_throughput varyantı hız için
        # raf kapasitesinden ödün verdiği için kendi uyarısını verebilir (bilinçli ödünleşim).
        balanced = next(l for l in q["layouts"] if l["variant_name"] == "balanced")
        recs = balanced["simulation"]["recommendations"]
        assert not any(r.startswith("Kapasite uyarısı") for r in recs), q["inputs"]["project_name"]


def test_full_replications_and_limitations(quotes):
    for q in quotes:
        assert q["simulation"]["replication_count"] == 25
        assert len(q["simulation"]["model_limitations"]) >= 4


def test_deterministic(presets):
    a = client.post("/api/v1/generate-quote", json=presets[0]).json()
    b = client.post("/api/v1/generate-quote", json=presets[0]).json()
    assert a["costs"]["capex_usd"] == b["costs"]["capex_usd"]
    assert a["simulation"]["hourly_order_capacity"] == b["simulation"]["hourly_order_capacity"]


def test_conveyor_zone_present(quotes):
    for q in quotes:
        for lay in q["layouts"]:
            assert any(z["zone_type"] == "conveyor" for z in lay["zones"])
            assert lay["tuscore_topology"]["conveyor_drawn_length_m"] > 0


def test_bom_has_price_source_field(quotes):
    assert all("price_source" in item for item in quotes[0]["bom"])


def test_exports(quotes):
    assert client.post("/api/v1/export-pdf?variant_name=balanced", json=quotes[0]).status_code == 200
    g = client.post("/api/v1/export-gazebo?variant_name=balanced", json=quotes[0])
    assert g.status_code == 200 and b"<sdf" in g.content


def test_dxf_floorplan():
    d = ezdxf.new(setup=True)
    d.header["$INSUNITS"] = 6
    d.modelspace().add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
    buf = io.StringIO()
    d.write(buf)
    r = client.post("/api/v1/parse-floorplan", files={"file": ("k.dxf", buf.getvalue().encode(), "application/dxf")})
    assert r.status_code == 200
    assert (r.json()["length_m"], r.json()["width_m"]) == (60.0, 40.0)


def test_dwg_rejected():
    r = client.post("/api/v1/parse-floorplan", files={"file": ("k.dwg", b"x", "application/octet-stream")})
    assert r.status_code == 400 and "DXF" in r.json()["detail"]


def test_roi_not_unrealistically_short(quotes):
    """Geri ödeme süresi 1 yılın altında çıkmamalı (otomasyonda paketleme personeli hesaba katılır)."""
    for q in quotes:
        roi = q.costs.roi_years if hasattr(q, "costs") else q["costs"]["roi_years"]
        assert roi is None or roi >= 1.0


def test_regex_parser_reads_shift_lines_and_pallet_ratio(monkeypatch):
    """LLM anahtarı yokken basit ifadeler okunmalı ve '%60 palet' depolama sayısı sanılmamalı."""
    from app.llm_parser import parse_rfq_text

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    w = parse_rfq_text("60x40 m depo, 3 vardiya, sipariş başına 5 satır, %60 palet, günlük 1500 sipariş")
    assert w.shifts_per_day == 3
    assert w.lines_per_order == 5.0
    assert abs(w.pallet_ratio - 0.6) < 0.01
    assert abs(w.pallet_ratio + w.case_ratio + w.piece_ratio - 1.0) < 0.01
    assert w.daily_orders == 1500
    assert w.total_storage_pallets != 60


def test_fx_rate_switches_labor_to_try_basis(presets):
    """Kur girilince işçilik TL bazlı hesaplanır, tutarlar kura göre değişir ve PDF üretilir."""
    base = dict(presets[1])
    without = client.post("/api/v1/generate-quote", json=base).json()
    with_fx = client.post("/api/v1/generate-quote", json={**base, "fx_rate_try_per_usd": 40.0}).json()
    assert without["costs"]["fx_rate_try_per_usd"] is None
    assert with_fx["costs"]["fx_rate_try_per_usd"] == 40.0
    assert "TL/yıl" in with_fx["costs"]["labor_cost_basis"]
    # 482.568 TL / 40 = ~12.064 USD < 14.500 USD varsayımı: kur girilince OPEX düşmeli
    assert with_fx["costs"]["annual_opex_usd"] < without["costs"]["annual_opex_usd"]
    # Daha yüksek kur işçiliği ucuzlatır
    cheaper = client.post("/api/v1/generate-quote", json={**base, "fx_rate_try_per_usd": 80.0}).json()
    assert cheaper["costs"]["annual_opex_usd"] < with_fx["costs"]["annual_opex_usd"]