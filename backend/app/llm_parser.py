import base64
import io
import json
import logging
import os
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from openai import OpenAI

from app.schemas import AutomationLevel, WarehouseInput

logger = logging.getLogger(__name__)

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def _load_backend_dotenv() -> None:
    """Ek paket gerektirmeden backend/.env dosyasındaki anahtarları ortama yükler."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


_load_backend_dotenv()

SYSTEM_PROMPT = """
Sen bir 3PL depo otomasyonu ve intralojistik mühendislik asistanısın.
Görevin, müşterinin serbest metin olarak verdiği depo talebinden (RFQ) veya doğrudan sahne komutundan
fiziksel ve operasyonel parametreleri çıkarmaktır.
Metinde açıkça belirtilmeyen alanlar için JSON içinde null döndür.

Döndüreceğin JSON anahtarları birebir şu şemaya uymalıdır:
{
  "project_name": string | null,
  "length_m": float | null,
  "width_m": float | null,
  "clear_height_m": float | null,
  "column_spacing_m": float | null,
  "dock_count": int | null,
  "sku_count": int | null,
  "pallet_ratio": float | null,
  "case_ratio": float | null,
  "piece_ratio": float | null,
  "total_storage_pallets": int | null,
  "daily_orders": int | null,
  "lines_per_order": float | null,
  "peak_factor": float | null,
  "shifts_per_day": int | null,
  "automation_level": "manual" | "partial" | "full" | null,
  "budget_min_usd": float | null,
  "budget_limit_usd": float | null,
  "target_aisle_count": int | null,
  "target_amr_count": int | null
}
"""

FIELD_LABELS_TR = {
    "length_m": "Bina uzunluğu (varsayılan: 60.0 m)",
    "width_m": "Bina genişliği (varsayılan: 40.0 m)",
    "clear_height_m": "Net tavan yüksekliği (varsayılan: 9.0 m)",
    "column_spacing_m": "Kolon aks aralığı (varsayılan: 12.0 m)",
    "dock_count": "Rampa sayısı (varsayılan: 4 adet)",
    "sku_count": "SKU çeşidi (varsayılan: 5000 SKU)",
    "pallet_ratio": "Paletli ürün oranı (varsayılan: %40)",
    "case_ratio": "Kolili ürün oranı (varsayılan: %40)",
    "piece_ratio": "Parça ürün oranı (varsayılan: %20)",
    "total_storage_pallets": "Hedef stok kapasitesi (varsayılan: 2500 palet)",
    "daily_orders": "Günlük sipariş adedi (varsayılan: 2000 sipariş)",
    "lines_per_order": "Sipariş başına satır (varsayılan: 3.0 satır)",
    "peak_factor": "Pik dönem çarpanı (varsayılan: 1.3x)",
    "shifts_per_day": "Günlük vardiya sayısı (varsayılan: 2 vardiya)",
    "automation_level": "Otomasyon seviyesi (varsayılan: Kısmi/Hibrit)",
}

DEFAULT_VALUES: Dict[str, Any] = {
    "project_name": "3PL Depo Teklif Projesi",
    "length_m": 60.0,
    "width_m": 40.0,
    "clear_height_m": 9.0,
    "column_spacing_m": 12.0,
    "dock_count": 4,
    "sku_count": 5000,
    "pallet_ratio": 0.40,
    "case_ratio": 0.40,
    "piece_ratio": 0.20,
    "total_storage_pallets": 2500,
    "daily_orders": 2000,
    "lines_per_order": 3.0,
    "peak_factor": 1.3,
    "shifts_per_day": 2,
    "automation_level": AutomationLevel.PARTIAL,
    "budget_min_usd": None,
    "budget_limit_usd": None,
    "target_aisle_count": None,
    "target_amr_count": None,
}

NUMERIC_BOUNDS: Dict[str, tuple] = {
    "length_m": (11.0, 500.0),
    "width_m": (11.0, 500.0),
    "clear_height_m": (3.5, 30.0),
    "column_spacing_m": (5.0, 30.0),
    "dock_count": (1, 60),
    "sku_count": (1, 500_000),
    "total_storage_pallets": (50, 100_000),
    "daily_orders": (10, 50_000),
    "lines_per_order": (1.0, 50.0),
    "peak_factor": (1.0, 3.0),
    "shifts_per_day": (1, 3),
    "target_aisle_count": (1, 80),
    "target_amr_count": (0, 200),
}


def _parse_numeric_token(raw_num: str, has_unit_multiplier: bool) -> float:
    cleaned = raw_num.strip()
    if has_unit_multiplier:
        return float(cleaned.replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", cleaned):
        return float(cleaned.replace(".", ""))
    return float(cleaned.replace(",", "."))


_PCT_SUFFIX = r"(?:['’]?\s*(?:si|sı|su|sü|i|ı|u|ü))?"
# "%60 palet", "yüzde 30 koli", "yüzde 20'si palet", "%80'i palet"
PCT_BEFORE = (
    r"(?:%\s*|yüzde\s*)(\d+(?:[.,]\d+)?)" + _PCT_SUFFIX + r"\s*(?:oranında\s*)?(palet|koli|case|parça|parca|piece)"
)
# "palet (%80)", "palet %80", "palet yüzde 80"
PCT_AFTER = r"(palet|koli|parça|parca)\w*\s*[(:]?\s*(?:%\s*|yüzde\s*)(\d+(?:[.,]\d+)?)"


def _fallback_regex_parse(text: str) -> Dict[str, Any]:
    lower = text.lower()
    extracted: Dict[str, Any] = {}

    dim_match = re.search(r"(\d+(?:[.,]\d+)?)\s*m?\s*[xX×*]\s*(\d+(?:[.,]\d+)?)\s*m?", lower)
    if dim_match:
        d1 = float(dim_match.group(1).replace(",", "."))
        d2 = float(dim_match.group(2).replace(",", "."))
        extracted["length_m"] = max(d1, d2)
        extracted["width_m"] = min(d1, d2)

    if "length_m" not in extracted:
        area_match = re.search(
            r"(\d+(?:[.,]\d+)?)\s*(bin\s*)?(?:m2|m²|metrekare|metre\s*kare|m\^2)", lower
        )
        if area_match:
            area = _parse_numeric_token(area_match.group(1), has_unit_multiplier=bool(area_match.group(2)))
            if area_match.group(2):
                area *= 1000
            if 100 <= area <= 100000:
                # Yalnızca alan verildi: boy/en oranı bilinmiyor, 3:2 varsayılır ve açıkça belirtilir.
                width = math.sqrt(area / 1.5)
                extracted["length_m"] = round(width * 1.5, 1)
                extracted["width_m"] = round(width, 1)
                extracted["_notes"] = [
                    f"Bina ölçüsü: yalnızca {area:,.0f} m² verildi; boy/en oranı 3:2 varsayılarak "
                    f"{extracted['length_m']} x {extracted['width_m']} m alındı (gerçek ölçüyü girin)"
                ]

    height_match = re.search(r"(?:tavan|yükseklik|height)[^\d]{0,15}(\d+(?:[.,]\d+)?)\s*m", lower)
    if height_match:
        extracted["clear_height_m"] = float(height_match.group(1).replace(",", "."))

    dock_match = re.search(r"(\d+)\s*(?:adet\s*)?(?:rampa|yükleme\s*kapısı|dock)", lower)
    if dock_match:
        extracted["dock_count"] = int(dock_match.group(1))

    aisle_match = re.search(r"(\d+)\s*(?:adet\s*)?(?:koridor|aisle)", lower)
    if aisle_match:
        extracted["target_aisle_count"] = int(aisle_match.group(1))

    amr_match = re.search(r"(\d+)\s*(?:adet\s*)?(?:amr|robot)\b", lower)
    if amr_match:
        extracted["target_amr_count"] = int(amr_match.group(1))

    # Oran ifadeleri ("%60 palet", "yüzde 30 koli", "palet oranı %60") önce okunur ve metinden çıkarılır;
    # böylece "%60 palet" yanlışlıkla 60 palet depolama olarak okunmaz.
    ratio_keys = {"palet": "pallet_ratio", "koli": "case_ratio", "case": "case_ratio",
                  "parça": "piece_ratio", "parca": "piece_ratio", "piece": "piece_ratio"}
    scrubbed = lower
    for m in list(re.finditer(
        PCT_BEFORE, scrubbed
    )):
        extracted[ratio_keys[m.group(2)]] = float(m.group(1).replace(",", ".")) / 100.0
    scrubbed = re.sub(PCT_BEFORE, " ", scrubbed)
    # "palet (%80)", "ağırlıklı palet %80", "palet yüzde 80"
    for m in list(re.finditer(PCT_AFTER, scrubbed)):
        extracted.setdefault(ratio_keys[m.group(1)], float(m.group(2).replace(",", ".")) / 100.0)
    scrubbed = re.sub(PCT_AFTER, " ", scrubbed)
    for m in list(re.finditer(
        r"(palet|koli|parça|parca)\w*\s*(?:oranı|payı)[^\d]{0,8}(?:%|yüzde)?\s*(\d+(?:[.,]\d+)?)", scrubbed
    )):
        extracted[ratio_keys[m.group(1)]] = float(m.group(2).replace(",", ".")) / 100.0
    scrubbed = re.sub(
        r"(palet|koli|parça|parca)\w*\s*(?:oranı|payı)[^\d]{0,8}(?:%|yüzde)?\s*(\d+(?:[.,]\d+)?)", " ", scrubbed
    )

    num_words = {"bir": 1, "iki": 2, "üç": 3, "uc": 3}
    shift_match = re.search(r"(\d+|bir|iki|üç|uc)\s*(?:'?\s*)vardiya", lower) or re.search(
        r"vardiya\s*(?:sayısı)?[^\d]{0,10}(\d)", lower
    )
    if shift_match:
        tok = shift_match.group(1)
        extracted["shifts_per_day"] = num_words.get(tok, int(tok) if tok.isdigit() else None)

    lines_match = (
        re.search(
            r"sipariş\w*\s*(?:başına|basina|başı|başına\s*ortalama)\s*(?:ortalama\s*)?(\d+(?:[.,]\d+)?)\s*(?:satır|kalem|ürün)",
            lower,
        )
        or re.search(r"(\d+(?:[.,]\d+)?)\s*(?:satır|kalem)\s*(?:/|\s)\s*sipariş", lower)
        or re.search(r"ortalama\s*(\d+(?:[.,]\d+)?)\s*(?:satır|kalem)", lower)
    )
    if lines_match:
        extracted["lines_per_order"] = float(lines_match.group(1).replace(",", "."))

    pallet_match = re.search(r"(\d+(?:[.,]\d+)?)\s*(bin\s*|k\b)?\s*(?:adet\s*)?palet", scrubbed)
    if pallet_match:
        has_bin = bool(pallet_match.group(2))
        val = _parse_numeric_token(pallet_match.group(1), has_unit_multiplier=has_bin)
        if has_bin:
            val *= 1000
        extracted["total_storage_pallets"] = int(round(val))

    order_match = re.search(
        r"(?:günlük|günde|gün\s*başına|gün\s*basina|her\s*gün|daily)[^\d]{0,35}(\d+(?:[.,]\d+)?)\s*(bin\s*|k\b)?\s*(?:adet\s*)?(?:sipariş|order)",
        lower,
    )
    if order_match:
        has_bin = bool(order_match.group(2))
        val = _parse_numeric_token(order_match.group(1), has_unit_multiplier=has_bin)
        if has_bin:
            val *= 1000
        extracted["daily_orders"] = int(round(val))

    sku_match = re.search(r"(\d+(?:[.,]\d+)?)\s*(bin\s*|k\b)?\s*(?:adet\s*)?(?:sku|çeşit)", lower)
    if sku_match:
        has_bin = bool(sku_match.group(2))
        val = _parse_numeric_token(sku_match.group(1), has_unit_multiplier=has_bin)
        if has_bin:
            val *= 1000
        extracted["sku_count"] = int(round(val))

    # Bütçe aralığı ("500 bin - 750 bin dolar") veya tek üst limit
    range_match = re.search(
        r"(\d+(?:[.,]\d+)?)\s*(bin|k|milyon|m)?\s*[-–]\s*(\d+(?:[.,]\d+)?)\s*(bin|k|milyon|m)?\s*(?:\$|usd|dolar)",
        lower,
    )
    if range_match:
        v1 = _parse_numeric_token(range_match.group(1), bool(range_match.group(2)))
        m1 = (range_match.group(2) or range_match.group(4) or "").strip()
        if m1 in ("milyon", "m"):
            v1 *= 1_000_000
        elif m1 in ("bin", "k"):
            v1 *= 1_000

        v2 = _parse_numeric_token(range_match.group(3), bool(range_match.group(4)))
        m2 = (range_match.group(4) or "").strip()
        if m2 in ("milyon", "m"):
            v2 *= 1_000_000
        elif m2 in ("bin", "k"):
            v2 *= 1_000

        extracted["budget_min_usd"] = min(v1, v2)
        extracted["budget_limit_usd"] = max(v1, v2)
    else:
        budget_match = re.search(
            r"(?:(?:\$|usd|dolar)\s*(\d+(?:[.,]\d+)?)\s*(bin|k|milyon|m)?|(\d+(?:[.,]\d+)?)\s*(bin|k|milyon|m)?\s*(?:\$|usd|dolar))",
            lower,
        )
        if budget_match:
            raw_num = budget_match.group(1) or budget_match.group(3)
            mult_token = (budget_match.group(2) or budget_match.group(4) or "").strip()
            b_val = _parse_numeric_token(raw_num, has_unit_multiplier=bool(mult_token))
            if mult_token in ("milyon", "m"):
                b_val *= 1_000_000
            elif mult_token in ("bin", "k"):
                b_val *= 1_000
            extracted["budget_limit_usd"] = b_val

    if any(k in lower for k in ["tam otomasyon", "full automation", "insansız"]):
        extracted["automation_level"] = AutomationLevel.FULL
    elif any(k in lower for k in ["manuel", "manual", "forklift ağırlıklı"]):
        extracted["automation_level"] = AutomationLevel.MANUAL
    elif any(k in lower for k in ["kısmi", "hibrit", "partial", "amr"]):
        extracted["automation_level"] = AutomationLevel.PARTIAL

    return extracted


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _build_llm_client() -> Optional[tuple[OpenAI, str]]:
    gemini_key = os.getenv("GEMINI_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")

    if gemini_key:
        base_url = os.getenv("OPENAI_BASE_URL", GEMINI_OPENAI_BASE_URL)
        model = os.getenv("LLM_MODEL", DEFAULT_GEMINI_MODEL)
        return OpenAI(api_key=gemini_key, base_url=base_url), model
    if openai_key:
        base_url = os.getenv("OPENAI_BASE_URL")
        model = os.getenv("LLM_MODEL", DEFAULT_OPENAI_MODEL)
        client = OpenAI(api_key=openai_key, base_url=base_url) if base_url else OpenAI(api_key=openai_key)
        return client, model
    return None


def _get_llm_client() -> Optional[tuple[OpenAI, str]]:
    """İstemci oluşturulamazsa (ör. openai/httpx sürüm uyumsuzluğu) None döner; çağıran regex yedeğine geçer."""
    try:
        return _build_llm_client()
    except Exception as exc:
        logger.warning("LLM istemcisi oluşturulamadı, yedek yönteme geçiliyor: %s", exc)
        return None


def _llm_extract(text: str) -> Optional[Dict[str, Any]]:
    client_pair = _get_llm_client()
    if not client_pair:
        return None
    client, model = client_pair

    try:
        response = client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Müşteri Depo Talebi / Sahne Komutu:\n{text}"},
            ],
        )
        raw_content = response.choices[0].message.content or "{}"
        return json.loads(_strip_json_fences(raw_content))
    except Exception as exc:
        logger.warning("LLM ayrıştırma çağrısı başarısız oldu, regex yedeğine geçiliyor: %s", exc)
        return None


def _sanitize_extracted_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    clean = dict(payload)

    level = clean.get("automation_level", AutomationLevel.PARTIAL)
    level = getattr(level, "value", level)
    level = str(level).lower().strip()
    if level in ("manual", "manuel"):
        clean["automation_level"] = AutomationLevel.MANUAL
    elif level in ("full", "tam"):
        clean["automation_level"] = AutomationLevel.FULL
    else:
        clean["automation_level"] = AutomationLevel.PARTIAL

    for field, (low, high) in NUMERIC_BOUNDS.items():
        if field in clean and clean[field] is not None:
            try:
                num = float(clean[field])
                clamped = max(low, min(high, num))
                clean[field] = int(round(clamped)) if isinstance(low, int) else round(clamped, 2)
            except (TypeError, ValueError):
                clean[field] = DEFAULT_VALUES[field]

    for b_field in ("budget_min_usd", "budget_limit_usd"):
        if clean.get(b_field) is not None:
            try:
                b_num = float(clean[b_field])
                clean[b_field] = round(b_num, 2) if b_num > 0 else None
            except (TypeError, ValueError):
                clean[b_field] = None

    if (
        clean.get("budget_min_usd") is not None
        and clean.get("budget_limit_usd") is not None
        and clean["budget_min_usd"] > clean["budget_limit_usd"]
    ):
        clean["budget_min_usd"], clean["budget_limit_usd"] = (
            clean["budget_limit_usd"],
            clean["budget_min_usd"],
        )

    return clean


def _build_warehouse_input(parsed: Dict[str, Any]) -> WarehouseInput:
    final_payload: Dict[str, Any] = {}
    assumed: List[str] = []

    for field_name, default_val in DEFAULT_VALUES.items():
        val = parsed.get(field_name)
        if val is None or val == "":
            final_payload[field_name] = default_val
            if field_name in FIELD_LABELS_TR:
                assumed.append(FIELD_LABELS_TR[field_name])
        else:
            final_payload[field_name] = val

    # Oranların yalnızca bir kısmı verildiyse (ör. sadece "%60 palet"), kalan payı eksik olanlara
    # varsayılan oranlarıyla bölüştür. Aksi halde toplam 1'i aşar ve normalleştirme verilen değeri bozar.
    ratio_fields = ("pallet_ratio", "case_ratio", "piece_ratio")
    given = {k: float(parsed[k]) for k in ratio_fields if parsed.get(k) not in (None, "")}
    if 0 < len(given) < 3:
        remaining = max(0.0, 1.0 - sum(given.values()))
        missing = [k for k in ratio_fields if k not in given]
        weight = sum(DEFAULT_VALUES[k] for k in missing)
        for k in missing:
            final_payload[k] = remaining * DEFAULT_VALUES[k] / weight

    final_payload = _sanitize_extracted_fields(final_payload)

    p = max(0.0, float(final_payload["pallet_ratio"]))
    c = max(0.0, float(final_payload["case_ratio"]))
    u = max(0.0, float(final_payload["piece_ratio"]))
    total_r = p + c + u
    if total_r > 0:
        final_payload["pallet_ratio"] = round(p / total_r, 3)
        final_payload["case_ratio"] = round(c / total_r, 3)
        final_payload["piece_ratio"] = round(u / total_r, 3)
    else:
        final_payload["pallet_ratio"] = 0.40
        final_payload["case_ratio"] = 0.40
        final_payload["piece_ratio"] = 0.20

    assumed.extend(parsed.get("_notes") or [])
    final_payload["assumed_fields"] = assumed
    return WarehouseInput(**final_payload)


def parse_rfq_text(raw_text: str) -> WarehouseInput:
    """Serbest metin müşteri talebini veya doğrudan sahne komutunu doğrulanmış WarehouseInput'a çevirir."""
    llm_data = _llm_extract(raw_text)
    parsed = llm_data if llm_data is not None else _fallback_regex_parse(raw_text)
    return _build_warehouse_input(parsed)


