import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Database,
  Download,
  FileText,
  Moon,
  Play,
  RefreshCw,
  Search,
  Settings,
  Square,
  Sun,
  Terminal,
  Upload,
  Wifi,
} from "lucide-react";
import {
  AreaChart,
  BarChart,
  Button,
  Callout,
  Card,
  CardHeader,
  CodeBlock,
  IconButton,
  Input,
  Label,
  LineChart,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Separator,
  SingleStackedBar,
  SwitchItem,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  ThemeProvider,
  openuiLibrary,
} from "@openuidev/react-ui";
import { Renderer } from "@openuidev/react-lang";
import { raypacketDarkTheme, raypacketLightTheme } from "./theme";
import type {
  DailyResponse,
  DiscoveredDevice,
  HelioConfig,
  HistoryResponse,
  ProbeRegisterRow,
  StatusResponse,
} from "./types";

type ViewId = "console" | "openui" | "analytics" | "archive" | "probe" | "setup";

const REPORT_PRESETS = [
  { id: "overview", label: "Summary", query: "overview" },
  { id: "pv", label: "PV Strings", query: "pv string balance" },
  { id: "grid", label: "Grid Quality", query: "grid voltage stability" },
  { id: "thermal", label: "Thermal & Efficiency", query: "thermal efficiency" },
  { id: "yield", label: "Daily Yield", query: "daily lifetime yield" },
  { id: "archive", label: "Storage Health", query: "archive sqlite health" },
];

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok && data?.error) {
    throw new Error(String(data.error));
  }
  return data as T;
}

function fmtPower(watts: number): { value: string; unit: string } {
  if (Math.abs(watts) >= 1000) return { value: (watts / 1000).toFixed(2), unit: "kW" };
  return { value: Math.round(watts).toString(), unit: "W" };
}

function fmtEnergy(kwh: number): { value: string; unit: string } {
  if (kwh >= 10000) return { value: (kwh / 1000).toFixed(2), unit: "MWh" };
  return { value: kwh.toFixed(2), unit: "kWh" };
}

function shortTime(iso?: string | null): string {
  if (!iso) return "--";
  const parts = iso.split("T");
  return parts[1] ? parts[1].slice(0, 8) : iso;
}

