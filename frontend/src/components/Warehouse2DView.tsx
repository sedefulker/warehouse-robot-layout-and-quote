import React, { useCallback, useEffect, useRef, useState } from "react";
import type { LayoutVariant, WarehouseInput } from "../types/quote";

interface Props {
  inputs: WarehouseInput;
  variant: LayoutVariant;
}

const ZONE_COLORS: Record<string, string> = {
  storage: "#2563eb",
  receiving: "#94a3b8",
  shipping: "#64748b",
  picking: "#0d9488",
  packing: "#16a34a",
  charging: "#eab308",
  conveyor: "#1e1e24",
};

const ZONE_LABELS: Record<string, string> = {
  receiving: "KABUL",
  shipping: "SEVKİYAT",
  picking: "TOPLAMA",
  packing: "PAKETLEME",
  charging: "AMR ŞARJ",
};

export const Warehouse2DView: React.FC<Props> = ({ inputs, variant }) => {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [showTopology, setShowTopology] = useState(true);
  const [showRobots, setShowRobots] = useState(true);

  const robots = variant.tuscore_topology?.robots ?? [];
  const nodeCount = variant.tuscore_topology?.nodes?.length ?? 0;
  const lightCount = robots.filter((r) => r.robot_type !== "heavy_amr").length;
  const heavyCount = robots.filter((r) => r.robot_type === "heavy_amr").length;

  const drawCanvas = useCallback(
    (containerWidth: number) => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const logicalW = Math.max(300, Math.floor(containerWidth));
      const logicalH = Math.max(260, Math.min(560, Math.round(logicalW * 0.56)));

      canvas.width = logicalW * dpr;
      canvas.height = logicalH * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const padX = logicalW < 480 ? 32 : 48;
      const padY = logicalW < 480 ? 34 : 42;
      const availW = Math.max(120, logicalW - padX * 2);
      const availH = Math.max(120, logicalH - padY * 2);
      const scale = Math.min(availW / inputs.length_m, availH / inputs.width_m);

      const drawW = inputs.length_m * scale;
      const drawH = inputs.width_m * scale;
      const offsetX = (logicalW - drawW) / 2;
      const offsetY = (logicalH - drawH) / 2;

      ctx.clearRect(0, 0, logicalW, logicalH);

      ctx.fillStyle = "#ffffff";
      ctx.fillRect(offsetX, offsetY, drawW, drawH);

      ctx.strokeStyle = "#f1f5f9";
      ctx.lineWidth = 1;
      ctx.fillStyle = "#94a3b8";
      ctx.font = "10px ui-monospace, SFMono-Regular, monospace";

      const labelStep = logicalW < 520 ? 20 : 10;
      for (let x = 5; x < inputs.length_m; x += 5) {
        const px = offsetX + x * scale;
        ctx.beginPath();
        ctx.moveTo(px, offsetY);
        ctx.lineTo(px, offsetY + drawH);
        ctx.stroke();
        if (x % labelStep === 0) {
          ctx.fillText(`${x}m`, px - 8, offsetY - 6);
        }
      }
      for (let y = 5; y < inputs.width_m; y += 5) {
        const py = offsetY + y * scale;
        ctx.beginPath();
        ctx.moveTo(offsetX, py);
        ctx.lineTo(offsetX + drawW, py);
        ctx.stroke();
        if (y % labelStep === 0) {
          ctx.fillText(`${y}m`, Math.max(4, offsetX - 28), py + 3);
        }
      }

      for (const z of variant.zones) {
        if (z.zone_type === "column") continue;

        const zx = offsetX + z.x * scale;
        const zy = offsetY + z.y * scale;
        const zw = Math.max(1.5, z.width * scale);
        const zh = Math.max(1.5, z.height * scale);

        ctx.fillStyle = ZONE_COLORS[z.zone_type] || "#cbd5e1";
        ctx.fillRect(zx, zy, zw, zh);

        ctx.strokeStyle = "rgba(15, 23, 42, 0.14)";
        ctx.lineWidth = 0.8;
        ctx.strokeRect(zx, zy, zw, zh);

        const label = ZONE_LABELS[z.zone_type];
        if (label && zw > 30 && zh > 14) {
          ctx.fillStyle = z.zone_type === "charging" ? "#422006" : "#ffffff";
          ctx.font = "bold 9px sans-serif";
          ctx.fillText(label, zx + 4, zy + 12);
        }
      }

      ctx.strokeStyle = "#0f172a";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(offsetX, offsetY, drawW, drawH);

      const res = variant.grid_resolution_m;
      const colMarkerSize = Math.max(4.4, res * scale);
      ctx.fillStyle = "#0f172a";
      variant.grid_matrix.forEach((row, rIdx) => {
        row.forEach((cell, cIdx) => {
          if (cell === 5) {
            const cx = offsetX + (cIdx + 0.5) * res * scale;
            const cy = offsetY + (rIdx + 0.5) * res * scale;
            ctx.fillRect(
              cx - colMarkerSize / 2,
              cy - colMarkerSize / 2,
              colMarkerSize,
              colMarkerSize
            );
          }
        });
      });

      const topo = variant.tuscore_topology;
      if (showTopology && topo?.nodes && topo?.edges) {
        const nodeMap = new Map(topo.nodes.map((n) => [n.id, n]));
        ctx.strokeStyle = "rgba(220, 38, 38, 0.55)";
        ctx.lineWidth = 1.6;
        ctx.setLineDash([4, 3]);
        for (const edge of topo.edges) {
          const a = nodeMap.get(edge.from);
          const b = nodeMap.get(edge.to);
          if (!a || !b) continue;
          ctx.beginPath();
          ctx.moveTo(offsetX + a.x * scale, offsetY + a.y * scale);
          ctx.lineTo(offsetX + b.x * scale, offsetY + b.y * scale);
          ctx.stroke();
        }
        ctx.setLineDash([]);

        for (const node of topo.nodes) {
          const nx = offsetX + node.x * scale;
          const ny = offsetY + node.y * scale;
          ctx.fillStyle = "#dc2626";
          ctx.beginPath();
          ctx.arc(nx, ny, 3.0, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      if (showRobots && topo?.robots) {
        for (const rob of topo.robots) {
          const rx = offsetX + rob.x * scale;
          const ry = offsetY + rob.y * scale;
          const isHeavy = rob.robot_type === "heavy_amr";
          ctx.fillStyle = isHeavy ? "#991b1b" : "#ea580c";
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 1.3;
          ctx.beginPath();
          ctx.arc(rx, ry, isHeavy ? 4.8 : 3.6, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
      }

      ctx.fillStyle = "#334155";
      ctx.font = "600 11px sans-serif";
      const leftSummary = `Bina: ${inputs.length_m}m × ${inputs.width_m}m (${(
        inputs.length_m * inputs.width_m
      ).toLocaleString()} m²)`;
      const estPal = topo?.storage_position_estimate ?? 0;
      const rackMeters = topo?.rack_linear_meters ?? 0;
      const rightSummary = `Ort. Mesafe: ${variant.avg_travel_distance_m} m  |  Kapasite: ~${estPal.toLocaleString()} palet (${rackMeters} m raf)`;

      if (drawW < 460) {
        ctx.fillText(leftSummary, offsetX, offsetY + drawH + 16);
        ctx.fillText(rightSummary, offsetX, offsetY + drawH + 30);
      } else {
        ctx.fillText(leftSummary, offsetX, offsetY + drawH + 22);
        const textW = ctx.measureText(rightSummary).width;
        ctx.fillText(rightSummary, offsetX + drawW - textW, offsetY + drawH + 22);
      }
    },
    [inputs, variant, showTopology, showRobots]
  );

  useEffect(() => {
    const wrapper = wrapperRef.current;
    if (!wrapper) return;

    drawCanvas(wrapper.clientWidth || 860);

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        drawCanvas(entry.contentRect.width);
      }
    });
    observer.observe(wrapper);

    return () => observer.disconnect();
  }, [drawCanvas]);

  return (
    <div className="space-y-3 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-50 px-3.5 py-2.5 rounded-lg border border-slate-200 text-xs">
        <div className="flex flex-wrap items-center gap-3 text-slate-700">
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-blue-600 inline-block rounded-xs" /> Selektif Raf
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-teal-600 inline-block rounded-xs" /> Toplama (Picking)
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-green-600 inline-block rounded-xs" /> Paketleme
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-yellow-500 inline-block rounded-xs" /> AMR Şarj
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-zinc-900 inline-block rounded-xs" /> Konveyör (şematik)
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-3 h-3 bg-slate-500 inline-block rounded-xs" /> Kabul/Sevkiyat
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-2.5 h-2.5 bg-slate-900 inline-block" /> Kolon Aksı
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-2.5 h-2.5 bg-orange-600 rounded-full inline-block" /> Hafif AMR ({lightCount})
          </span>
          <span className="flex items-center gap-1.5">
            <i className="w-2.5 h-2.5 bg-red-800 rounded-full inline-block" /> Ağır AMR ({heavyCount})
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-1.5 cursor-pointer font-medium text-slate-700 select-none">
            <input
              type="checkbox"
              checked={showTopology}
              onChange={(e) => setShowTopology(e.target.checked)}
              className="accent-blue-600"
            />
            TusCore Yol Ağı ({nodeCount} Düğüm)
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer font-medium text-slate-700 select-none">
            <input
              type="checkbox"
              checked={showRobots}
              onChange={(e) => setShowRobots(e.target.checked)}
              className="accent-blue-600"
            />
            AMR Filosu ({robots.length})
          </label>
        </div>
      </div>

      <div
        ref={wrapperRef}
        className="w-full min-w-0 border border-slate-200 rounded-xl bg-slate-50/60 p-2 overflow-hidden"
      >
        <canvas ref={canvasRef} className="w-full block rounded-lg bg-white shadow-2xs" />
      </div>
    </div>
  );
};