"""Teklifleri JSON dosyası olarak kaydeder, listeler, açar, siler ve iki teklifi karşılaştırır."""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.company import DATA_DIR, format_quote_number, load_company_config
from app.schemas import QuoteResponse

STORE_DIR = DATA_DIR / "saved_quotes"
_ID_RE = re.compile(r"^[A-Z0-9]{1,8}-\d{8}-\d{4}$")


def _path(quote_id: str) -> Path:
    if not _ID_RE.match(quote_id):
        raise ValueError("Geçersiz teklif numarası.")
    return STORE_DIR / f"{quote_id}.json"


def _summary(record: Dict[str, Any]) -> Dict[str, Any]:
    q = record["quote"]
    return {
        "id": record["id"],
        "quote_number": record["id"],
        "name": record.get("name") or q["inputs"]["project_name"],
        "created_at": record["created_at"],
        "automation_level": q["inputs"]["automation_level"],
        "capex_usd": q["costs"]["capex_usd"],
        "annual_opex_usd": q["costs"]["annual_opex_usd"],
        "roi_years": q["costs"].get("roi_years"),
    }


def save_quote(quote: QuoteResponse, name: Optional[str] = None) -> Dict[str, Any]:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    prefix = load_company_config()["quote_prefix"]
    seq = 1
    while True:
        qid = format_quote_number(prefix, now, seq)
        if not (STORE_DIR / f"{qid}.json").exists():
            break
        seq += 1
    quote = quote.model_copy(update={"quote_number": qid, "created_at": now.isoformat(timespec="seconds")})
    record = {
        "id": qid,
        "name": (name or "").strip()[:120] or quote.inputs.project_name,
        "created_at": quote.created_at,
        "quote": quote.model_dump(mode="json"),
    }
    _path(qid).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return _summary(record)


def list_quotes() -> List[Dict[str, Any]]:
    if not STORE_DIR.exists():
        return []
    items: List[Dict[str, Any]] = []
    for f in STORE_DIR.glob("*.json"):
        try:
            items.append(_summary(json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError):
            continue  # bozuk dosyayı listeden at, uygulamayı durdurma
    return sorted(items, key=lambda s: s["created_at"], reverse=True)


def get_quote(quote_id: str) -> QuoteResponse:
    p = _path(quote_id)
    if not p.is_file():
        raise FileNotFoundError(quote_id)
    return QuoteResponse.model_validate(json.loads(p.read_text(encoding="utf-8"))["quote"])


def delete_quote(quote_id: str) -> None:
    p = _path(quote_id)
    if not p.is_file():
        raise FileNotFoundError(quote_id)
    p.unlink()


def _active(q: QuoteResponse):
    v = next((x for x in q.layouts if x.variant_name == "balanced"), q.layouts[0] if q.layouts else None)
    costs = (v.costs if v and v.costs else q.costs)
    sim = (v.simulation if v and v.simulation else q.simulation)
    bom = (v.bom if v and v.bom else q.bom)
    return costs, sim, bom


def _row(label: str, a: Any, b: Any, unit: str = "", lower_is_better: Optional[bool] = None) -> Dict[str, Any]:
    diff = diff_pct = None
    better = None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        diff = round(b - a, 2)
        diff_pct = round((b - a) / a * 100, 1) if a else None
        if lower_is_better is not None and diff != 0:
            better = "b" if (diff < 0) == lower_is_better else "a"
    return {"label": label, "a": a, "b": b, "unit": unit, "diff": diff, "diff_pct": diff_pct, "better": better}


def compare_quotes(id_a: str, id_b: str) -> Dict[str, Any]:
    qa, qb = get_quote(id_a), get_quote(id_b)
    ca, sa, ba = _active(qa)
    cb, sb, bb = _active(qb)
    rows = [
        _row("CAPEX", round(ca.capex_usd), round(cb.capex_usd), "USD", True),
        _row("Artımlı otomasyon yatırımı", round(ca.incremental_automation_capex_usd), round(cb.incremental_automation_capex_usd), "USD", True),
        _row("Yıllık OPEX", round(ca.annual_opex_usd), round(cb.annual_opex_usd), "USD/yıl", True),
        _row("Geri ödeme süresi", ca.roi_years, cb.roi_years, "yıl", True),
        _row("Saatlik sipariş kapasitesi", round(sa.hourly_order_capacity, 1), round(sb.hourly_order_capacity, 1), "sipariş/sa", False),
        _row("Hedef karşılanıyor mu", sa.is_target_met, sb.is_target_met),
        _row("P95 bekleme", sa.p95_wait_time_sec, sb.p95_wait_time_sec, "sn", True),
        _row("Darboğaz", sa.bottleneck_resource, sb.bottleneck_resource),
    ]
    inputs = [
        _row("Otomasyon seviyesi", qa.inputs.automation_level.value, qb.inputs.automation_level.value),
        _row("Palet kapasitesi", qa.inputs.total_storage_pallets, qb.inputs.total_storage_pallets, "palet"),
        _row("Günlük sipariş", qa.inputs.daily_orders, qb.inputs.daily_orders, "sipariş"),
        _row("Vardiya", qa.inputs.shifts_per_day, qb.inputs.shifts_per_day),
        _row("Kur", qa.inputs.fx_rate_try_per_usd, qb.inputs.fx_rate_try_per_usd, "TL/USD"),
    ]
    codes = sorted({i.code for i in ba} | {i.code for i in bb})
    qty_a = {i.code: i.quantity for i in ba}
    qty_b = {i.code: i.quantity for i in bb}
    bom_rows = [_row(c, qty_a.get(c, 0), qty_b.get(c, 0), "adet") for c in codes]
    return {
        "a": {"id": id_a, "name": qa.inputs.project_name, "created_at": qa.created_at},
        "b": {"id": id_b, "name": qb.inputs.project_name, "created_at": qb.created_at},
        "metrics": rows,
        "inputs": inputs,
        "bom": bom_rows,
    }