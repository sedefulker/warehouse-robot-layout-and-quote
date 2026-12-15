import math
import random
from typing import Dict, List, Optional
import numpy as np
import simpy

from app.schemas import (
    AutomationLevel,
    BOMItem,
    SimulationResult,
    WarehouseInput,
)

SIM_DURATION_SEC = 8 * 3600       # Tek vardiya simülasyon süresi: 8 saat (28.800 sn)
N_REPLICATIONS = 25               # Standart Monte Carlo tekrar sayısı
SAFE_UTIL_CEILING = 0.85          # M/G/c kuyruk kararlılık üst sınırı (%85)
WARN_UTIL_THRESHOLD = 0.78        # Kuyruk eğrisi kırılma noktası uyarı eşiği (%78)
MAX_P95_WAIT_SEC = 180.0          # Kabul edilebilir P95 kuyruk bekleme üst sınırı (sn)


# Kullanıcıya gösterilen model sınırları (koddaki gerçek davranışla uyumlu tutulmalıdır)
MODEL_LIMITATIONS = [
    "Kabul akışı basitleştirilmiştir: rampada boşaltma ve rafa yerleştirme taşıması vardır; kalite kontrol, tasnif ve bekleme alanı yoktur.",
    "Konveyör sabit gecikme olarak modellenir; kapasite sınırı ve tıkanma simüle edilmez.",
    "Operatör (toplayıcı/paketleyici) sayısı simülasyonda kaynak değildir; yalnızca OPEX hesabında yer alır.",
    "Forklift, AMR'li senaryolarda simülasyona dahil değildir; üst raf katlarına erişim süresi modellenmemiştir.",
    "Robot çarpışma/yol çakışması ve şarj çevrimleri modellenmez; çevrim süreleri sabit hız + sabit elleçleme varsayımıdır.",
]


def _extract_bom_quantities(bom: List[BOMItem]) -> Dict[str, int]:
    """BOM listesindeki ekipman adetlerini tam sayı kaynağa dönüştürür."""
    return {item.code: max(0, int(round(item.quantity))) for item in bom}


