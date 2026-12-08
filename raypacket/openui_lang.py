"""Local telemetry report synthesizer for RayPacket."""

from __future__ import annotations

import json


def _q(text: object) -> str:
    return json.dumps(str(text))


def _arr(items: list[object]) -> str:
    return json.dumps(items)


def _sample_points(history: list[dict[str, object]], max_points: int = 36) -> list[dict[str, object]]:
    if len(history) <= max_points:
        return history
    step = max(1, len(history) // max_points)
    out = history[::step]
    if history[-1] is not out[-1]:
        out.append(history[-1])
    return out


def classify_query_topic(query: str) -> str:
    """Match a local report query to a telemetry report view."""
    q = (query or "").strip().lower()
    if not q or any(w in q for w in ("brief", "overview", "summary", "all", "full", "dashboard", "report")):
        return "overview"
    if any(w in q for w in ("pv", "string", "panel", "dc", "array", "balance", "mppt")):
        return "pv"
    if any(w in q for w in ("grid", "volt", "freq", "hz", "excursion", "ac bus", "quality")):
        return "grid"
    if any(w in q for w in ("temp", "thermal", "heat", "efficien", "loss", "conversion")):
        return "thermal"
    if any(w in q for w in ("yield", "daily", "lifetime", "kwh", "energy", "month", "history")):
        return "yield"
    if any(w in q for w in ("archive", "backup", "export", "sqlite", "db", "storage", "csv")):
        return "archive"
    return "overview"


def build_openui_telemetry_spec(
    config: dict[str, object],
    latest: dict[str, object] | None,
    history: list[dict[str, object]],
    analytics: dict[str, object],
    daily_rollups: list[dict[str, object]],
    archive: dict[str, object],
    range_key: str = "24h",
    query: str = "",
) -> dict[str, str]:
    """Compile live local telemetry into a structured report layout."""
    topic = classify_query_topic(query)
    site = str(config.get("site_name") or "RayPacket")
    profile = str(config.get("profile_id") or "sofar_ktlx")
    demo = bool(config.get("demo_mode", False))

    if not latest or not history:
        spec = "\n".join(
            [
                'root = Stack([emptyCard], "column", "m")',
                "emptyCard = Card([hdr, note])",
                f"hdr = CardHeader({_q(site + ' Report')}, {_q('Waiting for inverter data')})",
                'note = Callout("info", "No readings yet", "Connect your Wi-Fi logger in Hardware Setup or turn on Demo Mode to view reports.")',
            ]
        )
        return {"topic": topic, "spec": spec}

    summary = latest.get("summary", {}) if isinstance(latest, dict) else {}
    energy = analytics.get("energy", {}) if isinstance(analytics, dict) else {}
    grid_q = analytics.get("grid_quality", {}) if isinstance(analytics, dict) else {}
    sampling = analytics.get("sampling", {}) if isinstance(analytics, dict) else {}
    dists = analytics.get("distributions", {}) if isinstance(analytics, dict) else {}
    solar_g = analytics.get("solar_geometry", {}) if isinstance(analytics, dict) else {}
    mode_str = "Demo Mode" if demo else "Local Network"

    sampled = _sample_points(history, 36)
    time_labels = [str(r.get("timestamp", ""))[11:16] or str(r.get("timestamp", "")) for r in sampled]

    # Topic: PV String Balance
    if topic == "pv":
        pv1_w = float(summary.get("pv1_w", 0.0) or 0.0)
        pv2_w = float(summary.get("pv2_w", 0.0) or 0.0)
        dc_w = float(summary.get("dc_power_w", 0.0) or 0.0)
        pv1_series = [round(float((r.get("summary") or {}).get("pv1_w", 0.0)), 1) for r in sampled]
        pv2_series = [round(float((r.get("summary") or {}).get("pv2_w", 0.0)), 1) for r in sampled]
        imbalance_pct = round(abs(pv1_w - pv2_w) / max(dc_w, 1.0) * 100.0, 1) if dc_w > 50 else 0.0
        callout_v = "warning" if imbalance_pct > 25.0 else "success"
        callout_t = (
            f"String Imbalance: {imbalance_pct}% Difference" if imbalance_pct > 25.0 else "Balanced String Output"
        )
        callout_d = (
            f"PV1 is producing {pv1_w:.0f} W ({summary.get('pv1_v', 0)} V, {summary.get('pv1_a', 0)} A) and "
            f"PV2 is producing {pv2_w:.0f} W ({summary.get('pv2_v', 0)} V, {summary.get('pv2_a', 0)} A)."
        )
        entities = [
            {"left": "PV1 String", "right": f"{pv1_w:.0f} W ({summary.get('pv1_v', 0)} V · {summary.get('pv1_a', 0)} A)", "rightVariant": "number"},
            {"left": "PV2 String", "right": f"{pv2_w:.0f} W ({summary.get('pv2_v', 0)} V · {summary.get('pv2_a', 0)} A)", "rightVariant": "number"},
            {"left": "Total DC Array Input", "right": f"{dc_w:.0f} W", "rightVariant": "number"},
            {"left": "String Difference", "right": f"{imbalance_pct:.1f}%", "rightVariant": "number"},
        ]
        spec = "\n".join(
            [
                'root = Stack([topCard, chartCard], "column", "m")',
                "topCard = Card([hdr, note, splitChart, listBlock])",
                f"hdr = CardHeader(\"PV String Balance\", {_q(site + ' · ' + range_key.upper())})",
                f"note = Callout({_q(callout_v)}, {_q(callout_t)}, {_q(callout_d)})",
                f"splitChart = SingleStackedBarChart([Slice(\"PV1 (W)\", {max(1, round(pv1_w))}), Slice(\"PV2 (W)\", {max(1, round(pv2_w))})])",
                f"listBlock = EntityList({json.dumps(entities)}, \"default\")",
                "chartCard = Card([cHdr, pvChart])",
                f"cHdr = CardHeader(\"PV1 vs PV2 Power\", {_q('Last ' + range_key.upper())})",
                f"pvChart = AreaChart({_arr(time_labels)}, [sPv1, sPv2], \"natural\", \"Time\", \"Watts\")",
                f"sPv1 = Series(\"PV1 (W)\", {_arr(pv1_series)})",
                f"sPv2 = Series(\"PV2 (W)\", {_arr(pv2_series)})",
            ]
        )
        return {"topic": topic, "spec": spec}

    # Topic: Grid Quality & Voltage
    if topic == "grid":
        v_series = [round(float((r.get("summary") or {}).get("grid_v", 0.0)), 1) for r in sampled]
        excursions = int(grid_q.get("voltage_excursions", 0) or 0)
        gv_dist = dists.get("grid_v", {})
        gh_dist = dists.get("grid_hz", {})
        c_var = "warning" if excursions > 0 else "success"
        c_title = f"{excursions} Voltage Excursion(s)" if excursions > 0 else "Grid Within Normal Range"
        c_desc = (
            f"Normal range: {grid_q.get('v_band_low')}–{grid_q.get('v_band_high')} V "
            f"({grid_q.get('nominal_v')} V / {grid_q.get('nominal_hz')} Hz). "
            f"Max frequency drift: ±{grid_q.get('max_freq_dev_hz')} Hz."
        )
        spec = "\n".join(
            [
                'root = Stack([topCard, vCard, tblCard], "column", "m")',
                "topCard = Card([hdr, note])",
                f"hdr = CardHeader(\"Grid Stability\", {_q(site + ' · ' + range_key.upper())})",
                f"note = Callout({_q(c_var)}, {_q(c_title)}, {_q(c_desc)})",
                "vCard = Card([vHdr, vChart])",
                'vHdr = CardHeader("Grid Voltage", "AC line voltage over time")',
                f"vChart = LineChart({_arr(time_labels)}, [sVolt], \"linear\", \"Time\", \"Volts\")",
                f"sVolt = Series(\"Grid Voltage (V)\", {_arr(v_series)})",
                "tblCard = Card([tHdr, tbl])",
                'tHdr = CardHeader("Grid Summary", "Voltage and frequency spread")',
                "tbl = Table([cSig, cMin, cP50, cMean, cP95, cMax, cStd])",
                'cSig = Col("Metric", ["Grid Voltage (V)", "Grid Frequency (Hz)"])',
                f"cMin = Col(\"Min\", {_arr([gv_dist.get('min') or 0, gh_dist.get('min') or 0])}, \"number\")",
                f"cP50 = Col(\"Median\", {_arr([gv_dist.get('p50') or 0, gh_dist.get('p50') or 0])}, \"number\")",
                f"cMean = Col(\"Mean\", {_arr([gv_dist.get('mean') or 0, gh_dist.get('mean') or 0])}, \"number\")",
                f"cP95 = Col(\"P95\", {_arr([gv_dist.get('p95') or 0, gh_dist.get('p95') or 0])}, \"number\")",
                f"cMax = Col(\"Max\", {_arr([gv_dist.get('max') or 0, gh_dist.get('max') or 0])}, \"number\")",
                f"cStd = Col(\"σ\", {_arr([gv_dist.get('std') or 0, gh_dist.get('std') or 0])}, \"number\")",
            ]
        )
        return {"topic": topic, "spec": spec}

    # Topic: Thermal & Efficiency
    if topic == "thermal":
        eff_series = [round(float((r.get("summary") or {}).get("efficiency_pct", 0.0)), 2) for r in sampled]
        temp_series = [round(float((r.get("summary") or {}).get("temp_c", 0.0)), 1) for r in sampled]
        t_dist = dists.get("temp_c", {})
        max_t = float(t_dist.get("max") or 0)
        c_var = "warning" if max_t >= 60.0 else "success"
        c_title = "High Inverter Temperature" if max_t >= 60.0 else "Normal Thermal & Conversion Performance"
        c_desc = (
            f"Average DC to AC efficiency: {energy.get('mean_efficiency_pct') or '--'}%. "
            f"Peak temperature: {max_t:.1f} °C (median {t_dist.get('p50') or '--'} °C)."
        )
        spec = "\n".join(
            [
                'root = Stack([topCard, chartsRow], "column", "m")',
                "topCard = Card([hdr, note])",
                f"hdr = CardHeader(\"Thermal & Efficiency\", {_q(site + ' · ' + range_key.upper())})",
                f"note = Callout({_q(c_var)}, {_q(c_title)}, {_q(c_desc)})",
                'chartsRow = Stack([effCard, tempCard], "row", "m", "stretch", "start", true)',
                "effCard = Card([eHdr, eChart])",
                'eHdr = CardHeader("Conversion Efficiency", "AC output divided by DC input (%)")',
                f"eChart = LineChart({_arr(time_labels)}, [sEff], \"natural\", \"Time\", \"%\")",
                f"sEff = Series(\"Efficiency (%)\", {_arr(eff_series)})",
                "tempCard = Card([tHdr, tChart])",
                'tHdr = CardHeader("Inverter Temperature", "Operating temperature (°C)")',
                f"tChart = AreaChart({_arr(time_labels)}, [sTemp], \"natural\", \"Time\", \"°C\")",
                f"sTemp = Series(\"Temp (°C)\", {_arr(temp_series)})",
            ]
        )
        return {"topic": topic, "spec": spec}

    # Topic: Daily & Lifetime Yield
    if topic == "yield":
        recent_days = daily_rollups[-30:]
        d_labels = [str(d["date"])[5:] for d in recent_days] or ["--"]
        d_kwh = [round(float(d["energy_kwh"]), 2) for d in recent_days] or [0]
        d_peak = [round(float(d["peak_power_w"]), 0) for d in recent_days] or [0]
        d_eff = [round(float(d["avg_efficiency_pct"]), 1) for d in recent_days] or [0]
        d_temp = [round(float(d["max_temp_c"]), 1) for d in recent_days] or [0]
        total_sum = sum(d_kwh)
        spec = "\n".join(
            [
                'root = Stack([barCard, tblCard], "column", "m")',
                "barCard = Card([bHdr, bChart])",
                f"bHdr = CardHeader(\"Daily Yield\", {_q(f'{len(recent_days)} day(s) · Total {total_sum:.2f} kWh')})",
                f"bChart = BarChart({_arr(d_labels)}, [sYield], \"grouped\", \"Date\", \"kWh\")",
                f"sYield = Series(\"Yield (kWh)\", {_arr(d_kwh)})",
                "tblCard = Card([tHdr, tbl])",
                'tHdr = CardHeader("Daily Breakdown", "Energy, peak output, efficiency, and max temperature")',
                "tbl = Table([cDate, cKwh, cPeak, cEff, cTemp])",
                f"cDate = Col(\"Date\", {_arr([str(d['date']) for d in recent_days] or ['--'])})",
                f"cKwh = Col(\"Yield (kWh)\", {_arr(d_kwh)}, \"number\")",
                f"cPeak = Col(\"Peak (W)\", {_arr(d_peak)}, \"number\")",
                f"cEff = Col(\"Avg Eff (%)\", {_arr(d_eff)}, \"number\")",
                f"cTemp = Col(\"Max Temp (°C)\", {_arr(d_temp)}, \"number\")",
            ]
        )
        return {"topic": topic, "spec": spec}

    # Topic: Storage Summary
    if topic == "archive":
        ok = bool(archive.get("integrity_ok", True))
        entities = [
            {"left": "Storage Health", "right": "Healthy" if ok else str(archive.get("integrity_message")), "rightVariant": "text"},
            {"left": "Storage Used", "right": f"{archive.get('db_size_kb', 0)} KB", "rightVariant": "number"},
            {"left": "Saved Readings", "right": str(archive.get("total_readings", 0)), "rightVariant": "number"},
            {"left": "Days Recorded", "right": f"{archive.get('daily_rollups', 0)} days", "rightVariant": "number"},
            {"left": "History Span", "right": f"{archive.get('span_days', 0)} days", "rightVariant": "number"},
            {"left": "First Reading", "right": str(archive.get("oldest_timestamp") or "--"), "rightVariant": "text"},
            {"left": "Highest Peak Power", "right": f"{archive.get('lifetime_peak_w', 0)} W", "rightVariant": "number"},
        ]
        spec = "\n".join(
            [
                'root = Stack([arCard], "column", "m")',
                "arCard = Card([hdr, note, listBlock])",
                f"hdr = CardHeader(\"Saved History Summary\", {_q(site)})",
                f"note = Callout({_q('success' if ok else 'error')}, {_q('Local Storage Healthy' if ok else 'Storage Check Needed')}, \"Download CSV, NDJSON, or full backup files anytime from the Archive & Export tab.\")",
                f"listBlock = EntityList({json.dumps(entities)}, \"default\")",
            ]
        )
        return {"topic": topic, "spec": spec}

    # Default Topic: Full Summary Report
    power_w = float(summary.get("power_w", 0.0) or 0.0)
    dc_w = float(summary.get("dc_power_w", 0.0) or 0.0)
    eff_pct = float(summary.get("efficiency_pct", 0.0) or 0.0)
    daily_kwh = float(summary.get("daily_kwh", 0.0) or 0.0)
    total_kwh = float(summary.get("total_kwh", 0.0) or 0.0)
    grid_v = float(summary.get("grid_v", 0.0) or 0.0)
    grid_hz = float(summary.get("grid_hz", 0.0) or 0.0)
    temp_c = float(summary.get("temp_c", 0.0) or 0.0)

    ac_vals = [round(float((r.get("summary") or {}).get("power_w", 0.0)), 1) for r in sampled]
    dc_vals = [round(float((r.get("summary") or {}).get("dc_power_w", 0.0)), 1) for r in sampled]

    signal_rows = [
        ("AC Output (W)", "power_w"),
        ("DC Input (W)", "dc_power_w"),
        ("Efficiency (%)", "efficiency_pct"),
        ("Grid Voltage (V)", "grid_v"),
        ("Grid Freq (Hz)", "grid_hz"),
        ("Temp (°C)", "temp_c"),
    ]
    col_sig = [label for label, _ in signal_rows]
    col_min = [dists.get(k, {}).get("min") if dists.get(k, {}).get("min") is not None else 0 for _, k in signal_rows]
    col_p50 = [dists.get(k, {}).get("p50") if dists.get(k, {}).get("p50") is not None else 0 for _, k in signal_rows]
    col_mean = [dists.get(k, {}).get("mean") if dists.get(k, {}).get("mean") is not None else 0 for _, k in signal_rows]
    col_p95 = [dists.get(k, {}).get("p95") if dists.get(k, {}).get("p95") is not None else 0 for _, k in signal_rows]
    col_max = [dists.get(k, {}).get("max") if dists.get(k, {}).get("max") is not None else 0 for _, k in signal_rows]
    col_std = [dists.get(k, {}).get("std") if dists.get(k, {}).get("std") is not None else 0 for _, k in signal_rows]

    excursions = int(grid_q.get("voltage_excursions", 0) or 0)
    coverage = float(sampling.get("coverage_pct", 0.0) or 0.0)
    callout_variant = "warning" if excursions > 0 else "success"
    callout_title = (
        f"{excursions} Grid Voltage Excursion(s)" if excursions > 0 else "System Operating Normally"
    )
    callout_desc = (
        f"Max frequency drift: ±{grid_q.get('max_freq_dev_hz', 0)} Hz. "
        f"Data coverage: {coverage:.1f}% across {analytics.get('sample_count', 0)} readings."
    )

    entities = [
        {"left": "AC Output / DC Input", "right": f"{power_w:.0f} W / {dc_w:.0f} W", "rightVariant": "number"},
        {"left": "Conversion Efficiency", "right": f"{eff_pct:.2f}%", "rightVariant": "number"},
        {"left": "Today / Lifetime Energy", "right": f"{daily_kwh:.2f} kWh / {total_kwh:.1f} kWh", "rightVariant": "number"},
        {"left": "Window Energy (∫ P dt)", "right": f"{float(energy.get('integrated_kwh', 0.0)):.3f} kWh", "rightVariant": "number"},
        {"left": "Grid Supply", "right": f"{grid_v:.1f} V · {grid_hz:.2f} Hz", "rightVariant": "number"},
        {"left": "Inverter Temp / State", "right": f"{temp_c:.1f} °C · {summary.get('state', 'Online')}", "rightVariant": "text"},
        {"left": "Saved History", "right": f"{archive.get('total_readings', 0)} readings · {archive.get('daily_rollups', 0)} days", "rightVariant": "number"},
    ]
    if solar_g.get("configured"):
        entities.append(
            {
                "left": "Sun Elevation / Clear-Sky",
                "right": f"{solar_g.get('elevation_deg')}° · {solar_g.get('clear_sky_ghi_wm2')} W/m²",
                "rightVariant": "number",
            }
        )

    lines = [
        'root = Stack([headerCard, chartsRow, distCard], "column", "m")',
        "headerCard = Card([hdr, tags, statusCallout, summaryList])",
        f"hdr = CardHeader({_q(site + ' Summary (' + range_key.upper() + ')')}, {_q(mode_str + ' · Updated ' + str(latest.get('timestamp', ''))[11:19])})",
        f"tags = TagBlock({_arr([mode_str, profile])})",
        f"statusCallout = Callout({_q(callout_variant)}, {_q(callout_title)}, {_q(callout_desc)})",
        f"summaryList = EntityList({json.dumps(entities)}, \"default\")",
        "",
        'chartsRow = Stack([powerCard, dailyCard], "row", "m", "stretch", "start", true)',
        "powerCard = Card([powerHdr, powerChart])",
        f"powerHdr = CardHeader(\"Power Output\", {_q('AC output vs DC array input (' + range_key.upper() + ')')})",
        f"powerChart = AreaChart({_arr(time_labels)}, [sAc, sDc], \"natural\", \"Time\", \"Watts\")",
        f"sAc = Series(\"AC Output (W)\", {_arr(ac_vals)})",
        f"sDc = Series(\"DC Input (W)\", {_arr(dc_vals)})",
    ]

    if daily_rollups:
        d_labels = [str(d["date"])[5:] for d in daily_rollups[-14:]]
        d_kwh = [round(float(d["energy_kwh"]), 2) for d in daily_rollups[-14:]]
        lines.extend(
            [
                "",
                "dailyCard = Card([dailyHdr, dailyChart])",
                'dailyHdr = CardHeader("Daily Yield", "Energy generated per day (kWh)")',
                f"dailyChart = BarChart({_arr(d_labels)}, [sDaily], \"grouped\", \"Date\", \"kWh\")",
                f"sDaily = Series(\"Yield (kWh)\", {_arr(d_kwh)})",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "dailyCard = Card([dailyHdr, dailyNote])",
                'dailyHdr = CardHeader("Daily Yield", "Energy generated per day")',
                'dailyNote = TextContent("Daily totals appear automatically as readings are saved.")',
            ]
        )

    lines.extend(
        [
            "",
            "distCard = Card([distHdr, distTable])",
            f"distHdr = CardHeader(\"Electrical Summary\", {_q(range_key.upper() + ' · ' + str(analytics.get('sample_count', 0)) + ' readings')})",
            "distTable = Table([cSig, cMin, cP50, cMean, cP95, cMax, cStd])",
            f"cSig = Col(\"Metric\", {_arr(col_sig)})",
            f"cMin = Col(\"Min\", {_arr(col_min)}, \"number\")",
            f"cP50 = Col(\"Median\", {_arr(col_p50)}, \"number\")",
            f"cMean = Col(\"Mean\", {_arr(col_mean)}, \"number\")",
            f"cP95 = Col(\"P95\", {_arr(col_p95)}, \"number\")",
            f"cMax = Col(\"Max\", {_arr(col_max)}, \"number\")",
            f"cStd = Col(\"σ\", {_arr(col_std)}, \"number\")",
        ]
    )

    return {"topic": "overview", "spec": "\n".join(lines)}
