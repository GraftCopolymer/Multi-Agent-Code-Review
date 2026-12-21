import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiGet, apiPost, apiText, setToken } from "./client";

function mockFetch(status: number, body: unknown, contentType = "application/json") {
  const raw = contentType.includes("json") && body !== null ? JSON.stringify(body) : String(body);
  const fetchMock = vi.fn(async () =>
    new Response(body === null ? null : raw, {
      status,
      headers: { "content-type": contentType },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

beforeEach(() => {
  setToken("token-1");
});

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

describe("api client", () => {
  it("attaches bearer token and serializes query", async () => {
    const fetchMock = mockFetch(200, { ok: true });
    const result = await apiGet("/api/tasks", { limit: 50, verdict: undefined, q: "支 付" });

    expect(result).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/tasks?limit=50&q=%E6%94%AF+%E4%BB%98");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
    expect(init.method).toBe("GET");
  });

  it("notifies the app when the session token changes", () => {
    const listener = vi.fn();
    window.addEventListener("review:token-changed", listener);
    setToken("new-token");
    expect(listener).toHaveBeenCalledOnce();
    setToken(null);
    window.removeEventListener("review:token-changed", listener);
  });

  it("posts json body with content type", async () => {
    const fetchMock = mockFetch(200, { task_id: "t1" });
    await apiPost("/api/quick-reviews", { snippet: "A = 1" });

    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(init.body).toBe(JSON.stringify({ snippet: "A = 1" }));
  });

  it("posts multipart form data without replacing its content type", async () => {
    const fetchMock = mockFetch(200, { upload_id: "upload-1", filename: "main.py" });
    const formData = new FormData();
    formData.append("file", new File(["print('ok')"], "main.py", { type: "text/x-python" }));
    await apiPost("/api/uploads", formData, { project_id: "p1" });

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/uploads?project_id=p1");
    expect(init.body).toBe(formData);
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
    expect((init.headers as Record<string, string>)?.["Content-Type"]).toBeUndefined();
  });

  it("normalizes backend errors to ApiError with detail", async () => {
    mockFetch(404, { detail: "评审结果尚未生成" });

    await expect(apiGet("/api/reviews/none/result")).rejects.toMatchObject({
      status: 404,
      detail: "评审结果尚未生成",
      name: "ApiError",
    });
    await expect(apiGet("/api/reviews/none/result")).rejects.toBeInstanceOf(ApiError);
  });

  it("clears token and redirects to login with next on 401", async () => {
    window.history.pushState({}, "", "/home");
    mockFetch(401, { detail: "未登录或会话已过期" });
    const assign = vi.fn();
    Object.defineProperty(window, "location", {
      value: { ...window.location, assign },
      writable: true,
    });

    await expect(apiGet("/api/tasks")).rejects.toBeInstanceOf(ApiError);

    expect(localStorage.getItem("review.token")).toBeNull();
    expect(assign).toHaveBeenCalledWith(`/login?next=${encodeURIComponent("/home")}`);
  });

  it("apiText returns raw body text", async () => {
    mockFetch(200, "# 报告内容", "text/markdown");
    const text = await apiText("/api/reviews/id/report.md");
    expect(text).toBe("# 报告内容");
  });
});
