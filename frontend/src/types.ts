export interface HelioConfig {
  site_name: string;
  transport: "solarman_v5" | "modbus_tcp" | "modbus_rtu_tcp";
  logger_ip: string;
  logger_port: number;
  logger_serial: number;
  inverter_sn: string;
  slave_id: number;
  profile_id: string;
  poll_interval: number;
  timeout_seconds: number;
  rated_kwp: number;
  nominal_grid_v: number;
  nominal_grid_hz: number;
  latitude: number | string;
  longitude: number | string;
  install_date: string;
  co2_factor_kg_per_kwh: number;
  tree_co2_kg_per_year: number;
  demo_mode: boolean;
}

export interface WireFrame {
  block: string;
  function_code: string;
  request_hex: string;
  response_hex: string;
  latency_ms: number;
}

export interface PollerStatus {
  running: boolean;
  state: "unconfigured" | "idle" | "connected" | "demo" | "error";
  configured: boolean;
  uptime_seconds: number;
  last_poll_at: string | null;
  last_error: string | null;
  last_latency_ms: number | null;
  consecutive_errors: number;
  last_frames: WireFrame[];
}

export interface DecodedMetric {
  key: string;
  label: string;
  address: string;
  value: number | string;
  unit: string;
  group: string;
  raw: number;
}

export interface TelemetrySummary {
  power_w: number;
  dc_power_w: number;
  pv1_w: number;
  pv2_w: number;
  pv1_v: number;
  pv1_a: number;
  pv2_v: number;
  pv2_a: number;
  efficiency_pct: number;
  load_w: number;
  feed_in_w: number;
  purchase_w: number;
  daily_kwh: number;
  daily_purchase_kwh: number;
  daily_feed_in_kwh: number;
  daily_consumption_kwh: number;
  total_kwh: number;
  grid_v: number;
  grid_hz: number;
  grid_a: number;
  temp_c: number;
  state: string;
  has_meter: boolean;
}

export interface TelemetryReading {
  id: number;
  timestamp: string;
  ts_utc: string;
  ts_epoch: number;
  date_local: string;
  profile_id: string;
  is_simulated: boolean;
  summary: TelemetrySummary;
  metrics?: DecodedMetric[];
}

export interface ArchiveHealth {
  integrity_ok: boolean;
  integrity_message: string;
  total_readings: number;
  demo_readings: number;
  daily_rollups: number;
  oldest_timestamp: string | null;
  newest_timestamp: string | null;
  span_days: number;
  peak_power_today_w: number;
  lifetime_peak_w: number;
  db_size_kb: number;
}

export interface OperationStats {
  running_days: number;
  active_days: number;
  total_production_kwh: number;
  total_production_mwh: number;
  co2_reduction_kg: number;
  co2_reduction_tons: number;
  trees_planted: number;
  co2_factor_kg_per_kwh: number;
  first_recorded_date: string | null;
}

export interface InverterProfileInfo {
  id: string;
  name: string;
  brand: string;
  description: string;
  default_function_code: string;
  supports_meter: boolean;
  register_count: number;
}

export interface SignalDistribution {
  count: number;
  min: number | null;
  p50: number | null;
  mean: number | null;
  p90: number | null;
  p95: number | null;
  p99: number | null;
  max: number | null;
  std: number | null;
}

export interface WindowAnalytics {
  sample_count: number;
  distributions: Record<string, SignalDistribution>;
  energy: {
    integrated_kwh: number;
    reported_daily_kwh: number;
    specific_yield_kwh_per_kwp: number | null;
    capacity_factor_pct: number | null;
    mean_efficiency_pct: number | null;
  };
  grid_quality: {
    nominal_v: number;
    nominal_hz: number;
    voltage_excursions: number;
    max_freq_dev_hz: number;
    v_band_low: number;
    v_band_high: number;
  };
  sampling: {
    median_interval_s: number | null;
    gap_count: number;
    coverage_pct: number;
    span_hours: number;
  };
  solar_geometry: {
    configured: boolean;
    elevation_deg?: number;
    azimuth_deg?: number;
    declination_deg?: number;
    air_mass?: number | null;
    clear_sky_ghi_wm2?: number;
    daylight_hours?: number;
    is_daylight?: boolean;
  };
}

export interface DailyRollup {
  date: string;
  samples: number;
  energy_kwh: number;
  purchase_kwh: number;
  feed_in_kwh: number;
  consumption_kwh: number;
  peak_power_w: number;
  avg_power_w: number;
  min_grid_v: number;
  max_grid_v: number;
  avg_temp_c: number;
  max_temp_c: number;
  avg_efficiency_pct: number;
  total_kwh_end: number;
}

export interface ReportPoint {
  label: string;
  solar: number;
  consumption: number;
  feed_in: number;
  purchase: number;
}

export interface ReportResponse {
  mode: "day" | "month" | "year" | "total" | "custom";
  period_label: string;
  unit: "W" | "kWh";
  chart_type: "area" | "bar";
  totals: {
    production_kwh: number;
    consumption_kwh: number;
    feed_in_kwh: number;
    purchase_kwh: number;
  };
  series: ReportPoint[];
  operation: OperationStats;
}

export interface DevicesResponse {
  inverter: {
    name: string;
    brand: string;
    profile_id: string;
    serial_number: string;
    rated_kwp: number;
    slave_id: number;
    supports_meter: boolean;
    state: string;
    temp_c: number;
    power_w: number;
    total_production_mwh: number;
    running_days: number;
  };
  logger: {
    type: string;
    serial_number: string;
    ip: string;
    port: number;
    protocol: string;
    status: string;
    running: boolean;
    latency_ms: number | null;
    last_poll_at: string | null;
    last_error: string | null;
  };
}

export interface StatusResponse {
  app: string;
  version: string;
  config: HelioConfig;
  poller: PollerStatus;
  latest: TelemetryReading | null;
  archive: ArchiveHealth;
  operation: OperationStats;
  profiles: InverterProfileInfo[];
}

export interface HistoryResponse {
  range: string;
  granularity: string;
  include_demo: boolean;
  readings: TelemetryReading[];
  analytics: WindowAnalytics;
}

export interface DailyResponse {
  days: string;
  rollups: DailyRollup[];
}

export interface DiscoveredDevice {
  ip: string;
  mac: string;
  serial: number | null;
  model?: string;
  port: number;
  method: string;
}

export interface ProbeRegisterRow {
  address_hex: string;
  address_dec: number;
  raw_hex: string;
  u16: number;
  s16: number;
  div10: number;
  div100: number;
}