export default function App() {
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    localStorage.getItem("raypacket_theme") === "dark" ? "dark" : "light"
  );
  const [view, setView] = useState<ViewId>("console");
  const [range, setRange] = useState<"1h" | "6h" | "24h" | "7d">("24h");
  const [granularity, setGranularity] = useState<"raw" | "5m" | "1h">("raw");
  const [dailyDays, setDailyDays] = useState<"30" | "365" | "all">("30");
  const [groupFilter, setGroupFilter] = useState<string>("all");
  const [chartMode, setChartMode] = useState<"power" | "voltage">("power");

  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [historyData, setHistoryData] = useState<HistoryResponse | null>(null);
  const [dailyData, setDailyData] = useState<DailyResponse | null>(null);

  // Interactive Reports state
  const [openuiQueryInput, setOpenuiQueryInput] = useState<string>("");
  const [activeOpenuiQuery, setActiveOpenuiQuery] = useState<string>("overview");
  const [activeOpenuiTopic, setActiveOpenuiTopic] = useState<string>("overview");
  const [openuiSpec, setOpenuiSpec] = useState<string>("");

  // Setup form state
  const [formCfg, setFormCfg] = useState<HelioConfig | null>(null);
  const [setupFeedback, setSetupFeedback] = useState<{ kind: "info" | "success" | "danger"; msg: string } | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanStatus, setScanStatus] = useState(
    "Ensure this host shares the same Wi-Fi router as your inverter logger, then click Scan LAN."
  );
  const [discovered, setDiscovered] = useState<DiscoveredDevice[]>([]);

  // Register probe state
  const [probeFc, setProbeFc] = useState("0x03");
  const [probeStart, setProbeStart] = useState("0x0000");
  const [probeCount, setProbeCount] = useState(28);
  const [probeRows, setProbeRows] = useState<ProbeRegisterRow[]>([]);
  const [probeFeedback, setProbeFeedback] = useState<{ kind: "info" | "success" | "danger"; msg: string } | null>(null);
  const [probing, setProbing] = useState(false);

  // Archive export/import state
  const [expRange, setExpRange] = useState("all");
  const [expGran, setExpGran] = useState("raw");
  const [importFeedback, setImportFeedback] = useState<{ kind: "info" | "success" | "danger"; msg: string } | null>(null);
  const [maintFeedback, setMaintFeedback] = useState<{ kind: "info" | "success" | "danger"; msg: string } | null>(null);
  const [clearAllArmed, setClearAllArmed] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [busyPoll, setBusyPoll] = useState(false);
  const [busyDemo, setBusyDemo] = useState(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-hv-theme", theme);
    localStorage.setItem("raypacket_theme", theme);
  }, [theme]);

  const refreshAll = useCallback(
    async (syncForm = false) => {
      try {
        const [st, hist, daily, oui] = await Promise.all([
          api<StatusResponse>("/api/status"),
          api<HistoryResponse>(
            `/api/history?range=${encodeURIComponent(range)}&granularity=${encodeURIComponent(granularity)}`
          ),
          api<DailyResponse>(`/api/daily?days=${encodeURIComponent(dailyDays)}`),
          api<{ topic: string; spec: string }>(
            `/api/openui/spec?range=${encodeURIComponent(range)}&q=${encodeURIComponent(activeOpenuiQuery)}`
          ),
        ]);
        setStatus(st);
        setHistoryData(hist);
        setDailyData(daily);
        setOpenuiSpec(oui.spec);
        setActiveOpenuiTopic(oui.topic || "overview");
        if (syncForm || !formCfg) {
          setFormCfg(st.config);
        }
      } catch (err) {
        console.error("RayPacket refresh error:", err);
      }
    },
    [range, granularity, dailyDays, activeOpenuiQuery, formCfg]
  );

  useEffect(() => {
    refreshAll(false);
    const id = window.setInterval(() => refreshAll(false), 5000);
    return () => window.clearInterval(id);
  }, [refreshAll]);

  const cfg = status?.config;
  const poller = status?.poller;
  const latest = status?.latest;
  const archive = status?.archive;
  const profiles = status?.profiles ?? [];
  const readings = historyData?.readings ?? [];
  const analytics = historyData?.analytics;
  const rollups = dailyData?.rollups ?? [];

  const statusTagVariant = useMemo(() => {
    const s = poller?.state;
    if (s === "connected") return "success" as const;
    if (s === "demo") return "info" as const;
    if (s === "error") return "danger" as const;
    if (s === "unconfigured") return "warning" as const;
    return "neutral" as const;
  }, [poller?.state]);

  const statusLabel = useMemo(() => {
    const s = poller?.state ?? "unconfigured";
    if (s === "connected") return poller?.running ? "Live Polling" : "Connected";
    if (s === "demo") return poller?.running ? "Demo Polling" : "Demo Mode";
    if (s === "error") return "Poll Error";
    if (s === "unconfigured") return "Setup Needed";
    return "Idle";
  }, [poller]);

  const powerChartData = useMemo(() => {
    const step = Math.max(1, Math.floor(readings.length / 48));
    return readings
      .filter((_, idx) => idx % step === 0 || idx === readings.length - 1)
      .map((r) => ({
        time: shortTime(r.timestamp).slice(0, 5),
        "AC Output (W)": Math.round(r.summary.power_w || 0),
        "DC Input (W)": Math.round(r.summary.dc_power_w || 0),
      }));
  }, [readings]);

  const voltageChartData = useMemo(() => {
    const step = Math.max(1, Math.floor(readings.length / 48));
    return readings
      .filter((_, idx) => idx % step === 0 || idx === readings.length - 1)
      .map((r) => ({
        time: shortTime(r.timestamp).slice(0, 5),
        "Grid Voltage (V)": Number((r.summary.grid_v || 0).toFixed(1)),
      }));
  }, [readings]);

  const pvSplitData = useMemo(() => {
    const pv1 = Math.max(0, Math.round(latest?.summary.pv1_w || 0));
    const pv2 = Math.max(0, Math.round(latest?.summary.pv2_w || 0));
    if (pv1 === 0 && pv2 === 0) return null;
    return [
      { string: "PV1 String", watts: pv1 },
      { string: "PV2 String", watts: pv2 },
    ];
  }, [latest]);

  const dailyChartData = useMemo(
    () =>
      rollups.map((d) => ({
        date: d.date.slice(5),
        "Yield (kWh)": Number(d.energy_kwh.toFixed(2)),
      })),
    [rollups]
  );

  const filteredMetrics = useMemo(() => {
    const list = latest?.metrics ?? [];
    if (groupFilter === "all") return list;
    return list.filter((m) => m.group === groupFilter);
  }, [latest, groupFilter]);

  // Handlers
  async function handleSeedDemo() {
    setBusyDemo(true);
    try {
      await api("/api/demo/seed", { method: "POST", body: "{}" });
      await refreshAll(true);
    } finally {
      setBusyDemo(false);
    }
  }

  async function handlePollOnce() {
    setBusyPoll(true);
    try {
      await api("/api/poll/once", { method: "POST", body: "{}" });
      await refreshAll(false);
    } finally {
      setBusyPoll(false);
    }
  }

  async function handleTogglePoll() {
    await api(poller?.running ? "/api/poll/stop" : "/api/poll/start", { method: "POST", body: "{}" });
    await refreshAll(false);
  }

  async function handleSaveConfig(pollAfter: boolean) {
    if (!formCfg) return;
    try {
      await api("/api/config", { method: "POST", body: JSON.stringify(formCfg) });
      if (pollAfter) {
        const res = await api<{ ok: boolean; error?: string }>("/api/poll/once", { method: "POST", body: "{}" });
        if (res.ok) setSetupFeedback({ kind: "success", msg: "Configuration saved and inverter polled successfully." });
        else setSetupFeedback({ kind: "danger", msg: `Saved, but poll failed: ${res.error}` });
      } else {
        setSetupFeedback({ kind: "success", msg: "Settings saved." });
      }
      await refreshAll(true);
    } catch (err) {
      setSetupFeedback({ kind: "danger", msg: (err as Error).message });
    }
  }

  async function handleTestTcp() {
    if (!formCfg?.logger_ip.trim()) {
      setSetupFeedback({ kind: "danger", msg: "Enter a Logger Local IP address first." });
      return;
    }
    setSetupFeedback({ kind: "info", msg: `Testing TCP ${formCfg.logger_ip}:${formCfg.logger_port}...` });
    try {
      const res = await api<{ reachable: boolean; latency_ms: number | null; error: string | null }>(
        "/api/test-connection",
        {
          method: "POST",
          body: JSON.stringify({
            logger_ip: formCfg.logger_ip,
            logger_port: formCfg.logger_port,
            timeout_seconds: 3,
          }),
        }
      );
      if (res.reachable) {
        setSetupFeedback({
          kind: "success",
          msg: `TCP ${formCfg.logger_ip}:${formCfg.logger_port} is OPEN (${res.latency_ms} ms).`,
        });
      } else {
        setSetupFeedback({ kind: "danger", msg: `Connection failed: ${res.error}` });
      }
    } catch (err) {
      setSetupFeedback({ kind: "danger", msg: (err as Error).message });
    }
  }

  async function handleDiscover() {
    setScanning(true);
    setScanStatus("Broadcasting UDP 48899 and probing local /24 subnet TCP 8899...");
    try {
      const res = await api<{ local_ip: string | null; devices: DiscoveredDevice[] }>("/api/discover", {
        method: "POST",
        body: JSON.stringify({ include_tcp_scan: true }),
      });
      setDiscovered(res.devices ?? []);
      setScanStatus(`Host LAN IP: ${res.local_ip || "unknown"} · Found ${(res.devices ?? []).length} device(s).`);
    } catch (err) {
      setScanStatus(`Scan failed: ${(err as Error).message}`);
    } finally {
      setScanning(false);
    }
  }

  async function handleProbe(ev: React.FormEvent) {
    ev.preventDefault();
    setProbing(true);
    try {
      const res = await api<{
        ok: boolean;
        error?: string;
        simulated?: boolean;
        latency_ms?: number;
        registers?: ProbeRegisterRow[];
      }>("/api/probe", {
        method: "POST",
        body: JSON.stringify({
          function_code: probeFc,
          start_register: probeStart.trim(),
          count: probeCount,
        }),
      });
      if (!res.ok) {
        setProbeFeedback({ kind: "danger", msg: res.error || "Probe failed." });
      } else {
        setProbeRows(res.registers ?? []);
        setProbeFeedback({
          kind: "success",
          msg: `Read ${(res.registers ?? []).length} registers (${res.simulated ? "Demo Mode" : `${res.latency_ms} ms`}).`,
        });
      }
    } catch (err) {
      setProbeFeedback({ kind: "danger", msg: (err as Error).message });
    } finally {
      setProbing(false);
    }
  }

  async function handleImport() {
    const file = fileInputRef.current?.files?.[0];
    if (!file) {
      setImportFeedback({ kind: "danger", msg: "Select a .csv or .ndjson archive file first." });
      return;
    }
    const fmt = file.name.toLowerCase().endsWith(".csv") ? "csv" : "ndjson";
    try {
      const content = await file.text();
      const res = await api<{ inserted: number; skipped: number }>("/api/import", {
        method: "POST",
        body: JSON.stringify({ format: fmt, content }),
      });
      setImportFeedback({
        kind: "success",
        msg: `Merged ${res.inserted} new row(s); skipped ${res.skipped} duplicate(s).`,
      });
      if (fileInputRef.current) fileInputRef.current.value = "";
      await refreshAll(false);
    } catch (err) {
      setImportFeedback({ kind: "danger", msg: `Import failed: ${(err as Error).message}` });
    }
  }

  async function handleVacuum() {
    const res = await api<{ before_kb: number; after_kb: number }>("/api/archive/vacuum", {
      method: "POST",
      body: "{}",
    });
    setMaintFeedback({ kind: "success", msg: `Database compacted: ${res.before_kb} KB → ${res.after_kb} KB.` });
    await refreshAll(false);
  }

  async function handleClearDemo() {
    const res = await api<{ deleted: number }>("/api/data/clear", {
      method: "POST",
      body: JSON.stringify({ only_demo: true }),
    });
    setMaintFeedback({ kind: "success", msg: `Removed ${res.deleted} demo row(s).` });
    await refreshAll(false);
  }

  async function handleClearAll() {
    if (!clearAllArmed) {
      setClearAllArmed(true);
      window.setTimeout(() => setClearAllArmed(false), 4000);
      return;
    }
    setClearAllArmed(false);
    const res = await api<{ deleted: number }>("/api/data/clear", {
      method: "POST",
      body: JSON.stringify({ only_demo: false }),
    });
    setMaintFeedback({ kind: "success", msg: `Cleared ${res.deleted} archived row(s).` });
    await refreshAll(false);
  }

  function runOpenuiQuery(q: string) {
    setActiveOpenuiQuery(q.trim() || "overview");
  }

  const powerReadout = fmtPower(latest?.summary.power_w ?? 0);
  const totalReadout = fmtEnergy(latest?.summary.total_kwh ?? 0);
  const peakReadout = fmtPower(archive?.peak_power_today_w || latest?.summary.power_w || 0);

  const navItems: { id: ViewId; label: string; icon: React.ReactNode }[] = [
    { id: "console", label: "Live Console", icon: <Activity size={16} /> },
    { id: "openui", label: "Reports", icon: <FileText size={16} /> },
    { id: "analytics", label: "Analytics & Yield", icon: <BarChart3 size={16} /> },
    { id: "archive", label: "Archive & Export", icon: <Database size={16} /> },
    { id: "probe", label: "Register Probe", icon: <Terminal size={16} /> },
    { id: "setup", label: "Hardware Setup", icon: <Settings size={16} /> },
  ];

  const chartPalette = theme === "dark" ? ["#f59e0b", "#60a5fa"] : ["#c2410c", "#1d4ed8"];
  const voltPalette = theme === "dark" ? ["#2dd4bf"] : ["#0f766e"];

  return (
    <ThemeProvider mode={theme} lightTheme={raypacketLightTheme} darkTheme={raypacketDarkTheme}>
      <div className="hv-shell">
        <aside className="hv-rail" aria-label="Primary navigation">
          <div>
            <div className="hv-rail-head">
              <span className="hv-brand-mark" aria-hidden="true">
                <Sun size={18} />
              </span>
              <div className="hv-brand-meta">
                <span className="hv-brand-name">{cfg?.site_name || "RayPacket"}</span>
                <span className="hv-brand-ver">v{status?.version || "1.0.0"} · Local</span>
              </div>
            </div>

            <nav className="hv-nav" role="tablist" aria-orientation="vertical">
              {navItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={view === item.id}
                  className={`hv-nav-btn${view === item.id ? " active" : ""}`}
                  onClick={() => setView(item.id)}
                >
                  {item.icon}
                  <span>{item.label}</span>
                </button>
              ))}
            </nav>
          </div>

          <div className="hv-rail-foot">
            <Separator />
            <Card variant="sunk" width="full" className="hv-pulse-card">
              <div className="hv-pulse-row">
                <Tag text={statusLabel} size="sm" variant={statusTagVariant} />
                <span className="hv-mono hv-muted-xs">
                  {poller?.last_latency_ms != null ? `${poller.last_latency_ms} ms` : "-- ms"}
                </span>
              </div>
              <div className="hv-pulse-meta">
                <span>{archive?.total_readings ?? 0} rows</span>
                <span>{shortTime(poller?.last_poll_at)}</span>
              </div>
            </Card>

            <div className="hv-rail-actions">
              <Button
                variant="primary"
                size="small"
                buttonType={poller?.running ? "destructive" : "normal"}
                iconLeft={poller?.running ? <Square size={13} /> : <Play size={13} />}
                onClick={handleTogglePoll}
                style={{ width: "100%" }}
              >
                {poller?.running ? "Stop Polling" : "Start Polling"}
              </Button>
              <div className="hv-rail-actions-row">
                <Button
                  variant="secondary"
                  size="small"
                  iconLeft={<RefreshCw size={13} />}
                  disabled={busyPoll}
                  onClick={handlePollOnce}
                >
                  {busyPoll ? "Polling..." : "Poll Once"}
                </Button>
                <IconButton
                  variant="secondary"
                  size="small"
                  aria-label="Toggle color theme"
                  title="Switch light / dark theme"
                  icon={theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
                  onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
                />
              </div>
            </div>
          </div>
        </aside>

        <main className="hv-workspace">
          {poller?.state === "unconfigured" && (
            <Card variant="card" width="full" className="hv-notice-card">
              <div className="hv-notice-row">
                <div>
                  <strong>Logger not configured</strong>
                  <div className="hv-hint">
                    Open Hardware Setup to discover your Solarman V5 logger on LAN, or launch Demo Mode with sample multi-day solar curves.
                  </div>
                </div>
                <div className="hv-toolbar">
                  <Button variant="secondary" size="small" onClick={() => setView("setup")}>
                    Hardware Setup
                  </Button>
                  <Button variant="primary" size="small" disabled={busyDemo} onClick={handleSeedDemo}>
                    {busyDemo ? "Seeding..." : "Launch Demo Mode"}
                  </Button>
                </div>
              </div>
            </Card>
          )}

          {poller?.state === "error" && poller.last_error && (
            <Callout variant="danger" title="Inverter poll error" description={poller.last_error} />
          )}

          {/* VIEW 1: LIVE CONSOLE */}
          {view === "console" && (
            <>
              <header className="hv-view-head">
                <h1>Live Console</h1>
                <span className="hv-view-meta">
                  {latest
                    ? `${latest.is_simulated ? "Demo Mode" : "Live LAN"} · Profile ${latest.profile_id} · Updated ${shortTime(latest.timestamp)}`
                    : "Awaiting telemetry samples"}
                </span>
              </header>

              <div className="hv-instrument-band">
                <div className="hv-instrument-primary">
                  <div className="hv-primary-top">
                    <div>
                      <span className="hv-label">AC Output Power</span>
                      <div className="hv-big-readout">
                        <span className="hv-big-num">{latest ? powerReadout.value : "--"}</span>
                        <span className="hv-big-unit">{latest ? powerReadout.unit : "W"}</span>
                      </div>
                    </div>
                    <div className="hv-eff-box">
                      <span className="hv-label">DC → AC Efficiency</span>
                      <div className="hv-eff-val">
                        {latest && latest.summary.efficiency_pct > 0
                          ? `${latest.summary.efficiency_pct.toFixed(1)}%`
                          : "--%"}
                      </div>
                      <span className="hv-sub-line">
                        DC In: {latest ? `${Math.round(latest.summary.dc_power_w)} W` : "-- W"}
                      </span>
                    </div>
                  </div>

                  <div>
                    <div className="hv-string-meta">
                      <span>
                        PV1:{" "}
                        {latest
                          ? `${Math.round(latest.summary.pv1_w)} W (${latest.summary.pv1_v.toFixed(1)} V / ${latest.summary.pv1_a.toFixed(2)} A)`
                          : "--"}
                      </span>
                      <span>
                        PV2:{" "}
                        {latest
                          ? `${Math.round(latest.summary.pv2_w)} W (${latest.summary.pv2_v.toFixed(1)} V / ${latest.summary.pv2_a.toFixed(2)} A)`
                          : "--"}
                      </span>
                    </div>
                    {pvSplitData ? (
                      <SingleStackedBar
                        data={pvSplitData}
                        categoryKey="string"
                        dataKey="watts"
                        customPalette={chartPalette}
                        legend={false}
                      />
                    ) : (
                      <div style={{ height: 8, background: "var(--hv-surface-alt)", borderRadius: 2 }} />
                    )}
                  </div>
                </div>

                <div className="hv-instrument-grid">
                  <div className="hv-inst-cell">
                    <span className="hv-label">Daily Yield</span>
                    <div className="hv-cell-readout">
                      <span>{latest ? latest.summary.daily_kwh.toFixed(2) : "--"}</span>
                      <span className="hv-cell-unit">kWh</span>
                    </div>
                    <span className="hv-sub-line">
                      Peak: {latest ? `${peakReadout.value} ${peakReadout.unit}` : "--"}
                      {latest && cfg && cfg.rated_kwp > 0
                        ? ` · ${(latest.summary.daily_kwh / cfg.rated_kwp).toFixed(2)} kWh/kWp`
                        : ""}
                    </span>
                  </div>
                  <div className="hv-inst-cell">
                    <span className="hv-label">Lifetime Total</span>
                    <div className="hv-cell-readout">
                      <span>{latest ? totalReadout.value : "--"}</span>
                      <span className="hv-cell-unit">{latest ? totalReadout.unit : "kWh"}</span>
                    </div>
                    <span className="hv-sub-line">
                      Archive: {archive?.daily_rollups ?? 0}d ({archive?.total_readings ?? 0} rows)
                    </span>
                  </div>
                  <div className="hv-inst-cell">
                    <span className="hv-label">Grid Bus</span>
                    <div className="hv-cell-readout">
                      <span>{latest ? latest.summary.grid_v.toFixed(1) : "--"}</span>
                      <span className="hv-cell-unit">V</span>
                    </div>
                    <span className="hv-sub-line">
                      {latest
                        ? `${latest.summary.grid_hz.toFixed(2)} Hz · ${latest.summary.grid_a.toFixed(2)} A`
                        : "-- Hz · -- A"}
                    </span>
                  </div>
                  <div className="hv-inst-cell">
                    <span className="hv-label">Inverter State</span>
                    <div className="hv-cell-readout">
                      <span style={{ fontSize: "1.12rem" }}>{latest ? latest.summary.state || "Online" : "--"}</span>
                    </div>
                    <span className="hv-sub-line">
                      Temp: {latest ? `${latest.summary.temp_c.toFixed(1)} °C` : "-- °C"}
                    </span>
                  </div>
                </div>
              </div>

              <Card variant="card" width="full" className="hv-card-pad">
                <div className="hv-card-head-row">
                  <CardHeader
                    title={chartMode === "power" ? "Power Output (AC vs DC)" : "Grid Voltage"}
                    subtitle={`${readings.length} readings · ${granularity} · ${range.toUpperCase()}`}
                  />
                  <div className="hv-toolbar">
                    <div className="hv-segmented" role="group" aria-label="Chart signal">
                      <button
                        type="button"
                        className={`hv-seg-btn${chartMode === "power" ? " active" : ""}`}
                        onClick={() => setChartMode("power")}
                      >
                        Power (W)
                      </button>
                      <button
                        type="button"
                        className={`hv-seg-btn${chartMode === "voltage" ? " active" : ""}`}
                        onClick={() => setChartMode("voltage")}
                      >
                        Grid (V)
                      </button>
                    </div>
                    <div className="hv-segmented" role="group" aria-label="Bucket granularity">
                      {(["raw", "5m", "1h"] as const).map((g) => (
                        <button
                          key={g}
                          type="button"
                          className={`hv-seg-btn${granularity === g ? " active" : ""}`}
                          onClick={() => setGranularity(g)}
                        >
                          {g}
                        </button>
                      ))}
                    </div>
                    <div className="hv-segmented" role="group" aria-label="Time window">
                      {(["1h", "6h", "24h", "7d"] as const).map((r) => (
                        <button
                          key={r}
                          type="button"
                          className={`hv-seg-btn${range === r ? " active" : ""}`}
                          onClick={() => setRange(r)}
                        >
                          {r.toUpperCase()}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                {readings.length >= 2 ? (
                  chartMode === "power" ? (
                    <AreaChart
                      data={powerChartData}
                      categoryKey="time"
                      variant="natural"
                      condensed
                      crosshair
                      highlight
                      grid
                      showYAxis
                      height={270}
                      customPalette={chartPalette}
                      xAxisLabel="Local Time"
                      yAxisLabel="Watts"
                    />
                  ) : (
                    <LineChart
                      data={voltageChartData}
                      categoryKey="time"
                      variant="linear"
                      condensed
                      crosshair
                      highlight
                      grid
                      showYAxis
                      height={270}
                      customPalette={voltPalette}
                      xAxisLabel="Local Time"
                      yAxisLabel="Volts"
                    />
                  )
                ) : (
                  <div className="hv-empty">
                    No telemetry curve in this window yet. Poll your inverter or click Launch Demo Mode.
                  </div>
                )}
              </Card>

              <Card variant="card" width="full" className="hv-card-pad">
                <div className="hv-card-head-row">
                  <CardHeader title="Inverter Readings" subtitle="Latest values from your inverter" />
                  <div className="hv-segmented" role="group" aria-label="Filter by subsystem">
                    {["all", "pv", "generation", "grid", "battery", "status"].map((grp) => (
                      <button
                        key={grp}
                        type="button"
                        className={`hv-seg-btn${groupFilter === grp ? " active" : ""}`}
                        onClick={() => setGroupFilter(grp)}
                      >
                        {grp === "all" ? "All" : grp.toUpperCase()}
                      </button>
                    ))}
                  </div>
                </div>

                <Table className="hv-tnum">
                  <TableHeader>
                    <TableRow>
                      <TableHead>Address</TableHead>
                      <TableHead>Register</TableHead>
                      <TableHead>Subsystem</TableHead>
                      <TableHead align="right">Decoded</TableHead>
                      <TableHead align="right">Raw Word</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredMetrics.length ? (
                      filteredMetrics.map((m) => (
                        <TableRow key={m.key}>
                          <TableCell className="hv-mono">{m.address}</TableCell>
                          <TableCell><strong>{m.label}</strong></TableCell>
                          <TableCell><Tag text={m.group} size="sm" variant="neutral" /></TableCell>
                          <TableCell align="right">
                            <strong>{m.value}</strong> {m.unit}
                          </TableCell>
                          <TableCell align="right" className="hv-mono">{m.raw}</TableCell>
                        </TableRow>
                      ))
                    ) : (
                      <TableRow>
                        <TableCell colSpan={5} className="hv-empty">
                          No registers decoded in this subsystem yet.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>
            </>
          )}

          {/* VIEW 2: REPORTS */}
          {view === "openui" && (
            <>
              <header className="hv-view-head">
                <h1>Reports</h1>
                <div className="hv-toolbar">
                  <div className="hv-segmented" role="group" aria-label="Report window">
                    {(["1h", "6h", "24h", "7d"] as const).map((r) => (
                      <button
                        key={r}
                        type="button"
                        className={`hv-seg-btn${range === r ? " active" : ""}`}
                        onClick={() => setRange(r)}
                      >
                        {r.toUpperCase()}
                      </button>
                    ))}
                  </div>
                </div>
              </header>

              <Card variant="card" width="full" className="hv-card-pad">
                <form
                  className="hv-query-bar"
                  onSubmit={(e) => {
                    e.preventDefault();
                    runOpenuiQuery(openuiQueryInput);
                  }}
                >
                  <Input
                    size="medium"
                    placeholder="Search a report: PV strings, grid voltage, thermal efficiency, daily yield..."
                    value={openuiQueryInput}
                    onChange={(e) => setOpenuiQueryInput(e.target.value)}
                  />
                  <Button type="submit" variant="primary" size="small" iconLeft={<Search size={14} />}>
                    Show Report
                  </Button>
                </form>

                <div className="hv-preset-row">
                  {REPORT_PRESETS.map((p) => (
                    <Button
                      key={p.id}
                      variant={activeOpenuiTopic === p.id ? "primary" : "secondary"}
                      size="extra-small"
                      onClick={() => {
                        setOpenuiQueryInput(p.label);
                        runOpenuiQuery(p.query);
                      }}
                    >
                      {p.label}
                    </Button>
                  ))}
                </div>
              </Card>

              <div className="hv-openui-canvas">
                <Renderer library={openuiLibrary} response={openuiSpec} />
              </div>
            </>
          )}

          {/* VIEW 3: ANALYTICS & YIELD */}
          {view === "analytics" && (
            <>
              <header className="hv-view-head">
                <h1>Analytics &amp; Yield</h1>
                <span className="hv-view-meta">
                  Window: {range.toUpperCase()} · {analytics?.sample_count ?? 0} samples
                </span>
              </header>

              <div className="hv-kpi-row">
                <div className="hv-kpi-cell">
                  <span className="hv-label">Integrated Energy (∫ P dt)</span>
                  <div className="hv-kpi-val">
                    {analytics ? analytics.energy.integrated_kwh.toFixed(3) : "--"} <small>kWh</small>
                  </div>
                  <span className="hv-sub-line">
                    Inverter daily: {analytics ? analytics.energy.reported_daily_kwh.toFixed(2) : "--"} kWh
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Mean Conversion Efficiency</span>
                  <div className="hv-kpi-val">
                    {analytics?.energy.mean_efficiency_pct != null
                      ? analytics.energy.mean_efficiency_pct.toFixed(2)
                      : "--"}{" "}
                    <small>%</small>
                  </div>
                  <span className="hv-sub-line">
                    {analytics?.energy.specific_yield_kwh_per_kwp != null
                      ? `Yield: ${analytics.energy.specific_yield_kwh_per_kwp} kWh/kWp · CF ${analytics.energy.capacity_factor_pct}%`
                      : "Set Array kWp in Setup for specific yield"}
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Grid Stability</span>
                  <div className="hv-kpi-val">
                    {analytics ? `±${analytics.grid_quality.max_freq_dev_hz.toFixed(3)}` : "--"}{" "}
                    <small>Hz max dev</small>
                  </div>
                  <span className="hv-sub-line">
                    Excursions ({analytics?.grid_quality.v_band_low ?? 207}–{analytics?.grid_quality.v_band_high ?? 253} V):{" "}
                    {analytics?.grid_quality.voltage_excursions ?? 0}
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Sampling Integrity</span>
                  <div className="hv-kpi-val">
                    {analytics ? analytics.sampling.coverage_pct.toFixed(1) : "--"} <small>%</small>
                  </div>
                  <span className="hv-sub-line">
                    Median Δt: {analytics?.sampling.median_interval_s ?? "--"} s · Gaps: {analytics?.sampling.gap_count ?? 0}
                  </span>
                </div>
              </div>

              <Card variant="card" width="full" className="hv-card-pad">
                <CardHeader
                  title="Electrical Summary"
                  subtitle="Min, median, average, peak, and spread across the selected window"
                />
                <Table className="hv-tnum">
                  <TableHeader>
                    <TableRow>
                      <TableHead>Signal</TableHead>
                      <TableHead align="right">Samples</TableHead>
                      <TableHead align="right">Min</TableHead>
                      <TableHead align="right">P50</TableHead>
                      <TableHead align="right">Mean</TableHead>
                      <TableHead align="right">P90</TableHead>
                      <TableHead align="right">P95</TableHead>
                      <TableHead align="right">P99</TableHead>
                      <TableHead align="right">Max</TableHead>
                      <TableHead align="right">σ</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {analytics && analytics.sample_count > 0 ? (
                      [
                        ["AC Output Power (W)", "power_w"],
                        ["DC Input Power (W)", "dc_power_w"],
                        ["Conversion Efficiency (%)", "efficiency_pct"],
                        ["Grid Voltage (V)", "grid_v"],
                        ["Grid Frequency (Hz)", "grid_hz"],
                        ["Inverter Temperature (°C)", "temp_c"],
                      ].map(([label, key]) => {
                        const d = analytics.distributions[key];
                        const f = (v: number | null | undefined) => (v == null ? "--" : v);
                        return (
                          <TableRow key={key}>
                            <TableCell><strong>{label}</strong></TableCell>
                            <TableCell align="right">{d?.count ?? 0}</TableCell>
                            <TableCell align="right">{f(d?.min)}</TableCell>
                            <TableCell align="right"><strong>{f(d?.p50)}</strong></TableCell>
                            <TableCell align="right">{f(d?.mean)}</TableCell>
                            <TableCell align="right">{f(d?.p90)}</TableCell>
                            <TableCell align="right">{f(d?.p95)}</TableCell>
                            <TableCell align="right">{f(d?.p99)}</TableCell>
                            <TableCell align="right">{f(d?.max)}</TableCell>
                            <TableCell align="right">{f(d?.std)}</TableCell>
                          </TableRow>
                        );
                      })
                    ) : (
                      <TableRow>
                        <TableCell colSpan={10} className="hv-empty">
                          Collect telemetry samples to compute distributions.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>

              <div className="hv-two-col">
                <Card variant="card" width="full" className="hv-card-pad">
                  <div className="hv-card-head-row">
                    <CardHeader
                      title="Daily Lifetime Yield"
                      subtitle={`${rollups.length} day(s) · Sum ${rollups.reduce((a, r) => a + r.energy_kwh, 0).toFixed(2)} kWh`}
                    />
                    <div className="hv-segmented" role="group" aria-label="Daily window">
                      {(["30", "365", "all"] as const).map((d) => (
                        <button
                          key={d}
                          type="button"
                          className={`hv-seg-btn${dailyDays === d ? " active" : ""}`}
                          onClick={() => setDailyDays(d)}
                        >
                          {d === "30" ? "30D" : d === "365" ? "1Y" : "ALL"}
                        </button>
                      ))}
                    </div>
                  </div>
                  {dailyChartData.length > 0 ? (
                    <BarChart
                      data={dailyChartData}
                      categoryKey="date"
                      variant="grouped"
                      condensed
                      grid
                      showYAxis
                      height={220}
                      barRadius={3}
                      customPalette={chartPalette}
                      xAxisLabel="Date"
                      yAxisLabel="kWh"
                    />
                  ) : (
                    <div className="hv-empty">No daily rollups archived yet.</div>
                  )}
                </Card>

                <Card variant="card" width="full" className="hv-card-pad">
                  <CardHeader
                    title="Sun Position & Clear-Sky Estimate"
                    subtitle="Calculated locally from your optional site coordinates"
                  />
                  {analytics?.solar_geometry.configured ? (
                    <div className="hv-kv-grid">
                      <div className="hv-kv-item">
                        <span className="hv-label">Solar Elevation</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.elevation_deg}°</div>
                      </div>
                      <div className="hv-kv-item">
                        <span className="hv-label">Solar Azimuth</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.azimuth_deg}°</div>
                      </div>
                      <div className="hv-kv-item">
                        <span className="hv-label">Clear-Sky GHI</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.clear_sky_ghi_wm2} W/m²</div>
                      </div>
                      <div className="hv-kv-item">
                        <span className="hv-label">Kasten-Young Air Mass</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.air_mass ?? "Night"}</div>
                      </div>
                      <div className="hv-kv-item">
                        <span className="hv-label">Solar Declination</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.declination_deg}°</div>
                      </div>
                      <div className="hv-kv-item">
                        <span className="hv-label">Daylight Window</span>
                        <div className="hv-kv-val">{analytics.solar_geometry.daylight_hours} hrs</div>
                      </div>
                    </div>
                  ) : (
                    <div className="hv-empty">
                      Set Latitude and Longitude in Hardware Setup to compute live solar elevation, azimuth, air mass, and theoretical clear-sky irradiance (W/m²).
                    </div>
                  )}
                </Card>
              </div>
            </>
          )}

          {/* VIEW 4: ARCHIVE & EXPORT */}
          {view === "archive" && (
            <>
              <header className="hv-view-head">
                <h1>Archive &amp; Export</h1>
                <span className="hv-view-meta">Backup, export, and restore your history</span>
              </header>

              <div className="hv-kpi-row">
                <div className="hv-kpi-cell">
                  <span className="hv-label">Storage Health</span>
                  <div className="hv-kpi-val">{archive?.integrity_ok ? "Healthy" : "Check"}</div>
                  <span className="hv-sub-line">Storage used: {archive?.db_size_kb ?? 0} KB</span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Saved Readings</span>
                  <div className="hv-kpi-val">{archive?.total_readings ?? 0}</div>
                  <span className="hv-sub-line">Demo rows: {archive?.demo_readings ?? 0}</span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Days Recorded</span>
                  <div className="hv-kpi-val">
                    {archive?.daily_rollups ?? 0} <small>days</small>
                  </div>
                  <span className="hv-sub-line">Span: {archive?.span_days ?? 0} days</span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Highest Peak Power</span>
                  <div className="hv-kpi-val">
                    {Math.round(archive?.lifetime_peak_w ?? 0)} <small>W</small>
                  </div>
                  <span className="hv-sub-line">
                    Since: {archive?.oldest_timestamp ? archive.oldest_timestamp.slice(0, 10) : "--"}
                  </span>
                </div>
              </div>

              <div className="hv-two-col">
                <Card variant="card" width="full" className="hv-card-pad">
                  <CardHeader
                    title="Export & Backup"
                    subtitle="Download spreadsheet CSV, JSON lines, or a complete backup file"
                  />

                  <div className="hv-form-grid">
                    <div className="hv-field">
                      <Label>Time Window</Label>
                      <Select value={expRange} onValueChange={setExpRange} size="sm">
                        <SelectTrigger size="sm">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="all">Full History</SelectItem>
                          <SelectItem value="1y">Last 1 Year</SelectItem>
                          <SelectItem value="30d">Last 30 Days</SelectItem>
                          <SelectItem value="7d">Last 7 Days</SelectItem>
                          <SelectItem value="24h">Last 24 Hours</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="hv-field">
                      <Label>CSV Detail</Label>
                      <Select value={expGran} onValueChange={setExpGran} size="sm">
                        <SelectTrigger size="sm">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="raw">Every Reading</SelectItem>
                          <SelectItem value="hourly">Hourly Averages</SelectItem>
                          <SelectItem value="daily">Daily Totals</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>

                  <div className="hv-actions-row">
                    <Button
                      variant="primary"
                      size="small"
                      iconLeft={<Download size={14} />}
                      onClick={() => {
                        window.location.href = `/api/export.csv?range=${encodeURIComponent(expRange)}&granularity=${encodeURIComponent(expGran)}`;
                      }}
                    >
                      Download CSV
                    </Button>
                    <Button
                      variant="secondary"
                      size="small"
                      iconLeft={<Download size={14} />}
                      onClick={() => {
                        window.location.href = `/api/export.ndjson?range=${encodeURIComponent(expRange)}`;
                      }}
                    >
                      Download NDJSON
                    </Button>
                    <Button
                      variant="secondary"
                      size="small"
                      iconLeft={<Database size={14} />}
                      onClick={() => {
                        window.location.href = "/api/backup.db";
                      }}
                    >
                      Full Backup (.db)
                    </Button>
                  </div>
                </Card>

                <Card variant="card" width="full" className="hv-card-pad">
                  <CardHeader
                    title="Import & Maintenance"
                    subtitle="Restore or merge a previous CSV or NDJSON export without duplicates"
                  />

                  <div className="hv-import-box">
                    <input ref={fileInputRef} type="file" accept=".csv,.ndjson,.jsonl" />
                    <Button variant="secondary" size="small" iconLeft={<Upload size={14} />} onClick={handleImport}>
                      Import &amp; Merge
                    </Button>
                  </div>

                  {importFeedback && (
                    <div style={{ marginTop: "0.65rem" }}>
                      <Callout variant={importFeedback.kind} description={importFeedback.msg} />
                    </div>
                  )}

                  <div className="hv-actions-row">
                    <Button variant="secondary" size="small" onClick={handleVacuum}>
                      Optimize Storage
                    </Button>
                    <Button variant="secondary" size="small" onClick={handleClearDemo}>
                      Clear Demo Data
                    </Button>
                    <Button variant="secondary" buttonType="destructive" size="small" onClick={handleClearAll}>
                      {clearAllArmed ? "Confirm Clear All?" : "Clear All Data"}
                    </Button>
                  </div>

                  {maintFeedback && (
                    <div style={{ marginTop: "0.65rem" }}>
                      <Callout variant={maintFeedback.kind} description={maintFeedback.msg} />
                    </div>
                  )}
                </Card>
              </div>

              <Card variant="card" width="full" className="hv-card-pad">
                <CardHeader title="Recent Archived Rows" subtitle="Latest 50 records in the active window" />
                <Table className="hv-tnum">
                  <TableHeader>
                    <TableRow>
                      <TableHead>Local Time</TableHead>
                      <TableHead>Mode</TableHead>
                      <TableHead align="right">AC (W)</TableHead>
                      <TableHead align="right">DC (W)</TableHead>
                      <TableHead align="right">Eff (%)</TableHead>
                      <TableHead align="right">Daily (kWh)</TableHead>
                      <TableHead align="right">Grid (V)</TableHead>
                      <TableHead align="right">Temp (°C)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {readings.length ? (
                      [...readings]
                        .reverse()
                        .slice(0, 50)
                        .map((r) => (
                          <TableRow key={`${r.id}-${r.ts_epoch}`}>
                            <TableCell className="hv-mono">{r.timestamp.replace("T", " ")}</TableCell>
                            <TableCell>
                              <Tag
                                text={r.is_simulated ? "Demo" : "Live"}
                                size="sm"
                                variant={r.is_simulated ? "info" : "success"}
                              />
                            </TableCell>
                            <TableCell align="right"><strong>{Math.round(r.summary.power_w)}</strong></TableCell>
                            <TableCell align="right">{Math.round(r.summary.dc_power_w)}</TableCell>
                            <TableCell align="right">{r.summary.efficiency_pct.toFixed(1)}</TableCell>
                            <TableCell align="right">{r.summary.daily_kwh.toFixed(2)}</TableCell>
                            <TableCell align="right">{r.summary.grid_v.toFixed(1)}</TableCell>
                            <TableCell align="right">{r.summary.temp_c.toFixed(1)}</TableCell>
                          </TableRow>
                        ))
                    ) : (
                      <TableRow>
                        <TableCell colSpan={8} className="hv-empty">
                          No archived records yet.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>
            </>
          )}

          {/* VIEW 5: REGISTER PROBE */}
          {view === "probe" && (
            <>
              <header className="hv-view-head">
                <h1>Register Probe</h1>
                <span className="hv-view-meta">Strictly read-only Modbus RTU (0x03 / 0x04) inspection</span>
              </header>

              <Card variant="card" width="full" className="hv-card-pad">
                <form className="hv-probe-bar" onSubmit={handleProbe}>
                  <div className="hv-field">
                    <Label>Function Code</Label>
                    <Select value={probeFc} onValueChange={setProbeFc} size="sm">
                      <SelectTrigger size="sm">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="0x03">0x03 Read Holding Registers</SelectItem>
                        <SelectItem value="0x04">0x04 Read Input Registers</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="hv-field">
                    <Label htmlFor="probe-start">Start Address (Hex/Dec)</Label>
                    <Input
                      id="probe-start"
                      size="small"
                      value={probeStart}
                      onChange={(e) => setProbeStart(e.target.value)}
                    />
                  </div>
                  <div className="hv-field">
                    <Label htmlFor="probe-count">Count (1–64)</Label>
                    <Input
                      id="probe-count"
                      type="number"
                      min={1}
                      max={64}
                      size="small"
                      value={probeCount}
                      onChange={(e) => setProbeCount(Number(e.target.value) || 16)}
                    />
                  </div>
                  <Button type="submit" variant="primary" size="small" disabled={probing}>
                    {probing ? "Reading..." : "Read Registers"}
                  </Button>
                </form>

                {probeFeedback && (
                  <div style={{ marginBottom: "0.85rem" }}>
                    <Callout variant={probeFeedback.kind} description={probeFeedback.msg} />
                  </div>
                )}

                <Table className="hv-tnum">
                  <TableHeader>
                    <TableRow>
                      <TableHead>Hex Addr</TableHead>
                      <TableHead align="right">Dec Addr</TableHead>
                      <TableHead>Raw Hex</TableHead>
                      <TableHead align="right">UInt16</TableHead>
                      <TableHead align="right">Int16</TableHead>
                      <TableHead align="right">÷ 10</TableHead>
                      <TableHead align="right">÷ 100</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {probeRows.length ? (
                      probeRows.map((r) => (
                        <TableRow key={r.address_dec}>
                          <TableCell className="hv-mono"><strong>{r.address_hex}</strong></TableCell>
                          <TableCell align="right" className="hv-mono">{r.address_dec}</TableCell>
                          <TableCell className="hv-mono">{r.raw_hex}</TableCell>
                          <TableCell align="right">{r.u16}</TableCell>
                          <TableCell align="right">{r.s16}</TableCell>
                          <TableCell align="right">{r.div10}</TableCell>
                          <TableCell align="right">{r.div100}</TableCell>
                        </TableRow>
                      ))
                    ) : (
                      <TableRow>
                        <TableCell colSpan={7} className="hv-empty">
                          Click Read Registers to inspect raw inverter memory.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>

              <Card variant="card" width="full" className="hv-card-pad">
                <CardHeader
                  title="Latest Solarman V5 Wire Frames"
                  subtitle="Exact hexadecimal TX and RX packets exchanged with the logger"
                />
                {poller?.last_frames.length ? (
                  poller.last_frames.map((f, i) => (
                    <div key={i} style={{ marginBottom: "0.8rem" }}>
                      <div className="hv-wire-head">
                        <span>Block {f.block} · FC {f.function_code}</span>
                        <Tag text={`${f.latency_ms} ms`} size="sm" variant="neutral" />
                      </div>
                      <CodeBlock
                        language="text"
                        codeString={`TX: ${f.request_hex}\nRX: ${f.response_hex}`}
                      />
                    </div>
                  ))
                ) : (
                  <div className="hv-empty">Poll the inverter to capture binary wire frames.</div>
                )}
              </Card>
            </>
          )}

          {/* VIEW 6: HARDWARE SETUP */}
          {view === "setup" && formCfg && (
            <>
              <header className="hv-view-head">
                <h1>Hardware Setup</h1>
                <span className="hv-view-meta">Local device settings</span>
              </header>

              <div className="hv-two-col">
                <Card variant="card" width="full" className="hv-card-pad">
                  <CardHeader
                    title="Inverter & Site Configuration"
                    subtitle="Zero credentials or telemetry leave your local network"
                  />

                  <form
                    className="hv-form-grid"
                    onSubmit={(e) => {
                      e.preventDefault();
                      handleSaveConfig(false);
                    }}
                  >
                    <div className="hv-field hv-field-full">
                      <Label htmlFor="cfg-site">Site Name</Label>
                      <Input
                        id="cfg-site"
                        size="small"
                        value={formCfg.site_name}
                        onChange={(e) => setFormCfg({ ...formCfg, site_name: e.target.value })}
                      />
                    </div>

                    <div className="hv-field hv-field-full">
                      <Label>Inverter Register Profile</Label>
                      <Select
                        value={formCfg.profile_id}
                        onValueChange={(val) => setFormCfg({ ...formCfg, profile_id: val })}
                        size="sm"
                      >
                        <SelectTrigger size="sm">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {profiles.map((p) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <span className="hv-hint">
                        {profiles.find((p) => p.id === formCfg.profile_id)?.description}
                      </span>
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-ip">Logger Local IP</Label>
                      <Input
                        id="cfg-ip"
                        size="small"
                        placeholder="e.g. 192.168.1.50"
                        value={formCfg.logger_ip}
                        onChange={(e) => setFormCfg({ ...formCfg, logger_ip: e.target.value })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-port">TCP Port</Label>
                      <Input
                        id="cfg-port"
                        type="number"
                        size="small"
                        value={formCfg.logger_port}
                        onChange={(e) => setFormCfg({ ...formCfg, logger_port: Number(e.target.value) || 8899 })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-sn">10-Digit Logger Serial</Label>
                      <Input
                        id="cfg-sn"
                        size="small"
                        placeholder="Printed on Wi-Fi stick"
                        value={formCfg.logger_serial || ""}
                        onChange={(e) =>
                          setFormCfg({
                            ...formCfg,
                            logger_serial: Number(e.target.value.replace(/\D/g, "")) || 0,
                          })
                        }
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-slave">Modbus Slave ID</Label>
                      <Input
                        id="cfg-slave"
                        type="number"
                        size="small"
                        value={formCfg.slave_id}
                        onChange={(e) => setFormCfg({ ...formCfg, slave_id: Number(e.target.value) || 1 })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-interval">Poll Interval (s)</Label>
                      <Input
                        id="cfg-interval"
                        type="number"
                        min={3}
                        max={3600}
                        size="small"
                        value={formCfg.poll_interval}
                        onChange={(e) => setFormCfg({ ...formCfg, poll_interval: Number(e.target.value) || 15 })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-timeout">TCP Timeout (s)</Label>
                      <Input
                        id="cfg-timeout"
                        type="number"
                        min={1}
                        max={30}
                        step={0.5}
                        size="small"
                        value={formCfg.timeout_seconds}
                        onChange={(e) => setFormCfg({ ...formCfg, timeout_seconds: Number(e.target.value) || 5 })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-kwp">Array Size (kWp, optional)</Label>
                      <Input
                        id="cfg-kwp"
                        type="number"
                        min={0}
                        step={0.1}
                        size="small"
                        placeholder="e.g. 8.8"
                        value={formCfg.rated_kwp || ""}
                        onChange={(e) => setFormCfg({ ...formCfg, rated_kwp: Number(e.target.value) || 0 })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label>Nominal Grid (V / Hz)</Label>
                      <div className="hv-inline-pair">
                        <Input
                          type="number"
                          size="small"
                          value={formCfg.nominal_grid_v}
                          onChange={(e) => setFormCfg({ ...formCfg, nominal_grid_v: Number(e.target.value) || 230 })}
                        />
                        <Select
                          value={String(Math.round(formCfg.nominal_grid_hz))}
                          onValueChange={(v) => setFormCfg({ ...formCfg, nominal_grid_hz: Number(v) })}
                          size="sm"
                        >
                          <SelectTrigger size="sm">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="50">50 Hz</SelectItem>
                            <SelectItem value="60">60 Hz</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-lat">Latitude (optional)</Label>
                      <Input
                        id="cfg-lat"
                        size="small"
                        placeholder="e.g. 28.6139"
                        value={String(formCfg.latitude ?? "")}
                        onChange={(e) => setFormCfg({ ...formCfg, latitude: e.target.value })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-lon">Longitude (optional)</Label>
                      <Input
                        id="cfg-lon"
                        size="small"
                        placeholder="e.g. 77.2090"
                        value={String(formCfg.longitude ?? "")}
                        onChange={(e) => setFormCfg({ ...formCfg, longitude: e.target.value })}
                      />
                    </div>

                    <div className="hv-field hv-field-full">
                      <SwitchItem
                        label="Offline Demo Mode"
                        description="Feeds realistic solar curves through the real Solarman V5 decoder. Kept separate from live records."
                        checked={formCfg.demo_mode}
                        onChange={(checked) => setFormCfg({ ...formCfg, demo_mode: checked })}
                      />
                    </div>

                    <div className="hv-actions-row hv-field-full">
                      <Button type="button" variant="secondary" size="small" onClick={handleTestTcp}>
                        Test TCP Port
                      </Button>
                      <Button type="submit" variant="secondary" size="small">
                        Save
                      </Button>
                      <Button type="button" variant="primary" size="small" onClick={() => handleSaveConfig(true)}>
                        Save &amp; Poll Now
                      </Button>
                    </div>

                    {setupFeedback && (
                      <div className="hv-field-full" style={{ marginTop: "0.35rem" }}>
                        <Callout variant={setupFeedback.kind} description={setupFeedback.msg} />
                      </div>
                    )}
                  </form>
                </Card>

                <Card variant="card" width="full" className="hv-card-pad">
                  <div className="hv-card-head-row">
                    <CardHeader
                      title="Local Network Discovery"
                      subtitle="UDP 48899 broadcast + TCP 8899 local subnet scan"
                    />
                    <Button
                      variant="primary"
                      size="small"
                      iconLeft={<Wifi size={14} />}
                      disabled={scanning}
                      onClick={handleDiscover}
                    >
                      {scanning ? "Scanning..." : "Scan LAN"}
                    </Button>
                  </div>

                  <p className="hv-hint" style={{ marginBottom: "0.85rem" }}>{scanStatus}</p>

                  <Table className="hv-tnum">
                    <TableHeader>
                      <TableRow>
                        <TableHead>IP Address</TableHead>
                        <TableHead>Serial</TableHead>
                        <TableHead>Method</TableHead>
                        <TableHead align="right">Action</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {discovered.length ? (
                        discovered.map((d) => (
                          <TableRow key={d.ip}>
                            <TableCell className="hv-mono"><strong>{d.ip}</strong></TableCell>
                            <TableCell className="hv-mono">{d.serial ?? "Manual"}</TableCell>
                            <TableCell><Tag text={d.method} size="sm" variant="neutral" /></TableCell>
                            <TableCell align="right">
                              <Button
                                variant="secondary"
                                size="extra-small"
                                onClick={() => {
                                  setFormCfg({
                                    ...formCfg,
                                    logger_ip: d.ip,
                                    logger_serial: d.serial ?? formCfg.logger_serial,
                                    demo_mode: false,
                                  });
                                  setSetupFeedback({
                                    kind: "success",
                                    msg: `Filled logger ${d.ip}. Click Save & Poll Now to connect.`,
                                  });
                                }}
                              >
                                Use
                              </Button>
                            </TableCell>
                          </TableRow>
                        ))
                      ) : (
                        <TableRow>
                          <TableCell colSpan={4} className="hv-empty">
                            No loggers discovered yet.
                          </TableCell>
                        </TableRow>
                      )}
                    </TableBody>
                  </Table>

                  <div style={{ marginTop: "1rem" }}>
                    <Callout
                      variant="info"
                      title="Air-Gapped Operation"
                      description="Once local polling succeeds on TCP port 8899, you can block outbound internet access for the logger IP in your router firewall. RayPacket continues polling locally indefinitely."
                    />
                  </div>
                </Card>
              </div>
            </>
          )}
        </main>
      </div>
    </ThemeProvider>
  );
}
