const TOKEN_KEY = "review.token";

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

export function setToken(token: string | null): void {
  if (token === null) {
    localStorage.removeItem(TOKEN_KEY);
  } else {
    localStorage.setItem(TOKEN_KEY, token);
  }
  window.dispatchEvent(new Event("review:token-changed"));
}

export interface QueryParams {
  [key: string]: string | number | boolean | undefined;
}

function buildUrl(path: string, query?: QueryParams): string {
  if (!query) {
    return path;
  }
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `${path}?${encoded}` : path;
}

function buildHeaders(body: BodyInit | undefined): Record<string, string> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined && !(typeof FormData !== "undefined" && body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

function serializeBody(body: unknown): BodyInit | undefined {
  if (body === undefined) {
    return undefined;
  }
  if (typeof FormData !== "undefined" && body instanceof FormData) {
    return body;
  }
  return JSON.stringify(body);
}

export function handleUnauthorized(): never {
  setToken(null);
  const next = encodeURIComponent(
    `${window.location.pathname}${window.location.search}`,
  );
  window.location.assign(`/login?next=${next}`);
  throw new ApiError(401, "未登录或会话已过期");
}

async function request<T>(
  path: string,
  init: { method: string; body?: BodyInit; query?: QueryParams; plain?: boolean },
): Promise<T> {
  const response = await fetch(buildUrl(path, init.query), {
    method: init.method,
    headers: buildHeaders(init.body),
    body: init.body,
  });
  if (response.status === 401) {
    handleUnauthorized();
  }
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        detail = payload.detail;
      }
    } catch {
      // 非 JSON 错误体保留默认文案
    }
    throw new ApiError(response.status, detail);
  }
  const contentType = response.headers.get("content-type") ?? "";
  if (init.plain || !contentType.includes("application/json")) {
    return (await response.text()) as T;
  }
  return (await response.json()) as T;
}

export async function apiGet<T>(
  path: string,
  query?: QueryParams,
): Promise<T> {
  return request<T>(path, { method: "GET", query });
}

export async function apiPost<T>(
  path: string,
  body?: unknown,
  query?: QueryParams,
): Promise<T> {
  return request<T>(path, {
    method: "POST",
    body: serializeBody(body),
    query,
  });
}

export async function apiPut<T>(
  path: string,
  body?: unknown,
  query?: QueryParams,
): Promise<T> {
  return request<T>(path, {
    method: "PUT",
    body: serializeBody(body),
    query,
  });
}

export async function apiPatch<T>(
  path: string,
  body?: unknown,
  query?: QueryParams,
): Promise<T> {
  return request<T>(path, {
    method: "PATCH",
    body: serializeBody(body),
    query,
  });
}

export async function apiDelete<T>(
  path: string,
  query?: QueryParams,
): Promise<T> {
  return request<T>(path, { method: "DELETE", query });
}

export async function apiText(path: string, query?: QueryParams): Promise<string> {
  return request<string>(path, { method: "GET", query, plain: true });
}
