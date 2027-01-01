import os
from datetime import datetime
from pathlib import Path
from fpdf import FPDF

from app.company import load_company_config, logo_path, valid_until, format_quote_number

from app.schemas import LayoutVariant, QuoteResponse


def tr_num(value: float, decimals: int = 0) -> str:
    """Türkçe sayı biçimi: 127.521.828,00 (binlik nokta, ondalık virgül)."""
    return f"{value:,.{decimals}f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def tr_compact(value: float, decimals: int = 1) -> str:
    """Tam sayıysa ondalıksız, değilse en fazla `decimals` basamakla Türkçe biçimde yazar."""
    if abs(value - round(value)) < 1e-9:
        return tr_num(value, 0)
    return tr_num(value, decimals)


# BOM birim kodlarının Türkçe karşılıkları (bilinmeyen kod olduğu gibi yazılır)
UNIT_LABELS_TR = {
    "pallet_position": "palet gözü",
    "meter": "metre",
    "unit": "adet",
    "robot_year": "robot/yıl",
}


def _sanitize_ascii(text: str) -> str:
    mapping = str.maketrans("ıİğĞüÜşŞöÖçÇ", "iIgGuUsSoOcC")
    return text.translate(mapping)


class QuotePDF(FPDF):
    def __init__(self, company: dict | None = None):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.company = company or load_company_config()
        self.logo = logo_path(self.company)
        self.set_margins(15.0, 15.0, 15.0)
        self.font_family_name = "Helvetica"
        self.use_ascii_fallback = True
        self._configure_fonts()

    def _configure_fonts(self) -> None:
        candidates = [
            ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
            ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ]
        for reg_path, bold_path in candidates:
            if os.path.exists(reg_path):
                self.add_font("CorpFont", style="", fname=reg_path)
                if os.path.exists(bold_path):
                    self.add_font("CorpFont", style="B", fname=bold_path)
                else:
                    self.add_font("CorpFont", style="B", fname=reg_path)
                self.font_family_name = "CorpFont"
                self.use_ascii_fallback = False
                break

    def txt(self, value: str) -> str:
        return _sanitize_ascii(value) if self.use_ascii_fallback else value

    def header(self):
        self.set_font(self.font_family_name, "B", 11)
        self.set_text_color(30, 41, 59)
        x0 = self.l_margin
        if self.logo is not None:
            try:
                self.image(str(self.logo), x=x0, y=7, h=8)
                x0 += 24
            except Exception:
                pass  # logo bozuksa metin başlıkla devam et
        self.set_x(x0)
        self.cell(
            0,
            8,
            self.txt(f"{self.company['company_name']} | 3PL DEPO ÖN TEKLİF RAPORU"),
            border="B",
            new_x="LMARGIN",
            new_y="NEXT",
        )
        self.ln(3)

    def footer(self):
        self.set_y(-16)
        self.set_font(self.font_family_name, "", 7)
        self.set_text_color(100, 116, 139)
        date_str = datetime.now().strftime("%d.%m.%Y")
        self.multi_cell(
            0,
            3.6,
            self.txt(
                f"Tarih: {date_str} | Birim fiyatların bir kısmı yayınlanmış kaynaklara dayanır, kalanı varsayımdır (kaynak sütununa bakın); "
                f"±%20 hedef banttır, gerçek bir teklifle doğrulanmadı. | Sayfa {self.page_no()}/{{nb}}"
            ),
            align="C",
        )


def _draw_bom_header(pdf: QuotePDF, col_widths: list[int], headers: list[str]) -> None:
    pdf.set_fill_color(30, 41, 59)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(pdf.font_family_name, "B", 8.5)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 7, pdf.txt(h), border=1, fill=True, align="C" if w < 30 else "L")
    pdf.ln()