def extract_text_from_document(filename: str, raw_bytes: bytes) -> str:
    """TXT, CSV, MD veya PDF RFQ dosyasından düz metin çıkarır."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw_bytes))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            logger.warning("PDF metin okuma hatası: %s", exc)
            return raw_bytes.decode("utf-8", errors="ignore")
    return raw_bytes.decode("utf-8", errors="ignore")


def _dxf_building_size(raw_bytes: bytes) -> Dict[str, Any]:
    """DXF çiziminin sınırlayıcı kutusundan bina uzunluk/genişliğini (metre) çıkarır."""
    import tempfile
    import ezdxf
    from ezdxf import bbox

    with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as tmp:
        tmp.write(raw_bytes)
        tmp_path = tmp.name
    try:
        doc = ezdxf.readfile(tmp_path)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    ext = bbox.extents(doc.modelspace())
    if not ext.has_data:
        raise ValueError("DXF dosyasında çizim geometrisi bulunamadı.")
    dx = float(ext.size.x)
    dy = float(ext.size.y)

    # $INSUNITS: 1=inç, 2=fit, 4=mm, 5=cm, 6=m
    unit_code = int(doc.header.get("$INSUNITS", 0))
    factors = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
    unit_note = ""
    if unit_code in factors:
        factor = factors[unit_code]
    else:
        # Birim tanımsız: büyük sayılar milimetre kabul edilir (DOĞRULANMADI VARSAYIM)
        factor = 0.001 if max(dx, dy) > 1000 else 1.0
        unit_note = (
            "DXF birimi tanımsız; "
            + ("milimetre" if factor == 0.001 else "metre")
            + " varsayıldı, ölçüleri kontrol edin."
        )
    out: Dict[str, Any] = {
        "length_m": round(max(dx, dy) * factor, 2),
        "width_m": round(min(dx, dy) * factor, 2),
        "_note": unit_note,
    }
    return out


def _pdf_first_page_png(raw_bytes: bytes) -> bytes:
    """PDF krokinin ilk sayfasını 150 dpi PNG'ye çevirir (PyMuPDF)."""
    import pymupdf

    doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
    if doc.page_count == 0:
        raise ValueError("PDF dosyasında sayfa yok.")
    pix = doc[0].get_pixmap(dpi=150)
    return pix.tobytes("png")


