// Thin typed client for the QuantForge Terminal API.
const TOKEN_KEY = "qf_token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(t: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, t);
  } catch {
    /* storage unavailable - token kept for this session only */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = getToken();
  if (t) headers.Authorization = `Bearer ${t}`;
  const r = await fetch(path, { ...init, headers: { ...headers, ...(init?.headers as Record<string, string>) } });
  if (!r.ok) throw new ApiError(r.status, `${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

export const api = {
  get: <T,>(p: string) => request<T>(p),
  post: <T,>(p: string, body?: unknown) => request<T>(p, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
};

export type Json = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

export function connectWs(onMessage: (topic: string, data: Json) => void): () => void {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const t = getToken();
  let ws: WebSocket | null = null;
  let closed = false;
  let retry = 1000;
  const open = () => {
    ws = new WebSocket(`${proto}://${location.host}/ws${t ? `?token=${encodeURIComponent(t)}` : ""}`);
    ws.onmessage = (e) => {
      try {
        const m = JSON.parse(e.data);
        onMessage(m.topic, m.data);
      } catch {
        /* ignore malformed */
      }
    };
    ws.onopen = () => (retry = 1000);
    ws.onclose = () => {
      if (!closed) setTimeout(open, (retry = Math.min(retry * 2, 30000)));
    };
  };
  open();
  return () => {
    closed = true;
    ws?.close();
  };
}
