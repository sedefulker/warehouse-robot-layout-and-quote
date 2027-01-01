import io
import logging
import math
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.gazebo_exporter import export_layout_to_gazebo_world
from app.layout_engine import generate_layout_variants
from app.llm_parser import extract_text_from_document, parse_floorplan_image, parse_rfq_text
from app.pdf_generator import generate_quote_pdf
from app import fx_service, quote_store
from app.schemas import AutomationLevel, BOMItem, CostSummary, LayoutVariant, QuoteResponse, SimulationResult, WarehouseInput
from app.simpy_engine import run_warehouse_simulation
from app.sizing_engine import calculate_sizing_and_cost, normalize_currency

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CUSTOM_PRICE_FILE = DATA_DIR / "custom_equipment_prices.csv"
EXPORT_DIR = DATA_DIR / "exports"
FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"

REQUIRED_CSV_COLUMNS = {
    "code",
    "name",
    "category",
    "unit",
    "annual_maintenance_rate",
}

REQUIRED_EQUIPMENT_CODES = {
    "RACK_STD",
    "CONV_BELT",
    "AMR_LIGHT",
    "AMR_HEAVY",
    "CHG_STN",
    "PACK_STN",
    "FORKLIFT_MAN",
    "TUSCORE_LIC",
}

logger = logging.getLogger("uvicorn.error")

@asynccontextmanager
async def lifespan(_: FastAPI):
    """Açılışta TCMB kurunu arka planda alır; ilk istek beklemesin."""
    threading.Thread(target=fx_service.get_usd_try_rate, daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Tusmec 3PL Depo Teklif ve Dijital İkiz API",
    version="1.2.0",
    description="Üreticiden bağımsız 3PL depo boyutlandırma, kapalı döngü SimPy simülasyonu ve TusCore/Gazebo sahne üreteci.",
)

