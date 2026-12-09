import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Cpu,
  Database,
  Download,
  FileText,
  Moon,
  Play,
  RefreshCw,
  Settings,
  Square,
  Sun,
  Terminal,
  Upload,
  Wifi,
} from "lucide-react";
import {
  Button,
  Callout,
  Card,
  CardHeader,
  CodeBlock,
  IconButton,
  Input,
  Label,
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
} from "@openuidev/react-ui";
import { apiUrl, getNativePlatform, getSavedServerUrl, isNativeApp, normalizeServerUrl, saveServerUrl } from "./apiBase";
import { InteractiveChart } from "./components/InteractiveChart";
import { PowerFlowDiagram } from "./components/PowerFlowDiagram";
import { raypacketDarkTheme, raypacketLightTheme } from "./theme";
import type {
  DailyResponse,
  DevicesResponse,
  DiscoveredDevice,
  HelioConfig,
  HistoryResponse,
  ProbeRegisterRow,
  ReportResponse,
  StatusResponse,
} from "./types";

type ViewId = "overview" | "reports" | "devices" | "analytics" | "archive" | "probe" | "setup";
type ReportMode = "day" | "month" | "year" | "total" | "custom";
type ParamKey = "solar" | "consumption" | "feed_in" | "purchase";

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok && data?.error) {
    throw new Error(String(data.error));
  }
  return data as T;
}

function shortTime(iso?: string | null): string {
  if (!iso) return "--";
  const parts = iso.split("T");
  return parts[1] ? parts[1].slice(0, 8) : iso;
}

