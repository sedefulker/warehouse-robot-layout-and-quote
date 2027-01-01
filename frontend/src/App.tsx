import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Box,
  Building2,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Download,
  FileText,
  FileUp,
  FolderOpen,
  Gauge,
  Image as ImageIcon,
  Layers,
  Package,
  Play,
  RotateCcw,
  Sliders,
  Sparkles,
  Upload,
} from "lucide-react";
import type { AutomationLevel, QuoteResponse, WarehouseInput } from "./types/quote";
import { Warehouse2DView } from "./components/Warehouse2DView";
import { Warehouse3DView } from "./components/Warehouse3DView";
import { SavedQuotes } from "./components/SavedQuotes";

const API_BASE =
  import.meta.env.VITE_API_BASE ??
  (window.location.port === "8000" ? "" : "http://localhost:8000");

const INITIAL_INPUT: WarehouseInput = {
  project_name: "3PL Otomasyon Teklif Projesi",
  length_m: 80,
  width_m: 50,
  clear_height_m: 10,
  column_spacing_m: 12,
  dock_count: 6,
  sku_count: 8500,
  pallet_ratio: 0.4,
  case_ratio: 0.4,
  piece_ratio: 0.2,
  total_storage_pallets: 4500,
  daily_orders: 3000,
  lines_per_order: 3.5,
  peak_factor: 1.3,
  shifts_per_day: 2,
  automation_level: "partial",
  budget_min_usd: null,
  budget_limit_usd: null,
  fx_rate_try_per_usd: null,
  display_currency: "USD",
  assumed_fields: [],
};

const VARIANT_META: Record<string, { title: string; subtitle: string }> = {
  balanced: {
    title: "Dengeli Yerleşim",
    subtitle: "2.8m standart koridor",
  },
  high_density: {
    title: "Yüksek Yoğunluk",
    subtitle: "2.2m dar koridor, max raf",
  },
  high_throughput: {
    title: "Yüksek Sipariş Hızı",
    subtitle: "3.4m koridor + çapraz geçiş",
  },
};

const RESOURCE_LABELS: Record<string, string> = {
  light_amr: "Hafif AMR Filosu (AMR_LIGHT)",
  heavy_amr: "Ağır AMR Filosu (AMR_HEAVY)",
  forklift: "Manuel Forklift Filosu (FORKLIFT_MAN)",
  packing_station: "Paketleme İstasyonları (PACK_STN)",
  receiving_dock: "Mal Kabul Rampaları (DOCK_IN)",
  shipping_dock: "Sevkiyat Rampaları (DOCK_OUT)",
};

const SAMPLE_RFQS = [
  {
    label: "Orta Ölçekli 3PL",
    text: "Marmara bölgesinde 90x55 m ölçülerinde, tavan yüksekliği 11 m olan bir 3PL dağıtım merkezi kuracağız. 6 rampa bulunuyor. İçeride 8500 SKU ve 6000 palet stok kapasitesi hedefliyoruz. Günde 2 vardiya çalışarak günlük 3200 sipariş çıkışı yapacağız. Kısmi otomasyon istiyoruz, bütçe aralığımız 550 bin - 750 bin dolar.",
  },
  {
    label: "Sahne Komutu",
    text: "80x50m depo, 8 koridor, 12 AMR, kısmi otomasyon",
  },
];

interface NumberInputProps {
  value: number;
  onChange: (val: number) => void;
  min?: number;
  max?: number;
  step?: string;
  className?: string;
}

function NumberInput({ value, onChange, min, max, step, className }: NumberInputProps) {
  const [text, setText] = useState<string>(String(value));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) {
      setText(String(value));
    }
  }, [value, focused]);

  return (
    <input
      type="number"
      min={min}
      max={max}
      step={step}
      value={text}
      onFocus={() => setFocused(true)}
      onChange={(e) => {
        const raw = e.target.value;
        setText(raw);
        if (raw !== "" && !Number.isNaN(Number(raw))) {
          onChange(Number(raw));
        }
      }}
      onBlur={() => {
        setFocused(false);
        const parsed = Number(text);
        const low = min ?? -Infinity;
        const high = max ?? Infinity;
        const next =
          text.trim() === "" || Number.isNaN(parsed)
            ? (min ?? 0)
            : Math.min(high, Math.max(low, parsed));
        setText(String(next));
        onChange(next);
      }}
      className={`min-w-0 ${className ?? ""}`}
    />
  );
}