def _run_single_replication(
    seed: int,
    data: WarehouseInput,
    qty: Dict[str, int],
    travel_m: float,
    batch_lines_light: float,
    target_hourly_orders: float,
) -> dict:
    """Tek bir stokastik 8 saatlik pik vardiya koşusu yürütür (Kabul + Toplama + Paketleme + Sevkiyat)."""
    rng = random.Random(seed)
    env = simpy.Environment()

    outbound_rate_per_sec = max(1e-6, target_hourly_orders / 3600.0)
    # Kabul (inbound) akışı, sevkiyat hacminin ortalama %35'i oranında rampa ve taşıma kaynağı kullanır
    inbound_rate_per_sec = max(1e-6, outbound_rate_per_sec * 0.35)

    light_amr_cap = qty.get("AMR_LIGHT", 0)
    heavy_amr_cap = qty.get("AMR_HEAVY", 0)
    forklift_cap = qty.get("FORKLIFT_MAN", 0)
    packing_cap = max(1, qty.get("PACK_STN", 2))

    # Yerleşimdeki rampa bölünmesiyle birebir uyumlu kabul ve sevkiyat rampa kapasiteleri
    receiving_dock_cap = max(1, math.ceil(data.dock_count / 2)) if data.dock_count > 1 else 1
    shipping_dock_cap = max(1, data.dock_count - receiving_dock_cap) if data.dock_count > 1 else 1
    conveyor_m = float(qty.get("CONV_BELT", 0))

    resources: Dict[str, simpy.Resource] = {
        "packing_station": simpy.Resource(env, capacity=packing_cap),
        "receiving_dock": simpy.Resource(env, capacity=receiving_dock_cap),
        "shipping_dock": simpy.Resource(env, capacity=shipping_dock_cap),
    }
    capacities: Dict[str, int] = {
        "packing_station": packing_cap,
        "receiving_dock": receiving_dock_cap,
        "shipping_dock": shipping_dock_cap,
    }
    busy_time: Dict[str, float] = {
        "packing_station": 0.0,
        "receiving_dock": 0.0,
        "shipping_dock": 0.0,
    }

    if data.automation_level == AutomationLevel.MANUAL:
        fk_cap = max(1, forklift_cap)
        resources["forklift"] = simpy.Resource(env, capacity=fk_cap)
        capacities["forklift"] = fk_cap
        busy_time["forklift"] = 0.0
    else:
        if light_amr_cap > 0:
            resources["light_amr"] = simpy.Resource(env, capacity=light_amr_cap)
            capacities["light_amr"] = light_amr_cap
            busy_time["light_amr"] = 0.0
        if heavy_amr_cap > 0:
            resources["heavy_amr"] = simpy.Resource(env, capacity=heavy_amr_cap)
            capacities["heavy_amr"] = heavy_amr_cap
            busy_time["heavy_amr"] = 0.0
        if forklift_cap > 0 and ("light_amr" not in resources or "heavy_amr" not in resources):
            resources["forklift"] = simpy.Resource(env, capacity=forklift_cap)
            capacities["forklift"] = forklift_cap
            busy_time["forklift"] = 0.0

    ratio_sum = data.pallet_ratio + data.case_ratio + data.piece_ratio
    pallet_share = (data.pallet_ratio / ratio_sum) if ratio_sum > 0 else 0.4

    if data.automation_level == AutomationLevel.MANUAL:
        pack_base_sec, pack_per_line_sec = 42.0, 11.0
    elif data.automation_level == AutomationLevel.PARTIAL:
        pack_base_sec, pack_per_line_sec = 28.0, 7.5
    else:
        pack_base_sec, pack_per_line_sec = 18.0, 5.0

    stats = {
        "completed_orders": 0,
        "completed_lines": 0,
    }
    order_wait_times: List[float] = []

    def process_inbound_receipt():
        """Mal kabul rampasına gelen palet/koli sevkiyatlarının raf yerleşimi (putaway)."""
        with resources["receiving_dock"].request() as req:
            yield req
            unload_sec = (22.0 + 35.0 * pallet_share) * rng.uniform(0.90, 1.10)
            yield env.timeout(unload_sec)
            busy_time["receiving_dock"] += unload_sec

        # Kabul sonrası rafa yerleştirme (putaway) taşıması
        carrier_key = (
            "heavy_amr"
            if ("heavy_amr" in resources and rng.random() < pallet_share)
            else ("light_amr" if "light_amr" in resources else "forklift")
        )
        if carrier_key in resources:
            with resources[carrier_key].request() as req:
                yield req
                putaway_sec = ((1.6 * travel_m / 1.3) + 18.0) * rng.lognormvariate(0.0, 0.08)
                yield env.timeout(putaway_sec)
                busy_time[carrier_key] += putaway_sec

    def process_outbound_order(order_lines: int):
        """Tek bir müşteri siparişinin toplama, konveyör, paketleme ve sevkiyat rampası akışı."""
        total_wait = 0.0

        heavy_lines = sum(1 for _ in range(order_lines) if rng.random() < pallet_share)
        light_lines = order_lines - heavy_lines

        if data.automation_level == AutomationLevel.MANUAL:
            trips = max(1, math.ceil((heavy_lines + light_lines) / batch_lines_light))
            for _ in range(trips):
                req_t = env.now
                with resources["forklift"].request() as req:
                    yield req
                    total_wait += env.now - req_t
                    service_sec = ((2.0 * travel_m / 1.2) + 24.0) * rng.lognormvariate(0.0, 0.10)
                    yield env.timeout(service_sec)
                    busy_time["forklift"] += service_sec
        else:
            if light_lines > 0:
                light_trips = math.ceil(light_lines / batch_lines_light)
                if "light_amr" in resources:
                    speed = 1.6 if data.automation_level == AutomationLevel.FULL else 1.5
                    handling_s = 15.0 if data.automation_level == AutomationLevel.FULL else 18.0
                    for _ in range(light_trips):
                        req_t = env.now
                        with resources["light_amr"].request() as req:
                            yield req
                            total_wait += env.now - req_t
                            service_sec = ((2.0 * travel_m / speed) + handling_s) * rng.lognormvariate(0.0, 0.10)
                            yield env.timeout(service_sec)
                            busy_time["light_amr"] += service_sec
                elif "forklift" in resources:
                    for _ in range(light_trips):
                        req_t = env.now
                        with resources["forklift"].request() as req:
                            yield req
                            total_wait += env.now - req_t
                            service_sec = ((2.0 * travel_m / 1.2) + 24.0) * rng.lognormvariate(0.0, 0.10)
                            yield env.timeout(service_sec)
                            busy_time["forklift"] += service_sec

            if heavy_lines > 0:
                if "heavy_amr" in resources:
                    speed = 1.2 if data.automation_level == AutomationLevel.FULL else 1.1
                    handling_s = 22.0 if data.automation_level == AutomationLevel.FULL else 25.0
                    for _ in range(heavy_lines):
                        req_t = env.now
                        with resources["heavy_amr"].request() as req:
                            yield req
                            total_wait += env.now - req_t
                            service_sec = ((2.0 * travel_m / speed) + handling_s) * rng.lognormvariate(0.0, 0.10)
                            yield env.timeout(service_sec)
                            busy_time["heavy_amr"] += service_sec
                elif "forklift" in resources:
                    for _ in range(heavy_lines):
                        req_t = env.now
                        with resources["forklift"].request() as req:
                            yield req
                            total_wait += env.now - req_t
                            service_sec = ((2.0 * travel_m / 1.2) + 24.0) * rng.lognormvariate(0.0, 0.10)
                            yield env.timeout(service_sec)
                            busy_time["forklift"] += service_sec

        if conveyor_m > 0:
            active_conv_sec = (conveyor_m * 0.35) / 0.65
            yield env.timeout(active_conv_sec)

        req_pack = env.now
        with resources["packing_station"].request() as req:
            yield req
            total_wait += env.now - req_pack
            pack_sec = (pack_base_sec + pack_per_line_sec * order_lines) * rng.uniform(0.92, 1.10)
            yield env.timeout(pack_sec)
            busy_time["packing_station"] += pack_sec

        req_dock = env.now
        with resources["shipping_dock"].request() as req:
            yield req
            total_wait += env.now - req_dock
            base_dock_sec = 14.0 + (36.0 * pallet_share)
            dock_sec = base_dock_sec * rng.uniform(0.90, 1.10)
            yield env.timeout(dock_sec)
            busy_time["shipping_dock"] += dock_sec

        stats["completed_orders"] += 1
        stats["completed_lines"] += order_lines
        order_wait_times.append(total_wait)

    def outbound_generator():
        while True:
            yield env.timeout(rng.expovariate(outbound_rate_per_sec))
            lam = max(0.0, data.lines_per_order - 1.0)
            threshold = math.exp(-lam)
            k = 0
            prod = 1.0
            while prod > threshold:
                k += 1
                prod *= rng.random()
            lines = max(1, k)
            env.process(process_outbound_order(lines))

    def inbound_generator():
        while True:
            yield env.timeout(rng.expovariate(inbound_rate_per_sec))
            env.process(process_inbound_receipt())

    env.process(outbound_generator())
    env.process(inbound_generator())
    env.run(until=SIM_DURATION_SEC)

    utilization: Dict[str, float] = {}
    for res_name, cap in capacities.items():
        raw_util = busy_time[res_name] / (cap * SIM_DURATION_SEC)
        utilization[res_name] = min(1.0, raw_util)

    sim_hours = SIM_DURATION_SEC / 3600.0
    return {
        "observed_hourly_orders": stats["completed_orders"] / sim_hours,
        "observed_hourly_lines": stats["completed_lines"] / sim_hours,
        "utilization": utilization,
        "wait_times": order_wait_times,
    }


