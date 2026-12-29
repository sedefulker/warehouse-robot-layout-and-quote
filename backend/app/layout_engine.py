import math
from typing import List, Optional, Tuple
import numpy as np

from app.schemas import (
    BOMItem,
    LayoutVariant,
    PALLETS_PER_BAY_WIDTH,
    RACK_BAY_LENGTH_M,
    RACK_TIER_HEIGHT_M,
    RobotNode,
    SPRINKLER_CLEARANCE_M,
    WarehouseInput,
    ZoneBlock,
)

# Grid hücre kodları
CELL_AISLE = 0
CELL_RACK = 1
CELL_DOCK = 2
CELL_PACKING = 3
CELL_CHARGING = 4
CELL_COLUMN = 5
CELL_PICKING = 6
CELL_CONVEYOR = 7

# Rafların uç tarafındaki (duvar yanı) çapraz koridor genişliği: 4 hücre = 2.0 m.
# 1.0 m iken AMR (0.85 m geniş, dönerken ~1.5 m) buradan geçemiyordu.
END_AISLE_CELLS = 4


def _place_columns(
    grid: np.ndarray,
    res: float,
    spacing_m: float,
    clear_height_m: float,
    zones: List[ZoneBlock],
    rack_blocks: Optional[List[Tuple[int, int]]] = None,
    storage_c_range: Optional[Tuple[int, int]] = None,
    storage_r_range: Optional[Tuple[int, int]] = None,
    cross_r_range: Optional[Tuple[int, int]] = None,
) -> None:
    """Kolon akslarını yerleştirir.

    Depo bölgesinde (storage_c_range) kolonlar en yakın raf bloğunun içine oturtulur, uç
    koridorlardaki kolonlar rafların içine alınır (storage_r_range). Böylece koridorlar ve uç
    koridorlar AMR için açık kalır; gerçek depolarda da kolonlar raf sırasının içindedir.
    """
    rows, cols = grid.shape
    step = max(2, int(round(spacing_m / res)))
    placed = set()
    for r in range(step, rows - 1, step):
        for c in range(step, cols - 1, step):
            rr, cc = r, c
            if rack_blocks and storage_c_range and storage_c_range[0] <= cc < storage_c_range[1]:
                c0, _c1 = min(rack_blocks, key=lambda b: abs((b[0] + b[1]) / 2.0 - cc))
                cc = c0 + 1
            if storage_r_range and storage_c_range and storage_c_range[0] <= c < storage_c_range[1]:
                top_r, bot_r = storage_r_range
                rr = min(max(rr, top_r + 1), bot_r - 2)
                if cross_r_range:
                    cs, ce = cross_r_range
                    if cs - 1 <= rr <= ce + 1:   # çapraz koridorun içine düşen kolon rafın içine alınır
                        rr = cs - 2 if rr <= (cs + ce) // 2 else ce + 2
            if (rr, cc) in placed:
                continue
            placed.add((rr, cc))
            grid[rr, cc] = CELL_COLUMN
            zones.append(
                ZoneBlock(
                    zone_type="column",
                    x=round(cc * res, 2),
                    y=round(rr * res, 2),
                    width=res,
                    height=res,
                    z_height=round(clear_height_m, 2),
                )
            )


def _is_cell_clear_of_columns(grid: np.ndarray, res: float, rx: float, ry: float) -> bool:
    rows, cols = grid.shape
    cc = int(round(rx / res))
    rr = int(round(ry / res))
    r_min, r_max = max(0, rr - 1), min(rows - 1, rr + 1)
    c_min, c_max = max(0, cc - 1), min(cols - 1, cc + 1)
    return not bool(np.any(grid[r_min : r_max + 1, c_min : c_max + 1] == CELL_COLUMN))


