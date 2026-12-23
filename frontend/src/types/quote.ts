export type AutomationLevel = "manual" | "partial" | "full";

export interface WarehouseInput {
  project_name: string;
  length_m: number;
  width_m: number;
  clear_height_m: number;
  column_spacing_m: number;
  dock_count: number;
  sku_count: number;
  pallet_ratio: number;
  case_ratio: number;
  piece_ratio: number;
  total_storage_pallets: number;
  daily_orders: number;
  lines_per_order: number;
  peak_factor: number;
  shifts_per_day: number;
  automation_level: AutomationLevel;
  budget_min_usd: number | null;
  budget_limit_usd: number | null;
  fx_rate_try_per_usd?: number | null;
  display_currency?: "USD" | "TRY";
  fx_source?: "tcmb" | "manual" | null;
  fx_date?: string | null;
  target_aisle_count?: number | null;
  target_amr_count?: number | null;
  assumed_fields: string[];
}

export interface BOMItem {
  code: string;
  name: string;
  category: string;
  quantity: number;
  unit: string;
  unit_price_usd: number;
  total_price_usd: number;
  price_source?: string;
}

export interface CostSummary {
  capex_usd: number;
  capex_min_usd: number;
  capex_max_usd: number;
  incremental_automation_capex_usd: number;
  annual_opex_usd: number;
  roi_years: number | null;
  fx_rate_try_per_usd?: number | null;
  labor_cost_basis?: string;
}

export interface ZoneBlock {
  zone_type: string;
  x: number;
  y: number;
  width: number;
  height: number;
  z_height: number;
}

export interface SimulationResult {
  hourly_order_capacity: number;
  hourly_line_capacity: number;
  target_hourly_orders: number;
  is_target_met: boolean;
  bottleneck_resource: string;
  resource_utilization: Record<string, number>;
  avg_wait_time_sec: number;
  p95_wait_time_sec: number;
  replication_count: number;
  closed_loop_iterations?: number;
  recommendations: string[];
  limitations?: string[];
}

export interface LayoutVariant {
  variant_name: string;
  grid_resolution_m: number;
  grid_matrix: number[][];
  zones: ZoneBlock[];
  avg_travel_distance_m: number;
  tuscore_topology: {
    aisle_count?: number;
    rack_block_count?: number;
    rack_footprint_cells?: number;
    net_rack_area_m2?: number;
    rack_tiers?: number;
    rack_linear_meters?: number;
    storage_position_estimate?: number;
    receiving_dock_count?: number;
    shipping_dock_count?: number;
    nodes: Array<{ id: string; x: number; y: number; zone: string }>;
    edges: Array<{ from: string; to: string; distance_m: number }>;
    robots: Array<{
      robot_id: string;
      robot_type: string;
      x: number;
      y: number;
      theta: number;
      max_speed_mps: number;
      payload_kg: number;
    }>;
  };
  bom: BOMItem[];
  costs?: CostSummary | null;
  simulation?: SimulationResult | null;
}

export interface QuoteResponse {
  inputs: WarehouseInput;
  bom: BOMItem[];
  costs: CostSummary;
  layouts: LayoutVariant[];
  simulation: SimulationResult;
  quote_number?: string | null;
  created_at?: string | null;
}