import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import pandas as pd

from app.layout_engine import generate_layout_variants
from app.schemas import (
    AutomationLevel,
    BOMItem,
    CostSummary,
    PALLETS_PER_BAY_WIDTH,
    RACK_BAY_LENGTH_M,
    RACK_TIER_HEIGHT_M,
    SPRINKLER_CLEARANCE_M,
    WarehouseInput,
)

DEFAULT_PRICE_CSV = Path(__file__).resolve().parent.parent / "data" / "equipment_prices.csv"

# Fiziksel yerleşim ve raf boyutlandırma sabitleri
PALLET_FOOTPRINT_M2 = 1.45          # Koridor payı dahil tek palet gözü taban alanı (m²)
STORAGE_RACK_BUFFER = 1.05          # Operasyonel boş göz tampon katsayısı (%5)

# Filo kapasite ve kuyruk kararlılık sabitleri
TOTE_MAX_LINES_PER_TRIP = 2.0       # Hafif AMR tote taşıyıcı maksimum satır kapasitesi
PALLETS_PER_TRIP_HEAVY = 1.0        # Ağır AMR sefer başına palet taşıma kapasitesi
TARGET_AMR_UTILIZATION = 0.78       # M/G/c kuyruk kararlılığı ve P95 <= 180sn hedef doluluk oranı

# Finansal referans sabitleri
ENGINEERING_INSTALL_RATE = 0.12     # Kurulum, saha haritalama ve devreye alma oranı
ANNUAL_OPERATOR_COST_USD = 14500.0  # Kur girilmezse kullanılan yıllık operatör maliyeti (USD, kaynaksız varsayım)
# Kur girilirse işçilik TL bazlı hesaplanır: 2026 asgari ücretin işveren maliyeti, "diğer sektörler",
# 2 puan SGK indirimli, aylık 40.214,03 TL x 12. Kaynak: PwC Türkiye (26 Aralık 2025).
# Bu bir TABAN değerdir; depo operatörleri çoğu zaman asgari ücretin üstünde kazanır.
ANNUAL_OPERATOR_COST_TRY = 482568.36
WORKING_DAYS_PER_YEAR = 300         # Yıllık aktif operasyon günü

# Manuel (temel) operasyon verim varsayımları. Kaynaksız, kaba kabuller.
MANUAL_PICKER_LINES_PER_HR = 45.0   # Elle toplama: satır/operatör/saat
MANUAL_FORKLIFT_MOVES_PER_HR = 18.0 # Forklift: palet hareketi/saat
MANUAL_PACKER_ORDERS_PER_HR = 32.0  # Elle paketleme: sipariş/istasyon operatörü/saat

# Otomasyonda toplama verimi, elle toplamanın kaç katı. Dematic, raftan-kişiye AMR'lerin
# elle arabalı toplamayı "çoğunlukla ikiye katladığını" yazıyor (kısmi otomasyon için kaynaklı).
# Tam otomasyon için 3 kaba bir varsayımdır, kaynağı yoktur.
PICK_PRODUCTIVITY_MULTIPLE = {"partial": 2.0, "full": 3.0}
AMRS_PER_SUPPORT_TECHNICIAN = 25.0  # Robot destek teknisyeni: kaba varsayım, kaynaksız
ELECTRICITY_RATE_USD_KWH = 0.12     # Endüstriyel elektrik birim maliyeti (USD/kWh)


SUPPORTED_CURRENCIES = {"USD", "TRY"}


def normalize_currency(value) -> str:
    """'TL' ve 'TRY' aynı kabul edilir. Desteklenmeyen para birimi ValueError verir."""
    cur = str(value).strip().upper()
    if cur == "TL":
        cur = "TRY"
    if cur not in SUPPORTED_CURRENCIES:
        raise ValueError(
            f"Desteklenmeyen para birimi: '{value}'. Şimdilik yalnızca TRY (TL) ve USD kullanılabilir."
        )
    return cur


