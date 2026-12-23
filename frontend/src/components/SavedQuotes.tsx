import { useCallback, useEffect, useState } from "react";
import { FolderOpen, GitCompare, Save, Trash2, X } from "lucide-react";
import type { QuoteResponse } from "../types/quote";

interface SavedSummary {
  id: string;
  name: string;
  created_at: string;
  automation_level: string;
  capex_usd: number;
  annual_opex_usd: number;
  roi_years: number | null;
}

interface CompareRow {
  label: string;
  a: string | number | boolean | null;
  b: string | number | boolean | null;
  unit: string;
  diff: number | null;
  diff_pct: number | null;
  better: "a" | "b" | null;
}

interface CompareResult {
  a: { id: string; name: string };
  b: { id: string; name: string };
  metrics: CompareRow[];
  inputs: CompareRow[];
  bom: CompareRow[];
}

interface Props {
  apiBase: string;
  quote: QuoteResponse | null;
  onClose: () => void;
  onLoad: (quote: QuoteResponse) => void;
  onSaved: (id: string, createdAt: string) => void;
}

const fmt = (v: CompareRow["a"], unit: string) => {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "Evet" : "Hayır";
  if (typeof v === "number") return `${v.toLocaleString("tr-TR")}${unit ? " " + unit : ""}`;
  return v;
};

function CompareTable({ title, rows }: { title: string; rows: CompareRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="mt-3">
      <h4 className="text-xs font-bold text-slate-700 mb-1">{title}</h4>
      <table className="w-full text-xs border border-slate-200">
        <thead className="bg-slate-50 text-slate-600">
          <tr>
            <th className="text-left px-2 py-1">Kalem</th>
            <th className="text-right px-2 py-1">A</th>
            <th className="text-right px-2 py-1">B</th>
            <th className="text-right px-2 py-1">Fark (B − A)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label} className="border-t border-slate-100">
              <td className="px-2 py-1">{r.label}</td>
              <td className={`px-2 py-1 text-right ${r.better === "a" ? "text-emerald-700 font-semibold" : ""}`}>
                {fmt(r.a, r.unit)}
              </td>
              <td className={`px-2 py-1 text-right ${r.better === "b" ? "text-emerald-700 font-semibold" : ""}`}>
                {fmt(r.b, r.unit)}
              </td>
              <td className="px-2 py-1 text-right text-slate-600">
                {r.diff === null || r.diff === 0
                  ? "—"
                  : `${r.diff > 0 ? "+" : ""}${r.diff.toLocaleString("tr-TR")}${r.diff_pct !== null ? ` (%${r.diff_pct})` : ""}`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SavedQuotes({ apiBase, quote, onClose, onLoad, onSaved }: Props) {
  const [items, setItems] = useState<SavedSummary[]>([]);
  const [name, setName] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [compare, setCompare] = useState<CompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/v1/quotes`);
      if (!res.ok) throw new Error("Kayıtlı teklifler alınamadı.");
      setItems(await res.json());
    } catch (e: any) {
      setError(e.message);
    }
  }, [apiBase]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const save = async () => {
    if (!quote) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/quotes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quote, name: name || null }),
      });
      if (!res.ok) throw new Error("Teklif kaydedilemedi.");
      const saved: SavedSummary = await res.json();
      onSaved(saved.id, saved.created_at);
      setName("");
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const open = async (id: string) => {
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/quotes/${id}`);
      if (!res.ok) throw new Error("Teklif açılamadı.");
      onLoad(await res.json());
      onClose();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const remove = async (id: string) => {
    if (!window.confirm(`${id} numaralı teklif silinsin mi?`)) return;
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/quotes/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("Teklif silinemedi.");
      setSelected((s) => s.filter((x) => x !== id));
      setCompare(null);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const toggle = (id: string) => {
    setCompare(null);
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= 2 ? [s[1], id] : [...s, id]));
  };

  const runCompare = async () => {
    if (selected.length !== 2) return;
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/quotes/compare?a=${selected[0]}&b=${selected[1]}`);
      if (!res.ok) throw new Error("Karşılaştırma yapılamadı.");
      setCompare(await res.json());
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <div className="fixed inset-0 z-40 bg-slate-950/60 flex items-start justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-3xl mt-8">
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-200">
          <h2 className="font-bold text-sm text-slate-900 flex items-center gap-2">
            <FolderOpen className="w-4 h-4" /> Kayıtlı Teklifler
          </h2>
          <button onClick={onClose} className="p-1 text-slate-500 hover:text-slate-900 cursor-pointer" aria-label="Kapat">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={quote ? `Ad (boşsa: ${quote.inputs.project_name})` : "Önce bir teklif hesaplayın"}
              disabled={!quote}
              maxLength={120}
              className="flex-1 min-w-48 text-xs border border-slate-300 rounded-lg px-3 py-2"
            />
            <button
              onClick={save}
              disabled={!quote || busy}
              className="text-xs bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-3 py-2 rounded-lg font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" /> Mevcut teklifi kaydet
            </button>
          </div>

          {error && <p className="text-xs text-red-600">{error}</p>}

          {items.length === 0 ? (
            <p className="text-xs text-slate-500">Henüz kayıtlı teklif yok.</p>
          ) : (
            <ul className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
              {items.map((it) => (
                <li key={it.id} className="flex items-center gap-3 px-3 py-2 text-xs">
                  <input
                    type="checkbox"
                    checked={selected.includes(it.id)}
                    onChange={() => toggle(it.id)}
                    aria-label={`${it.id} karşılaştırmaya ekle`}
                  />
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-slate-900 truncate">
                      {it.id} — {it.name}
                    </p>
                    <p className="text-slate-500">
                      CAPEX ${Math.round(it.capex_usd).toLocaleString("tr-TR")} • OPEX $
                      {Math.round(it.annual_opex_usd).toLocaleString("tr-TR")}/yıl •{" "}
                      {it.roi_years ? `${it.roi_years} yıl geri ödeme` : "geri ödeme yok"}
                    </p>
                  </div>
                  <button onClick={() => open(it.id)} className="text-blue-600 hover:underline cursor-pointer">
                    Aç
                  </button>
                  <button
                    onClick={() => remove(it.id)}
                    className="text-slate-400 hover:text-red-600 cursor-pointer"
                    aria-label={`${it.id} sil`}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}

          <div className="flex items-center gap-3">
            <button
              onClick={runCompare}
              disabled={selected.length !== 2}
              className="text-xs bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-white px-3 py-2 rounded-lg font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <GitCompare className="w-3.5 h-3.5" /> Seçili 2 teklifi karşılaştır
            </button>
            <span className="text-[11px] text-slate-500">İki teklif seçin: ilki A, ikincisi B.</span>
          </div>

          {compare && (
            <div>
              <p className="text-xs text-slate-600">
                A: {compare.a.id} ({compare.a.name}) — B: {compare.b.id} ({compare.b.name})
              </p>
              <CompareTable title="Sonuçlar" rows={compare.metrics} />
              <CompareTable title="Girdi farkları" rows={compare.inputs} />
              <CompareTable title="Ekipman adetleri" rows={compare.bom} />
              <p className="text-[11px] text-slate-500 mt-2">Yeşil, o satırda daha iyi olan teklifi gösterir.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}