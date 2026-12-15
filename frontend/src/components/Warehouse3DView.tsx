import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import type { LayoutVariant, WarehouseInput } from "../types/quote";

interface Props {
  inputs: WarehouseInput;
  variant: LayoutVariant;
}

type CameraPreset = "iso" | "top" | "aisle";

export const Warehouse3DView: React.FC<Props> = ({ inputs, variant }) => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const cameraPresetRef = useRef<(preset: CameraPreset) => void>(() => {});
  const routesGroupRef = useRef<THREE.Group | null>(null);
  const [showRoutes, setShowRoutes] = useState(true);
  const [activePreset, setActivePreset] = useState<CameraPreset>("iso");

  const showRoutesRef = useRef<boolean>(showRoutes);
  showRoutesRef.current = showRoutes;

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    setActivePreset("iso");

    const initialW = Math.max(280, container.clientWidth || 860);
    const initialH = Math.max(280, container.clientHeight || 480);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xeef2f6);

    const camera = new THREE.PerspectiveCamera(45, initialW / initialH, 0.5, 1200);
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.setSize(initialW, initialH, false);
    renderer.domElement.style.display = "block";
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";

    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    // Sahne ışıklandırması
    const ambient = new THREE.AmbientLight(0xffffff, 0.78);
    scene.add(ambient);

    const dirLight = new THREE.DirectionalLight(0xffffff, 0.72);
    dirLight.position.set(inputs.length_m * 0.8, inputs.clear_height_m * 3.2, inputs.width_m * 0.9);
    scene.add(dirLight);

    const L = inputs.length_m;
    const W = inputs.width_m;
    const H = inputs.clear_height_m;

    // Zemin plakası ve 5m kılavuz ızgarası
    const floorGeo = new THREE.PlaneGeometry(L, W);
    const floorMat = new THREE.MeshStandardMaterial({
      color: 0xf8fafc,
      roughness: 0.85,
      side: THREE.DoubleSide,
    });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.rotation.x = -Math.PI / 2;
    scene.add(floor);

    const gridHelper = new THREE.GridHelper(
      Math.max(L, W),
      Math.max(4, Math.round(Math.max(L, W) / 5)),
      0x94a3b8,
      0xdbeafe
    );
    gridHelper.position.y = 0.01;
    scene.add(gridHelper);

    // Bina dış çerçeve hatları
    const wallEdges = new THREE.EdgesGeometry(new THREE.BoxGeometry(L, H, W));
    const wallLines = new THREE.LineSegments(
      wallEdges,
      new THREE.LineBasicMaterial({ color: 0x334155 })
    );
    wallLines.position.set(0, H / 2, 0);
    scene.add(wallLines);

    // Bölgeler, taşıyıcı kolonlar ve çok katlı raf karkas çizgileri
    const colorMap: Record<string, number> = {
      storage: 0x2563eb,
      picking: 0x0d9488,
      packing: 0x16a34a,
      charging: 0xeab308,
      receiving: 0x64748b,
      shipping: 0x475569,
      conveyor: 0x1e1e24,
      column: 0x1e293b,
    };

    const rackLineMat = new THREE.LineBasicMaterial({ color: 0x93c5fd });

    for (const z of variant.zones) {
      const isFlat =
        z.zone_type === "receiving" ||
        z.zone_type === "shipping" ||
        z.zone_type === "charging" ||
        z.zone_type === "picking";
      const zh = isFlat ? 0.08 : Math.max(0.3, z.z_height);
      const geo = new THREE.BoxGeometry(z.width, zh, z.height);
      const mat = new THREE.MeshStandardMaterial({
        color: colorMap[z.zone_type] ?? 0x94a3b8,
        roughness: 0.55,
      });
      const mesh = new THREE.Mesh(geo, mat);
      const posX = z.x + z.width / 2 - L / 2;
      const posZ = z.y + z.height / 2 - W / 2;
      mesh.position.set(posX, zh / 2, posZ);
      scene.add(mesh);

      if (z.zone_type === "storage") {
        const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), rackLineMat);
        edges.position.copy(mesh.position);
        scene.add(edges);
      }
    }

    // TusCore Navigasyon Ağı (Kamerayı sıfırlamadan görünürlüğü değiştirilebilir grup)
    const routesGroup = new THREE.Group();
    routesGroup.visible = showRoutesRef.current;
    routesGroupRef.current = routesGroup;

    if (variant.tuscore_topology?.nodes && variant.tuscore_topology?.edges) {
      const nodeMap = new Map(variant.tuscore_topology.nodes.map((n) => [n.id, n]));
      const lineMat = new THREE.LineBasicMaterial({ color: 0xdc2626 });
      for (const edge of variant.tuscore_topology.edges) {
        const a = nodeMap.get(edge.from);
        const b = nodeMap.get(edge.to);
        if (!a || !b) continue;
        const points = [
          new THREE.Vector3(a.x - L / 2, 0.12, a.y - W / 2),
          new THREE.Vector3(b.x - L / 2, 0.12, b.y - W / 2),
        ];
        const lineGeo = new THREE.BufferGeometry().setFromPoints(points);
        routesGroup.add(new THREE.Line(lineGeo, lineMat));
      }
    }
    scene.add(routesGroup);

    // AMR Robot Modelleri
    const robots = variant.tuscore_topology?.robots ?? [];
    for (const rob of robots) {
      const isHeavy = rob.robot_type === "heavy_amr";
      const rLen = isHeavy ? 1.2 : 0.75;
      const rH = isHeavy ? 0.45 : 0.32;
      const rWid = isHeavy ? 0.85 : 0.55;

      const group = new THREE.Group();
      const body = new THREE.Mesh(
        new THREE.BoxGeometry(rLen, rH, rWid),
        new THREE.MeshStandardMaterial({ color: isHeavy ? 0xb91c1c : 0xea580c, roughness: 0.4 })
      );
      body.position.y = rH / 2 + 0.04;
      group.add(body);

      const visor = new THREE.Mesh(
        new THREE.BoxGeometry(0.12, 0.06, rWid * 0.7),
        new THREE.MeshStandardMaterial({ color: 0x0f172a })
      );
      visor.position.set(rLen * 0.44, rH + 0.05, 0);
      group.add(visor);

      group.position.set(rob.x - L / 2, 0, rob.y - W / 2);
      group.rotation.y = -(rob.theta ?? 0);
      scene.add(group);
    }

    // Yörünge kamera kontrolü
    let theta = 0.72;
    let phi = 0.88;
    let radius = Math.max(L, W) * 1.12;
    let isDragging = false;
    let prevX = 0;
    let prevY = 0;

    const updateCamera = () => {
      camera.position.x = radius * Math.sin(phi) * Math.cos(theta);
      camera.position.y = Math.max(3.5, radius * Math.cos(phi));
      camera.position.z = radius * Math.sin(phi) * Math.sin(theta);
      camera.lookAt(0, 1.5, 0);
    };

    cameraPresetRef.current = (preset: CameraPreset) => {
      if (preset === "iso") {
        theta = 0.72;
        phi = 0.88;
        radius = Math.max(L, W) * 1.12;
      } else if (preset === "top") {
        theta = 1.5708;
        phi = 0.08;
        radius = Math.max(L, W) * 1.18;
      } else {
        theta = 0.05;
        phi = 1.24;
        radius = Math.max(L, W) * 0.82;
      }
      updateCamera();
    };

    updateCamera();

    // Tarayıcı penceresi bölündüğünde veya tam ekran olduğunda 3D tuvali dinamik yeniden boyutlandır
    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.max(260, Math.floor(entry.contentRect.width));
        const h = Math.max(260, Math.floor(entry.contentRect.height));
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h, false);
      }
    });
    resizeObserver.observe(container);

    const onDown = (e: MouseEvent) => {
      isDragging = true;
      prevX = e.clientX;
      prevY = e.clientY;
    };
    const onMove = (e: MouseEvent) => {
      if (!isDragging) return;
      theta += (e.clientX - prevX) * 0.008;
      phi = Math.max(0.08, Math.min(1.45, phi - (e.clientY - prevY) * 0.008));
      prevX = e.clientX;
      prevY = e.clientY;
      updateCamera();
    };
    const onUp = () => {
      isDragging = false;
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      radius = Math.max(12, Math.min(280, radius + e.deltaY * 0.05));
      updateCamera();
    };

    const dom = renderer.domElement;
    dom.addEventListener("mousedown", onDown);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    dom.addEventListener("wheel", onWheel, { passive: false });

    let frameId = 0;
    const animate = () => {
      frameId = requestAnimationFrame(animate);
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(frameId);
      resizeObserver.disconnect();
      dom.removeEventListener("mousedown", onDown);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      dom.removeEventListener("wheel", onWheel);
      routesGroupRef.current = null;
      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh || obj instanceof THREE.Line) {
          obj.geometry.dispose();
          if (Array.isArray(obj.material)) {
            obj.material.forEach((m) => m.dispose());
          } else {
            obj.material.dispose();
          }
        }
      });
      renderer.dispose();
    };
  }, [inputs, variant]);

  useEffect(() => {
    if (routesGroupRef.current) {
      routesGroupRef.current.visible = showRoutes;
    }
  }, [showRoutes]);

  const applyPreset = (preset: CameraPreset) => {
    setActivePreset(preset);
    cameraPresetRef.current(preset);
  };

  return (
    <div className="space-y-3 min-w-0">
      <div className="text-xs text-slate-600 bg-slate-50 px-3.5 py-2.5 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-slate-700 mr-1">Kamera Açısı:</span>
          {(
            [
              ["iso", "İzometrik"],
              ["top", "Kuşbakışı Plan"],
              ["aisle", "Koridor Perspektifi"],
            ] as [CameraPreset, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              onClick={() => applyPreset(key)}
              className={`px-2.5 py-1 rounded-md border text-xs font-medium cursor-pointer transition ${
                activePreset === key
                  ? "bg-slate-900 text-white border-slate-900"
                  : "bg-white text-slate-700 border-slate-200 hover:bg-slate-100"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-1.5 cursor-pointer font-medium text-slate-700 select-none">
            <input
              type="checkbox"
              checked={showRoutes}
              onChange={(e) => setShowRoutes(e.target.checked)}
              className="accent-blue-600"
            />
            TusCore Zemin Rotaları
          </label>
          <span className="font-medium text-slate-800">
            Net Tavan: {inputs.clear_height_m} m
          </span>
        </div>
      </div>

      <div
        ref={mountRef}
        className="w-full min-w-0 h-[340px] sm:h-[440px] lg:h-[500px] xl:h-[560px] rounded-xl overflow-hidden border border-slate-200 cursor-grab active:cursor-grabbing shadow-2xs"
      />
      <p className="text-[11px] text-slate-500">
        Kontrol: Sol tık ile sürükleyerek sahneyi döndürebilir, fare tekerleği ile yakınlaştırabilirsiniz.
      </p>
    </div>
  );
};