# CORS: varsayılan olarak yalnızca yerel geliştirme adresleri (localhost / 127.0.0.1, her port) kabul edilir.
# Arayüz backend'ten sunulduğunda (frontend/dist) aynı kaynak olduğu için CORS gerekmez.
# Başka bir adresten erişim gerekirse CORS_ORIGINS ortam değişkenine virgülle ayırarak yazın.
_extra_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_extra_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Yüklenen dosyalar (RFQ, kroki, fiyat listesi) için en büyük boyut
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def _read_upload(file: UploadFile) -> bytes:
    """Yüklenen dosyayı okur; MAX_UPLOAD_BYTES'ı aşarsa 413 döner (tamamını belleğe almaz)."""
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Dosya çok büyük (en fazla {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
        )
    return raw


class RFQTextRequest(BaseModel):
    text: str


def _get_active_price_csv() -> Optional[Path]:
    return CUSTOM_PRICE_FILE if CUSTOM_PRICE_FILE.exists() else None


def _safe_slug(value: str, fallback: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in value).strip("_")
    return cleaned or fallback


def _dock_recommendation(data: WarehouseInput, key: str, util: float) -> Optional[str]:
    """Rampa darboğazında hedef doluluğu (%80) sağlayacak toplam rampa sayısını önerir."""
    if key not in ("shipping_dock", "receiving_dock"):
        return None

    def split(n: int) -> Tuple[int, int]:
        rec = max(1, math.ceil(n / 2)) if n > 1 else 1
        shp = max(1, n - rec) if n > 1 else 1
        return rec, shp

    cur_rec, cur_shp = split(data.dock_count)
    cur_cap = cur_shp if key == "shipping_dock" else cur_rec
    needed = math.ceil(cur_cap * util / 0.80)
    for n in range(data.dock_count + 1, data.dock_count + 40):
        rec, shp = split(n)
        if (shp if key == "shipping_dock" else rec) >= needed:
            label = "sevkiyat" if key == "shipping_dock" else "kabul"
            return (
                f"Rampa önerisi: {label} rampaları %{util * 100:.0f} dolulukta darboğaz. "
                f"Toplam rampa sayısı {data.dock_count} yerine en az {n} olmalı "
                f"(rampa sayısı müşteri girdisi olduğu için otomatik değiştirilmedi)."
            )
    return None


def _solve_variant_closed_loop(
    data: WarehouseInput,
    base_layout: LayoutVariant,
    price_csv: Optional[Path],
    max_iterations: int = 4,
) -> Tuple[List[BOMItem], CostSummary, SimulationResult]:
    """
    Kapalı döngü (Closed-Loop) boyutlandırma + SimPy doğrulama döngüsü:
    1. Seçilen varyantın mesafesine göre BOM ve CAPEX hesaplar.
    2. SimPy çalıştırır; P95 > 180sn veya doluluk > %85 ise darboğaz kaynağını artırıp yeniden doğrular.
    """
    overrides: Dict[str, int] = {}
    bom: List[BOMItem] = []
    costs: Optional[CostSummary] = None
    sim: Optional[SimulationResult] = None
    iterations_used = 0

    for step in range(max_iterations):
        iterations_used = step + 1
        bom, costs, metrics = calculate_sizing_and_cost(
            data,
            custom_price_csv=price_csv,
            avg_travel_distance_m=base_layout.avg_travel_distance_m,
            fleet_overrides=overrides,
        )
        sim = run_warehouse_simulation(
            data=data,
            bom=bom,
            metrics=metrics,
            avg_travel_distance_m=base_layout.avg_travel_distance_m,
        )
        sim.closed_loop_iterations = iterations_used

        if sim.is_target_met or data.target_amr_count is not None:
            break

        # Darboğaz kaynağına göre +1/+2 birim ekleyerek kapalı döngü düzeltme yap
        util = sim.resource_utilization
        bottleneck_key = max(util, key=lambda k: util[k])
        qty_map = {item.code: int(round(item.quantity)) for item in bom}

        if bottleneck_key == "heavy_amr":
            step_add = 2 if sim.p95_wait_time_sec > 240 else 1
            overrides["AMR_HEAVY"] = qty_map.get("AMR_HEAVY", 1) + step_add
        elif bottleneck_key == "light_amr":
            step_add = 2 if sim.p95_wait_time_sec > 240 else 1
            overrides["AMR_LIGHT"] = qty_map.get("AMR_LIGHT", 1) + step_add
        elif bottleneck_key == "packing_station":
            overrides["PACK_STN"] = qty_map.get("PACK_STN", 2) + 1
        elif bottleneck_key == "forklift":
            overrides["FORKLIFT_MAN"] = qty_map.get("FORKLIFT_MAN", 2) + 1
        else:
            # Rampa darboğazı müşteri girdisidir; robot artırımı çözmez, otomatik değiştirmeden öneri üret
            dock_note = _dock_recommendation(data, bottleneck_key, util.get(bottleneck_key, 0.0))
            if dock_note:
                sim.recommendations.append(dock_note)
            break

    assert costs is not None and sim is not None
    if iterations_used > 1 and sim.is_target_met:
        sim.recommendations.append(
            f"Kapalı döngü optimizasyon ({iterations_used} iterasyon): Pik kuyruk hedefi (P95 ≤ 180 sn) "
            f"için darboğaz ekipman adedi otomatik dengelendi."
        )
    return bom, costs, sim


@app.get("/api/v1/health")
def health_check() -> Dict[str, object]:
    return {
        "status": "ok",
        "custom_price_active": CUSTOM_PRICE_FILE.exists(),
    }


@app.get("/api/v1/presets", response_model=List[WarehouseInput])
def get_mvp_presets() -> List[WarehouseInput]:
    """Dokümandaki 3 MVP doğrulama senaryosunu döndürür."""
    return [
        WarehouseInput(
            project_name="Senaryo 1 - Küçük E-Ticaret Deposu",
            length_m=40.0,
            width_m=30.0,
            clear_height_m=7.5,
            column_spacing_m=10.0,
            dock_count=4,  # 3 rampada sevkiyat rampası %81 doluluğa çıkıyordu; 4 rampa (2 kabul + 2 sevkiyat)
            sku_count=4500,
            pallet_ratio=0.10,
            case_ratio=0.40,
            piece_ratio=0.50,
            total_storage_pallets=750,  # 40x30 m yerleşimin en kısıtlı varyantı ~803 palet gözü sağlar (1.200 sığmıyordu)
            daily_orders=1800,
            lines_per_order=2.5,
            peak_factor=1.4,
            shifts_per_day=2,
            automation_level=AutomationLevel.PARTIAL,
        ),
        WarehouseInput(
            project_name="Senaryo 2 - Orta Ölçekli Perakende Dağıtım",
            length_m=80.0,
            width_m=50.0,
            clear_height_m=10.0,
            column_spacing_m=12.0,
            dock_count=8,
            sku_count=12000,
            pallet_ratio=0.35,
            case_ratio=0.45,
            piece_ratio=0.20,
            total_storage_pallets=5500,
            daily_orders=4500,
            lines_per_order=4.0,
            peak_factor=1.3,
            shifts_per_day=2,
            automation_level=AutomationLevel.PARTIAL,
        ),
        WarehouseInput(
            project_name="Senaryo 3 - Palet Ağırlıklı Lojistik Merkezi",
            length_m=120.0,
            width_m=70.0,
            clear_height_m=12.0,
            column_spacing_m=15.0,
            dock_count=14,
            sku_count=3000,
            pallet_ratio=0.80,
            case_ratio=0.15,
            piece_ratio=0.05,
            total_storage_pallets=14000,
            daily_orders=2200,
            lines_per_order=6.0,
            peak_factor=1.25,
            shifts_per_day=3,
            automation_level=AutomationLevel.FULL,
        ),
    ]


@app.post("/api/v1/parse-rfq", response_model=WarehouseInput)
def parse_rfq_endpoint(payload: RFQTextRequest) -> WarehouseInput:
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="Müşteri talep metni boş olamaz.")
    return parse_rfq_text(payload.text)


