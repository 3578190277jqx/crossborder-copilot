/**
 * Thin fetch wrapper around the real backend REST API.
 * No mock data, no fake fallbacks: every call hits /api/v1 and surfaces real failures.
 */

const TOKEN_KEY = "cb_access_token";
const BASE = "/api/v1";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

type Query = Record<string, string | number | boolean | undefined | null>;

function buildUrl(path: string, query?: Query): string {
  const url = `${BASE}${path.startsWith("/") ? path : `/${path}`}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

async function parseError(res: Response): Promise<ApiError> {
  let detail = `${res.status} ${res.statusText}`;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
    else if (body?.detail) detail = JSON.stringify(body.detail);
    else if (typeof body?.message === "string") detail = body.message;
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, detail);
}

export async function request<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    query?: Query;
    formData?: FormData;
    raw?: boolean;
  } = {},
): Promise<T> {
  const { method = "GET", body, query, formData, raw } = options;
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let payload: BodyInit | undefined;
  if (formData) {
    payload = formData;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  const res = await fetch(buildUrl(path, query), { method, headers, body: payload });

  if (res.status === 401) {
    clearToken();
    throw new ApiError(401, "登录状态已失效，请重新登录");
  }
  if (!res.ok) throw await parseError(res);
  if (raw) return (await res.blob()) as unknown as T;
  if (res.status === 204) return undefined as unknown as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Download a file endpoint (CSV / Markdown exports) with auth header, then trigger browser save. */
export async function download(path: string, filename: string): Promise<void> {
  const blob = await request<Blob>(path, { raw: true });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>(path, { query }),
  post: <T>(path: string, body?: unknown, query?: Query) => request<T>(path, { method: "POST", body, query }),
  put: <T>(path: string, body?: unknown) => request<T>(path, { method: "PUT", body }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, { method: "PATCH", body }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
  upload: <T>(path: string, formData: FormData) => request<T>(path, { method: "POST", formData }),
};

/** SSE stream helper used by the Agent workbench for live node/tool events. */
export function openSse(path: string, onEvent: (event: string, data: unknown) => void): () => void {
  const token = getToken();
  const url = buildUrl(path);
  const controller = new AbortController();

  void (async () => {
    try {
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        onEvent("error", { message: `SSE 连接失败：HTTP ${res.status} ${res.statusText}` });
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        // sse_starlette uses CRLF (\r\n); accept both LF and CRLF frames.
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          let eventName = "message";
          const dataLines: string[] = [];
          for (const rawLine of frame.split(/\r?\n/)) {
            const line = rawLine.trim();
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          if (dataLines.length === 0) continue;
          const payload = dataLines.join("\n");
          try {
            onEvent(eventName, JSON.parse(payload));
          } catch {
            onEvent(eventName, payload);
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") onEvent("error", { message: String(err) });
    }
  })();

  return () => controller.abort();
}