def parse_floorplan_image(filename: str, raw_bytes: bytes, extra_notes: str = "") -> WarehouseInput:
    """
    Yüklenen depo krokisinden (PNG/JPG/WEBP/PDF/DXF) bina ölçülerini, rampa sayısını ve kolon aksını çıkarır.
    - DXF: geometri sınırlayıcı kutusundan (LLM gerekmez).
    - PDF: ilk sayfa görüntüye çevrilip Gemini Vision modeline verilir.
    - DWG: desteklenmez (ValueError).
    API anahtarı yoksa ek notlardan ayrıştırır.
    """
    lower_name = filename.lower()
    if lower_name.endswith(".dwg"):
        raise ValueError("DWG desteklenmiyor; lütfen DXF veya PDF olarak dışa aktarın.")

    if lower_name.endswith(".dxf"):
        dims = _dxf_building_size(raw_bytes)
        note = dims.pop("_note", "")
        notes_data = _fallback_regex_parse(extra_notes) if extra_notes else {}
        notes_data.update(dims)
        notes_data.setdefault("project_name", f"DXF Kroki Projesi ({filename})")
        wi = _build_warehouse_input(notes_data)
        if note:
            wi.assumed_fields.append(note)
        return wi

    if lower_name.endswith(".pdf"):
        raw_bytes = _pdf_first_page_png(raw_bytes)
        filename = Path(filename).stem + ".png"
        lower_name = filename.lower()

    client_pair = _get_llm_client()
    if not client_pair:
        fallback_data = _fallback_regex_parse(extra_notes) if extra_notes else {}
        fallback_data.setdefault("project_name", f"Kroki Projesi ({filename})")
        return _build_warehouse_input(fallback_data)

    client, model = client_pair
    mime = (
        "image/png" if lower_name.endswith(".png")
        else "image/webp" if lower_name.endswith(".webp")
        else "image/jpeg"
    )
    b64_img = base64.b64encode(raw_bytes).decode("ascii")

    try:
        response = client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Bu depo krokisindeki ölçüleri (uzunluk, genişlik, tavan yüksekliği, "
                                "kolon aks aralığı, rampa sayısı, koridor sayısı) oku ve JSON döndür. "
                                f"Ek müşteri notu: {extra_notes}"
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{b64_img}"},
                        },
                    ],
                },
            ],
        )
        raw_content = response.choices[0].message.content or "{}"
        parsed = json.loads(_strip_json_fences(raw_content))
        parsed.setdefault("project_name", f"Kroki Analizi - {Path(filename).stem}")
        return _build_warehouse_input(parsed)
    except Exception as exc:
        logger.warning("Kroki görüntü analizi başarısız, notlardan devam ediliyor: %s", exc)
        fallback_data = _fallback_regex_parse(extra_notes) if extra_notes else {}
        fallback_data.setdefault("project_name", f"Kroki Projesi ({filename})")
        return _build_warehouse_input(fallback_data)