function todayIso(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function daysAgoIso(days: number): string {
  const d = new Date(Date.now() - days * 86400_000);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export default function App() {
  const nativeApp = isNativeApp();
  const [serverUrl, setServerUrl] = useState<string>(() => getSavedServerUrl());
  const [serverInput, setServerInput] = useState<string>(() => getSavedServerUrl() || "http://192.168.1.50:8080");
  const [showServerConnect, setShowServerConnect] = useState<boolean>(() => nativeApp && !getSavedServerUrl());
  const [serverConnecting, setServerConnecting] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  const [theme, setTheme] = useState<"light" | "dark">(() =>
    localStorage.getItem("raypacket_theme") === "dark" ? "dark" : "light"
  );
  const [view, setView] = useState<ViewId>("overview");
  const [range, setRange] = useState<"1h" | "6h" | "24h" | "7d">("24h");
  const [granularity, setGranularity] = useState<"raw" | "5m" | "1h">("raw");
  const [dailyDays, setDailyDays] = useState<"30" | "365" | "all">("30");
  const [groupFilter, setGroupFilter] = useState<string>("all");
  const [chartMode, setChartMode] = useState<"power" | "voltage">("power");

  // Flexible Report state (Day / Month / Year / Total / Custom cycle + 4 parameters)
  const [reportMode, setReportMode] = useState<ReportMode>("day");
  const [reportDate, setReportDate] = useState<string>(todayIso);
  const [customFrom, setCustomFrom] = useState<string>(() => daysAgoIso(29));
  const [customTo, setCustomTo] = useState<string>(todayIso);
  const [selectedParams, setSelectedParams] = useState<Record<ParamKey, boolean>>({
    solar: true,
    consumption: true,
    feed_in: false,
    purchase: false,
  });

  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [historyData, setHistoryData] = useState<HistoryResponse | null>(null);
  const [dailyData, setDailyData] = useState<DailyResponse | null>(null);
  const [reportData, setReportData] = useState<ReportResponse | null>(null);
  const [devicesData, setDevicesData] = useState<DevicesResponse | null>(null);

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
  const [detecting, setDetecting] = useState(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-hv-theme", theme);
    localStorage.setItem("raypacket_theme", theme);
  }, [theme]);

  const refreshAll = useCallback(
    async (syncForm = false) => {
      try {
        const repParams = new URLSearchParams({ mode: reportMode });
        if (reportMode === "custom") {
          repParams.set("from", customFrom);
          repParams.set("to", customTo);
        } else if (reportMode !== "total") {
          repParams.set("date", reportDate);
        }

        const [st, hist, daily, rep, devs] = await Promise.all([
          api<StatusResponse>("/api/status"),
          api<HistoryResponse>(
            `/api/history?range=${encodeURIComponent(range)}&granularity=${encodeURIComponent(granularity)}`
          ),
          api<DailyResponse>(`/api/daily?days=${encodeURIComponent(dailyDays)}`),
          api<ReportResponse>(`/api/report?${repParams.toString()}`),
          api<DevicesResponse>("/api/devices"),
        ]);
        setStatus(st);
        setHistoryData(hist);
        setDailyData(daily);
        setReportData(rep);
        setDevicesData(devs);
        if (syncForm || !formCfg) {
          setFormCfg(st.config);
        }
      } catch (err) {
        console.error("RayPacket refresh error:", err);
      }
    },
    [range, granularity, dailyDays, reportMode, reportDate, customFrom, customTo, formCfg]
  );

  useEffect(() => {
    if (showServerConnect) return;
    refreshAll(false);
    const id = window.setInterval(() => refreshAll(false), 5000);
    return () => window.clearInterval(id);
  }, [refreshAll, showServerConnect]);

  async function handleConnectServer(ev: React.FormEvent) {
    ev.preventDefault();
    const target = normalizeServerUrl(serverInput);
    if (!target) {
      setServerError("Enter your RayPacket server URL (for example http://192.168.1.50:8080).");
      return;
    }
    setServerConnecting(true);
    setServerError(null);
    try {
      const res = await fetch(`${target}/api/health`, { method: "GET" });
      if (!res.ok) throw new Error(`Server returned HTTP ${res.status}.`);
      const health = (await res.json()) as { app?: string; version?: string };
      if (health.app !== "RayPacket") {
        throw new Error("Host responded, but it is not a RayPacket server.");
      }
      const saved = saveServerUrl(target);
      setServerUrl(saved);
      setShowServerConnect(false);
      await refreshAll(true);
    } catch (err) {
      setServerError(
        `Could not reach ${target}. Make sure your phone is on the same Wi-Fi and RayPacket is running. (${(err as Error).message})`
      );
    } finally {
      setServerConnecting(false);
    }
  }

  const cfg = status?.config;
  const poller = status?.poller;
  const latest = status?.latest;
  const archive = status?.archive;
  const operation = status?.operation;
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

  const paramDefs: { key: ParamKey; label: string; color: string }[] = useMemo(
    () => [
      { key: "solar", label: "Solar Power", color: theme === "dark" ? "#f59e0b" : "#c2410c" },
      { key: "consumption", label: "Consumption Power", color: theme === "dark" ? "#60a5fa" : "#1d4ed8" },
      { key: "feed_in", label: "Feed-in Power", color: theme === "dark" ? "#2dd4bf" : "#0f766e" },
      { key: "purchase", label: "Purchasing Power", color: theme === "dark" ? "#f87171" : "#b91c1c" },
    ],
    [theme]
  );

  const activeParams = useMemo(() => paramDefs.filter((p) => selectedParams[p.key]), [paramDefs, selectedParams]);

  const reportChartData = useMemo(() => {
    const pts = reportData?.series ?? [];
    if (!pts.length || !activeParams.length) return [];
    return pts.map((pt) => {
      const row: Record<string, string | number> = { period: pt.label };
      for (const p of activeParams) {
        row[p.label] = pt[p.key];
      }
      return row;
    });
  }, [reportData, activeParams]);

  const powerChartData = useMemo(() => {
    const step = Math.max(1, Math.floor(readings.length / 72));
    return readings
      .filter((_, idx) => idx % step === 0 || idx === readings.length - 1)
      .map((r) => ({
        time: range === "7d" ? `${r.date_local.slice(5)} ${shortTime(r.timestamp).slice(0, 5)}` : shortTime(r.timestamp).slice(0, 5),
        "Solar Output (W)": Math.round(r.summary.power_w || 0),
        "Consumption (W)": Math.round(r.summary.load_w || 0),
      }));
  }, [readings, range]);

  const voltageChartData = useMemo(() => {
    const step = Math.max(1, Math.floor(readings.length / 72));
    return readings
      .filter((_, idx) => idx % step === 0 || idx === readings.length - 1)
      .map((r) => ({
        time: range === "7d" ? `${r.date_local.slice(5)} ${shortTime(r.timestamp).slice(0, 5)}` : shortTime(r.timestamp).slice(0, 5),
        "Grid Voltage (V)": Number((r.summary.grid_v || 0).toFixed(1)),
      }));
  }, [readings, range]);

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

  function toggleParam(key: ParamKey) {
    setSelectedParams((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      // Ensure at least one parameter stays enabled
      if (!Object.values(next).some(Boolean)) return prev;
      return next;
    });
  }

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
        if (res.ok) setSetupFeedback({ kind: "success", msg: "Settings saved and inverter polled successfully." });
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
      setSetupFeedback({ kind: "danger", msg: "Enter a Device Local IP address first." });
      return;
    }
    setSetupFeedback({ kind: "info", msg: `Testing TCP ${formCfg.logger_ip}:${formCfg.logger_port}...` });
    try {
      const res = await api<{ reachable: boolean; latency_ms: number | null; error: string | null }>(
        "/api/test-connection",
        {
          method: "POST",
          body: JSON.stringify({
            transport: formCfg.transport,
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

  async function handleDetectProfile() {
    if (!formCfg) return;
    setDetecting(true);
    setSetupFeedback({ kind: "info", msg: "Probing read-only signature registers to identify inverter..." });
    try {
      const res = await api<{
        ok: boolean;
        matched_profile_id: string;
        matched_profile_name: string;
        confidence: string;
        inverter_sn: string;
        reason: string;
      }>("/api/detect-profile", {
        method: "POST",
        body: JSON.stringify({
          transport: formCfg.transport,
          logger_ip: formCfg.logger_ip,
          logger_port: formCfg.logger_port,
          logger_serial: formCfg.logger_serial,
          slave_id: formCfg.slave_id,
          timeout_seconds: formCfg.timeout_seconds,
        }),
      });
      setFormCfg({
        ...formCfg,
        profile_id: res.matched_profile_id,
        inverter_sn: res.inverter_sn || formCfg.inverter_sn,
      });
      const snNote = res.inverter_sn ? ` Inverter SN: ${res.inverter_sn}.` : "";
      setSetupFeedback({
        kind: res.confidence === "low" ? "info" : "success",
        msg: `Matched ${res.matched_profile_name} (${res.confidence} confidence).${snNote} ${res.reason}`,
      });
    } catch (err) {
      setSetupFeedback({ kind: "danger", msg: (err as Error).message });
    } finally {
      setDetecting(false);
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
    setMaintFeedback({ kind: "success", msg: `Storage optimized: ${res.before_kb} KB -> ${res.after_kb} KB.` });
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
    setMaintFeedback({ kind: "success", msg: `Cleared ${res.deleted} saved row(s).` });
    await refreshAll(false);
  }

  const navItems: { id: ViewId; label: string; shortLabel: string; icon: React.ReactNode }[] = [
    { id: "overview", label: "Overview", shortLabel: "Home", icon: <Activity size={16} /> },
    { id: "reports", label: "Reports", shortLabel: "Reports", icon: <FileText size={16} /> },
    { id: "devices", label: "Devices", shortLabel: "Devices", icon: <Cpu size={16} /> },
    { id: "analytics", label: "Analytics", shortLabel: "Analytics", icon: <BarChart3 size={16} /> },
    { id: "archive", label: "Archive & Export", shortLabel: "Archive", icon: <Database size={16} /> },
    { id: "probe", label: "Register Probe", shortLabel: "Probe", icon: <Terminal size={16} /> },
    { id: "setup", label: "Hardware Setup", shortLabel: "Setup", icon: <Settings size={16} /> },
  ];

  const chartPalette = theme === "dark" ? ["#f59e0b", "#60a5fa"] : ["#c2410c", "#1d4ed8"];
  const voltPalette = theme === "dark" ? ["#2dd4bf"] : ["#0f766e"];
  const hasMeter = Boolean(latest?.summary.has_meter);

  const co2Display = useMemo(() => {
    const kg = operation?.co2_reduction_kg ?? 0;
    if (kg >= 1000) return { val: (kg / 1000).toFixed(2), unit: "tons" };
    return { val: kg.toFixed(1), unit: "kg" };
  }, [operation]);

  if (showServerConnect) {
    return (
      <ThemeProvider mode={theme} lightTheme={raypacketLightTheme} darkTheme={raypacketDarkTheme}>
        <div className="hv-connect-shell">
          <Card variant="card" width="full" className="hv-connect-card">
            <div className="hv-connect-head">
              <img src="/logo.png" alt="RayPacket" className="hv-connect-logo" />
              <div>
                <h1 className="hv-connect-title">RayPacket</h1>
                <p className="hv-hint">
                  Connect your {getNativePlatform() === "ios" ? "iOS" : "Android"} companion app to your local RayPacket server.
                </p>
              </div>
            </div>

            <form className="hv-connect-form" onSubmit={handleConnectServer}>
              <div className="hv-field">
                <Label htmlFor="rp-server-url">Local RayPacket Server URL</Label>
                <Input
                  id="rp-server-url"
                  size="small"
                  placeholder="http://192.168.1.50:8080"
                  value={serverInput}
                  onChange={(e) => setServerInput(e.target.value)}
                />
                <span className="hv-hint">
                  Run <code>python app.py</code> or Docker on your home PC or Raspberry Pi, then enter its LAN IP and port.
                </span>
              </div>

              {serverError && <Callout variant="danger" description={serverError} />}

              <div className="hv-actions-row">
                <Button type="submit" variant="primary" size="small" disabled={serverConnecting} style={{ width: "100%" }}>
                  {serverConnecting ? "Testing Connection..." : "Test & Connect"}
                </Button>
                {serverUrl && (
                  <Button
                    type="button"
                    variant="secondary"
                    size="small"
                    style={{ width: "100%" }}
                    onClick={() => setShowServerConnect(false)}
                  >
                    Cancel
                  </Button>
                )}
              </div>
            </form>
          </Card>
        </div>
      </ThemeProvider>
    );
  }

  return (
    <ThemeProvider mode={theme} lightTheme={raypacketLightTheme} darkTheme={raypacketDarkTheme}>
      <div className="hv-shell">
        <aside className="hv-rail" aria-label="Primary navigation">
          <div>
            <div className="hv-rail-head">
              <span className="hv-brand-mark">
                <img src="/logo.png" alt="RayPacket" className="hv-brand-logo" />
              </span>
              <div className="hv-brand-meta">
                <span className="hv-brand-name">{cfg?.site_name || "RayPacket"}</span>
                <span className="hv-brand-ver">v{status?.version || "1.1.0"} · Local</span>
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
                <span>{archive?.total_readings ?? 0} readings</span>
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
              {nativeApp && (
                <Button
                  variant="secondary"
                  size="small"
                  iconLeft={<Wifi size={13} />}
                  style={{ width: "100%" }}
                  onClick={() => {
                    setServerInput(serverUrl || "http://192.168.1.50:8080");
                    setServerError(null);
                    setShowServerConnect(true);
                  }}
                >
                  Change Server
                </Button>
              )}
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
                    Open Hardware Setup to discover your Solarman V5 logger on LAN, or launch Demo Mode with sample multi-month solar curves.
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

          {/* VIEW 1: OVERVIEW (POWER FLOW + DAILY COUNTERS + OPERATION STATS) */}
          {view === "overview" && (
            <>
              <header className="hv-view-head">
                <h1>Overview</h1>
                <span className="hv-view-meta">
                  {latest
                    ? `${latest.is_simulated ? "Demo Mode" : "Local LAN"} · Updated ${shortTime(latest.timestamp)}`
                    : "Awaiting telemetry samples"}
                </span>
              </header>

              <div className="hv-overview-top">
                <div className="hv-flow-panel">
                  <PowerFlowDiagram summary={latest?.summary ?? null} />
                </div>

                <div className="hv-daily-grid" aria-label="Daily energy counters">
                  <div className="hv-inst-cell">
                    <span className="hv-label">Daily Production</span>
                    <div className="hv-cell-readout">
                      <span style={{ color: "var(--hv-accent)" }}>
                        {latest ? latest.summary.daily_kwh.toFixed(2) : "--"}
                      </span>
                      <span className="hv-cell-unit">kWh</span>
                    </div>
                    <span className="hv-sub-line">
                      PV1 {latest ? Math.round(latest.summary.pv1_w) : "--"} W · PV2{" "}
                      {latest ? Math.round(latest.summary.pv2_w) : "--"} W
                    </span>
                  </div>

                  <div className="hv-inst-cell">
                    <span className="hv-label">Daily Purchase</span>
                    <div className="hv-cell-readout">
                      <span style={{ color: hasMeter ? "var(--hv-buy)" : "var(--hv-muted)" }}>
                        {!latest ? "--" : hasMeter ? latest.summary.daily_purchase_kwh.toFixed(2) : "--"}
                      </span>
                      <span className="hv-cell-unit">kWh</span>
                    </div>
                    <span className="hv-sub-line">
                      {!latest ? "Grid import" : hasMeter ? "Imported from grid" : "Requires CT meter"}
                    </span>
                  </div>

                  <div className="hv-inst-cell">
                    <span className="hv-label">Daily Feed-in</span>
                    <div className="hv-cell-readout">
                      <span style={{ color: "var(--hv-ok)" }}>
                        {!latest
                          ? "--"
                          : hasMeter
                          ? latest.summary.daily_feed_in_kwh.toFixed(2)
                          : latest.summary.daily_kwh.toFixed(2)}
                      </span>
                      <span className="hv-cell-unit">kWh</span>
                    </div>
                    <span className="hv-sub-line">
                      {!latest ? "Grid export" : hasMeter ? "Exported to grid" : "Gross AC output"}
                    </span>
                  </div>

                  <div className="hv-inst-cell">
                    <span className="hv-label">Daily Consumption</span>
                    <div className="hv-cell-readout">
                      <span style={{ color: hasMeter ? "var(--hv-load)" : "var(--hv-muted)" }}>
                        {!latest ? "--" : hasMeter ? latest.summary.daily_consumption_kwh.toFixed(2) : "--"}
                      </span>
                      <span className="hv-cell-unit">kWh</span>
                    </div>
                    <span className="hv-sub-line">
                      {!latest ? "Home load" : hasMeter ? "Total site load" : "Requires CT meter"}
                    </span>
                  </div>
                </div>
              </div>

              {/* Operation & Environmental Statistics */}
              <div className="hv-kpi-row" aria-label="Operation statistics">
                <div className="hv-kpi-cell">
                  <span className="hv-label">Running Days</span>
                  <div className="hv-kpi-val">
                    {operation?.running_days ?? 0} <small>days</small>
                  </div>
                  <span className="hv-sub-line">
                    {operation?.first_recorded_date ? `First record: ${operation.first_recorded_date}` : "Active days logged"}
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Total Production</span>
                  <div className="hv-kpi-val">
                    {operation ? operation.total_production_mwh.toFixed(3) : "0.000"} <small>MWh</small>
                  </div>
                  <span className="hv-sub-line">
                    {operation ? `${operation.total_production_kwh.toLocaleString()} kWh lifetime` : "--"}
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">CO2 Reduction</span>
                  <div className="hv-kpi-val">
                    {co2Display.val} <small>{co2Display.unit}</small>
                  </div>
                  <span className="hv-sub-line">
                    Factor: {operation?.co2_factor_kg_per_kwh ?? 0.71} kg CO2/kWh
                  </span>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Equivalent Trees Planted</span>
                  <div className="hv-kpi-val">
                    {operation ? Math.round(operation.trees_planted).toLocaleString() : "0"} <small>trees</small>
                  </div>
                  <span className="hv-sub-line">Estimated annual CO2 offset</span>
                </div>
              </div>

              {/* PV String Split + Live Power Trace */}
              <Card variant="card" width="full" className="hv-card-pad">
                <div className="hv-card-head-row">
                  <CardHeader
                    title={chartMode === "power" ? "Solar & Consumption Power" : "Grid Voltage"}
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

                {pvSplitData && (
                  <div>
                    <div className="hv-string-meta">
                      <span>
                        PV1: {Math.round(latest?.summary.pv1_w ?? 0)} W ({(latest?.summary.pv1_v ?? 0).toFixed(1)} V /{" "}
                        {(latest?.summary.pv1_a ?? 0).toFixed(2)} A)
                      </span>
                      <span>
                        PV2: {Math.round(latest?.summary.pv2_w ?? 0)} W ({(latest?.summary.pv2_v ?? 0).toFixed(1)} V /{" "}
                        {(latest?.summary.pv2_a ?? 0).toFixed(2)} A)
                      </span>
                    </div>
                    <SingleStackedBar
                      data={pvSplitData}
                      categoryKey="string"
                      dataKey="watts"
                      customPalette={chartPalette}
                      legend={false}
                    />
                  </div>
                )}

                {readings.length >= 2 ? (
                  chartMode === "power" ? (
                    <InteractiveChart
                      data={powerChartData}
                      categoryKey="time"
                      type="area"
                      height={265}
                      series={[
                        { key: "Solar Output (W)", label: "Solar Output", color: chartPalette[0] },
                        { key: "Consumption (W)", label: "Consumption", color: chartPalette[1] },
                      ]}
                      xAxisLabel="Local Time"
                      yAxisLabel="Watts (W)"
                      unit="W"
                    />
                  ) : (
                    <InteractiveChart
                      data={voltageChartData}
                      categoryKey="time"
                      type="line"
                      smooth={false}
                      height={265}
                      series={[{ key: "Grid Voltage (V)", label: "Grid Voltage", color: voltPalette[0] }]}
                      xAxisLabel="Local Time"
                      yAxisLabel="Volts (V)"
                      unit="V"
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
                          No readings in this category yet.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>
            </>
          )}

          {/* VIEW 2: REPORTS (DAY / MONTH / YEAR / TOTAL / CUSTOM + 4 PARAMETER FILTERS) */}
          {view === "reports" && (
            <>
              <header className="hv-view-head">
                <h1>Reports</h1>
                <span className="hv-view-meta">
                  {reportData ? `${reportData.period_label} · Unit: ${reportData.unit}` : "Select period and parameters"}
                </span>
              </header>

              <Card variant="card" width="full" className="hv-card-pad">
                <div className="hv-report-controls">
                  <div className="hv-report-row">
                    <div className="hv-segmented" role="group" aria-label="Report period">
                      {(
                        [
                          ["day", "Day"],
                          ["month", "Month"],
                          ["year", "Year"],
                          ["total", "Total"],
                          ["custom", "Custom Cycle"],
                        ] as const
                      ).map(([m, label]) => (
                        <button
                          key={m}
                          type="button"
                          className={`hv-seg-btn${reportMode === m ? " active" : ""}`}
                          onClick={() => setReportMode(m)}
                        >
                          {label}
                        </button>
                      ))}
                    </div>

                    <div className="hv-date-range">
                      {reportMode === "day" && (
                        <input
                          type="date"
                          className="hv-date-input"
                          aria-label="Report date"
                          value={reportDate}
                          onChange={(e) => setReportDate(e.target.value)}
                        />
                      )}
                      {reportMode === "month" && (
                        <input
                          type="month"
                          className="hv-date-input"
                          aria-label="Report month"
                          value={reportDate.slice(0, 7)}
                          onChange={(e) => setReportDate(`${e.target.value}-01`)}
                        />
                      )}
                      {reportMode === "year" && (
                        <input
                          type="number"
                          min={2010}
                          max={2099}
                          className="hv-date-input"
                          aria-label="Report year"
                          style={{ width: 92 }}
                          value={reportDate.slice(0, 4)}
                          onChange={(e) => setReportDate(`${e.target.value}-01-01`)}
                        />
                      )}
                      {reportMode === "custom" && (
                        <>
                          <span className="hv-hint">From</span>
                          <input
                            type="date"
                            className="hv-date-input"
                            aria-label="Cycle start date"
                            value={customFrom}
                            onChange={(e) => setCustomFrom(e.target.value)}
                          />
                          <span className="hv-hint">to</span>
                          <input
                            type="date"
                            className="hv-date-input"
                            aria-label="Cycle end date"
                            value={customTo}
                            onChange={(e) => setCustomTo(e.target.value)}
                          />
                        </>
                      )}
                    </div>
                  </div>

                  <div className="hv-param-group" role="group" aria-label="Power parameters">
                    {paramDefs.map((p) => {
                      const checked = selectedParams[p.key];
                      return (
                        <label
                          key={p.key}
                          className={`hv-param-chip${checked ? " checked" : ""}`}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleParam(p.key)}
                            style={{ margin: 0, accentColor: p.color }}
                          />
                          <span className="hv-param-swatch" style={{ background: p.color }} />
                          <span>{p.label}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              </Card>

              <Card variant="card" width="full" className="hv-card-pad">
                <CardHeader
                  title={`Energy & Power Graph (${reportData?.period_label ?? ""})`}
                  subtitle={activeParams.map((p) => p.label).join(" · ")}
                />
                {reportChartData.length > 0 ? (
                  <InteractiveChart
                    data={reportChartData}
                    categoryKey="period"
                    type={reportData?.chart_type === "area" ? "area" : "bar"}
                    height={295}
                    series={activeParams.map((p) => ({
                      key: p.label,
                      label: p.label,
                      color: p.color,
                    }))}
                    xAxisLabel={reportData?.chart_type === "area" ? "Time" : "Period"}
                    yAxisLabel={reportData?.unit ?? "kWh"}
                    unit={reportData?.unit ?? "kWh"}
                  />
                ) : (
                  <div className="hv-empty">
                    No data recorded for this period. Try switching to another date or launch Demo Mode.
                  </div>
                )}
              </Card>

              {/* Selected Period Totals */}
              <div className="hv-kpi-row" aria-label="Period energy totals">
                <div className="hv-kpi-cell">
                  <span className="hv-label">Period Production</span>
                  <div className="hv-kpi-val">
                    {(reportData?.totals.production_kwh ?? 0).toFixed(2)} <small>kWh</small>
                  </div>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Period Consumption</span>
                  <div className="hv-kpi-val">
                    {(reportData?.totals.consumption_kwh ?? 0).toFixed(2)} <small>kWh</small>
                  </div>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Period Feed-in</span>
                  <div className="hv-kpi-val">
                    {(reportData?.totals.feed_in_kwh ?? 0).toFixed(2)} <small>kWh</small>
                  </div>
                </div>
                <div className="hv-kpi-cell">
                  <span className="hv-label">Period Purchase</span>
                  <div className="hv-kpi-val">
                    {(reportData?.totals.purchase_kwh ?? 0).toFixed(2)} <small>kWh</small>
                  </div>
                </div>
              </div>

              {/* Operation Statistics */}
              <Card variant="card" width="full" className="hv-card-pad">
                <CardHeader title="Operation Statistics" subtitle="Lifetime generation and environmental impact" />
                <div className="hv-kpi-row">
                  <div className="hv-kpi-cell">
                    <span className="hv-label">Running Days</span>
                    <div className="hv-kpi-val">
                      {operation?.running_days ?? 0} <small>days</small>
                    </div>
                  </div>
                  <div className="hv-kpi-cell">
                    <span className="hv-label">Total Production</span>
                    <div className="hv-kpi-val">
                      {operation ? operation.total_production_mwh.toFixed(3) : "0.000"} <small>MWh</small>
                    </div>
                  </div>
                  <div className="hv-kpi-cell">
                    <span className="hv-label">CO2 Reduction</span>
                    <div className="hv-kpi-val">
                      {co2Display.val} <small>{co2Display.unit}</small>
                    </div>
                  </div>
                  <div className="hv-kpi-cell">
                    <span className="hv-label">Equivalent Trees Planted</span>
                    <div className="hv-kpi-val">
                      {operation ? Math.round(operation.trees_planted).toLocaleString() : "0"} <small>trees</small>
                    </div>
                  </div>
                </div>
              </Card>
            </>
          )}

          {/* VIEW 3: DEVICES (INVERTER & LOGGER WITH SERIAL NUMBERS) */}
          {view === "devices" && (
            <>
              <header className="hv-view-head">
                <h1>Devices</h1>
                <span className="hv-view-meta">Inverter and Wi-Fi data logger hardware</span>
              </header>

              <div className="hv-two-col">
                <Card variant="card" width="full" className="hv-card-pad">
                  <div className="hv-card-head-row">
                    <CardHeader
                      title={devicesData?.inverter.name || "Solar Inverter"}
                      subtitle={devicesData?.inverter.brand || "Inverter"}
                    />
                    <Tag
                      text={devicesData?.inverter.state || "Offline"}
                      size="sm"
                      variant={devicesData?.inverter.state === "Normal" ? "success" : "neutral"}
                    />
                  </div>

                  <div className="hv-device-list">
                    <div className="hv-device-row">
                      <span>Inverter Serial Number (SN)</span>
                      <strong className="hv-mono">{devicesData?.inverter.serial_number || "Not set"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Profile</span>
                      <strong className="hv-mono">{devicesData?.inverter.profile_id || "--"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Modbus Slave ID</span>
                      <strong className="hv-mono">{devicesData?.inverter.slave_id ?? 1}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Rated Array Capacity</span>
                      <strong>
                        {devicesData?.inverter.rated_kwp ? `${devicesData.inverter.rated_kwp} kWp` : "Not set"}
                      </strong>
                    </div>
                    <div className="hv-device-row">
                      <span>CT / Consumption Meter</span>
                      <strong>{devicesData?.inverter.supports_meter ? "Available" : "Production only"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Live Output / Temperature</span>
                      <strong>
                        {Math.round(devicesData?.inverter.power_w ?? 0)} W · {(devicesData?.inverter.temp_c ?? 0).toFixed(1)} °C
                      </strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Lifetime Production</span>
                      <strong>{(devicesData?.inverter.total_production_mwh ?? 0).toFixed(3)} MWh</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Running Days</span>
                      <strong>{devicesData?.inverter.running_days ?? 0} days</strong>
                    </div>
                  </div>
                </Card>

                <Card variant="card" width="full" className="hv-card-pad">
                  <div className="hv-card-head-row">
                    <CardHeader
                      title={devicesData?.logger.type || "Wi-Fi Logger"}
                      subtitle="Local network telemetry bridge"
                    />
                    <Tag text={statusLabel} size="sm" variant={statusTagVariant} />
                  </div>

                  <div className="hv-device-list">
                    <div className="hv-device-row">
                      <span>Logger Serial Number (SN)</span>
                      <strong className="hv-mono">{devicesData?.logger.serial_number || "Not set"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Local IP Address</span>
                      <strong className="hv-mono">{devicesData?.logger.ip || "Not configured"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>TCP Port</span>
                      <strong className="hv-mono">{devicesData?.logger.port ?? 8899}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Protocol</span>
                      <strong>{devicesData?.logger.protocol || "Solarman V5 (Read-Only)"}</strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Response Latency</span>
                      <strong className="hv-mono">
                        {devicesData?.logger.latency_ms != null ? `${devicesData.logger.latency_ms} ms` : "--"}
                      </strong>
                    </div>
                    <div className="hv-device-row">
                      <span>Last Successful Poll</span>
                      <strong className="hv-mono">{shortTime(devicesData?.logger.last_poll_at)}</strong>
                    </div>
                  </div>

                  <div className="hv-actions-row">
                    <Button variant="secondary" size="small" onClick={() => setView("setup")}>
                      Edit Device Settings
                    </Button>
                    <Button variant="primary" size="small" onClick={handlePollOnce} disabled={busyPoll}>
                      {busyPoll ? "Polling..." : "Poll Now"}
                    </Button>
                  </div>
                </Card>
              </div>
            </>
          )}

          {/* VIEW 4: ANALYTICS */}
          {view === "analytics" && (
            <>
              <header className="hv-view-head">
                <h1>Analytics</h1>
                <span className="hv-view-meta">
                  Window: {range.toUpperCase()} · {analytics?.sample_count ?? 0} readings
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
                  <span className="hv-label">Data Coverage</span>
                  <div className="hv-kpi-val">
                    {analytics ? analytics.sampling.coverage_pct.toFixed(1) : "--"} <small>%</small>
                  </div>
                  <span className="hv-sub-line">
                    Median interval: {analytics?.sampling.median_interval_s ?? "--"} s · Gaps: {analytics?.sampling.gap_count ?? 0}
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
                      <TableHead>Metric</TableHead>
                      <TableHead align="right">Readings</TableHead>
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
                          Collect readings to compute electrical statistics.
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
                      title="Daily Yield"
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
                    <InteractiveChart
                      data={dailyChartData}
                      categoryKey="date"
                      type="bar"
                      height={230}
                      series={[{ key: "Yield (kWh)", label: "Daily Yield", color: chartPalette[0] }]}
                      xAxisLabel="Date"
                      yAxisLabel="kWh"
                      unit="kWh"
                    />
                  ) : (
                    <div className="hv-empty">No daily totals recorded yet.</div>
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
                        <span className="hv-label">Air Mass</span>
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

          {/* VIEW 5: ARCHIVE & EXPORT */}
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
                        window.location.href = apiUrl(
                          `/api/export.csv?range=${encodeURIComponent(expRange)}&granularity=${encodeURIComponent(expGran)}`
                        );
                      }}
                    >
                      Download CSV
                    </Button>
                    <Button
                      variant="secondary"
                      size="small"
                      iconLeft={<Download size={14} />}
                      onClick={() => {
                        window.location.href = apiUrl(`/api/export.ndjson?range=${encodeURIComponent(expRange)}`);
                      }}
                    >
                      Download NDJSON
                    </Button>
                    <Button
                      variant="secondary"
                      size="small"
                      iconLeft={<Database size={14} />}
                      onClick={() => {
                        window.location.href = apiUrl("/api/backup.db");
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
                <CardHeader title="Recent Saved Readings" subtitle="Latest 50 records in the active window" />
                <Table className="hv-tnum">
                  <TableHeader>
                    <TableRow>
                      <TableHead>Local Time</TableHead>
                      <TableHead>Mode</TableHead>
                      <TableHead align="right">Solar (W)</TableHead>
                      <TableHead align="right">Load (W)</TableHead>
                      <TableHead align="right">Feed-in (W)</TableHead>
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
                            <TableCell align="right">{Math.round(r.summary.load_w)}</TableCell>
                            <TableCell align="right">{Math.round(r.summary.feed_in_w)}</TableCell>
                            <TableCell align="right">{r.summary.daily_kwh.toFixed(2)}</TableCell>
                            <TableCell align="right">{r.summary.grid_v.toFixed(1)}</TableCell>
                            <TableCell align="right">{r.summary.temp_c.toFixed(1)}</TableCell>
                          </TableRow>
                        ))
                    ) : (
                      <TableRow>
                        <TableCell colSpan={8} className="hv-empty">
                          No saved readings yet.
                        </TableCell>
                      </TableRow>
                    )}
                  </TableBody>
                </Table>
              </Card>
            </>
          )}

          {/* VIEW 6: REGISTER PROBE */}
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

          {/* VIEW 7: HARDWARE SETUP */}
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
                      <Label>Local Transport Protocol</Label>
                      <Select
                        value={formCfg.transport || "solarman_v5"}
                        onValueChange={(val) => {
                          const nextTr = val as HelioConfig["transport"];
                          const curPort = formCfg.logger_port;
                          let nextPort = curPort;
                          if (nextTr === "solarman_v5" && curPort === 502) nextPort = 8899;
                          if (nextTr !== "solarman_v5" && curPort === 8899) nextPort = 502;
                          setFormCfg({ ...formCfg, transport: nextTr, logger_port: nextPort });
                        }}
                        size="sm"
                      >
                        <SelectTrigger size="sm">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="solarman_v5">Solarman V5 (Wi-Fi Stick, TCP 8899)</SelectItem>
                          <SelectItem value="modbus_tcp">Modbus TCP (Direct Gateway, TCP 502)</SelectItem>
                          <SelectItem value="modbus_rtu_tcp">Modbus RTU over TCP (RS485 Bridge, e.g. Waveshare / EW11)</SelectItem>
                        </SelectContent>
                      </Select>
                      <span className="hv-hint">
                        All transports strictly enforce read-only Modbus function codes 0x03 and 0x04.
                      </span>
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
                      <Label htmlFor="cfg-ip">
                        {formCfg.transport === "solarman_v5" ? "Logger Local IP" : "Gateway / Inverter IP"}
                      </Label>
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
                      <Label htmlFor="cfg-sn">
                        {formCfg.transport === "solarman_v5"
                          ? "10-Digit Logger Serial (SN)"
                          : "Logger Serial (Not Required)"}
                      </Label>
                      <Input
                        id="cfg-sn"
                        size="small"
                        placeholder={
                          formCfg.transport === "solarman_v5"
                            ? "Printed on Wi-Fi stick"
                            : "Not required for Modbus TCP / RTU"
                        }
                        disabled={formCfg.transport !== "solarman_v5"}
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
                      <Label htmlFor="cfg-inv-sn">Inverter Serial Number (Auto-Read)</Label>
                      <Input
                        id="cfg-inv-sn"
                        size="small"
                        placeholder="Auto-detected or printed on inverter"
                        value={formCfg.inverter_sn || ""}
                        onChange={(e) => setFormCfg({ ...formCfg, inverter_sn: e.target.value })}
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
                      <Label htmlFor="cfg-install">Install Date (Running Days)</Label>
                      <Input
                        id="cfg-install"
                        type="date"
                        size="small"
                        value={formCfg.install_date || ""}
                        onChange={(e) => setFormCfg({ ...formCfg, install_date: e.target.value })}
                      />
                    </div>

                    <div className="hv-field">
                      <Label htmlFor="cfg-co2">CO2 Factor (kg / kWh)</Label>
                      <Input
                        id="cfg-co2"
                        type="number"
                        min={0.01}
                        max={2}
                        step={0.01}
                        size="small"
                        value={formCfg.co2_factor_kg_per_kwh}
                        onChange={(e) =>
                          setFormCfg({ ...formCfg, co2_factor_kg_per_kwh: Number(e.target.value) || 0.71 })
                        }
                      />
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
                      <Button
                        type="button"
                        variant="secondary"
                        size="small"
                        disabled={detecting}
                        onClick={handleDetectProfile}
                      >
                        {detecting ? "Detecting..." : "Auto-Detect Inverter"}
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
                      subtitle="UDP 48899 (WIFIKIT + HF-A11) broadcast + TCP 8899 subnet scan"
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

        <nav className="hv-mobile-nav" aria-label="Primary navigation">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={view === item.id}
              className={`hv-mobile-nav-btn${view === item.id ? " active" : ""}`}
              onClick={() => setView(item.id)}
            >
              <span className="hv-mobile-nav-icon">{item.icon}</span>
              <span className="hv-mobile-nav-label">{item.shortLabel}</span>
            </button>
          ))}
        </nav>
      </div>
    </ThemeProvider>
  );
}
