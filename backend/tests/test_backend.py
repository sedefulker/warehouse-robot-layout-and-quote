import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ezdxf
import pandas as pd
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
        assert len(q["simulation"]["limitations"]) >= 4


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


def test_fx_rate_does_not_change_usd_results(presets):
    """Kur yalnızca gösterimi değiştirir; USD sonuçları (OPEX, ROI) kurdan bağımsız olmalı."""
    base = dict(presets[1])
    without = client.post("/api/v1/generate-quote", json=base).json()
    with_fx = client.post("/api/v1/generate-quote", json={**base, "fx_rate_try_per_usd": 40.0}).json()
    assert without["costs"]["fx_rate_try_per_usd"] is None
    assert with_fx["costs"]["fx_rate_try_per_usd"] == 40.0
    assert "14.500" in with_fx["costs"]["labor_cost_basis"]
    for key in ("annual_opex_usd", "capex_min_usd", "roi_years"):
        assert with_fx["costs"][key] == without["costs"][key], key


# ---- Kayıtlı teklifler ve kurumsal PDF ----

@pytest.fixture()
def store_dir(tmp_path, monkeypatch):
    from app import quote_store
    monkeypatch.setattr(quote_store, "STORE_DIR", tmp_path / "saved")
    return tmp_path / "saved"


def test_save_list_get_delete_quote(quotes, store_dir):
    saved = client.post("/api/v1/quotes", json={"quote": quotes[0], "name": "Deneme"}).json()
    qid = saved["id"]
    assert qid.startswith("TSM-") and saved["name"] == "Deneme"
    assert [s["id"] for s in client.get("/api/v1/quotes").json()] == [qid]
    got = client.get(f"/api/v1/quotes/{qid}").json()
    assert got["quote_number"] == qid
    assert got["costs"]["capex_usd"] == quotes[0]["costs"]["capex_usd"]
    assert client.delete(f"/api/v1/quotes/{qid}").status_code == 200
    assert client.get(f"/api/v1/quotes/{qid}").status_code == 404


def test_quote_numbers_are_unique_and_id_is_validated(quotes, store_dir):
    a = client.post("/api/v1/quotes", json={"quote": quotes[0]}).json()["id"]
    b = client.post("/api/v1/quotes", json={"quote": quotes[0]}).json()["id"]
    assert a != b
    assert client.get("/api/v1/quotes/..%2Fsecret").status_code in (400, 404)
    assert client.get("/api/v1/quotes/not-valid").status_code == 400


def test_compare_two_quotes(quotes, store_dir):
    a = client.post("/api/v1/quotes", json={"quote": quotes[0]}).json()["id"]
    b = client.post("/api/v1/quotes", json={"quote": quotes[1]}).json()["id"]
    cmp = client.get("/api/v1/quotes/compare", params={"a": a, "b": b}).json()
    capex = next(r for r in cmp["metrics"] if r["label"] == "CAPEX")
    assert capex["diff"] == capex["b"] - capex["a"]
    assert capex["better"] in ("a", "b")
    assert any(r["label"] == "AMR_HEAVY" or r["label"].startswith("AMR") for r in cmp["bom"])
    assert client.get("/api/v1/quotes/compare", params={"a": a, "b": "TSM-20200101-9999"}).status_code == 404


def test_pdf_has_quote_number_validity_and_terms(quotes, store_dir, tmp_path):
    from pypdf import PdfReader
    from app.pdf_generator import generate_quote_pdf
    from app.schemas import QuoteResponse
    saved = client.post("/api/v1/quotes", json={"quote": quotes[0]}).json()
    q = QuoteResponse.model_validate(client.get(f"/api/v1/quotes/{saved['id']}").json())
    out = generate_quote_pdf(q, tmp_path / "t.pdf")
    text = " ".join(p.extract_text() for p in PdfReader(str(out)).pages)
    assert saved["id"] in text
    assert "Ticari" in text and "Geçerlilik" in text or "Gecerlilik" in text