def _draw_layout_schematic(pdf: QuotePDF, quote: QuoteResponse, variant: LayoutVariant) -> None:
    max_w = pdf.epw
    max_h = 60.0
    scale = min(max_w / quote.inputs.length_m, max_h / quote.inputs.width_m)
    draw_w = quote.inputs.length_m * scale
    draw_h = quote.inputs.width_m * scale

    if pdf.get_y() + draw_h + 26.0 > pdf.page_break_trigger:
        pdf.add_page()

    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(
        0,
        7,
        pdf.txt(f"3. Depo 2D Yerleşim Şeması (Seçilen Varyant: {variant.variant_name.upper()})"),
        new_x="LMARGIN",
        new_y="NEXT",
    )

    box_x = pdf.l_margin
    box_y = pdf.get_y() + 2.0

    pdf.set_draw_color(30, 41, 59)
    pdf.set_fill_color(248, 250, 252)
    pdf.rect(box_x, box_y, draw_w, draw_h, style="DF")

    color_map = {
        "storage": (59, 130, 246),
        "receiving": (148, 163, 184),
        "shipping": (100, 116, 139),
        "picking": (13, 148, 136),
        "conveyor": (30, 30, 36),
        "packing": (34, 197, 94),
        "charging": (234, 179, 8),
        "column": (51, 65, 85),
    }

    for z in variant.zones:
        r, g, b = color_map.get(z.zone_type, (203, 213, 225))
        pdf.set_fill_color(r, g, b)
        pdf.set_draw_color(255, 255, 255)
        zx = box_x + (z.x * scale)
        zy = box_y + (z.y * scale)
        zw = max(0.6, z.width * scale)
        zh = max(0.6, z.height * scale)
        pdf.rect(zx, zy, zw, zh, style="DF")

    est_positions = int(variant.tuscore_topology.get("storage_position_estimate", 0))
    rack_meters = float(variant.tuscore_topology.get("rack_linear_meters", 0.0))
    legend_y = box_y + draw_h + 3.0
    pdf.set_xy(box_x, legend_y)
    pdf.set_font(pdf.font_family_name, "", 8)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(
        0,
        4.5,
        pdf.txt(
            f"Bina: {tr_compact(quote.inputs.length_m)} m x {tr_compact(quote.inputs.width_m)} m | "
            f"Ort. AMR Mesafesi: {tr_compact(variant.avg_travel_distance_m, 2)} m | "
            f"Yerleşim Raf Kapasitesi: ~{tr_num(est_positions)} palet ({tr_compact(rack_meters)} m raf)"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_x(box_x)
    pdf.multi_cell(
        0,
        4.5,
        pdf.txt(
            "Renkler: [Mavi: Raf] [Turkuaz: Toplama] [Yeşil: Paketleme] [Sarı: AMR Şarj] [Gri: Kabul/Sevkiyat] [Siyah şerit: Konveyör (şematik)] [Koyu Gri: Kolonlar]"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)


def generate_quote_pdf(
    quote: QuoteResponse,
    output_path: Path,
    selected_variant_name: str = "balanced",
) -> Path:
    """
    Seçilen yerleşim varyantının kendi BOM, maliyet ve SimPy sonuçlarıyla kurumsal ön teklif PDF'i üretir.
    """
    chosen_variant = next(
        (v for v in quote.layouts if v.variant_name == selected_variant_name),
        quote.layouts[0],
    )
    active_costs = chosen_variant.costs or quote.costs
    active_bom = chosen_variant.bom if chosen_variant.bom else quote.bom
    active_sim = chosen_variant.simulation or quote.simulation

    company = load_company_config()
    pdf = QuotePDF(company)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_font(pdf.font_family_name, "B", 15)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 9, pdf.txt(quote.inputs.project_name), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(pdf.font_family_name, "", 9.5)
    pdf.set_text_color(71, 85, 105)
    summary_line = (
        f"Ölçüler: {tr_compact(quote.inputs.length_m)} m x {tr_compact(quote.inputs.width_m)} m x {tr_compact(quote.inputs.clear_height_m)} m | "
        f"Hedef Stok: {tr_num(quote.inputs.total_storage_pallets)} Palet | "
        f"Günlük Sipariş: {tr_num(quote.inputs.daily_orders)} | "
        f"Varyant: {chosen_variant.variant_name.upper()}"
    )
    pdf.cell(0, 6, pdf.txt(summary_line), new_x="LMARGIN", new_y="NEXT")

    created = datetime.now()
    if quote.created_at:
        try:
            created = datetime.fromisoformat(quote.created_at)
        except ValueError:
            pass
    quote_no = quote.quote_number or format_quote_number(company["quote_prefix"], created, 0) + "-TASLAK"
    valid_to = valid_until(created, company)
    pdf.set_font(pdf.font_family_name, "B", 9.5)
    pdf.set_text_color(15, 23, 42)
    pdf.multi_cell(
        0,
        5,
        pdf.txt(
            f"Teklif No: {quote_no} | Tarih: {created:%d.%m.%Y} | "
            f"Geçerlilik: {valid_to:%d.%m.%Y} tarihine kadar ({company['validity_days']} gün)"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)

    # 1. Maliyet ve Yatırım Özeti
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 7, pdf.txt("1. Finansal Özet (CAPEX / OPEX - Seçili Varyant Bazlı)"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(pdf.font_family_name, "", 9.5)
    roi_text = (
        f"{tr_compact(active_costs.roi_years)} Yıl (artımlı otomasyon yatırımı / yıllık net OPEX tasarrufu)"
        if active_costs.roi_years
        else "Hesaplanmadı (Manuel mod veya net tasarruf negatif)"
    )
    fx = quote.inputs.fx_rate_try_per_usd
    tl_mode = quote.inputs.display_currency == "TRY" and bool(fx)

    def money(usd: float, decimals: int = 0) -> str:
        return f"{tr_num(usd * fx, decimals)} TL" if tl_mode else f"${tr_num(usd, decimals)}"

    def usd_note(usd: float) -> str:
        return f" (≈ ${tr_num(usd)})" if tl_mode else ""

    cost_rows = [
        ("Tahmini Toplam Yatırım (CAPEX):", money(active_costs.capex_usd, 2) + usd_note(active_costs.capex_usd)),
        ("Hedef Bant ±%20 (doğrulanmadı):", f"{money(active_costs.capex_min_usd)} - {money(active_costs.capex_max_usd)}"),
        ("Artımlı Otomasyon Yatırımı:", money(active_costs.incremental_automation_capex_usd, 2)),
        ("Tahmini Yıllık İşletme Gideri (OPEX):", money(active_costs.annual_opex_usd, 2) + " / yıl" + usd_note(active_costs.annual_opex_usd)),
        ("Tahmini Geri Ödeme Süresi:", roi_text),
    ]
    if fx:
        fx_src = (
            f"TCMB döviz satış kuru, {quote.inputs.fx_date}" if quote.inputs.fx_source == "tcmb" and quote.inputs.fx_date
            else "elle girilen"
        )
        cost_rows.insert(1, ("Kur:", f"1 USD = {tr_num(fx, 2)} TL ({fx_src})"))
    if fx and not tl_mode:
        cost_rows.insert(3, ("CAPEX (TL karşılığı):", f"{tr_num(active_costs.capex_usd * fx)} TL"))
        cost_rows.append(("OPEX (TL karşılığı):", f"{tr_num(active_costs.annual_opex_usd * fx)} TL / yıl"))
    if getattr(active_costs, "labor_cost_basis", ""):
        cost_rows.append(("İşçilik varsayımı:", active_costs.labor_cost_basis))
    for label, val in cost_rows:
        pdf.set_font(pdf.font_family_name, "B", 9.5)
        row_y = pdf.get_y()
        pdf.cell(75, 6, pdf.txt(label))
        pdf.set_font(pdf.font_family_name, "", 9.5)
        pdf.set_xy(pdf.l_margin + 75, row_y)
        pdf.multi_cell(0, 6, pdf.txt(val), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # 2. Ekipman Listesi (BOM) Tablosu
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.cell(0, 7, pdf.txt("2. Ekipman ve Yazılım Listesi (BOM)"), new_x="LMARGIN", new_y="NEXT")

    col_widths = [27, 61, 20, 20, 22, 30] if quote.inputs.display_currency == "TRY" and quote.inputs.fx_rate_try_per_usd else [27, 69, 20, 20, 20, 24]
    cur_label = "TL" if tl_mode else "$"
    k = fx if tl_mode else 1.0
    headers = ["Kod", "Ekipman / Kalem", "Miktar", "Birim", f"Birim ({cur_label})", f"Toplam ({cur_label})"]
    _draw_bom_header(pdf, col_widths, headers)

    for idx, item in enumerate(active_bom):
        if pdf.get_y() + 7.0 > pdf.page_break_trigger:
            pdf.add_page()
            _draw_bom_header(pdf, col_widths, headers)

        pdf.set_text_color(15, 23, 42)
        pdf.set_font(pdf.font_family_name, "", 8.0)
        fill = idx % 2 == 1
        pdf.set_fill_color(241, 245, 249)
        clean_name = item.name if len(item.name) <= 44 else item.name[:41] + "..."
        pdf.cell(col_widths[0], 6.5, pdf.txt(item.code), border=1, fill=fill)
        pdf.cell(col_widths[1], 6.5, pdf.txt(clean_name), border=1, fill=fill)
        no_price = item.unit_price_usd == 0 and item.total_price_usd == 0
        pdf.cell(col_widths[2], 6.5, tr_compact(item.quantity), border=1, fill=fill, align="R")
        pdf.cell(col_widths[3], 6.5, pdf.txt(UNIT_LABELS_TR.get(item.unit, item.unit)), border=1, fill=fill, align="C")
        pdf.cell(col_widths[4], 6.5, "dahil" if no_price else tr_num(item.unit_price_usd * k), border=1, fill=fill, align="R")
        pdf.cell(col_widths[5], 6.5, "dahil" if no_price else tr_num(item.total_price_usd * k), border=1, fill=fill, align="R")
        pdf.ln()

    pdf.set_fill_color(226, 232, 240)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font(pdf.font_family_name, "B", 8.5)
    pdf.cell(sum(col_widths[:5]), 7.0, pdf.txt("TOPLAM TAHMİNİ YATIRIM (CAPEX)"), border=1, fill=True, align="R")
    pdf.cell(col_widths[5], 7.0, money(active_costs.capex_usd), border=1, fill=True, align="R")
    pdf.ln(9)

    # 3. 2D Yerleşim Şeması
    _draw_layout_schematic(pdf, quote, chosen_variant)

    # 4. SimPy Kapasite ve Kuyruk Analizi Raporu
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(
        0,
        7,
        pdf.txt(f"4. Ayrık Olay Simülasyonu (SimPy - {active_sim.replication_count} Tekrar) Kapasite Raporu"),
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.set_font(pdf.font_family_name, "", 9)
    status_str = "KARŞILANIYOR" if active_sim.is_target_met else "YETERSİZ / DARBOĞAZ UYARISI"
    pdf.cell(
        0,
        6,
        pdf.txt(
            f"Pik Hedef: {tr_compact(active_sim.target_hourly_orders)} sip/sa | "
            f"Sürdürülebilir Kapasite (%85 sınır): {tr_compact(active_sim.hourly_order_capacity)} sip/sa | "
            f"Durum: {status_str}"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        6,
        pdf.txt(
            f"Birincil Darboğaz: {active_sim.bottleneck_resource} | "
            f"Ort. Kuyruk Bekleme: {tr_compact(active_sim.avg_wait_time_sec)} sn | P95 Bekleme: {tr_compact(active_sim.p95_wait_time_sec)} sn"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )

    for rec in active_sim.recommendations:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 5.5, pdf.txt(f"- {rec}"), new_x="LMARGIN", new_y="NEXT")

    if active_sim.limitations:
        pdf.ln(2)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 5, pdf.txt("Model Sınırları:"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(pdf.font_family_name, "", 7.5)
        for lim in active_sim.limitations:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(0, 4.0, pdf.txt(f"- {lim}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(15, 23, 42)

    if quote.inputs.assumed_fields:
        pdf.ln(2)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 5, pdf.txt("Not - Müşteri talebinde belirtilmeyip mühendislik varsayılanı atanan parametreler:"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(pdf.font_family_name, "", 8)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 4.5, pdf.txt(", ".join(quote.inputs.assumed_fields)), new_x="LMARGIN", new_y="NEXT")

    # Ticari koşullar (backend/data/company.json'dan okunur)
    pdf.ln(4)
    if pdf.get_y() + 40 > pdf.page_break_trigger:
        pdf.add_page()
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 7, pdf.txt("Ticari Koşullar"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.font_family_name, "", 9)
    pdf.set_text_color(51, 65, 85)
    terms = [
        f"Geçerlilik: {valid_to:%d.%m.%Y} tarihine kadar ({company['validity_days']} gün).",
    ] + ([
        f"Tutarlar 1 USD = {tr_num(fx, 2)} TL kuruyla TL'ye çevrilmiştir; hesaplar USD bazlıdır ve kur değişirse tutarlar değişir.",
    ] if tl_mode else []) + [
        f"Ödeme: {company['payment_terms']}",
        f"Teslim: {company['delivery_terms']}",
    ] + [str(n) for n in company["notes"]]
    for t in terms:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 5, pdf.txt(f"- {t}"), new_x="LMARGIN", new_y="NEXT")
    if company.get("address") or company.get("contact"):
        pdf.ln(2)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 5, pdf.txt(" | ".join(x for x in (company.get("address"), company.get("contact")) if x)), new_x="LMARGIN", new_y="NEXT")

    # Onay bölümü
    pdf.ln(4)
    if pdf.get_y() + 30 > pdf.page_break_trigger:
        pdf.add_page()
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 7, pdf.txt("Onay"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.font_family_name, "", 9)
    pdf.set_text_color(51, 65, 85)
    pdf.multi_cell(
        0,
        5,
        pdf.txt("Bu ön teklif, aşağıdaki taraflarca okunup kabul edildiğinde kesin tekliflendirme aşamasına geçilir."),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)
    box_w = (pdf.epw - 8) / 2
    y0 = pdf.get_y()
    for i, title in enumerate((company["company_name"], "Müşteri")):
        x = pdf.l_margin + i * (box_w + 8)
        pdf.set_draw_color(148, 163, 184)
        pdf.rect(x, y0, box_w, 19)
        pdf.set_xy(x + 2, y0 + 1.5)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.cell(box_w - 4, 4.5, pdf.txt(title))
        pdf.set_xy(x + 2, y0 + 14.5)
        pdf.set_font(pdf.font_family_name, "", 7.5)
        pdf.cell(box_w - 4, 4, pdf.txt("Ad Soyad / İmza / Tarih"))
    pdf.set_y(y0 + 21)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(output_path))
    return output_path