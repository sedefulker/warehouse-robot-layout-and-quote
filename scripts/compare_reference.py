"""
Aracın ürettiği CAPEX/OPEX değerlerini referans teklifle karşılaştırır (±%20 kriteri).

Kullanım (backend çalışırken, proje kök dizininden):
    python scripts/compare_reference.py
    python scripts/compare_reference.py --api http://localhost:8000 --ref scripts/reference_quotes.json

Sapma % = (araç - referans) / referans * 100. |sapma| <= 20 ise "GEÇTİ".
"""
import argparse
import json
import sys
import urllib.request


def _post_json(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


def _get_json(url: str):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def _verdict(tool: float, ref):
    if ref in (None, 0):
        return "referans girilmemiş", None
    dev = (tool - ref) / ref * 100.0
    return ("GEÇTİ" if abs(dev) <= 20.0 else "KALDI"), dev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--ref", default="scripts/reference_quotes.json")
    args = ap.parse_args()

    with open(args.ref, encoding="utf-8") as f:
        refs = json.load(f)
    presets = _get_json(f"{args.api}/api/v1/presets")

    any_filled = False
    print(f"{'Senaryo':48s} {'Kalem':6s} {'Araç ($)':>14s} {'Referans ($)':>14s} {'Sapma':>8s}  Sonuç")
    for p in presets:
        name = p["project_name"]
        quote = _post_json(f"{args.api}/api/v1/generate-quote", p)
        ref = refs.get(name, {})
        for label, key, tool_val in (
            ("CAPEX", "capex_usd", quote["costs"]["capex_usd"]),
            ("OPEX", "annual_opex_usd", quote["costs"]["annual_opex_usd"]),
        ):
            verdict, dev = _verdict(tool_val, ref.get(key))
            any_filled = any_filled or dev is not None
            ref_txt = f"{ref.get(key):,.0f}" if ref.get(key) else "-"
            dev_txt = f"{dev:+.1f}%" if dev is not None else "-"
            print(f"{name[:48]:48s} {label:6s} {tool_val:14,.0f} {ref_txt:>14s} {dev_txt:>8s}  {verdict}")
    if not any_filled:
        print("\nHiç referans girilmemiş: scripts/reference_quotes.json dosyasını elle hazırlanan teklif toplamlarıyla doldurun.")
    return 0


if __name__ == "__main__":
    sys.exit(main())