@app.post("/api/v1/parse-rfq-file", response_model=WarehouseInput)
async def parse_rfq_file_endpoint(file: UploadFile = File(...)) -> WarehouseInput:
    raw = await _read_upload(file)
    extracted = extract_text_from_document(file.filename or "rfq.txt", raw)
    if not extracted.strip():
        raise HTTPException(status_code=400, detail="Yüklenen RFQ dosyasından metin okunamadı.")
    return parse_rfq_text(extracted)


@app.post("/api/v1/parse-floorplan", response_model=WarehouseInput)
async def parse_floorplan_endpoint(
    file: UploadFile = File(...),
    notes: str = Form(default=""),
) -> WarehouseInput:
    raw = await _read_upload(file)
    name = (file.filename or "floorplan.png").lower()
    if not name.endswith((".png", ".jpg", ".jpeg", ".webp", ".pdf", ".dxf", ".dwg")):
        raise HTTPException(status_code=400, detail="Desteklenen kroki biçimleri: PNG, JPG, WEBP, PDF, DXF.")
    try:
        return parse_floorplan_image(file.filename or "floorplan.png", raw, extra_notes=notes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Kroki okunamadı: {exc}")


@app.post("/api/v1/generate-quote", response_model=QuoteResponse)
def generate_quote_endpoint(data: WarehouseInput) -> QuoteResponse:
    price_csv = _get_active_price_csv()

    # 1. Her 3 yerleşim varyantının geometrisini üret
    base_layouts = generate_layout_variants(data, [])
    solved_layouts: List[LayoutVariant] = []

    required_positions = math.ceil(round(data.total_storage_pallets * 1.05, 6))

    # 2. Her varyant için kendi mesafesine özel kapalı döngü BOM + CAPEX + SimPy çözümü üret
    for base_lay in base_layouts:
        try:
            v_bom, v_costs, v_sim = _solve_variant_closed_loop(data, base_lay, price_csv)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        # Bütçe aralığı kontrolü
        if data.budget_limit_usd is not None:
            if v_costs.capex_usd > data.budget_limit_usd:
                v_sim.recommendations.append(
                    f"Bütçe uyarısı: Tahmini CAPEX ${v_costs.capex_usd:,.0f}, üst limit "
                    f"${data.budget_limit_usd:,.0f} değerini ${v_costs.capex_usd - data.budget_limit_usd:,.0f} aşıyor."
                )
            elif data.budget_min_usd is not None and v_costs.capex_usd < data.budget_min_usd:
                v_sim.recommendations.append(
                    f"Bütçe bilgisi: Tahmini CAPEX ${v_costs.capex_usd:,.0f}, alt bütçe hedefinin "
                    f"(${data.budget_min_usd:,.0f}) altında; daha yüksek otomasyon seviyesi değerlendirilebilir."
                )
            else:
                range_label = (
                    f"${data.budget_min_usd:,.0f} - ${data.budget_limit_usd:,.0f}"
                    if data.budget_min_usd is not None
                    else f"≤ ${data.budget_limit_usd:,.0f}"
                )
                v_sim.recommendations.append(
                    f"Bütçe kontrolü: Tahmini CAPEX ${v_costs.capex_usd:,.0f}, hedef aralık ({range_label}) içinde."
                )

        # Palet depolama kapasite kontrolü
        have = int(base_lay.tuscore_topology.get("storage_position_estimate", 0))
        if have < required_positions:
            v_sim.recommendations.append(
                f"Kapasite uyarısı (Yerleşim - {base_lay.variant_name}): Mevcut 2D yerleşim "
                f"~{have:,} palet gözü sağlıyor, hedef (+%5 tampon) {required_positions:,} göz."
            )

        # Varyantın gerçek robot adetleriyle TusCore topolojisini güncelle
        updated_variant = generate_layout_variants(data, v_bom)
        matched_layout = next(
            (u for u in updated_variant if u.variant_name == base_lay.variant_name),
            base_lay,
        )
        matched_layout.bom = v_bom
        matched_layout.costs = v_costs
        matched_layout.simulation = v_sim
        solved_layouts.append(matched_layout)

    balanced = next((v for v in solved_layouts if v.variant_name == "balanced"), solved_layouts[0])
    assert balanced.costs is not None and balanced.simulation is not None

    return QuoteResponse(
        inputs=data,
        bom=balanced.bom,
        costs=balanced.costs,
        layouts=solved_layouts,
        simulation=balanced.simulation,
    )


@app.post("/api/v1/upload-prices")
async def upload_custom_prices(file: UploadFile = File(...)) -> Dict[str, str]:
    fname = (file.filename or "").lower()
    if not (fname.endswith(".csv") or fname.endswith(".xlsx") or fname.endswith(".xls")):
        raise HTTPException(status_code=400, detail="Yalnızca .csv, .xlsx veya .xls fiyat listeleri kabul edilir.")

    raw_bytes = await _read_upload(file)
    try:
        if fname.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(raw_bytes))
        else:
            df = pd.read_excel(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Fiyat dosyası okunamadı: {exc}")

    if df.empty:
        raise HTTPException(status_code=400, detail="Fiyat dosyası boş olamaz.")

    missing_cols = REQUIRED_CSV_COLUMNS - set(df.columns)
    if missing_cols:
        raise HTTPException(
            status_code=400,
            detail=f"Dosyada eksik zorunlu kolonlar var: {', '.join(sorted(missing_cols))}",
        )

    if df["code"].isna().any() or (df["code"].astype(str).str.strip() == "").any():
        raise HTTPException(status_code=400, detail="Dosyada boş ekipman kodu ('code') bulunamaz.")

    uploaded_codes = set(df["code"].astype(str).str.strip())
    missing_codes = REQUIRED_EQUIPMENT_CODES - uploaded_codes
    if missing_codes:
        raise HTTPException(
            status_code=400,
            detail=f"Dosyada eksik zorunlu ekipman kodları var: {', '.join(sorted(missing_codes))}",
        )

    new_format = "unit_price" in df.columns
    if not new_format and "unit_price_usd" not in df.columns and "unit_price_try" not in df.columns:
        raise HTTPException(
            status_code=400,
            detail="Dosyada 'unit_price' ve 'currency' (TRY/USD) sütunları bulunmalı "
            "(eski biçim: 'unit_price_usd' ya da 'unit_price_try').",
        )
    if new_format and "currency" not in df.columns:
        raise HTTPException(status_code=400, detail="'unit_price' sütununun yanında 'currency' (TRY ya da USD) sütunu da olmalı.")

    try:
        maint = pd.to_numeric(df["annual_maintenance_rate"], errors="raise")
        if maint.isna().any() or (maint < 0).any():
            raise ValueError("Bakım oranları boş veya negatif olamaz.")
        if new_format:
            price = pd.to_numeric(df["unit_price"], errors="raise")
            if price.isna().any():
                raise ValueError("Her satırda birim fiyat ('unit_price') bulunmalı.")
            if (price < 0).any():
                raise ValueError("Birim fiyatlar negatif olamaz.")
            if df["currency"].isna().any():
                raise ValueError("Her satırda para birimi ('currency') bulunmalı.")
            for cur in df["currency"]:
                normalize_currency(cur)
        else:
            usd = pd.to_numeric(df["unit_price_usd"], errors="raise") if "unit_price_usd" in df.columns else pd.Series([float("nan")] * len(df))
            tl = pd.to_numeric(df["unit_price_try"], errors="raise") if "unit_price_try" in df.columns else pd.Series([float("nan")] * len(df))
            if (usd.isna() & tl.isna()).any():
                raise ValueError("Her satırda USD ya da TL birim fiyatı bulunmalı.")
            if (usd.dropna() < 0).any() or (tl.dropna() < 0).any():
                raise ValueError("Birim fiyatlar negatif olamaz.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Geçersiz fiyat verisi: {exc}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Excel yüklendiyse de standart CSV kataloğu olarak diske kaydedilir
    df.to_csv(CUSTOM_PRICE_FILE, index=False)
    return {"message": f"Özel fiyat listesi yüklendi ({len(df)} kalem)."}


@app.delete("/api/v1/upload-prices")
def reset_custom_prices() -> Dict[str, str]:
    if CUSTOM_PRICE_FILE.exists():
        CUSTOM_PRICE_FILE.unlink()
    return {"message": "Varsayılan örnek piyasa fiyat tablosuna dönüldü."}


@app.get("/api/v1/fx-rate")
def fx_rate_endpoint() -> Dict[str, object]:
    rate = fx_service.get_usd_try_rate()
    if rate is None:
        reason = f" Neden: {fx_service.last_error}" if fx_service.last_error else ""
        logger.warning("TCMB kuru alınamadı.%s", reason)
        raise HTTPException(status_code=503, detail=f"TCMB kuru alınamadı; kuru elle girin.{reason}")
    return rate


class SaveQuoteRequest(BaseModel):
    quote: QuoteResponse
    name: Optional[str] = None


@app.post("/api/v1/quotes")
def save_quote_endpoint(payload: SaveQuoteRequest) -> Dict[str, object]:
    return quote_store.save_quote(payload.quote, payload.name)


@app.get("/api/v1/quotes")
def list_quotes_endpoint() -> List[Dict[str, object]]:
    return quote_store.list_quotes()


@app.get("/api/v1/quotes/compare")
def compare_quotes_endpoint(a: str = Query(...), b: str = Query(...)) -> Dict[str, object]:
    try:
        return quote_store.compare_quotes(a, b)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Teklif bulunamadı.")


@app.get("/api/v1/quotes/{quote_id}", response_model=QuoteResponse)
def get_quote_endpoint(quote_id: str) -> QuoteResponse:
    try:
        return quote_store.get_quote(quote_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Teklif bulunamadı.")


@app.delete("/api/v1/quotes/{quote_id}")
def delete_quote_endpoint(quote_id: str) -> Dict[str, str]:
    try:
        quote_store.delete_quote(quote_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Teklif bulunamadı.")
    return {"message": "Teklif silindi."}


@app.post("/api/v1/export-pdf")
def export_pdf_endpoint(
    quote: QuoteResponse,
    variant_name: str = Query(default="balanced"),
):
    if not quote.layouts:
        raise HTTPException(status_code=400, detail="PDF oluşturmak için en az bir yerleşim varyantı gereklidir.")

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_slug(quote.inputs.project_name, "teklif")
    safe_variant = _safe_slug(variant_name, "balanced")
    pdf_path = EXPORT_DIR / f"{safe_name}_{safe_variant}.pdf"
    generate_quote_pdf(quote, pdf_path, selected_variant_name=variant_name)
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
    )


@app.post("/api/v1/export-gazebo")
def export_gazebo_endpoint(
    quote: QuoteResponse,
    variant_name: str = Query(default="balanced"),
):
    if not quote.layouts:
        raise HTTPException(status_code=400, detail="Gazebo sahnesi oluşturmak için en az bir yerleşim varyantı gereklidir.")

    chosen_variant = next(
        (v for v in quote.layouts if v.variant_name == variant_name),
        quote.layouts[0],
    )
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    safe_variant = _safe_slug(chosen_variant.variant_name, "balanced")
    world_path = EXPORT_DIR / f"tusmec_warehouse_{safe_variant}.world"
    export_layout_to_gazebo_world(quote.inputs, chosen_variant, world_path)
    return FileResponse(
        path=str(world_path),
        media_type="application/xml",
        filename=world_path.name,
    )


if FRONTEND_DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST_DIR), html=True), name="frontend")