def run_warehouse_simulation(
    data: WarehouseInput,
    bom: List[BOMItem],
    metrics: dict,
    avg_travel_distance_m: Optional[float] = None,
    n_replications: int = N_REPLICATIONS,
) -> SimulationResult:
    """
    Çok tekrarlı SimPy simülasyonu çalıştırarak darboğaz ve kuyruk performansını raporlar.
    Tekrar sayısı yalnızca girdi yoğunluğuna bağlıdır (süreye bağlı kesme yoktur); aynı girdi her makinede aynı sonucu verir.
    """
    qty = _extract_bom_quantities(bom)
    travel_m = avg_travel_distance_m if avg_travel_distance_m is not None else metrics["est_avg_travel_m"]
    batch_lines_light = float(metrics.get("batch_lines_light", 2.0))

    effective_hours_per_day = data.shifts_per_day * 7.5
    target_hourly_orders = (data.daily_orders / effective_hours_per_day) * data.peak_factor
    target_hourly_lines = target_hourly_orders * data.lines_per_order

    # Çok yüksek olay yoğunluklarında (ör. 50.000 sipariş x 50 satır) tekrar sayısını adaptif ayarla
    if target_hourly_lines > 80_000:
        effective_reps = min(n_replications, 5)
    elif target_hourly_lines > 25_000:
        effective_reps = min(n_replications, 10)
    else:
        effective_reps = n_replications

    rep_orders: List[float] = []
    rep_lines: List[float] = []
    util_history: Dict[str, List[float]] = {}
    all_wait_times: List[float] = []

    for r in range(effective_reps):
        res = _run_single_replication(
            seed=100 + r,
            data=data,
            qty=qty,
            travel_m=travel_m,
            batch_lines_light=batch_lines_light,
            target_hourly_orders=target_hourly_orders,
        )
        rep_orders.append(res["observed_hourly_orders"])
        rep_lines.append(res["observed_hourly_lines"])
        for k, v in res["utilization"].items():
            util_history.setdefault(k, []).append(v)
        all_wait_times.extend(res["wait_times"])

    actual_reps = max(1, len(rep_orders))
    mean_observed_orders = float(np.mean(rep_orders))
    mean_observed_lines = float(np.mean(rep_lines))
    ci95_orders = (
        1.96 * float(np.std(rep_orders, ddof=1)) / math.sqrt(actual_reps)
        if actual_reps > 1
        else 0.0
    )

    utilization: Dict[str, float] = {
        k: round(float(np.mean(vals)), 3) for k, vals in util_history.items()
    }
    avg_wait_sec = round(float(np.mean(all_wait_times)), 1) if all_wait_times else 0.0
    p95_wait_sec = round(float(np.percentile(all_wait_times, 95)), 1) if all_wait_times else 0.0

    bottleneck_key = max(utilization, key=lambda k: utilization[k])
    max_util = utilization[bottleneck_key]

    avg_observed_lines_per_order = (
        mean_observed_lines / mean_observed_orders
        if mean_observed_orders > 0
        else data.lines_per_order
    )

    if max_util > 0.05:
        hourly_order_capacity = round(mean_observed_orders * (SAFE_UTIL_CEILING / max_util), 1)
    else:
        hourly_order_capacity = round(target_hourly_orders * 2.0, 1)

    hourly_line_capacity = round(hourly_order_capacity * avg_observed_lines_per_order, 1)
    is_target_met = (
        (mean_observed_orders >= target_hourly_orders * 0.96)
        and (max_util <= SAFE_UTIL_CEILING)
        and (p95_wait_sec <= MAX_P95_WAIT_SEC)
    )

    label_map = {
        "light_amr": "Hafif AMR Filosu (AMR_LIGHT)",
        "heavy_amr": "Ağır AMR Filosu (AMR_HEAVY)",
        "forklift": "Manuel Forklift Filosu (FORKLIFT_MAN)",
        "packing_station": "Paketleme İstasyonları (PACK_STN)",
        "receiving_dock": "Mal Kabul Rampaları (DOCK_IN)",
        "shipping_dock": "Sevkiyat Rampaları (DOCK_OUT)",
    }
    bottleneck_label = label_map.get(bottleneck_key, bottleneck_key)

    recommendations: List[str] = [
        f"{actual_reps} bağımsız vardiya koşusu ortalaması: {mean_observed_orders:.1f} ± {ci95_orders:.1f} sip/sa | "
        f"Ort. Kuyruk Bekleme: {avg_wait_sec} sn | P95 Bekleme: {p95_wait_sec} sn."
    ]

    if metrics.get("capacity_overflow"):
        recommendations.append(
            f"Depolama kapasitesi uyarısı: Hedef {data.total_storage_pallets} palet için "
            f"fiziksel raf kapasitesi ({metrics['max_physical_pallets']} palet) yetersiz; "
            f"tavan yüksekliği veya bina alanı artırılmalıdır."
        )

    if max_util > SAFE_UTIL_CEILING:
        recommendations.append(
            f"Kritik kapasite darboğazı: '{bottleneck_label}' doluluğu %{max_util * 100:.0f} ile "
            f"%85 kuyruk kararlılık sınırını aşıyor; pik saatte kuyruk birikmesini önlemek için ek birim zorunludur."
        )
    elif p95_wait_sec > MAX_P95_WAIT_SEC:
        recommendations.append(
            f"Kuyruk gecikmesi uyarısı: '{bottleneck_label}' doluluğu %{max_util * 100:.0f} seviyesinde "
            f"ancak kuyruk varyansı nedeniyle P95 bekleme ({p95_wait_sec} sn) {MAX_P95_WAIT_SEC:.0f} sn "
            f"sınırını aşıyor; +1 yedek birim eklenmesi önerilir."
        )
    elif mean_observed_orders < target_hourly_orders * 0.96:
        recommendations.append(
            f"Çevrim süresi uyarısı: Gözlemlenen hız ({mean_observed_orders:.1f} sip/sa) pik hedefin "
            f"({target_hourly_orders:.1f} sip/sa) altında kaldı; taşıma mesafesi kısaltılmalı veya filo artırılmalıdır."
        )
    elif max_util > WARN_UTIL_THRESHOLD:
        recommendations.append(
            f"Yüksek doluluk uyarısı: Hedef karşılanıyor ancak '{bottleneck_label}' %{max_util * 100:.0f} dolulukla "
            f"kuyruk eğrisinin kırılma noktasına (%80-%85) yakın çalışıyor; pik esnekliği için +1 yedek birim önerilir."
        )
    else:
        recommendations.append(
            f"Sistem dengeli: Pik talep hedefleri %{max_util * 100:.0f} maksimum kaynak doluluğu ve "
            f"{p95_wait_sec} sn P95 bekleme süresi ile güvenli marjda karşılanmaktadır."
        )

    return SimulationResult(
        hourly_order_capacity=hourly_order_capacity,
        hourly_line_capacity=hourly_line_capacity,
        target_hourly_orders=round(target_hourly_orders, 1),
        is_target_met=is_target_met,
        bottleneck_resource=bottleneck_label,
        resource_utilization=utilization,
        avg_wait_time_sec=avg_wait_sec,
        p95_wait_time_sec=p95_wait_sec,
        replication_count=actual_reps,
        recommendations=recommendations,
        model_limitations=list(MODEL_LIMITATIONS),
    )