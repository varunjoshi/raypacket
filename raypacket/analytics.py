"""Precision electrical statistics, trapezoidal integration, and NOAA solar geometry."""

from __future__ import annotations

import math
from datetime import datetime, timezone


def percentile(sorted_values: list[float], p: float) -> float:
    """Linearly interpolated percentile (R-7 / NumPy default)."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_values[0])
    idx = (p / 100.0) * (n - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(sorted_values[lo])
    frac = idx - lo
    return float(sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo]))


def compute_distribution(values: list[float], digits: int = 2) -> dict[str, object]:
    """Compute min, p50, mean, p90, p95, p99, max, and sample standard deviation."""
    clean = sorted(float(v) for v in values)
    n = len(clean)
    if n == 0:
        return {
            "count": 0,
            "min": None,
            "p50": None,
            "mean": None,
            "p90": None,
            "p95": None,
            "p99": None,
            "max": None,
            "std": None,
        }
    mean_v = sum(clean) / n
    if n > 1:
        var = sum((x - mean_v) ** 2 for x in clean) / (n - 1)
        std_v = math.sqrt(var)
    else:
        std_v = 0.0

    return {
        "count": n,
        "min": round(clean[0], digits),
        "p50": round(percentile(clean, 50), digits),
        "mean": round(mean_v, digits),
        "p90": round(percentile(clean, 90), digits),
        "p95": round(percentile(clean, 95), digits),
        "p99": round(percentile(clean, 99), digits),
        "max": round(clean[-1], digits),
        "std": round(std_v, digits),
    }


def compute_solar_position(lat_deg: float, lon_deg: float, dt_utc: datetime | None = None) -> dict[str, object]:
    """Pure-Python NOAA solar position and Haurwitz clear-sky GHI model (zero dependencies)."""
    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)
    elif dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)

    # Julian Day & Julian Century
    unix_ts = dt_utc.timestamp()
    jd = unix_ts / 86400.0 + 2440587.5
    jc = (jd - 2451545.0) / 36525.0

    geom_mean_long = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360.0
    geom_mean_anom = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    eccent = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)

    anom_rad = math.radians(geom_mean_anom)
    eq_ctr = (
        math.sin(anom_rad) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
        + math.sin(2.0 * anom_rad) * (0.019993 - 0.000101 * jc)
        + math.sin(3.0 * anom_rad) * 0.000289
    )

    true_long = geom_mean_long + eq_ctr
    omega = 125.04 - 1934.136 * jc
    app_long = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))

    mean_obliq = 23.0 + (26.0 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60.0) / 60.0
    obliq_corr = mean_obliq + 0.00256 * math.cos(math.radians(omega))

    sin_decl = math.sin(math.radians(obliq_corr)) * math.sin(math.radians(app_long))
    decl_rad = math.asin(max(-1.0, min(1.0, sin_decl)))
    decl_deg = math.degrees(decl_rad)

    y = math.tan(math.radians(obliq_corr / 2.0)) ** 2
    ml_rad = math.radians(geom_mean_long)
    eq_time = 4.0 * math.degrees(
        y * math.sin(2.0 * ml_rad)
        - 2.0 * eccent * math.sin(anom_rad)
        + 4.0 * eccent * y * math.sin(anom_rad) * math.cos(2.0 * ml_rad)
        - 0.5 * y * y * math.sin(4.0 * ml_rad)
        - 1.25 * eccent * eccent * math.sin(2.0 * anom_rad)
    )

    utc_minutes = dt_utc.hour * 60.0 + dt_utc.minute + dt_utc.second / 60.0
    true_solar_min = (utc_minutes + eq_time + 4.0 * lon_deg) % 1440.0
    hour_angle_deg = (true_solar_min / 4.0) - 180.0
    hour_angle_rad = math.radians(hour_angle_deg)

    lat_rad = math.radians(lat_deg)
    cos_zenith = (
        math.sin(lat_rad) * math.sin(decl_rad)
        + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(hour_angle_rad)
    )
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith_deg = math.degrees(math.acos(cos_zenith))
    elevation_deg = 90.0 - zenith_deg

    # Solar azimuth (0=North, 90=East, 180=South, 270=West)
    denom = math.cos(lat_rad) * math.sin(math.radians(zenith_deg))
    if abs(denom) > 1e-6:
        cos_az = (math.sin(lat_rad) * cos_zenith - math.sin(decl_rad)) / denom
        cos_az = max(-1.0, min(1.0, cos_az))
        az_base = math.degrees(math.acos(cos_az))
        azimuth_deg = (az_base + 180.0) % 360.0 if hour_angle_deg > 0 else (540.0 - az_base) % 360.0
    else:
        azimuth_deg = 180.0

    # Kasten-Young air mass & Haurwitz clear-sky GHI (W/m^2)
    if elevation_deg > 0.5:
        air_mass = 1.0 / (cos_zenith + 0.50572 * ((elevation_deg + 6.07995) ** -1.6364))
        clear_sky_ghi = 1098.0 * cos_zenith * math.exp(-0.057 / max(cos_zenith, 0.02))
    else:
        air_mass = None
        clear_sky_ghi = 0.0

    # Approximate solar noon & daylight duration
    cos_ha_sr = (math.cos(math.radians(90.833)) / (math.cos(lat_rad) * math.cos(decl_rad))) - (
        math.tan(lat_rad) * math.tan(decl_rad)
    )
    if -1.0 <= cos_ha_sr <= 1.0:
        ha_sr_deg = math.degrees(math.acos(cos_ha_sr))
        daylight_hours = round((ha_sr_deg * 8.0) / 60.0, 2)
    elif cos_ha_sr < -1.0:
        daylight_hours = 24.0
    else:
        daylight_hours = 0.0

    return {
        "configured": True,
        "elevation_deg": round(elevation_deg, 2),
        "azimuth_deg": round(azimuth_deg, 2),
        "declination_deg": round(decl_deg, 2),
        "air_mass": round(air_mass, 3) if air_mass is not None else None,
        "clear_sky_ghi_wm2": round(clear_sky_ghi, 1),
        "daylight_hours": daylight_hours,
        "is_daylight": elevation_deg > 0.0,
    }


def compute_window_analytics(readings: list[dict[str, object]], config: dict[str, object]) -> dict[str, object]:
    """Compute electrical precision stats, trapezoidal energy, grid quality, and sampling health."""
    rated_kwp = float(config.get("rated_kwp", 0.0) or 0.0)
    nominal_grid_v = float(config.get("nominal_grid_v", 230.0) or 230.0)
    nominal_grid_hz = float(config.get("nominal_grid_hz", 50.0) or 50.0)
    poll_interval = max(3, int(config.get("poll_interval", 15) or 15))

    lat = config.get("latitude")
    lon = config.get("longitude")
    if lat is not None and lon is not None and str(lat) != "" and str(lon) != "":
        try:
            solar_geom = compute_solar_position(float(lat), float(lon))
        except ValueError:
            solar_geom = {"configured": False}
    else:
        solar_geom = {"configured": False}

    if not readings:
        return {
            "sample_count": 0,
            "distributions": {},
            "energy": {
                "integrated_kwh": 0.0,
                "reported_daily_kwh": 0.0,
                "specific_yield_kwh_per_kwp": None,
                "capacity_factor_pct": None,
                "mean_efficiency_pct": None,
            },
            "grid_quality": {
                "nominal_v": nominal_grid_v,
                "nominal_hz": nominal_grid_hz,
                "voltage_excursions": 0,
                "max_freq_dev_hz": 0.0,
                "v_band_low": round(nominal_grid_v * 0.90, 1),
                "v_band_high": round(nominal_grid_v * 1.10, 1),
            },
            "sampling": {
                "median_interval_s": None,
                "gap_count": 0,
                "coverage_pct": 0.0,
                "span_hours": 0.0,
            },
            "solar_geometry": solar_geom,
        }

    powers: list[float] = []
    dc_powers: list[float] = []
    efficiencies: list[float] = []
    grid_vs: list[float] = []
    grid_hzs: list[float] = []
    temps: list[float] = []
    epochs: list[float] = []

    v_low = nominal_grid_v * 0.90
    v_high = nominal_grid_v * 1.10
    excursions = 0
    max_freq_dev = 0.0

    for r in readings:
        s = r.get("summary", {})
        if not isinstance(s, dict):
            continue
        pw = float(s.get("power_w", 0.0) or 0.0)
        dc = float(s.get("dc_power_w", 0.0) or 0.0)
        eff = float(s.get("efficiency_pct", 0.0) or 0.0)
        gv = float(s.get("grid_v", 0.0) or 0.0)
        gh = float(s.get("grid_hz", 0.0) or 0.0)
        tc = float(s.get("temp_c", 0.0) or 0.0)

        powers.append(pw)
        if dc > 0:
            dc_powers.append(dc)
        if eff > 0 and dc >= 50.0:
            efficiencies.append(eff)
        if gv > 0:
            grid_vs.append(gv)
            if gv < v_low or gv > v_high:
                excursions += 1
        if gh > 0:
            grid_hzs.append(gh)
            max_freq_dev = max(max_freq_dev, abs(gh - nominal_grid_hz))
        if tc != 0.0:
            temps.append(tc)

        ts_epoch = r.get("ts_epoch")
        if isinstance(ts_epoch, (int, float)) and ts_epoch > 0:
            epochs.append(float(ts_epoch))

    # Trapezoidal integration of AC power (W -> kWh) with gap guard
    integrated_wh = 0.0
    intervals: list[float] = []
    gap_threshold = max(poll_interval * 3.5, 300.0)
    gap_count = 0

    for i in range(1, min(len(epochs), len(powers))):
        dt_s = epochs[i] - epochs[i - 1]
        if dt_s <= 0:
            continue
        intervals.append(dt_s)
        if dt_s > gap_threshold:
            gap_count += 1
            continue
        avg_w = 0.5 * (powers[i - 1] + powers[i])
        integrated_wh += avg_w * (dt_s / 3600.0)

    integrated_kwh = round(integrated_wh / 1000.0, 4)
    latest_summary = readings[-1].get("summary", {}) if isinstance(readings[-1], dict) else {}
    reported_daily = float(latest_summary.get("daily_kwh", 0.0) or 0.0) if isinstance(latest_summary, dict) else 0.0

    span_s = (epochs[-1] - epochs[0]) if len(epochs) >= 2 else 0.0
    span_hours = round(span_s / 3600.0, 2)
    expected_samples = max(1, int(span_s / poll_interval) + 1) if span_s > 0 else len(readings)
    coverage_pct = round(min(100.0, (len(readings) / expected_samples) * 100.0), 1)
    median_interval = round(percentile(sorted(intervals), 50), 1) if intervals else None

    specific_yield = round(reported_daily / rated_kwp, 3) if rated_kwp > 0 else None
    mean_p = (sum(powers) / len(powers)) if powers else 0.0
    capacity_factor = round((mean_p / (rated_kwp * 1000.0)) * 100.0, 2) if rated_kwp > 0 else None
    mean_eff = round(sum(efficiencies) / len(efficiencies), 2) if efficiencies else None

    return {
        "sample_count": len(readings),
        "distributions": {
            "power_w": compute_distribution(powers, 1),
            "dc_power_w": compute_distribution(dc_powers, 1),
            "efficiency_pct": compute_distribution(efficiencies, 2),
            "grid_v": compute_distribution(grid_vs, 2),
            "grid_hz": compute_distribution(grid_hzs, 3),
            "temp_c": compute_distribution(temps, 1),
        },
        "energy": {
            "integrated_kwh": integrated_kwh,
            "reported_daily_kwh": round(reported_daily, 2),
            "specific_yield_kwh_per_kwp": specific_yield,
            "capacity_factor_pct": capacity_factor,
            "mean_efficiency_pct": mean_eff,
        },
        "grid_quality": {
            "nominal_v": nominal_grid_v,
            "nominal_hz": nominal_grid_hz,
            "voltage_excursions": excursions,
            "max_freq_dev_hz": round(max_freq_dev, 3),
            "v_band_low": round(v_low, 1),
            "v_band_high": round(v_high, 1),
        },
        "sampling": {
            "median_interval_s": median_interval,
            "gap_count": gap_count,
            "coverage_pct": coverage_pct,
            "span_hours": span_hours,
        },
        "solar_geometry": solar_geom,
    }


def downsample_readings(readings: list[dict[str, object]], granularity: str = "raw") -> list[dict[str, object]]:
    """Aggregate readings into 5-minute or 1-hour buckets while preserving min/mean/max."""
    if granularity not in ("5m", "1h") or not readings:
        return readings

    bucket_sec = 300 if granularity == "5m" else 3600
    buckets: dict[int, list[dict[str, object]]] = {}
    for r in readings:
        ep = float(r.get("ts_epoch", 0) or 0)
        key = int(ep // bucket_sec) * bucket_sec
        buckets.setdefault(key, []).append(r)

    out: list[dict[str, object]] = []
    for key in sorted(buckets):
        group = buckets[key]
        powers = [float(g["summary"]["power_w"]) for g in group]  # type: ignore[index]
        gvs = [float(g["summary"]["grid_v"]) for g in group]  # type: ignore[index]
        effs = [float(g["summary"]["efficiency_pct"]) for g in group if float(g["summary"]["efficiency_pct"]) > 0]  # type: ignore[index]
        temps = [float(g["summary"]["temp_c"]) for g in group]  # type: ignore[index]
        last = group[-1]
        ts_str = datetime.fromtimestamp(key).isoformat(timespec="seconds")
        out.append(
            {
                "id": last["id"],
                "timestamp": ts_str,
                "ts_epoch": key,
                "profile_id": last["profile_id"],
                "is_simulated": last["is_simulated"],
                "samples": len(group),
                "summary": {
                    "power_w": round(sum(powers) / len(powers), 1),
                    "power_min_w": round(min(powers), 1),
                    "power_max_w": round(max(powers), 1),
                    "dc_power_w": round(
                        sum(float(g["summary"].get("dc_power_w", 0)) for g in group) / len(group), 1  # type: ignore[union-attr]
                    ),
                    "efficiency_pct": round(sum(effs) / len(effs), 2) if effs else 0.0,
                    "daily_kwh": last["summary"]["daily_kwh"],  # type: ignore[index]
                    "total_kwh": last["summary"]["total_kwh"],  # type: ignore[index]
                    "grid_v": round(sum(gvs) / len(gvs), 2),
                    "grid_hz": last["summary"]["grid_hz"],  # type: ignore[index]
                    "temp_c": round(sum(temps) / len(temps), 1),
                    "state": last["summary"]["state"],  # type: ignore[index]
                },
            }
        )
    return out
