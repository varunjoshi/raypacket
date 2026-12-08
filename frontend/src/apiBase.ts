const STORAGE_KEY = "raypacket_server_url";

interface CapacitorGlobal {
  isNativePlatform?: () => boolean;
  getPlatform?: () => string;
}

export function isNativeApp(): boolean {
  if (typeof window === "undefined") return false;
  const cap = (window as unknown as { Capacitor?: CapacitorGlobal }).Capacitor;
  return Boolean(cap && typeof cap.isNativePlatform === "function" && cap.isNativePlatform());
}

export function getNativePlatform(): string {
  if (typeof window === "undefined") return "web";
  const cap = (window as unknown as { Capacitor?: CapacitorGlobal }).Capacitor;
  return cap && typeof cap.getPlatform === "function" ? cap.getPlatform() : "web";
}

export function normalizeServerUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return `http://${trimmed}`;
}

export function getSavedServerUrl(): string {
  try {
    return normalizeServerUrl(localStorage.getItem(STORAGE_KEY) || "");
  } catch {
    return "";
  }
}

export function saveServerUrl(url: string): string {
  const normalized = normalizeServerUrl(url);
  try {
    if (normalized) localStorage.setItem(STORAGE_KEY, normalized);
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
  return normalized;
}

export function apiUrl(path: string): string {
  const base = getSavedServerUrl();
  if (!base) return path;
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}