def _build_single_variant(
    data: WarehouseInput,
    bom: List[BOMItem],
    variant_name: str,
    aisle_width_m: float,
    use_cross_aisle: bool,
    process_ratio: float,
) -> LayoutVariant:
    res = 0.5
    cols = int(round(data.length_m / res))   # X ekseni (uzunluk)
    rows = int(round(data.width_m / res))    # Y ekseni (genişlik)

    grid = np.zeros((rows, cols), dtype=int)
    zones: List[ZoneBlock] = []

    # 1. Sol Şerit: Kabul & Sevkiyat Rampaları (bina boyutuna orantılı derinlik)
    dock_depth_m = max(4.0, min(10.0, data.length_m * 0.11))
    dock_cols = max(4, int(round(dock_depth_m / res)))

    receiving_docks = max(1, math.ceil(data.dock_count / 2)) if data.dock_count > 1 else 1
    dock_slot_span = rows // max(1, data.dock_count)
    for i in range(data.dock_count):
        r_start = i * dock_slot_span + 1
        r_end = min(rows - 1, (i + 1) * dock_slot_span - 1)
        if r_end > r_start:
            grid[r_start:r_end, 0:2] = CELL_DOCK
            zone_label = "receiving" if i < receiving_docks else "shipping"
            zones.append(
                ZoneBlock(
                    zone_type=zone_label,
                    x=0.0,
                    y=round(r_start * res, 2),
                    width=round(dock_depth_m, 2),
                    height=round((r_end - r_start) * res, 2),
                    z_height=0.2,
                )
            )

    conveyor_drawn_length_m = 0.0

    # 2. Orta Şerit: Toplama (Picking), Paketleme (Packing) ve AMR Şarj Alanı
    process_depth_m = max(4.5, min(12.0, data.length_m * process_ratio))
    proc_start_c = dock_cols + 2
    proc_end_c = min(cols - 8, proc_start_c + int(round(process_depth_m / res)))

    # Üst %36 Toplama & Konsolidasyon, Orta %42 Paketleme, Alt %22 AMR Şarj
    pick_end_r = max(4, int(rows * 0.36))
    pack_start_r = pick_end_r + 2
    pack_end_r = max(pack_start_r + 3, int(rows * 0.78))
    chg_start_r = min(rows - 4, pack_end_r + 2)

    if proc_end_c > proc_start_c + 2:
        # Toplama (Picking) bölgesi
        grid[2:pick_end_r, proc_start_c + 1 : proc_end_c - 1] = CELL_PICKING
        zones.append(
            ZoneBlock(
                zone_type="picking",
                x=round((proc_start_c + 1) * res, 2),
                y=round(2 * res, 2),
                width=round((proc_end_c - proc_start_c - 2) * res, 2),
                height=round((pick_end_r - 2) * res, 2),
                z_height=1.0,
            )
        )

        # Paketleme (Packing) bölgesi
        grid[pack_start_r:pack_end_r, proc_start_c + 1 : proc_end_c - 1] = CELL_PACKING
        zones.append(
            ZoneBlock(
                zone_type="packing",
                x=round((proc_start_c + 1) * res, 2),
                y=round(pack_start_r * res, 2),
                width=round((proc_end_c - proc_start_c - 2) * res, 2),
                height=round((pack_end_r - pack_start_r) * res, 2),
                z_height=1.1,
            )
        )

        # AMR Şarj bölgesi
        grid[chg_start_r : rows - 2, proc_start_c + 1 : proc_end_c - 1] = CELL_CHARGING
        zones.append(
            ZoneBlock(
                zone_type="charging",
                x=round((proc_start_c + 1) * res, 2),
                y=round(chg_start_r * res, 2),
                width=round((proc_end_c - proc_start_c - 2) * res, 2),
                height=round((rows - 2 - chg_start_r) * res, 2),
                z_height=0.8,
            )
        )

        # Konveyör (ŞEMATİK): rampalar ile toplama/paketleme şeridi arasındaki boşlukta dikey hat.
        # Çizilen uzunluk şematiktir; BOM'daki CONV_BELT metresi sizing_engine'de ayrıca hesaplanır.
        conv_c0 = dock_cols + 1
        grid[2:pack_end_r, conv_c0 : conv_c0 + 2] = CELL_CONVEYOR
        conveyor_drawn_length_m = round((pack_end_r - 2) * res, 1)
        zones.append(
            ZoneBlock(
                zone_type="conveyor",
                x=round(conv_c0 * res, 2),
                y=round(2 * res, 2),
                width=0.8,
                height=conveyor_drawn_length_m,
                z_height=0.3,
            )
        )

    # 3. Sağ Ana Bölge: Sırt Sırta Selektif Palet Rafları ve Koridorlar
    storage_start_c = proc_end_c + 3  # 1.5m ana dağıtım koridoru
    storage_end_c = cols - 2          # 1.0m çevre güvenlik koridoru
    storage_top_r = END_AISLE_CELLS
    storage_bot_r = rows - END_AISLE_CELLS

    rack_depth_cells = 4  # 2.0m sırt sırta çift derinlikli Euro palet raf bloğu (2 x 1.0m)
    avail_storage_cols = max(rack_depth_cells, storage_end_c - storage_start_c)

    if data.target_aisle_count and data.target_aisle_count > 0:
        # Doğrudan sahne komutu: istenen koridor sayısına göre modül aralığı hesapla
        pitch_cols = max(rack_depth_cells + 3, avail_storage_cols // data.target_aisle_count)
        aisle_cells = max(3, pitch_cols - rack_depth_cells)
    else:
        aisle_cells = max(4, int(round(aisle_width_m / res)))

    rack_z_height = round(max(3.0, data.clear_height_m - SPRINKLER_CLEARANCE_M), 2)
    cross_r_start = (rows // 2) - 2
    cross_r_end = (rows // 2) + 2

    # Raf bloklarının hücre aralıkları (kolonlar bunlara göre yerleştirilir)
    rack_blocks: List[Tuple[int, int]] = []
    _c = storage_start_c
    while _c + rack_depth_cells <= storage_end_c:
        rack_blocks.append((_c, _c + rack_depth_cells))
        _c += rack_depth_cells + aisle_cells

    # Kolon akslarını işle (depo bölgesinde raf bloklarının içine oturtulur)
    _place_columns(
        grid, res, data.column_spacing_m, data.clear_height_m, zones,
        rack_blocks=rack_blocks,
        # ana dağıtım koridoru da dahil: oradaki kolon ilk raf bloğunun içine alınır
        storage_c_range=(proc_end_c - 1, storage_end_c),
        storage_r_range=(storage_top_r, storage_bot_r),
        cross_r_range=(cross_r_start, cross_r_end) if use_cross_aisle else None,
    )

    c = storage_start_c
    aisle_centers_x: List[float] = []
    rack_block_count = 0

    while c + rack_depth_cells <= storage_end_c:
        rack_block_count += 1
        for rr in range(storage_top_r, storage_bot_r):
            if use_cross_aisle and cross_r_start <= rr <= cross_r_end:
                continue
            for cc in range(c, c + rack_depth_cells):
                if grid[rr, cc] != CELL_COLUMN:
                    grid[rr, cc] = CELL_RACK

        if use_cross_aisle:
            zones.append(
                ZoneBlock(
                    zone_type="storage",
                    x=round(c * res, 2),
                    y=round(storage_top_r * res, 2),
                    width=round(rack_depth_cells * res, 2),
                    height=round((cross_r_start - storage_top_r) * res, 2),
                    z_height=rack_z_height,
                )
            )
            zones.append(
                ZoneBlock(
                    zone_type="storage",
                    x=round(c * res, 2),
                    y=round((cross_r_end + 1) * res, 2),
                    width=round(rack_depth_cells * res, 2),
                    height=round((storage_bot_r - cross_r_end - 1) * res, 2),
                    z_height=rack_z_height,
                )
            )
        else:
            zones.append(
                ZoneBlock(
                    zone_type="storage",
                    x=round(c * res, 2),
                    y=round(storage_top_r * res, 2),
                    width=round(rack_depth_cells * res, 2),
                    height=round((storage_bot_r - storage_top_r) * res, 2),
                    z_height=rack_z_height,
                )
            )

        aisle_center_c = c + rack_depth_cells + (aisle_cells / 2.0)
        if aisle_center_c < storage_end_c:
            aisle_centers_x.append(round(aisle_center_c * res, 2))

        c += rack_depth_cells + aisle_cells

    # TusCore Navigasyon Grafiği (Düğüm ve Kenarlar)
    # Ana dağıtım koridorunun gerçek ortası: işlem bölgesinin bittiği çizgi ile ilk rafın başladığı çizgi arası
    main_highway_x = round(((proc_end_c - 1) + storage_start_c) / 2.0 * res, 2)
    pack_access_x = round((proc_end_c + 1) * res, 2)
    pick_mid_y = round(((2 + pick_end_r) / 2.0) * res, 2)
    pack_mid_y = round(((pack_start_r + pack_end_r) / 2.0) * res, 2)
    chg_mid_y = round(((chg_start_r + rows - 2) / 2.0) * res, 2)

    # Uç koridorların orta çizgisi (rafın ucu ile duvar arasının ortası)
    top_y = round(storage_top_r * res / 2.0, 2)
    bot_y = round(rows * res - storage_top_r * res / 2.0, 2)

    nodes = [
        {"id": "N_PICK", "x": pack_access_x, "y": pick_mid_y, "zone": "picking"},
        {"id": "N_PACK", "x": pack_access_x, "y": pack_mid_y, "zone": "packing"},
        {"id": "N_CHG", "x": pack_access_x, "y": chg_mid_y, "zone": "charging"},
        {"id": "N_HW_TOP", "x": main_highway_x, "y": top_y, "zone": "aisle"},
        {"id": "N_HW_MID", "x": main_highway_x, "y": round((rows / 2.0) * res, 2), "zone": "aisle"},
        {"id": "N_HW_BOT", "x": main_highway_x, "y": bot_y, "zone": "aisle"},
    ]

    edges = [
        {"from": "N_PICK", "to": "N_HW_TOP", "distance_m": round(abs(main_highway_x - pack_access_x) + abs(pick_mid_y - top_y), 2)},
        {"from": "N_PACK", "to": "N_HW_MID", "distance_m": round(abs(main_highway_x - pack_access_x), 2)},
        {"from": "N_CHG", "to": "N_HW_BOT", "distance_m": round(abs(main_highway_x - pack_access_x) + abs(chg_mid_y - bot_y), 2)},
        {"from": "N_HW_TOP", "to": "N_HW_MID", "distance_m": round((rows / 2.0) * res - top_y, 2)},
        {"from": "N_HW_MID", "to": "N_HW_BOT", "distance_m": round(bot_y - (rows / 2.0) * res, 2)},
    ]

    aisle_distances_from_pack: List[float] = []
    for idx, ax in enumerate(aisle_centers_x):
        n_top = f"N_A{idx}_TOP"
        n_mid = f"N_A{idx}_MID"
        n_bot = f"N_A{idx}_BOT"
        nodes.extend([
            {"id": n_top, "x": ax, "y": top_y, "zone": "storage_aisle"},
            {"id": n_mid, "x": ax, "y": round((rows / 2.0) * res, 2), "zone": "storage_aisle"},
            {"id": n_bot, "x": ax, "y": bot_y, "zone": "storage_aisle"},
        ])
        dx_hw = round(abs(ax - main_highway_x), 2)
        dy_half = round((bot_y - top_y) / 2.0, 2)
        edges.extend([
            {"from": "N_HW_TOP", "to": n_top, "distance_m": dx_hw},
            {"from": "N_HW_BOT", "to": n_bot, "distance_m": dx_hw},
            {"from": n_top, "to": n_mid, "distance_m": dy_half},
            {"from": n_mid, "to": n_bot, "distance_m": dy_half},
        ])
        if use_cross_aisle:
            edges.append({"from": "N_HW_MID", "to": n_mid, "distance_m": dx_hw})

        manhattan_m = abs(ax - pack_access_x) + abs((rows / 2.0) * res - pick_mid_y) + (dy_half * 0.45)
        aisle_distances_from_pack.append(manhattan_m)

    if aisle_distances_from_pack:
        base_travel = sum(aisle_distances_from_pack) / len(aisle_distances_from_pack)
        avg_travel_distance_m = round(base_travel * (0.85 if use_cross_aisle else 1.06), 2)
    else:
        avg_travel_distance_m = round(0.42 * (data.length_m + data.width_m), 2)

    # Robotları şarj bölgesi içine yerleştir
    qty_map = {item.code: int(round(item.quantity)) for item in bom}
    light_count = qty_map.get("AMR_LIGHT", 0)
    heavy_count = qty_map.get("AMR_HEAVY", 0)

    robots: List[RobotNode] = []
    zone_x_start = round((proc_start_c + 1.5) * res, 2)
    zone_x_end = round((proc_end_c - 1.5) * res, 2)
    zone_y_start = round((chg_start_r + 1.0) * res, 2)
    zone_y_end = round((rows - 2.5) * res, 2)

    all_specs = (
        [("light_amr", 1.5, 300.0)] * light_count
        + [("heavy_amr", 1.1, 1000.0)] * heavy_count
    )

    # Robot gövdesi en fazla 1.20 x 0.85 m. Şarj alanındaki yerleşim sıkı (tüm filo alana sığsın),
    # Gazebo demosu için ise robotların önü boş kalsın diye ayrı, geniş aralıklı bir slot listesi tutulur.
    def _clear_slots(step_x: float, step_y: float) -> List[tuple]:
        cols_fit = max(1, int((zone_x_end - zone_x_start) // step_x) + 1)
        rows_fit = max(1, int((zone_y_end - zone_y_start) // step_y) + 1)
        slots = []
        for slot_i in range(cols_fit * rows_fit):
            sx = zone_x_start + (slot_i % cols_fit) * step_x
            sy = zone_y_start + (slot_i // cols_fit) * step_y
            if _is_cell_clear_of_columns(grid, res, sx, sy):
                slots.append((sx, sy))
        return slots

    valid_charging_slots = _clear_slots(1.3, 1.2)
    demo_slots = _clear_slots(2.6, 1.6)

    for idx, (r_type, speed, payload) in enumerate(all_specs):
        if idx < len(valid_charging_slots):
            rx, ry = valid_charging_slots[idx]
        else:
            overflow_i = idx - len(valid_charging_slots)
            rx = main_highway_x
            ry = min(data.width_m - 2.0, round(storage_top_r * res + overflow_i * 1.3, 2))

        prefix = "tusmec_heavy" if r_type == "heavy_amr" else "tusmec_light"
        robots.append(
            RobotNode(
                robot_id=f"{prefix}_{idx+1:02d}",
                robot_type=r_type,
                x=round(rx, 2),
                y=round(ry, 2),
                theta=0.0,
                max_speed_mps=speed,
                payload_kg=payload,
            )
        )

    # Fiziksel raf geometrisinden gerçek palet gözü ve raf metresi hesabı
    rack_cells_count = int(np.sum(grid == CELL_RACK))
    net_rack_area_m2 = rack_cells_count * (res ** 2)
    tiers = max(1, int(max(2.0, data.clear_height_m - SPRINKLER_CLEARANCE_M) // RACK_TIER_HEIGHT_M))

    # Sırt sırta raf bloğu: 2.0m derinlikte 2 yüz (ön + arka), her 2.85m travers modülünde 3 palet/yüz = 6 palet/modül
    # Tek bir palet gözünün saf raf izdüşümü = (1.0m derinlik * 0.95m genişlik) = 0.95 m²
    PURE_PALLET_RACK_FOOTPRINT_M2 = 0.95
    storage_position_estimate = int((net_rack_area_m2 / PURE_PALLET_RACK_FOOTPRINT_M2) * tiers)
    rack_linear_meters = round((storage_position_estimate / (PALLETS_PER_BAY_WIDTH * tiers)) * RACK_BAY_LENGTH_M, 1)

    tuscore_topology = {
        "coordinate_frame": "warehouse_origin_bottom_left_m",
        "warehouse_bounds_m": {"length_x": data.length_m, "width_y": data.width_m},
        "aisle_count": len(aisle_centers_x),
        "rack_block_count": rack_block_count,
        "rack_footprint_cells": rack_cells_count,
        "net_rack_area_m2": round(net_rack_area_m2, 1),
        "rack_tiers": tiers,
        "rack_linear_meters": rack_linear_meters,
        "storage_position_estimate": storage_position_estimate,
        "conveyor_drawn_length_m": conveyor_drawn_length_m,
        "demo_spawn_slots": [[round(x, 2), round(y, 2)] for x, y in demo_slots[:12]],
        "receiving_dock_count": receiving_docks,
        "shipping_dock_count": max(1, data.dock_count - receiving_docks),
        "nodes": nodes,
        "edges": edges,
        "robots": [r.model_dump() for r in robots],
    }

    return LayoutVariant(
        variant_name=variant_name,
        grid_resolution_m=res,
        grid_matrix=grid.tolist(),
        zones=zones,
        avg_travel_distance_m=avg_travel_distance_m,
        tuscore_topology=tuscore_topology,
    )


def generate_layout_variants(data: WarehouseInput, bom: List[BOMItem]) -> List[LayoutVariant]:
    """
    Müşteri karşılaştırması için 3 farklı depo yerleşim varyantı üretir:
    1. balanced: Standart koridor ve dengeli akış
    2. high_density: Dar koridor (VNA / dar koridor AMR), maksimum raf kapasitesi
    3. high_throughput: Geniş koridor + çapraz geçiş koridoru, en kısa çevrim süresi
    """
    return [
        _build_single_variant(
            data=data,
            bom=bom,
            variant_name="balanced",
            aisle_width_m=2.8,
            use_cross_aisle=False,
            process_ratio=0.12,
        ),
        _build_single_variant(
            data=data,
            bom=bom,
            variant_name="high_density",
            aisle_width_m=2.2,
            use_cross_aisle=False,
            process_ratio=0.10,
        ),
        _build_single_variant(
            data=data,
            bom=bom,
            variant_name="high_throughput",
            aisle_width_m=3.4,
            use_cross_aisle=True,
            process_ratio=0.14,
        ),
    ]