def load_price_catalog(
    csv_path: Optional[Path] = None,
    fx_rate_try_per_usd: Optional[float] = None,
) -> Dict[str, dict]:
    """
    Birim fiyat ve yıllık bakım oranlarını içeren CSV kataloğunu yükler.

    Yeni biçim: `unit_price` + `currency` (TRY veya USD) sütunları; her satır kendi para biriminde yazılır.
    TRY satırları kur ile USD'ye çevrilir; kur yoksa ValueError verilir.

    Eski biçim de çalışır: `unit_price_usd` ve/veya `unit_price_try` sütunları.
    Orada TL dolu ve kur varsa TL kullanılır; yoksa USD fiyatı kullanılır.
    """
    path = csv_path or DEFAULT_PRICE_CSV
    df = pd.read_csv(path).dropna(subset=["code"])
    new_format = "unit_price" in df.columns
    has_try = "unit_price_try" in df.columns
    has_usd = "unit_price_usd" in df.columns
    catalog: Dict[str, dict] = {}
    for _, row in df.iterrows():
        code = str(row["code"]).strip()
        if not code:
            continue
        source = (
            str(row["source_url"]).strip()
            if "source_url" in df.columns and pd.notna(row.get("source_url"))
            else ""
        )
        if new_format:
            if "currency" not in df.columns or pd.isna(row.get("currency")):
                raise ValueError(f"'{code}' kaleminde 'currency' (TRY ya da USD) yazılmamış.")
            price = float(row["unit_price"])
            currency = normalize_currency(row["currency"])
            try_price = price if currency == "TRY" else None
            usd = price if currency == "USD" else None
            if try_price is not None and not fx_rate_try_per_usd:
                raise ValueError(
                    f"'{code}' kalemi TL fiyatlı; kur girilmeden USD'ye çevrilemez. "
                    "Kur alanını doldurun (TCMB kurunu alabilirsiniz)."
                )
        else:
            usd = float(row["unit_price_usd"]) if has_usd and pd.notna(row.get("unit_price_usd")) else None
            try_price = float(row["unit_price_try"]) if has_try and pd.notna(row.get("unit_price_try")) else None
        if try_price is not None and fx_rate_try_per_usd:
            usd = try_price / fx_rate_try_per_usd
            note = f"TL liste fiyatı ({try_price:,.0f} TL, kur {fx_rate_try_per_usd:g} ile USD'ye çevrildi)"
            if "price_note" in df.columns and pd.notna(row.get("price_note")):
                note += f"; {str(row['price_note']).strip()}"
            source = f"{note}. {source}".strip()
        elif usd is None:
            raise ValueError(
                f"'{code}' kalemi yalnızca TL fiyatlı; kur girilmeden USD'ye çevrilemez. "
                "Kur alanını doldurun (TCMB kurunu alabilirsiniz)."
            )
        catalog[code] = {
            "name": str(row["name"]).strip(),
            "category": str(row["category"]).strip(),
            "unit": str(row["unit"]).strip(),
            "unit_price_usd": float(usd),
            "annual_maintenance_rate": float(row["annual_maintenance_rate"]),
            # Opsiyonel sütun: fiyatın kaynağı. Boşsa fiyat "doğrulanmamış" sayılır.
            "price_source": source,
        }
    return catalog


def _expected_light_trips_per_order(mean_lines_per_order: float, light_share: float) -> float:
    """
    Kaydırılmış Poisson sipariş satır dağılımı (1 + Poisson(lambda)) altında
    kesikli ceil(light_lines / 2.0) beklentisini analitik olarak hesaplar.
    """
    if light_share <= 0.0:
        return 0.0
    lam = max(0.0, mean_lines_per_order - 1.0)
    expected_trips = 0.0
    for total_lines in range(1, 65):
        k = total_lines - 1
        pmf = math.exp(-lam) * (lam ** k) / math.factorial(k) if lam > 0 else (1.0 if k == 0 else 0.0)
        exp_light_lines = total_lines * light_share
        expected_trips += pmf * math.ceil(exp_light_lines / TOTE_MAX_LINES_PER_TRIP)
    return max(0.1, expected_trips)