def test_company_config_falls_back_to_defaults(tmp_path):
    from app.company import load_company_config
    cfg = load_company_config(tmp_path / "yok.json")
    assert cfg["validity_days"] == 30 and cfg["quote_prefix"] == "TSM"
    (tmp_path / "bozuk.json").write_text("{bozuk", encoding="utf-8")
    assert load_company_config(tmp_path / "bozuk.json")["validity_days"] == 30

def test_tl_display_requires_fx_and_pdf_uses_tl(presets, tmp_path):
    from pypdf import PdfReader
    from app.pdf_generator import generate_quote_pdf
    from app.schemas import QuoteResponse
    bad = dict(presets[0], display_currency="TRY", fx_rate_try_per_usd=None)
    assert client.post("/api/v1/generate-quote", json=bad).status_code == 422
    ok = dict(presets[0], display_currency="TRY", fx_rate_try_per_usd=45)
    q = QuoteResponse.model_validate(client.post("/api/v1/generate-quote", json=ok).json())
    out = generate_quote_pdf(q, tmp_path / "tl.pdf")
    text = " ".join(p.extract_text() for p in PdfReader(str(out)).pages)
    assert "Birim (TL)" in text and "TL" in text


# ---- TL fiyat listesi ----

def test_try_prices_convert_with_fx_and_need_fx(tmp_path):
    from app.sizing_engine import load_price_catalog
    csv = tmp_path / "tl.csv"
    csv.write_text(
        "code,name,category,unit,unit_price_try,unit_price_usd,annual_maintenance_rate,source_url,price_note\n"
        "A,Kalem A,rack,unit,4500,100,0.03,,KDV hariç\n"
        "B,Kalem B,rack,unit,,200,0.03,,\n"
        "C,Kalem C,rack,unit,900,,0.03,,\n",
        encoding="utf-8",
    )
    cat = load_price_catalog(csv, 45.0)
    assert cat["A"]["unit_price_usd"] == pytest.approx(100.0)       # 4500 / 45
    assert "TL liste fiyatı" in cat["A"]["price_source"] and "KDV hariç" in cat["A"]["price_source"]
    assert cat["B"]["unit_price_usd"] == 200.0                       # TL boş: USD kullanılır
    assert cat["C"]["unit_price_usd"] == pytest.approx(20.0)         # yalnızca TL
    with pytest.raises(ValueError):
        load_price_catalog(csv, None)                                # C için kur yok


def test_regex_parser_handles_common_phrasings_without_key(monkeypatch):
    from app import llm_parser
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(llm_parser, "_llm_extract", lambda text: None)
    parse = llm_parser.parse_rfq_text

    w = parse("120 x 70 m merkez, 3 vardiya, ağırlıklı palet (%80), 12000 palet gözü, günde 6000 sipariş")
    assert w.pallet_ratio == pytest.approx(0.8, abs=0.01) and w.total_storage_pallets == 12000

    w = parse("30x20 metre, gün başına 1500 sipariş, ürünlerin yüzde 20'si palet")
    assert w.daily_orders == 1500
    assert w.pallet_ratio == pytest.approx(0.2, abs=0.01)
    assert w.total_storage_pallets != 20          # "%20'si palet" depolama adedi sanılmamalı

    w = parse("Her gün 3000 sipariş, ürünlerin %70'i palet, 80x50 m")
    assert w.daily_orders == 3000 and w.pallet_ratio == pytest.approx(0.7, abs=0.01)

    # Yalnızca alan verilirse ölçü 3:2 varsayımıyla türetilir ve varsayım olarak işaretlenir
    w = parse("5000 m2 depo, 20 bin palet")
    assert w.length_m * w.width_m == pytest.approx(5000, rel=0.02)
    assert any("3:2" in a for a in w.assumed_fields)

    # Okunamayan alan sessizce yanlış okunmaz: varsayılan olarak işaretlenir
    w = parse("Depo 60x40 m, günde 8000 koli çıkış")
    assert w.daily_orders == 2000
    assert any("Günlük sipariş" in a for a in w.assumed_fields)