export default function App() {
  const [form, setForm] = useState<WarehouseInput>(INITIAL_INPUT);
  const [presets, setPresets] = useState<WarehouseInput[]>([]);
  const [inputMode, setInputMode] = useState<"form" | "rfq">("form");
  const [rfqText, setRfqText] = useState(SAMPLE_RFQS[0].text);

  const [quote, setQuote] = useState<QuoteResponse | null>(null);
  const [selectedVariant, setSelectedVariant] = useState<string>("balanced");
  const [activeTab, setActiveTab] = useState<"2d" | "3d" | "bom" | "simpy">("2d");
  const [loading, setLoading] = useState(false);
  const [downloadingType, setDownloadingType] = useState<"pdf" | "gazebo" | null>(null);
  const [customPriceActive, setCustomPriceActive] = useState(false);
  const [apiConnected, setApiConnected] = useState<boolean | null>(null);
  const [copiedJson, setCopiedJson] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedOpen, setSavedOpen] = useState(false);
  const latestQuoteRequest = useRef(0);

  const refreshHealth = () => {
    fetch(`${API_BASE}/api/v1/health`)
      .then((r) => r.json())
      .then((data) => {
        setApiConnected(true);
        setCustomPriceActive(Boolean(data.custom_price_active));
      })
      .catch(() => setApiConnected(false));
  };

  // TCMB'den güncel USD/TL satış kurunu alır; ulaşılamazsa null döner (kur elle girilebilir).
  const fetchFx = async (): Promise<{ rate: number; date: string; stale: boolean } | null> => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/fx-rate`);
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  };

  // Form değerleri (örn. hazır senaryo, RFQ sonucu) değişse de kur ve para birimi seçimi korunur.
  const keepFx = (p: WarehouseInput): WarehouseInput => ({
    ...p,
    fx_rate_try_per_usd: form.fx_rate_try_per_usd ?? null,
    fx_source: form.fx_source ?? null,
    fx_date: form.fx_date ?? null,
    display_currency: form.fx_rate_try_per_usd ? (form.display_currency ?? "TRY") : "USD",
  });

  const refreshFxFromTcmb = async () => {
    const fx = await fetchFx();
    if (!fx) {
      setErrorMsg("TCMB kuru alınamadı. Kuru elle girebilirsiniz.");
      return;
    }
    setErrorMsg(null);
    setForm((f) => ({
      ...f,
      fx_rate_try_per_usd: fx.rate,
      fx_source: "tcmb",
      fx_date: fx.date,
      display_currency: "TRY",
    }));
    setStatusMsg(`TCMB kuru alındı: 1 $ = ${fx.rate} ₺ (${fx.date})${fx.stale ? " - son bilinen kur, TCMB'ye ulaşılamadı" : ""}. Teklifi yeniden hesaplayın.`);
  };

  const runQuote = async (payload: WarehouseInput) => {
    // Üst üste gelen isteklerde (ör. açılışta önce USD, sonra TCMB kuruyla TL) yalnızca en son isteğin sonucu gösterilir.
    const requestId = ++latestQuoteRequest.current;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/generate-quote`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        setApiConnected(true);
        let detail = "Teklif hesaplanırken sunucu hatası oluştu.";
        try {
          const body = await res.json();
          if (typeof body.detail === "string") detail = body.detail;
          else if (Array.isArray(body.detail) && body.detail[0]?.msg) {
            detail = `Geçersiz girdi: ${body.detail[0].loc?.slice(-1)[0] ?? ""} — ${body.detail[0].msg}`;
          }
        } catch {
          /* gövde JSON değil */
        }
        throw new Error(detail);
      }
      const data: QuoteResponse = await res.json();
      if (requestId !== latestQuoteRequest.current) return; // daha yeni bir istek başlamış
      setQuote(data);
      setApiConnected(true);
    } catch (err: any) {
      if (requestId !== latestQuoteRequest.current) return;
      if (err instanceof TypeError) setApiConnected(false);
      setErrorMsg(err.message || "Bağlantı hatası. FastAPI sunucusunun çalıştığından emin olun.");
    } finally {
      if (requestId === latestQuoteRequest.current) setLoading(false);
    }
  };

  useEffect(() => {
    refreshHealth();
    fetch(`${API_BASE}/api/v1/presets`)
      .then((r) => r.json())
      .then((data) => setPresets(data))
      .catch(() => {});
    // Teklif hemen hesaplanır; kur gelirse TL ile yeniden hesaplanır (kur gecikse bile ekran beklemez).
    runQuote(INITIAL_INPUT);
    fetchFx().then((fx) => {
      if (!fx) return;
      const init: WarehouseInput = {
        ...INITIAL_INPUT,
        fx_rate_try_per_usd: fx.rate,
        fx_source: "tcmb",
        fx_date: fx.date,
        display_currency: "TRY",
      };
      setForm(init);
      runQuote(init);
    });
  }, []);

  const handleParseRFQ = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/parse-rfq`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: rfqText }),
      });
      if (!res.ok) throw new Error("Müşteri talep metni ayrıştırılamadı.");
      const parsed: WarehouseInput = keepFx(await res.json());
      setForm(parsed);
      setInputMode("form");
      setStatusMsg("Metin/komut parametreleri çıkarıldı ve kapalı döngü simülasyon güncellendi.");
      await runQuote(parsed);
    } catch (err: any) {
      setErrorMsg(err.message);
      setLoading(false);
    }
  };

  const handleUploadRfqOrFloorplan = async (
    e: React.ChangeEvent<HTMLInputElement>,
    kind: "rfq-file" | "floorplan"
  ) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (kind === "floorplan") {
        fd.append("notes", rfqText);
      }
      const endpoint = kind === "floorplan" ? "parse-floorplan" : "parse-rfq-file";
      const res = await fetch(`${API_BASE}/api/v1/${endpoint}`, {
        method: "POST",
        body: fd,
      });
      const raw = await res.json();
      if (!res.ok) throw new Error(raw.detail || "Dosya ayrıştırılamadı.");
      const body: WarehouseInput = keepFx(raw);
      setForm(body);
      setInputMode("form");
      setStatusMsg(
        kind === "floorplan"
          ? `Kroki (${file.name}) analiz edildi ve yerleşim üretildi.`
          : `RFQ belgesi (${file.name}) okundu ve teklif oluşturuldu.`
      );
      await runQuote(body);
    } catch (err: any) {
      setErrorMsg(err.message);
      setLoading(false);
    } finally {
      e.target.value = "";
    }
  };

  const handlePriceFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await fetch(`${API_BASE}/api/v1/upload-prices`, { method: "POST", body: fd });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || "Fiyat dosyası yükleme hatası");
      setStatusMsg(body.message);
      setCustomPriceActive(true);
      await runQuote(form);
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      e.target.value = "";
    }
  };

  const handleResetPrices = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/upload-prices`, { method: "DELETE" });
      const body = await res.json();
      if (!res.ok) throw new Error("Fiyat listesi sıfırlanamadı.");
      setCustomPriceActive(false);
      setStatusMsg(body.message);
      await runQuote(form);
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  };

  const handleDownloadFile = async (
    endpoint: "export-pdf" | "export-gazebo",
    fallbackFilename: string,
    kind: "pdf" | "gazebo"
  ) => {
    if (!quote) return;
    setDownloadingType(kind);
    setErrorMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/${endpoint}?variant_name=${selectedVariant}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(quote),
      });
      if (!res.ok) throw new Error("Dosya dışa aktarılamadı.");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fallbackFilename;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setDownloadingType(null);
    }
  };

  const currentVariant =
    quote?.layouts.find((l) => l.variant_name === selectedVariant) || quote?.layouts[0];

  // Seçilen varyanta ait aktif maliyet, BOM ve SimPy sonuçları
  const activeCosts = currentVariant?.costs ?? quote?.costs;
  const activeBom = (currentVariant?.bom && currentVariant.bom.length > 0 ? currentVariant.bom : quote?.bom) ?? [];
  const activeSim = currentVariant?.simulation ?? quote?.simulation;

  const handleCopyTopology = () => {
    if (!currentVariant) return;
    navigator.clipboard.writeText(JSON.stringify(currentVariant.tuscore_topology, null, 2));
    setCopiedJson(true);
    setTimeout(() => setCopiedJson(false), 2000);
  };

  const grossAreaM2 = Math.round(form.length_m * form.width_m);
  const estPeakOrdersHr = Math.round((form.daily_orders / (form.shifts_per_day * 7.5)) * form.peak_factor);
  const ratioSum = Math.max(0.01, form.pallet_ratio + form.case_ratio + form.piece_ratio);
  const palletPct = Math.round((form.pallet_ratio / ratioSum) * 100);
  const casePct = Math.round((form.case_ratio / ratioSum) * 100);
  const piecePct = Math.max(0, 100 - palletPct - casePct);

  const quoteFx = quote?.inputs.fx_rate_try_per_usd ?? null;
  const tlMode = quote?.inputs.display_currency === "TRY" && !!quoteFx;
  const money = (usd: number) =>
    tlMode && quoteFx
      ? `${Math.round(usd * quoteFx).toLocaleString("tr-TR")} ₺`
      : `$${Math.round(usd).toLocaleString("en-US")}`;
  const altMoney = (usd: number) =>
    !quoteFx
      ? null
      : tlMode
        ? `≈ $${Math.round(usd).toLocaleString("en-US")}`
        : `≈ ${Math.round(usd * quoteFx).toLocaleString("tr-TR")} ₺`;
  const setDisplayCurrency = (c: "USD" | "TRY") => {
    setQuote((q) => (q ? { ...q, inputs: { ...q.inputs, display_currency: c } } : q));
    setForm((f) => ({ ...f, display_currency: c }));
  };

  const isOverBudget =
    quote &&
    activeCosts &&
    quote.inputs.budget_limit_usd !== null &&
    activeCosts.capex_usd > quote.inputs.budget_limit_usd;

  const p95Wait = activeSim?.p95_wait_time_sec ?? 0;
  const avgWait = activeSim?.avg_wait_time_sec ?? 0;
  const repCount = activeSim?.replication_count ?? 25;

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900 flex flex-col overflow-x-hidden">
      {/* Kurumsal Üst Bar */}
      <header className="bg-slate-950 text-white border-b border-slate-800 sticky top-0 z-20">
        <div className="w-full max-w-[1920px] mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center shrink-0">
              <Cpu className="w-5 h-5 text-blue-400" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="font-bold text-sm sm:text-base tracking-tight text-white truncate">
                  TUSMEC KARMA ROBOT TEKNOLOJİLERİ
                </h1>
                <span className="inline-flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700 shrink-0">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      apiConnected === false ? "bg-red-500" : "bg-emerald-400"
                    }`}
                  />
                  {apiConnected === false ? "API Kapalı" : "v1.2"}
                </span>
              </div>
              <p className="hidden md:block text-xs text-slate-400 truncate">
                Üreticiden Bağımsız Depo Boyutlandırma • Kapalı Döngü SimPy Analizi • TusCore / Gazebo Sahne Üreteci
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {presets.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 bg-slate-900 border border-slate-800 rounded-lg p-1">
                <span className="hidden xl:inline text-[11px] text-slate-400 px-2 font-medium">
                  Hazır Senaryo:
                </span>
                {presets.map((p, idx) => (
                  <button
                    key={idx}
                    onClick={() => {
                      const pf = keepFx(p);
                      setForm(pf);
                      setStatusMsg(`"${p.project_name}" senaryosu yüklendi.`);
                      runQuote(pf);
                    }}
                    className="text-[11px] sm:text-xs bg-slate-800 hover:bg-slate-700 text-slate-100 px-2 py-1 rounded-md transition cursor-pointer"
                  >
                    {p.project_name.split(" - ")[1] || p.project_name}
                  </button>
                ))}
              </div>
            )}

            <button
              onClick={() => setSavedOpen(true)}
              className="text-xs bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 px-3 py-1.5 sm:py-2 rounded-lg cursor-pointer flex items-center gap-1.5 font-medium transition"
            >
              <FolderOpen className="w-3.5 h-3.5 shrink-0" />
              <span>Kayıtlı Teklifler</span>
            </button>

            <label className="text-xs bg-blue-600 hover:bg-blue-500 text-white px-3 py-1.5 sm:py-2 rounded-lg cursor-pointer flex items-center gap-1.5 font-medium transition shadow-2xs">
              <Upload className="w-3.5 h-3.5 shrink-0" />
              <span>{customPriceActive ? "Fiyat Güncelle" : "Fiyat CSV / Excel"}</span>
              <input
                type="file"
                accept=".csv,.xlsx,.xls"
                onChange={handlePriceFileUpload}
                className="hidden"
              />
            </label>

            {customPriceActive && (
              <button
                onClick={handleResetPrices}
                title="Varsayılan örnek piyasa fiyat kataloğuna dön"
                className="text-xs bg-slate-800 hover:bg-slate-700 text-amber-300 border border-amber-500/30 px-2.5 py-1.5 sm:py-2 rounded-lg flex items-center gap-1 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Varsayılan</span>
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Bildirim Şeritleri */}
      <div className="w-full max-w-[1920px] mx-auto px-4 sm:px-6">
        {errorMsg && (
          <div className="mt-4 bg-red-50 border border-red-200 text-red-800 px-4 py-2.5 rounded-lg text-xs flex items-center justify-between gap-2">
            <span className="font-medium">{errorMsg}</span>
            <button onClick={() => setErrorMsg(null)} className="underline font-semibold cursor-pointer shrink-0">
              Kapat
            </button>
          </div>
        )}

        {statusMsg && (
          <div className="mt-4 bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-xs flex items-center justify-between gap-2">
            <span className="font-medium">{statusMsg}</span>
            <button onClick={() => setStatusMsg(null)} className="underline font-semibold cursor-pointer shrink-0">
              Kapat
            </button>
          </div>
        )}
      </div>

      {/* Ana Çalışma Alanı */}
      <main className="w-full max-w-[1920px] mx-auto p-4 sm:p-6 grid grid-cols-1 lg:grid-cols-12 gap-5 sm:gap-6 flex-1">
        {/* SOL PANEL */}
        <section className="lg:col-span-5 xl:col-span-4 2xl:col-span-3 min-w-0 bg-white rounded-xl shadow-xs border border-slate-200 p-4 sm:p-5 space-y-4 h-fit">
          <div className="flex rounded-lg bg-slate-100 p-1 text-xs font-semibold">
            <button
              onClick={() => setInputMode("form")}
              className={`flex-1 py-2 px-2 rounded-md cursor-pointer flex items-center justify-center gap-1.5 transition ${
                inputMode === "form" ? "bg-white shadow-2xs text-slate-900" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Sliders className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">Parametrik Form</span>
            </button>
            <button
              onClick={() => setInputMode("rfq")}
              className={`flex-1 py-2 px-2 rounded-md cursor-pointer flex items-center justify-center gap-1.5 transition ${
                inputMode === "rfq" ? "bg-white shadow-2xs text-blue-600" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Sparkles className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">RFQ / Kroki Okuyucu</span>
            </button>
          </div>

          {inputMode === "rfq" ? (
            <div className="space-y-3.5">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <label className="text-xs font-bold text-slate-800">Müşteri Talebi / Sahne Komutu</label>
                <div className="flex gap-1.5">
                  {SAMPLE_RFQS.map((s, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => setRfqText(s.text)}
                      className="text-[11px] bg-slate-100 hover:bg-slate-200 text-slate-700 px-2 py-0.5 rounded cursor-pointer"
                    >
                      {s.label}
                    </button>
                  ))}
                </div>
              </div>

              <textarea
                rows={7}
                value={rfqText}
                onChange={(e) => setRfqText(e.target.value)}
                className="w-full border border-slate-300 rounded-lg p-3 text-xs leading-relaxed focus:outline-none focus:border-blue-600"
                placeholder="Örn: 80x50m depo, 8 koridor, 12 AMR veya serbest RFQ metni..."
              />

              <div className="grid grid-cols-2 gap-2">
                <label className="text-[11px] bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300 px-2.5 py-2 rounded-lg cursor-pointer flex items-center justify-center gap-1.5 font-semibold">
                  <FileUp className="w-3.5 h-3.5 text-blue-600 shrink-0" />
                  <span>RFQ Dosyası (.txt/.pdf)</span>
                  <input
                    type="file"
                    accept=".txt,.md,.csv,.pdf"
                    onChange={(e) => handleUploadRfqOrFloorplan(e, "rfq-file")}
                    className="hidden"
                  />
                </label>

                <label className="text-[11px] bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300 px-2.5 py-2 rounded-lg cursor-pointer flex items-center justify-center gap-1.5 font-semibold">
                  <ImageIcon className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                  <span>Kroki Yükle (PNG/JPG/PDF/DXF)</span>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp,.pdf,.dxf,.dwg"
                    onChange={(e) => handleUploadRfqOrFloorplan(e, "floorplan")}
                    className="hidden"
                  />
                </label>
              </div>

              <button
                onClick={handleParseRFQ}
                disabled={loading}
                className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white font-semibold py-2.5 rounded-lg text-xs cursor-pointer transition"
              >
                {loading ? "Parametreler Çıkarılıyor..." : "Metni Ayrıştır ve Teklif Üret"}
              </button>
            </div>
          ) : (
            <div className="space-y-4 text-xs">
              {/* Grup 1: Bina Geometrisi */}
              <div className="space-y-2.5 pb-3.5 border-b border-slate-100">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-800 flex items-center gap-1.5">
                    <Building2 className="w-3.5 h-3.5 text-blue-600 shrink-0" /> Bina Geometrisi
                  </span>
                  <span className="text-[11px] font-mono bg-slate-100 text-slate-700 px-2 py-0.5 rounded shrink-0">
                    Taban: {grossAreaM2.toLocaleString()} m²
                  </span>
                </div>

                <div>
                  <label className="block font-medium text-slate-600 mb-1">Proje / Müşteri Adı</label>
                  <input
                    type="text"
                    value={form.project_name}
                    onChange={(e) => setForm({ ...form, project_name: e.target.value })}
                    className="w-full min-w-0 border border-slate-300 rounded-md px-2.5 py-1.5 focus:outline-none focus:border-blue-600"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Uzunluk (m)</label>
                    <NumberInput
                      min={11}
                      value={form.length_m}
                      onChange={(val) => setForm({ ...form, length_m: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Genişlik (m)</label>
                    <NumberInput
                      min={11}
                      value={form.width_m}
                      onChange={(val) => setForm({ ...form, width_m: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Net Tavan (m)</label>
                    <NumberInput
                      min={3.5}
                      step="0.5"
                      value={form.clear_height_m}
                      onChange={(val) => setForm({ ...form, clear_height_m: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Kolon Aksı (m)</label>
                    <NumberInput
                      min={5}
                      value={form.column_spacing_m}
                      onChange={(val) => setForm({ ...form, column_spacing_m: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Rampa Sayısı</label>
                    <NumberInput
                      min={1}
                      value={form.dock_count}
                      onChange={(val) => setForm({ ...form, dock_count: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Vardiya / Gün</label>
                    <NumberInput
                      min={1}
                      max={3}
                      value={form.shifts_per_day}
                      onChange={(val) => setForm({ ...form, shifts_per_day: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>
              </div>

              {/* Grup 2: Stok ve Sipariş Profili */}
              <div className="space-y-2.5 pb-3.5 border-b border-slate-100">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-800 flex items-center gap-1.5">
                    <Package className="w-3.5 h-3.5 text-blue-600 shrink-0" /> Stok & Operasyon Talebi
                  </span>
                  <span className="text-[11px] font-mono bg-blue-50 text-blue-700 px-2 py-0.5 rounded shrink-0">
                    Pik: ~{estPeakOrdersHr} sip/sa
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Hedef Stok (Palet)</label>
                    <NumberInput
                      min={50}
                      value={form.total_storage_pallets}
                      onChange={(val) => setForm({ ...form, total_storage_pallets: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">SKU Çeşidi</label>
                    <NumberInput
                      min={1}
                      value={form.sku_count}
                      onChange={(val) => setForm({ ...form, sku_count: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Günlük Sipariş</label>
                    <NumberInput
                      min={10}
                      value={form.daily_orders}
                      onChange={(val) => setForm({ ...form, daily_orders: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Satır/Sipariş</label>
                    <NumberInput
                      min={1}
                      step="0.5"
                      value={form.lines_per_order}
                      onChange={(val) => setForm({ ...form, lines_per_order: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Pik Çarpanı</label>
                    <NumberInput
                      min={1}
                      step="0.1"
                      value={form.peak_factor}
                      onChange={(val) => setForm({ ...form, peak_factor: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>
              </div>

              {/* Grup 3: Ürün Hacim Dağılımı */}
              <div className="space-y-2 pb-3.5 border-b border-slate-100">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span className="font-bold text-slate-800">Ürün Hacim Dağılımı</span>
                  <span className="text-[11px] text-slate-500">
                    %{palletPct} Palet • %{casePct} Koli • %{piecePct} Parça
                  </span>
                </div>

                <div className="w-full h-2 rounded-full overflow-hidden flex bg-slate-200">
                  <div style={{ width: `${palletPct}%` }} className="bg-red-700" />
                  <div style={{ width: `${casePct}%` }} className="bg-orange-500" />
                  <div style={{ width: `${piecePct}%` }} className="bg-blue-500" />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Palet Oranı</label>
                    <NumberInput
                      step="0.05"
                      min={0}
                      max={1}
                      value={form.pallet_ratio}
                      onChange={(val) => setForm({ ...form, pallet_ratio: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Koli Oranı</label>
                    <NumberInput
                      step="0.05"
                      min={0}
                      max={1}
                      value={form.case_ratio}
                      onChange={(val) => setForm({ ...form, case_ratio: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-medium text-slate-600 mb-1 truncate">Parça Oranı</label>
                    <NumberInput
                      step="0.05"
                      min={0}
                      max={1}
                      value={form.piece_ratio}
                      onChange={(val) => setForm({ ...form, piece_ratio: val })}
                      className="w-full border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>
              </div>

              {/* Grup 4: Otomasyon ve Bütçe Aralığı */}
              <div className="space-y-2.5">
                <div className="min-w-0">
                  <label className="block font-bold text-slate-800 mb-1 truncate">Otomasyon Seviyesi</label>
                  <select
                    value={form.automation_level}
                    onChange={(e) => setForm({ ...form, automation_level: e.target.value as AutomationLevel })}
                    className="w-full min-w-0 border border-slate-300 rounded-md px-2.5 py-1.5 bg-white"
                  >
                    <option value="manual">Manuel (Forklift + Konveyör)</option>
                    <option value="partial">Kısmi (Karma AMR + Konveyör)</option>
                    <option value="full">Tam Otomasyon (Yoğun Filo)</option>
                  </select>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div className="min-w-0">
                    <label className="block font-bold text-slate-800 mb-1 truncate">Alt Bütçe ($)</label>
                    <input
                      type="number"
                      placeholder="Opsiyonel"
                      value={form.budget_min_usd ?? ""}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          budget_min_usd: e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                      className="w-full min-w-0 border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                  <div className="min-w-0">
                    <label className="block font-bold text-slate-800 mb-1 truncate">Üst Bütçe ($)</label>
                    <input
                      type="number"
                      placeholder="Örn: 750000"
                      value={form.budget_limit_usd ?? ""}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          budget_limit_usd: e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                      className="w-full min-w-0 border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                  </div>
                </div>

                <div className="min-w-0">
                  <label className="block font-bold text-slate-800 mb-1 truncate">Kur (1 $ = ? ₺)</label>
                  <div className="flex gap-2">
                    <input
                      type="number"
                      step="0.01"
                      placeholder="Boşsa USD bazlı hesaplanır"
                      value={form.fx_rate_try_per_usd ?? ""}
                      onChange={(e) => {
                        const v = e.target.value === "" ? null : Number(e.target.value);
                        setForm({
                          ...form,
                          fx_rate_try_per_usd: v,
                          fx_source: v === null ? null : "manual",
                          fx_date: null,
                          display_currency: v === null ? "USD" : (form.display_currency ?? "TRY"),
                        });
                      }}
                      className="flex-1 min-w-0 border border-slate-300 rounded-md px-2.5 py-1.5"
                    />
                    <button
                      type="button"
                      onClick={refreshFxFromTcmb}
                      className="shrink-0 text-[11px] bg-slate-100 hover:bg-slate-200 border border-slate-300 rounded-md px-2 cursor-pointer"
                    >
                      TCMB kuru
                    </button>
                  </div>
                  <p className="text-[10px] text-slate-500 mt-1">
                    {form.fx_source === "tcmb"
                      ? `TCMB döviz satış kuru, ${form.fx_date}. İsterseniz elle değiştirebilirsiniz.`
                      : form.fx_source === "manual"
                        ? "Elle girilen kur."
                        : "Kur girilirse tutarlar TL olarak da gösterilir; USD hesabı değişmez."}{" "}
                    Değişiklikten sonra teklifi yeniden hesaplayın.
                  </p>
                </div>
              </div>

              <button
                onClick={() => runQuote(form)}
                disabled={loading}
                className="w-full bg-slate-900 hover:bg-slate-800 disabled:opacity-60 text-white font-semibold py-2.5 rounded-lg text-xs flex items-center justify-center gap-2 cursor-pointer transition shadow-2xs"
              >
                <Play className="w-4 h-4 shrink-0" />
                <span>{loading ? "Kapalı Döngü SimPy Çalışıyor..." : "Teklif ve Simülasyon Hesapla"}</span>
              </button>

              {form.assumed_fields.length > 0 && (
                <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-[11px] text-amber-950">
                  <p className="font-bold mb-1">Mühendislik Varsayılanı Atanan Alanlar:</p>
                  <p className="leading-relaxed">{form.assumed_fields.join(" • ")}</p>
                </div>
              )}
            </div>
          )}
        </section>

        {/* SAĞ PANEL */}
        <section className="lg:col-span-7 xl:col-span-8 2xl:col-span-9 min-w-0 space-y-5">
          {quote && currentVariant && activeCosts && activeSim && (
            <>
              {activeSim.recommendations.some((r) => r.startsWith("Kapasite uyarısı")) && (
                <div className="bg-amber-50 border border-amber-200 text-amber-900 px-4 py-2.5 rounded-lg text-xs">
                  Seçilen yerleşim, talep edilen palet kapasitesinin tamamını karşılamıyor. Ayrıntı: SimPy sekmesi.
                </div>
              )}

              {/* Para birimi seçimi: yalnızca gösterimi değiştirir, hesap USD bazlıdır */}
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-semibold text-slate-600">Para birimi:</span>
                <div className="inline-flex rounded-lg border border-slate-300 overflow-hidden">
                  <button
                    onClick={() => setDisplayCurrency("USD")}
                    className={`px-3 py-1.5 cursor-pointer ${!tlMode ? "bg-slate-900 text-white" : "bg-white text-slate-700"}`}
                  >
                    USD ($)
                  </button>
                  <button
                    onClick={() => setDisplayCurrency("TRY")}
                    disabled={!quoteFx}
                    className={`px-3 py-1.5 cursor-pointer disabled:cursor-not-allowed disabled:opacity-40 ${tlMode ? "bg-slate-900 text-white" : "bg-white text-slate-700"}`}
                  >
                    TL (₺)
                  </button>
                </div>
                <span className="text-slate-500">
                  {quoteFx
                    ? `Kur: 1 $ = ${quoteFx.toLocaleString("tr-TR")} ₺ (${quote?.inputs.fx_source === "tcmb" ? `TCMB, ${quote.inputs.fx_date}` : "elle girildi"})`
                    : "TL için formda kur girip teklifi yeniden hesaplayın."}
                </span>
              </div>

              {/* 4'lü Yönetici KPI Kartları (Seçili varyantın verisini yansıtır) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5 sm:gap-4">
                <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs text-slate-500 font-semibold truncate">Tahmini CAPEX</p>
                    {isOverBudget && (
                      <span className="text-[10px] font-bold bg-red-100 text-red-700 px-1.5 py-0.5 rounded shrink-0">
                        Bütçe Üstü
                      </span>
                    )}
                  </div>
                  <p className="text-lg sm:text-xl font-bold text-slate-950 mt-1 truncate">
                    {money(activeCosts.capex_usd)}
                  </p>
                  {altMoney(activeCosts.capex_usd) ? (
                    <p className="text-[11px] text-slate-700 font-semibold mt-0.5 truncate">
                      {altMoney(activeCosts.capex_usd)}
                    </p>
                  ) : null}
                  <p className="text-[11px] text-slate-500 mt-1 truncate">
                    Hedef bant ±%20 (referansla doğrulanmadı): {money(activeCosts.capex_min_usd)} – {money(activeCosts.capex_max_usd)}
                  </p>
                </div>

                <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs min-w-0">
                  <p className="text-xs text-slate-500 font-semibold truncate">Yıllık OPEX & Artımlı ROI</p>
                  <p className="text-lg sm:text-xl font-bold text-slate-950 mt-1 truncate">
                    {money(activeCosts.annual_opex_usd)}
                  </p>
                  {altMoney(activeCosts.annual_opex_usd) ? (
                    <p className="text-[11px] text-slate-700 font-semibold mt-0.5 truncate">
                      {altMoney(activeCosts.annual_opex_usd)} / yıl
                    </p>
                  ) : null}
                  <p className="text-[11px] text-slate-500 mt-1 truncate">
                    Geri Dönüş: {activeCosts.roi_years ? `${activeCosts.roi_years} Yıl (Artımlı CAPEX)` : "Hesaplanmadı"}
                  </p>
                </div>

                <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs min-w-0">
                  <p className="text-xs text-slate-500 font-semibold truncate">Sürdürülebilir Kapasite (%85)</p>
                  <p className="text-lg sm:text-xl font-bold text-slate-950 mt-1">
                    {activeSim.hourly_order_capacity}{" "}
                    <span className="text-xs font-medium text-slate-500">sip/sa</span>
                  </p>
                  <p className="text-[11px] text-slate-500 mt-1 truncate">
                    Pik Hedef: {activeSim.target_hourly_orders} sip/sa ({activeSim.hourly_line_capacity} satır/sa)
                  </p>
                </div>

                <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs min-w-0">
                  <p className="text-xs text-slate-500 font-semibold truncate">Kuyruk & Darboğaz ({repCount} Koşu)</p>
                  <div className="flex items-center gap-1.5 mt-1">
                    {activeSim.is_target_met ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                    ) : (
                      <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                    )}
                    <span className="text-sm font-bold text-slate-900 truncate">
                      {activeSim.is_target_met ? "Kararlı & Yeterli" : "Darboğaz Uyarısı"}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1 truncate">
                    P95 Bekleme: <span className="font-semibold">{p95Wait} sn</span> (Ort: {avgWait} sn)
                  </p>
                </div>
              </div>

              {/* Yerleşim Varyantı Seçici ve Çıktı İndirme Barı */}
              <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs flex flex-col xl:flex-row items-stretch xl:items-center justify-between gap-3.5">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2 flex-1 min-w-0">
                  {quote.layouts.map((v) => {
                    const meta = VARIANT_META[v.variant_name] || { title: v.variant_name, subtitle: "" };
                    const active = selectedVariant === v.variant_name;
                    const vCapex = v.costs?.capex_usd ?? quote.costs.capex_usd;
                    const vRobots = v.tuscore_topology?.robots?.length ?? 0;
                    return (
                      <button
                        key={v.variant_name}
                        onClick={() => setSelectedVariant(v.variant_name)}
                        className={`text-left px-3 py-2 rounded-lg border transition cursor-pointer min-w-0 ${
                          active
                            ? "bg-blue-50/80 border-blue-600 ring-1 ring-blue-600"
                            : "bg-slate-50 border-slate-200 hover:bg-slate-100"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className={`text-xs font-bold truncate ${active ? "text-blue-700" : "text-slate-800"}`}>
                            {meta.title}
                          </span>
                          <span className="text-[11px] font-mono font-semibold text-slate-600 shrink-0">
                            {v.avg_travel_distance_m} m
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500 mt-0.5 truncate">
                          {meta.subtitle} • {vRobots} AMR • {tlMode && quoteFx ? `${Math.round((vCapex * quoteFx) / 1_000_000 * 10) / 10} Mn ₺` : `$${Math.round(vCapex / 1000)}k`}
                        </p>
                      </button>
                    );
                  })}
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    onClick={() => handleDownloadFile("export-pdf", `Tusmec_On_Teklif_${selectedVariant}.pdf`, "pdf")}
                    disabled={downloadingType !== null}
                    className="flex-1 xl:flex-initial justify-center text-xs bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white px-3.5 py-2.5 rounded-lg font-semibold flex items-center gap-1.5 cursor-pointer transition shadow-2xs"
                  >
                    <FileText className="w-3.5 h-3.5 shrink-0" />
                    <span>{downloadingType === "pdf" ? "Hazırlanıyor..." : "Ön Teklif PDF"}</span>
                  </button>
                  <button
                    onClick={() => handleDownloadFile("export-gazebo", `tusmec_warehouse_${selectedVariant}.world`, "gazebo")}
                    disabled={downloadingType !== null}
                    className="flex-1 xl:flex-initial justify-center text-xs bg-slate-900 hover:bg-slate-800 disabled:opacity-60 text-white px-3.5 py-2.5 rounded-lg font-semibold flex items-center gap-1.5 cursor-pointer transition shadow-2xs"
                  >
                    <Download className="w-3.5 h-3.5 shrink-0" />
                    <span>{downloadingType === "gazebo" ? "Hazırlanıyor..." : "Gazebo (.world)"}</span>
                  </button>
                </div>
              </div>

              {/* Detay Sekmeleri */}
              <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden min-w-0">
                <div className="flex overflow-x-auto border-b border-slate-200 bg-slate-50 text-xs font-semibold">
                  <button
                    onClick={() => setActiveTab("2d")}
                    className={`px-4 py-3 flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap ${
                      activeTab === "2d" ? "bg-white text-blue-600 border-b-2 border-blue-600" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <Layers className="w-4 h-4 shrink-0" /> 2D Yerleşim & TusCore Haritası
                  </button>
                  <button
                    onClick={() => setActiveTab("3d")}
                    className={`px-4 py-3 flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap ${
                      activeTab === "3d" ? "bg-white text-blue-600 border-b-2 border-blue-600" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <Box className="w-4 h-4 shrink-0" /> 3D Dijital İkiz Görünümü
                  </button>
                  <button
                    onClick={() => setActiveTab("bom")}
                    className={`px-4 py-3 flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap ${
                      activeTab === "bom" ? "bg-white text-blue-600 border-b-2 border-blue-600" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <Package className="w-4 h-4 shrink-0" /> Ekipman Listesi (BOM)
                  </button>
                  <button
                    onClick={() => setActiveTab("simpy")}
                    className={`px-4 py-3 flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap ${
                      activeTab === "simpy" ? "bg-white text-blue-600 border-b-2 border-blue-600" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <Gauge className="w-4 h-4 shrink-0" /> SimPy Kuyruk Analizi & TusCore JSON
                  </button>
                </div>

                <div className="p-4 sm:p-5 min-w-0">
                  {activeTab === "2d" && <Warehouse2DView inputs={quote.inputs} variant={currentVariant} />}
                  {activeTab === "3d" && <Warehouse3DView inputs={quote.inputs} variant={currentVariant} />}

                  {activeTab === "bom" && (
                    <div className="space-y-3 min-w-0">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-slate-700">
                          Kalem Bazlı Ekipman ve Yazılım Dökümü ({activeBom.length} Kalem — {VARIANT_META[selectedVariant]?.title})
                        </span>
                        <span className="text-[11px] bg-slate-100 text-slate-600 px-2.5 py-1 rounded-md">
                          {customPriceActive
                            ? "Aktif Katalog: Müşteri Özel Fiyat Listesi"
                            : "Aktif Katalog: Kısmen kaynaklı fiyatlar, kalanı varsayım (kaynak sütununa bakın)"}
                        </span>
                      </div>

                      <div className="w-full overflow-x-auto border border-slate-200 rounded-lg">
                        <table className="w-full text-xs text-left border-collapse min-w-[640px]">
                          <thead>
                            <tr className="bg-slate-900 text-white">
                              <th className="p-2.5">Kod</th>
                              <th className="p-2.5">Ekipman / Yazılım Kalemi</th>
                              <th className="p-2.5">Kategori</th>
                              <th className="p-2.5 text-right">Miktar</th>
                              <th className="p-2.5">Birim</th>
                              <th className="p-2.5 text-right">Birim Fiyat ({tlMode ? "₺" : "$"})</th>
                              <th className="p-2.5 text-right">Toplam ({tlMode ? "₺" : "$"})</th>
                              <th className="p-2.5">Fiyat Kaynağı</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeBom.map((item) => (
                              <tr key={item.code} className="border-b border-slate-200 hover:bg-slate-50">
                                <td className="p-2.5 font-mono font-semibold text-slate-800">{item.code}</td>
                                <td className="p-2.5 font-medium text-slate-900">{item.name}</td>
                                <td className="p-2.5">
                                  <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                                    {item.category}
                                  </span>
                                </td>
                                <td className="p-2.5 text-right font-semibold">{item.quantity.toLocaleString()}</td>
                                <td className="p-2.5 text-slate-600">{item.unit}</td>
                                <td className="p-2.5 text-right">{money(item.unit_price_usd)}</td>
                                <td className="p-2.5 text-right font-bold text-slate-950">
                                  {money(item.total_price_usd)}
                                </td>
                                <td className="p-2.5 text-[11px] max-w-[220px] truncate">
                                  {item.price_source ? (
                                    <span className="text-slate-700" title={item.price_source}>{item.price_source}</span>
                                  ) : (
                                    <span className="text-amber-700">doğrulanmadı</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                          <tfoot>
                            <tr className="bg-slate-50 font-bold text-slate-900">
                              <td colSpan={7} className="p-2.5 text-right">
                                Toplam Yatırım (Kurulum ve Saha Devreye Alma Dahil CAPEX):
                              </td>
                              <td className="p-2.5 text-right text-blue-700">
                                {money(activeCosts.capex_usd)}
                              </td>
                              <td />
                            </tr>
                          </tfoot>
                        </table>
                      </div>
                    </div>
                  )}

                  {activeTab === "simpy" && (
                    <div className="space-y-5 text-xs min-w-0">
                      <div>
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                          <h3 className="font-bold text-slate-800">
                            Kaynak Doluluk Oranları (8 Saatlik Pik Vardiya — {repCount} Tekrar Ortalaması)
                          </h3>
                          <span className="text-[11px] text-slate-500">
                            Kırmızı çizgi: %85 M/G/c kuyruk kararlılık sınırı
                          </span>
                        </div>

                        <div className="space-y-3">
                          {Object.entries(activeSim.resource_utilization).map(([resName, val]) => {
                            const pct = Math.min(100, val * 100);
                            return (
                              <div key={resName}>
                                <div className="flex justify-between mb-1 font-medium gap-2">
                                  <span className="text-slate-800 truncate">{RESOURCE_LABELS[resName] || resName}</span>
                                  <span className="font-mono font-bold shrink-0">%{pct.toFixed(1)}</span>
                                </div>
                                <div className="relative w-full bg-slate-200 h-2.5 rounded-full overflow-hidden">
                                  <div
                                    className={`h-full transition-all ${
                                      val > 0.85 ? "bg-red-600" : val > 0.78 ? "bg-amber-500" : "bg-blue-600"
                                    }`}
                                    style={{ width: `${pct}%` }}
                                  />
                                  <div
                                    title="%85 M/G/c Kararlılık Sınırı"
                                    style={{ left: "85%" }}
                                    className="absolute top-0 bottom-0 w-0.5 bg-red-900/70"
                                  />
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>

                      <div className="bg-slate-50 border border-slate-200 rounded-lg p-3.5 space-y-1.5">
                        <h4 className="font-bold text-slate-800">Mühendislik Değerlendirmesi & Darboğaz Analizi</h4>
                        {activeSim.recommendations.map((rec, i) => (
                          <p key={i} className="text-slate-700 leading-relaxed">
                            • {rec}
                          </p>
                        ))}
                      </div>

                      {activeSim.limitations && activeSim.limitations.length > 0 && (
                        <div className="bg-amber-50 border border-amber-200 rounded-lg p-3.5 space-y-1.5">
                          <h4 className="font-bold text-amber-900">Model Sınırları (sonuçları yorumlarken dikkate alın)</h4>
                          {activeSim.limitations.map((m, i) => (
                            <p key={i} className="text-amber-900 leading-relaxed">• {m}</p>
                          ))}
                        </div>
                      )}

                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                          <h4 className="font-bold text-slate-800">
                            TusCore Filo Orkestrasyon Topolojisi (JSON Önizleme)
                          </h4>
                          <button
                            onClick={handleCopyTopology}
                            className="text-[11px] bg-slate-100 hover:bg-slate-200 text-slate-700 px-2.5 py-1 rounded-md flex items-center gap-1 cursor-pointer font-medium shrink-0"
                          >
                            {copiedJson ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                            {copiedJson ? "Kopyalandı" : "JSON Kopyala"}
                          </button>
                        </div>
                        <pre className="w-full bg-slate-950 text-emerald-400 p-3.5 rounded-lg overflow-x-auto max-h-60 text-[11px] font-mono">
                          {JSON.stringify(currentVariant.tuscore_topology, null, 2)}
                        </pre>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      </main>
      {savedOpen && (
        <SavedQuotes
          apiBase={API_BASE}
          quote={quote}
          onClose={() => setSavedOpen(false)}
          onLoad={(q) => {
            setQuote(q);
            setForm(q.inputs);
            setStatusMsg(`${q.quote_number ?? "Teklif"} açıldı.`);
          }}
          onSaved={(id, createdAt) => {
            setQuote((q) => (q ? { ...q, quote_number: id, created_at: createdAt } : q));
            setStatusMsg(`Teklif kaydedildi: ${id}`);
          }}
        />
      )}
    </div>
  );
}