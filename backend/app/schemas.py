from enum import Enum
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

# Ortak fiziksel raf boyutlandırma sabitleri
RACK_TIER_HEIGHT_M = 1.65           # Standart Euro palet raf kat yüksekliği (m)
SPRINKLER_CLEARANCE_M = 1.20        # Tavan sprinkler ve kiriş emniyet boşluğu (m)
PALLETS_PER_BAY_WIDTH = 3           # Standart 2.7m travers modülündeki yan yana Euro palet sayısı
RACK_BAY_LENGTH_M = 2.85            # Travers (2.70m) + dikme ayak payı (0.15m)


class AutomationLevel(str, Enum):
    MANUAL = "manual"
    PARTIAL = "partial"
    FULL = "full"


class WarehouseInput(BaseModel):
    project_name: str = Field(default="3PL Depo Teklif Projesi", description="Proje veya müşteri adı")
    length_m: float = Field(..., gt=10, le=500, description="Bina uzunluğu (metre)")
    width_m: float = Field(..., gt=10, le=500, description="Bina genişliği (metre)")
    clear_height_m: float = Field(default=9.0, gt=3, le=30, description="Net tavan yüksekliği (metre)")
    column_spacing_m: float = Field(default=12.0, gt=4, le=30, description="Kolon aks aralığı (metre)")
    dock_count: int = Field(default=4, ge=1, le=60, description="Kabul ve sevkiyat rampa sayısı")

    sku_count: int = Field(default=5000, ge=1, le=500000, description="Toplam SKU çeşidi")
    pallet_ratio: float = Field(default=0.40, ge=0, le=1, description="Paletli ürün hacim oranı")
    case_ratio: float = Field(default=0.40, ge=0, le=1, description="Kolili ürün hacim oranı")
    piece_ratio: float = Field(default=0.20, ge=0, le=1, description="Parça (adet) ürün hacim oranı")
    total_storage_pallets: int = Field(default=2500, ge=50, le=100000, description="Hedef palet stok kapasitesi")

    daily_orders: int = Field(default=2000, ge=10, le=50000, description="Günlük ortalama sipariş adedi")
    lines_per_order: float = Field(default=3.0, ge=1.0, le=50.0, description="Sipariş başına ortalama satır sayısı")
    peak_factor: float = Field(default=1.3, ge=1.0, le=3.0, description="Pik dönem talep çarpanı")
    shifts_per_day: int = Field(default=2, ge=1, le=3, description="Günlük vardiya sayısı (1 vardiya = 8 saat)")

    automation_level: AutomationLevel = Field(default=AutomationLevel.PARTIAL)
    budget_min_usd: Optional[float] = Field(default=None, ge=0, description="Müşteri alt bütçe hedefi (USD)")
    budget_limit_usd: Optional[float] = Field(default=None, gt=0, description="Müşteri üst bütçe sınırı (USD)")
    fx_rate_try_per_usd: Optional[float] = Field(
        default=None, gt=0, le=1000,
        description="Elle girilen kur (1 USD kaç TL). Girilirse işçilik TL bazlı hesaplanır ve tutarlar TL olarak da gösterilir.",
    )
    fx_source: Optional[Literal["tcmb", "manual"]] = Field(default=None, description="Kurun kaynağı: TCMB veya elle girilen")
    fx_date: Optional[str] = Field(default=None, description="TCMB kur bülteninin tarihi (GG.AA.YYYY)")
    display_currency: Literal["USD", "TRY"] = Field(
        default="USD",
        description="Tutarların gösterim para birimi. TRY için kur girilmiş olmalıdır; hesaplar USD bazlı kalır.",
    )
    target_aisle_count: Optional[int] = Field(default=None, ge=1, le=80, description="İstenen koridor sayısı (opsiyonel)")
    target_amr_count: Optional[int] = Field(default=None, ge=0, le=200, description="İstenen sabit AMR sayısı (opsiyonel)")
    assumed_fields: List[str] = Field(default_factory=list, description="Varsayılan atanan parametreler")

    @model_validator(mode="after")
    def validate_fields(self) -> "WarehouseInput":
        if (self.pallet_ratio + self.case_ratio + self.piece_ratio) <= 0:
            raise ValueError("Palet, koli ve parça ürün oranlarının toplamı sıfırdan büyük olmalıdır.")
        if (
            self.budget_min_usd is not None
            and self.budget_limit_usd is not None
            and self.budget_min_usd > self.budget_limit_usd
        ):
            raise ValueError("Alt bütçe limiti, üst bütçe limitinden büyük olamaz.")
        if self.display_currency == "TRY" and self.fx_rate_try_per_usd is None:
            raise ValueError("TL gösterimi için kur (1 USD = ? TL) girilmelidir.")
        return self


class BOMItem(BaseModel):
    code: str
    name: str
    category: str
    quantity: float
    unit: str
    unit_price_usd: float
    total_price_usd: float
    price_source: str = ""  # fiyatın kaynağı (URL/belge); boşsa doğrulanmamış


class CostSummary(BaseModel):
    capex_usd: float
    capex_min_usd: float
    capex_max_usd: float
    incremental_automation_capex_usd: float
    annual_opex_usd: float
    roi_years: Optional[float] = None
    fx_rate_try_per_usd: Optional[float] = None
    labor_cost_basis: str = ""


class ZoneBlock(BaseModel):
    zone_type: str  # receiving, storage, picking, packing, shipping, charging, column
    x: float
    y: float
    width: float
    height: float
    z_height: float = 0.0


class RobotNode(BaseModel):
    robot_id: str
    robot_type: str
    x: float
    y: float
    theta: float = 0.0
    max_speed_mps: float = 1.5
    payload_kg: float = 500.0


class SimulationResult(BaseModel):
    hourly_order_capacity: float
    hourly_line_capacity: float
    target_hourly_orders: float
    is_target_met: bool
    bottleneck_resource: str
    resource_utilization: Dict[str, float]
    avg_wait_time_sec: float = 0.0
    p95_wait_time_sec: float = 0.0
    replication_count: int = 25
    closed_loop_iterations: int = 1
    recommendations: List[str]
    limitations: List[str] = Field(default_factory=list)


class LayoutVariant(BaseModel):
    variant_name: str  # balanced, high_density, high_throughput
    grid_resolution_m: float = 0.5
    grid_matrix: List[List[int]]  # 0: koridor, 1: raf, 2: rampa, 3: paketleme, 4: şarj, 5: kolon, 6: toplama
    zones: List[ZoneBlock]
    avg_travel_distance_m: float
    tuscore_topology: Dict
    bom: List[BOMItem] = Field(default_factory=list)
    costs: Optional[CostSummary] = None
    simulation: Optional[SimulationResult] = None


class QuoteResponse(BaseModel):
    inputs: WarehouseInput
    bom: List[BOMItem]
    costs: CostSummary
    layouts: List[LayoutVariant]
    simulation: SimulationResult
    quote_number: Optional[str] = None
    created_at: Optional[str] = None