def test_currency_column_mixed_prices(tmp_path):
    from app.sizing_engine import load_price_catalog
    csv = tmp_path / "karisik.csv"
    csv.write_text(
        "code,name,category,unit,unit_price,currency,annual_maintenance_rate,source_url,price_note\n"
        "A,Kalem A,rack,unit,4500,TRY,0.03,,KDV hariç\n"
        "B,Kalem B,rack,unit,200,USD,0.03,,\n"
        "C,Kalem C,rack,unit,900,TL,0.03,,\n",
        encoding="utf-8",
    )
    cat = load_price_catalog(csv, 45.0)
    assert cat["A"]["unit_price_usd"] == pytest.approx(100.0)   # 4500 TRY / 45
    assert "KDV hariç" in cat["A"]["price_source"]
    assert cat["B"]["unit_price_usd"] == 200.0                  # USD olduğu gibi
    assert cat["C"]["unit_price_usd"] == pytest.approx(20.0)    # 'TL' = 'TRY'
    with pytest.raises(ValueError):
        load_price_catalog(csv, None)                           # TRY satırı için kur yok


def test_currency_column_rejects_bad_currency(tmp_path):
    from app.sizing_engine import load_price_catalog
    csv = tmp_path / "eur.csv"
    csv.write_text(
        "code,name,category,unit,unit_price,currency,annual_maintenance_rate\n"
        "A,Kalem A,rack,unit,100,EUR,0.03\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_price_catalog(csv, 45.0)
    # Para birimi boşsa da hata
    csv.write_text(
        "code,name,category,unit,unit_price,currency,annual_maintenance_rate\n"
        "A,Kalem A,rack,unit,100,,0.03\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_price_catalog(csv, 45.0)


def test_try_template_uploads_and_quote_still_works(presets):
    from app import main as m
    data_dir = Path(__file__).resolve().parent.parent / "data"
    template = data_dir / "turkiye_fiyat_sablonu.csv"
    backup = m.CUSTOM_PRICE_FILE.read_bytes() if m.CUSTOM_PRICE_FILE.exists() else None
    try:
        r = client.post("/api/v1/upload-prices", files={"file": ("sablon.csv", template.read_bytes(), "text/csv")})
        assert r.status_code == 200, r.text
        q = client.post("/api/v1/generate-quote", json=dict(presets[0], fx_rate_try_per_usd=45)).json()
        assert q["costs"]["capex_usd"] > 0
        # Kaynaklı TL listesi de yüklenir ve kurla USD'ye çevrilir
        filled = data_dir / "turkiye_fiyat_listesi.csv"
        assert client.post("/api/v1/upload-prices", files={"file": ("tr.csv", filled.read_bytes(), "text/csv")}).status_code == 200
        q2 = client.post("/api/v1/generate-quote", json=dict(presets[0], fx_rate_try_per_usd=45)).json()
        assert q2["costs"]["capex_usd"] > 0
        # Desteklenmeyen para birimi yüklemede reddedilir
        df_eur = pd.read_csv(filled)
        df_eur.loc[0, "currency"] = "EUR"
        r_eur = client.post("/api/v1/upload-prices", files={"file": ("eur.csv", df_eur.to_csv(index=False).encode(), "text/csv")})
        assert r_eur.status_code == 400
        # currency sütunu olmadan 'unit_price' reddedilir
        r_nocur = client.post("/api/v1/upload-prices", files={"file": ("nc.csv", pd.read_csv(filled).drop(columns=["currency"]).to_csv(index=False).encode(), "text/csv")})
        assert r_nocur.status_code == 400
        # Eski biçim (unit_price_usd) hâlâ yüklenebilir
        legacy = "code,name,category,unit,unit_price_usd,annual_maintenance_rate\n" + "\n".join(
            f"{c},x,k,u,10,0.03" for c in sorted(m.REQUIRED_EQUIPMENT_CODES)
        ) + "\n"
        assert client.post("/api/v1/upload-prices", files={"file": ("l.csv", legacy.encode(), "text/csv")}).status_code == 200
        # Dosyada hiç fiyat kolonu yoksa reddedilir
        bad = "code,name,category,unit,annual_maintenance_rate\nRACK_STD,x,rack,u,0.03\n"
        assert client.post("/api/v1/upload-prices", files={"file": ("k.csv", bad.encode(), "text/csv")}).status_code == 400
    finally:
        if backup is None:
            client.delete("/api/v1/upload-prices")
        else:
            m.CUSTOM_PRICE_FILE.write_bytes(backup)


# ---- TCMB kur servisi ----

SAMPLE_TCMB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Tarih_Date Tarih="04.09.2026" Date="09/04/2026" Bulten_No="2026/166">
<Currency CrossOrder="0" Kod="USD" CurrencyCode="USD"><Unit>1</Unit><ForexBuying>48.2326</ForexBuying><ForexSelling>48.3195</ForexSelling></Currency>
<Currency CrossOrder="1" Kod="EUR" CurrencyCode="EUR"><Unit>1</Unit><ForexSelling>56.0000</ForexSelling></Currency>
</Tarih_Date>"""


def test_tcmb_xml_parse_and_weekend_fallback(tmp_path, monkeypatch):
    from datetime import date
    from app import fx_service
    monkeypatch.setattr(fx_service, "CACHE_FILE", tmp_path / "fx.json")
    assert fx_service.parse_usd_selling(SAMPLE_TCMB_XML) == {"rate": 48.3195, "date": "04.09.2026"}
    calls = []

    def fetcher(url):  # Pazar günü için dosya yok, Cumartesi de yok, Cuma var
        calls.append(url)
        return SAMPLE_TCMB_XML if "04092026" in url else None

    got = fx_service.get_usd_try_rate(today=date(2026, 9, 6), fetcher=fetcher)
    assert got["rate"] == 48.3195 and got["stale"] is False and len(calls) == 3


def test_tcmb_offline_uses_last_known_rate_or_none(tmp_path, monkeypatch):
    from datetime import date
    from app import fx_service
    monkeypatch.setattr(fx_service, "CACHE_FILE", tmp_path / "fx.json")
    assert fx_service.get_usd_try_rate(today=date(2026, 9, 6), fetcher=lambda u: None) is None
    fx_service.get_usd_try_rate(today=date(2026, 9, 4), fetcher=lambda u: SAMPLE_TCMB_XML)
    stale = fx_service.get_usd_try_rate(today=date(2026, 9, 6), fetcher=lambda u: None)
    assert stale["stale"] is True and stale["rate"] == 48.3195


def test_fx_endpoint(monkeypatch):
    from app import fx_service
    monkeypatch.setattr(fx_service, "get_usd_try_rate", lambda *a, **k: {"rate": 48.0, "date": "04.09.2026", "source": "TCMB", "stale": False})
    assert client.get("/api/v1/fx-rate").json()["rate"] == 48.0
    monkeypatch.setattr(fx_service, "get_usd_try_rate", lambda *a, **k: None)
    assert client.get("/api/v1/fx-rate").status_code == 503

# ---- Güvenlik ve PDF biçimi ----

def test_cors_allows_localhost_any_port_but_not_foreign_origin():
    ok = client.options("/api/v1/presets", headers={"Origin": "http://localhost:5174", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5174"
    bad = client.options("/api/v1/presets", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_upload_over_10mb_is_rejected():
    big = b"x" * (10 * 1024 * 1024 + 1)
    for url in ("/api/v1/parse-rfq-file", "/api/v1/parse-floorplan", "/api/v1/upload-prices"):
        r = client.post(url, files={"file": ("buyuk.csv", big, "text/csv")})
        assert r.status_code == 413, url


def test_pdf_uses_turkish_number_format_and_no_dev_note(presets, tmp_path):
    from pypdf import PdfReader
    from app.pdf_generator import generate_quote_pdf, tr_num
    from app.schemas import QuoteResponse
    assert tr_num(127521828, 2) == "127.521.828,00"
    q = QuoteResponse.model_validate(client.post("/api/v1/generate-quote", json=presets[0]).json())
    text = " ".join(p.extract_text() for p in PdfReader(str(generate_quote_pdf(q, tmp_path / "f.pdf"))).pages)
    assert "company.json" not in text
    assert "Tahmini Geri" in text
    assert "palet" in text.lower()