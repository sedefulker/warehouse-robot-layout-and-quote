"""Kurumsal teklif ayarları (backend/data/company.json) ve teklif numarası üretimi."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
COMPANY_FILE = DATA_DIR / "company.json"

DEFAULT_COMPANY: Dict[str, Any] = {
    "company_name": "TUSMEC KARMA ROBOT TEKNOLOJİLERİ A.Ş.",
    "address": "",
    "contact": "",
    "logo_file": "logo.png",
    "quote_prefix": "TSM",
    "validity_days": 30,
    "payment_terms": "Ödeme planı kesin tekliflendirme aşamasında belirlenecektir.",
    "delivery_terms": "Teslim süresi kesin tekliflendirme aşamasında bildirilecektir.",
    "notes": [],
}


def load_company_config(path: Optional[Path] = None) -> Dict[str, Any]:
    """Dosya yoksa ya da bozuksa varsayılanlara döner; eksik alanları varsayılanla doldurur."""
    cfg = dict(DEFAULT_COMPANY)
    try:
        raw = json.loads((path or COMPANY_FILE).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg.update({k: v for k, v in raw.items() if k in DEFAULT_COMPANY})
    except (OSError, ValueError):
        pass
    try:
        cfg["validity_days"] = max(1, int(cfg["validity_days"]))
    except (TypeError, ValueError):
        cfg["validity_days"] = DEFAULT_COMPANY["validity_days"]
    if not isinstance(cfg.get("notes"), list):
        cfg["notes"] = []
    return cfg


def logo_path(cfg: Dict[str, Any]) -> Optional[Path]:
    name = str(cfg.get("logo_file") or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    p = DATA_DIR / name
    return p if p.is_file() else None


def valid_until(created: datetime, cfg: Dict[str, Any]) -> datetime:
    return created + timedelta(days=int(cfg["validity_days"]))


def format_quote_number(prefix: str, when: datetime, seq: int) -> str:
    safe = "".join(c for c in prefix.upper() if c.isalnum())[:8] or "TSM"
    return f"{safe}-{when:%Y%m%d}-{seq:04d}"