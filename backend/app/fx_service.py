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
TODAY_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
# Bazı kamu siteleri varsayılan Python istemcisini engelleyebildiği için tarayıcı benzeri başlık kullanılır.
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TusmecQuoteTool/1.0)", "Accept": "application/xml,text/xml,*/*"}
last_error: str = ""
_unreachable = False  # bağlantı kurulamadıysa diğer günleri denemenin anlamı yok
TIMEOUT = httpx.Timeout(20.0, connect=15.0)


def tcmb_url(day: date) -> str:
    return f"https://www.tcmb.gov.tr/kurlar/{day:%Y%m}/{day:%d%m%Y}.xml"


def _http_get(url: str) -> Optional[str]:
    """Başarısızlık nedenini `last_error` içinde tutar (arayüzde ve günlükte gösterilir)."""
    global last_error, _unreachable
    try:
        resp = httpx.get(url, timeout=TIMEOUT, follow_redirects=True, headers=HEADERS)
    except httpx.HTTPError as exc:
        last_error = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            _unreachable = True
        return None
    if resp.status_code != 200:
        last_error = f"HTTP {resp.status_code} ({url})"
        return None
    return resp.text


def parse_usd_selling(xml_text: str) -> Dict[str, object]:
    """TCMB XML'inden USD satış kurunu ve bülten tarihini çıkarır."""
    root = ET.fromstring(xml_text.lstrip("\ufeff"))
    for cur in root.iter("Currency"):
        if "USD" in (cur.attrib.get("Kod"), cur.attrib.get("CurrencyCode")):
            raw = (cur.findtext("ForexSelling") or "").strip() or (cur.findtext("BanknoteSelling") or "").strip()
            rate = float(raw.replace(",", "."))
            unit = float((cur.findtext("Unit") or "1").strip() or 1)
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
    urls = ([TODAY_URL] if fetcher is None else []) + [tcmb_url(day - timedelta(days=b)) for b in range(MAX_LOOKBACK_DAYS + 1)]
    global _unreachable
    _unreachable = False
    for url in urls:
        text = fetch(url)
        if not text:
            if _unreachable:
                break  # TCMB'ye hiç bağlanılamıyor; 8 kez daha beklemeyelim
            continue
        try:
            parsed = parse_usd_selling(text)
        except (ET.ParseError, ValueError) as exc:
            global last_error
            last_error = f"Kur dosyası okunamadı ({url}): {type(exc).__name__}: {exc}"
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