def calculate_sizing_and_cost(
    data: WarehouseInput,
    custom_price_csv: Optional[Path] = None,
    avg_travel_distance_m: Optional[float] = None,
    fleet_overrides: Optional[Dict[str, int]] = None,
) -> Tuple[List[BOMItem], CostSummary, dict]:
    """
    Depo parametrelerinden deterministik ekipman adetlerini ve finansal özeti üretir.
    fleet_overrides verilirse (kapalı döngü optimizasyonu), ilgili ekipman adetlerini uygular.
    """
    catalog = load_price_catalog(custom_price_csv, data.fx_rate_try_per_usd)
    overrides = fleet_overrides or {}

    # 1. Alan dağılımı ve hacimsel raf kapasitesi
    gross_area_m2 = data.length_m * data.width_m
    dock_zone_area_m2 = min(gross_area_m2 * 0.22, 10.0 * data.width_m)
    process_zone_area_m2 = gross_area_m2 * 0.12
    net_storage_area_m2 = max(
        gross_area_m2 * 0.50,
        gross_area_m2 - dock_zone_area_m2 - process_zone_area_m2,
    )

    usable_height_m = max(2.0, data.clear_height_m - SPRINKLER_CLEARANCE_M)
    rack_tiers = max(1, int(usable_height_m // RACK_TIER_HEIGHT_M))

    max_physical_pallets = int((net_storage_area_m2 / PALLET_FOOTPRINT_M2) * rack_tiers)
    required_rack_positions = math.ceil(data.total_storage_pallets * STORAGE_RACK_BUFFER)
    required_rack_meters = round(
        (required_rack_positions / (PALLETS_PER_BAY_WIDTH * rack_tiers)) * RACK_BAY_LENGTH_M,
        1,
    )

    # 2. Saatlik talep profili ve ortalama taşıma mesafesi
    effective_hours_per_day = data.shifts_per_day * 7.5
    avg_hourly_orders = data.daily_orders / effective_hours_per_day
    avg_hourly_lines = avg_hourly_orders * data.lines_per_order
    peak_hourly_orders = avg_hourly_orders * data.peak_factor
    peak_hourly_lines = peak_hourly_orders * data.lines_per_order

    if avg_travel_distance_m is not None:
        est_avg_travel_m = float(avg_travel_distance_m)
    else:
        est_avg_travel_m = float(generate_layout_variants(data, [])[0].avg_travel_distance_m)

    ratio_sum = data.pallet_ratio + data.case_ratio + data.piece_ratio
    if ratio_sum <= 0:
        p_ratio, c_ratio, u_ratio = 0.4, 0.4, 0.2
    else:
        p_ratio = data.pallet_ratio / ratio_sum
        c_ratio = data.case_ratio / ratio_sum
        u_ratio = data.piece_ratio / ratio_sum

    light_share = c_ratio + u_ratio
    light_lines_per_hour = peak_hourly_lines * light_share
    heavy_lines_per_hour = peak_hourly_lines * p_ratio

    # Analitik kesikli Poisson sefer talebi
    exp_light_trips_per_order = _expected_light_trips_per_order(data.lines_per_order, light_share)
    light_trips_per_hour = peak_hourly_orders * exp_light_trips_per_order
    heavy_trips_per_hour = heavy_lines_per_hour / PALLETS_PER_TRIP_HEAVY

    # 3. Otomasyon seviyesine göre filo ve hat boyutlandırma
    light_amr_count = 0
    heavy_amr_count = 0
    forklift_count = 0
    conveyor_meters = 0.0

    if data.automation_level == AutomationLevel.MANUAL:
        conveyor_meters = round(max(12.0, data.width_m * 0.35), 1)
        manual_trips_per_hour = heavy_trips_per_hour + light_trips_per_hour
        forklift_cycle_sec = (2.0 * est_avg_travel_m / 1.2) + 24.0
        forklift_cap_per_unit = (3600.0 / forklift_cycle_sec) * TARGET_AMR_UTILIZATION
        forklift_count = max(2, math.ceil(manual_trips_per_hour / forklift_cap_per_unit))
        operators_per_shift = max(4, math.ceil(peak_hourly_orders / 28.0) + forklift_count)

    elif data.automation_level == AutomationLevel.PARTIAL:
        conveyor_meters = round((data.length_m * 0.55) + (data.dock_count * 4.0), 1)

        light_cycle_sec = (2.0 * est_avg_travel_m / 1.5) + 18.0
        light_cap_per_amr = (3600.0 / light_cycle_sec) * TARGET_AMR_UTILIZATION
        light_amr_count = max(1, math.ceil(light_trips_per_hour / light_cap_per_amr)) if light_lines_per_hour > 0 else 0

        heavy_cycle_sec = (2.0 * est_avg_travel_m / 1.1) + 25.0
        heavy_cap_per_amr = (3600.0 / heavy_cycle_sec) * TARGET_AMR_UTILIZATION
        heavy_amr_count = max(1, math.ceil(heavy_trips_per_hour / heavy_cap_per_amr)) if heavy_lines_per_hour > 0 else 0

        forklift_count = max(1, math.ceil(data.total_storage_pallets / 3500.0))
        operators_per_shift = max(3, math.ceil(peak_hourly_orders / 38.0) + forklift_count)

    else:  # AutomationLevel.FULL
        conveyor_meters = round((data.length_m * 1.1) + (data.width_m * 0.4) + (data.dock_count * 6.0), 1)

        light_cycle_sec = (2.0 * est_avg_travel_m / 1.6) + 15.0
        light_cap_per_amr = (3600.0 / light_cycle_sec) * TARGET_AMR_UTILIZATION
        light_amr_count = max(2, math.ceil(light_trips_per_hour / light_cap_per_amr)) if light_lines_per_hour > 0 else 0

        heavy_cycle_sec = (2.0 * est_avg_travel_m / 1.2) + 22.0
        heavy_cap_per_amr = (3600.0 / heavy_cycle_sec) * TARGET_AMR_UTILIZATION
        heavy_amr_count = max(1, math.ceil(heavy_trips_per_hour / heavy_cap_per_amr)) if heavy_lines_per_hour > 0 else 0

        forklift_count = 1 if rack_tiers > 4 else 0
        operators_per_shift = max(2, math.ceil(peak_hourly_orders / 60.0))

    # Kullanıcı doğrudan sahne komutuyla sabit AMR sayısı verdiyse uygula
    if data.target_amr_count is not None and data.automation_level != AutomationLevel.MANUAL:
        total_req = data.target_amr_count
        if total_req == 0:
            light_amr_count, heavy_amr_count = 0, 0
        else:
            heavy_amr_count = max(0, round(total_req * p_ratio))
            light_amr_count = max(0, total_req - heavy_amr_count)

    # Kapalı döngü SimPy iyileştirmelerini uygula
    if "AMR_LIGHT" in overrides:
        light_amr_count = overrides["AMR_LIGHT"]
    if "AMR_HEAVY" in overrides:
        heavy_amr_count = overrides["AMR_HEAVY"]
    if "FORKLIFT_MAN" in overrides:
        forklift_count = overrides["FORKLIFT_MAN"]

    total_amrs = light_amr_count + heavy_amr_count
    charger_count = math.ceil(total_amrs / 3.0) if total_amrs > 0 else 0
    packing_station_count = overrides.get("PACK_STN", max(2, math.ceil(peak_hourly_orders / 35.0)))

    # 4. Ekipman ve yazılım listesi (BOM) oluşturma (Raf gözü + Raf metresi dahil)
    quantities = {
        "RACK_STD": float(required_rack_positions),
        "RACK_METER": float(required_rack_meters),
        "CONV_BELT": float(conveyor_meters),
        "AMR_LIGHT": float(light_amr_count),
        "AMR_HEAVY": float(heavy_amr_count),
        "CHG_STN": float(charger_count),
        "PACK_STN": float(packing_station_count),
        "FORKLIFT_MAN": float(forklift_count),
        "TUSCORE_LIC": float(total_amrs),
    }

    bom: List[BOMItem] = []
    hardware_subtotal = 0.0
    annual_maintenance_cost = 0.0
    annual_software_cost = 0.0

    core_codes = [c for c in quantities if c != "RACK_METER"]
    missing_codes = [code for code in core_codes if quantities[code] > 0 and code not in catalog]
    if missing_codes:
        raise ValueError(
            "Fiyat listesinde eksik ekipman kodu var: " + ", ".join(missing_codes)
            + ". Teklif eksik çıkmaması için hesaplama durduruldu."
        )

    for code, qty in quantities.items():
        if qty <= 0:
            continue
        if code == "RACK_METER":
            # Raf uzunluğu bilgi ve ihale metrajı satırıdır; fiyatı RACK_STD göz bedeline dahildir (çifte sayım önlenir)
            bom.append(
                BOMItem(
                    code="RACK_METER",
                    name="Selektif Palet Rafı Toplam Hat Metrajı (2.7m Travers Modülü)",
                    category="storage_metric",
                    quantity=qty,
                    unit="metre",
                    unit_price_usd=0.0,
                    total_price_usd=0.0,
                )
            )
            continue

        item_meta = catalog[code]
        total_price = round(qty * item_meta["unit_price_usd"], 2)
        bom.append(
            BOMItem(
                code=code,
                name=item_meta["name"],
                category=item_meta["category"],
                quantity=qty,
                unit=item_meta["unit"],
                unit_price_usd=item_meta["unit_price_usd"],
                total_price_usd=total_price,
                price_source=item_meta.get("price_source", ""),
            )
        )
        if item_meta["category"] == "software":
            annual_software_cost += total_price
        else:
            hardware_subtotal += total_price
            annual_maintenance_cost += total_price * item_meta["annual_maintenance_rate"]

    # 5. CAPEX, OPEX ve Artımlı Yatırım Bazlı ROI Hesabı
    engineering_and_install_cost = hardware_subtotal * ENGINEERING_INSTALL_RATE
    capex_usd = round(hardware_subtotal + engineering_and_install_cost, 2)
    capex_min_usd = round(capex_usd * 0.80, 2)
    capex_max_usd = round(capex_usd * 1.20, 2)

    # Referans tam manuel operasyon (temel durum): kişi sayıları
    scheduled_lines_hr = avg_hourly_lines * 1.15
    scheduled_orders_hr = avg_hourly_orders * 1.15
    manual_pickers_per_shift = math.ceil((scheduled_lines_hr * (1.0 - p_ratio)) / MANUAL_PICKER_LINES_PER_HR)
    manual_forklifts_per_shift = max(2, math.ceil((scheduled_lines_hr * p_ratio) / MANUAL_FORKLIFT_MOVES_PER_HR))
    manual_packers_per_shift = max(2, math.ceil(scheduled_orders_hr / MANUAL_PACKER_ORDERS_PER_HR))

    # Otomasyonlu senaryoda personel: paketleme elle kalır, toplama verimi katsayıyla artar,
    # forklift sürücüleri ve robot destek teknisyeni eklenir. (Eskiden yalnızca sipariş/saat
    # oranıyla hesaplanıyordu; paketleyiciler ve palet hareketi eksik kalıyordu.)
    if data.automation_level != AutomationLevel.MANUAL:
        multiple = PICK_PRODUCTIVITY_MULTIPLE["full" if data.automation_level == AutomationLevel.FULL else "partial"]
        support_techs = math.ceil(total_amrs / AMRS_PER_SUPPORT_TECHNICIAN) if total_amrs > 0 else 0
        operators_per_shift = (
            math.ceil(manual_pickers_per_shift / multiple)
            + manual_packers_per_shift
            + forklift_count
            + support_techs
        )

    annual_energy_usd = round(
        (total_amrs * 1.4 + conveyor_meters * 0.08 + forklift_count * 2.5)
        * effective_hours_per_day
        * WORKING_DAYS_PER_YEAR
        * ELECTRICITY_RATE_USD_KWH,
        2,
    )
    fx_rate = data.fx_rate_try_per_usd
    operator_cost_usd = ANNUAL_OPERATOR_COST_TRY / fx_rate if fx_rate else ANNUAL_OPERATOR_COST_USD
    labor_cost_basis = (
        f"Operatör maliyeti: asgari ücret işveren maliyeti {ANNUAL_OPERATOR_COST_TRY:,.0f} TL/yıl, kur {fx_rate:g} TL/USD"
        if fx_rate
        else f"Operatör maliyeti: varsayım {ANNUAL_OPERATOR_COST_USD:,.0f} USD/yıl (kur girilmedi)"
    )
    annual_labor_usd = round(operators_per_shift * data.shifts_per_day * operator_cost_usd, 2)
    annual_opex_usd = round(
        annual_maintenance_cost + annual_software_cost + annual_energy_usd + annual_labor_usd,
        2,
    )


    baseline_manual_operators = (
        manual_pickers_per_shift + manual_forklifts_per_shift + manual_packers_per_shift
    )
    baseline_manual_labor_usd = (
        baseline_manual_operators * data.shifts_per_day * operator_cost_usd
    )
    forklift_unit_price = (
        catalog["FORKLIFT_MAN"]["unit_price_usd"] if "FORKLIFT_MAN" in catalog else 32000.0
    )
    rack_unit_price = (
        catalog["RACK_STD"]["unit_price_usd"] if "RACK_STD" in catalog else 95.0
    )
    baseline_manual_capex_usd = (
        (required_rack_positions * rack_unit_price)
        + (manual_forklifts_per_shift * forklift_unit_price)
    ) * (1.0 + ENGINEERING_INSTALL_RATE)

    incremental_automation_capex = round(max(0.0, capex_usd - baseline_manual_capex_usd), 2)

    baseline_forklift_opex_usd = manual_forklifts_per_shift * (
        forklift_unit_price * 0.12
        + (2.5 * effective_hours_per_day * WORKING_DAYS_PER_YEAR * ELECTRICITY_RATE_USD_KWH)
    )
    baseline_manual_total_opex_usd = baseline_manual_labor_usd + baseline_forklift_opex_usd

    net_annual_savings = baseline_manual_total_opex_usd - annual_opex_usd
    if data.automation_level != AutomationLevel.MANUAL and net_annual_savings > 5000 and incremental_automation_capex > 0:
        roi_years = round(incremental_automation_capex / net_annual_savings, 1)
    else:
        roi_years = None

    costs = CostSummary(
        capex_usd=capex_usd,
        capex_min_usd=capex_min_usd,
        capex_max_usd=capex_max_usd,
        incremental_automation_capex_usd=incremental_automation_capex,
        annual_opex_usd=annual_opex_usd,
        roi_years=roi_years,
        fx_rate_try_per_usd=fx_rate,
        labor_cost_basis=labor_cost_basis,
    )

    metrics = {
        "gross_area_m2": gross_area_m2,
        "net_storage_area_m2": round(net_storage_area_m2, 1),
        "rack_tiers": rack_tiers,
        "required_rack_positions": required_rack_positions,
        "required_rack_meters": required_rack_meters,
        "max_physical_pallets": max_physical_pallets,
        "capacity_overflow": required_rack_positions > max_physical_pallets,
        "peak_hourly_orders": round(peak_hourly_orders, 1),
        "peak_hourly_lines": round(peak_hourly_lines, 1),
        "est_avg_travel_m": round(est_avg_travel_m, 2),
        "batch_lines_light": TOTE_MAX_LINES_PER_TRIP,
        "light_amr_count": light_amr_count,
        "heavy_amr_count": heavy_amr_count,
        "forklift_count": forklift_count,
        "packing_station_count": packing_station_count,
        "operators_per_shift": operators_per_shift,
    }

    return bom, costs, metrics