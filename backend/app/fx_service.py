"""TCMB günlük döviz kurundan USD/TL satış kurunu alır.

Kaynak: https://www.tcmb.gov.tr/kurlar/YYYYAA/GGAAYYYY.xml (hafta sonu ve tatilde dosya yoktur;
bu yüzden en fazla 7 gün geriye gidilir). Ağ yoksa son başarılı kur dosyadan okunur ve
`stale=True` işaretlenir.
"""
import json
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Callable, Dict, Optional

import httpx

from app.company import DATA_DIR

CACHE_FILE = DATA_DIR / "last_fx.json"
CACHE_TTL_SEC = 3 * 3600
MAX_LOOKBACK_DAYS = 7

Fetcher = Callable[[str], Optional[str]]
_memory: Dict[str, object] = {"t": 0.0, "data": None}


def tcmb_url(day: date) -> str:
    return f"https://www.tcmb.gov.tr/kurlar/{day:%Y%m}/{day:%d%m%Y}.xml"


def _http_get(url: str) -> Optional[str]:
    try:
        resp = httpx.get(url, timeout=5.0, follow_redirects=True)
        return resp.text if resp.status_code == 200 else None
    except httpx.HTTPError:
        return None


def parse_usd_selling(xml_text: str) -> Dict[str, object]:
    """TCMB XML'inden USD satış kurunu ve bülten tarihini çıkarır."""
    root = ET.fromstring(xml_text)
    for cur in root.findall("Currency"):
        if cur.attrib.get("Kod") == "USD":
            rate = float((cur.findtext("ForexSelling") or "").replace(",", "."))
            unit = float(cur.findtext("Unit") or 1)
            if rate <= 0 or unit <= 0:
                break
            return {"rate": round(rate / unit, 4), "date": root.attrib.get("Tarih", "")}
    raise ValueError("USD kuru bulunamadı.")


def get_usd_try_rate(
    today: Optional[date] = None, fetcher: Optional[Fetcher] = None, use_cache: bool = True
) -> Optional[Dict[str, object]]:
    if use_cache and fetcher is None and _memory["data"] and time.time() - float(_memory["t"]) < CACHE_TTL_SEC:
        return _memory["data"]  # type: ignore[return-value]
    fetch = fetcher or _http_get
    day = today or datetime.now().date()
    for back in range(MAX_LOOKBACK_DAYS + 1):
        text = fetch(tcmb_url(day - timedelta(days=back)))
        if not text:
            continue
        try:
            parsed = parse_usd_selling(text)
        except (ET.ParseError, ValueError):
            continue
        result = {**parsed, "source": "TCMB", "stale": False}
        try:
            CACHE_FILE.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        if fetcher is None:
            _memory.update(t=time.time(), data=result)
        return result
    try:  # TCMB'ye ulaşılamadı: son başarılı kuru eski olarak göster
        last = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return {**last, "stale": True}
    except (OSError, ValueError):
        return None