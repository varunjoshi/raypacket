export interface HelioConfig {
  site_name: string;
  logger_ip: string;
  logger_port: number;
  logger_serial: number;
  slave_id: number;
  profile_id: string;
  poll_interval: number;
  timeout_seconds: number;
  rated_kwp: number;
  nominal_grid_v: number;
  nominal_grid_hz: number;
  latitude: number | string;
  longitude: number | string;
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
  daily_kwh: number;
  total_kwh: number;
  grid_v: number;
  grid_hz: number;
  grid_a: number;
  temp_c: number;
  state: string;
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

export interface InverterProfileInfo {
  id: string;
  name: string;
  brand: string;
  description: string;
  default_function_code: string;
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
  peak_power_w: number;
  avg_power_w: number;
  min_grid_v: number;
  max_grid_v: number;
  avg_temp_c: number;
  max_temp_c: number;
  avg_efficiency_pct: number;
  total_kwh_end: number;
}

export interface StatusResponse {
  app: string;
  version: string;
  config: HelioConfig;
  poller: PollerStatus;
  latest: TelemetryReading | null;
  archive: ArchiveHealth;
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
