import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, afterEach } from "vitest";
import { useTaskEvents } from "./useTaskEvents";

function sseStream(chunks: string[]): Response {
  const encoder = new TextEncoder();
  return new Response(new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  }), { status: 200, headers: { "content-type": "text/event-stream" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("useTaskEvents", () => {
  it("parses backend envelopes and stops at a terminal event", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => sseStream([
      'id: 1\nevent: running\ndata: {"event":"running","payload":{"source":"snippet"}}\n\n',
      'id: 2\nevent: agent_finished\ndata: {"event":"agent_finished","payload":{"agent":"security","findings_count":1,"status":"completed"}}\n\n',
      'id: 3\nevent: completed\ndata: {"event":"completed","payload":{"conclusion":"yellow"}}\n\n',
    ])));
    const { result } = renderHook(() => useTaskEvents("t-1"));
    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.events.map((event) => event.event)).toEqual(["running", "agent_finished", "completed"]);
    expect(result.current.agentStatus.security).toBe("completed");
    expect(result.current.events[1].payload.findings_count).toBe(1);
  });

  it("records failed agents", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => sseStream([
      'id: 1\nevent: agent_finished\ndata: {"event":"agent_finished","payload":{"agent":"logic_boundary","findings_count":0,"status":"failed"}}\n\n',
      'id: 2\nevent: failed\ndata: {"event":"failed","payload":{"reason":"x"}}\n\n',
    ])));
    const { result } = renderHook(() => useTaskEvents("t-2"));
    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.agentStatus.logic_boundary).toBe("failed");
  });

  it("deduplicates replayed sequence ids", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => sseStream([
      'id: 1\nevent: running\ndata: {"payload":{}}\n\n',
      'id: 1\nevent: running\ndata: {"payload":{}}\n\n',
      'id: 2\nevent: failed\ndata: {"payload":{}}\n\n',
    ])));
    const { result } = renderHook(() => useTaskEvents("t-3"));
    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.events.map((event) => event.seq)).toEqual([1, 2]);
  });

  it("preserves the last state and reports EOF before a terminal event", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => sseStream([
      'id: 1\nevent: running\ndata: {"event":"running","payload":{}}\n\n',
    ])));
    const { result } = renderHook(() => useTaskEvents("t-disconnect"));
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.events.map((event) => event.event)).toEqual(["running"]);
  });

  it("clears expired sessions and preserves the execution URL on SSE 401", async () => {
    localStorage.setItem("review.token", "expired");
    window.history.replaceState({}, "", "/reviews/t-401/execution?from=home");
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 401 })));
    const { result } = renderHook(() => useTaskEvents("t-401"));
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(localStorage.getItem("review.token")).toBeNull();
    expect(assign).toHaveBeenCalledWith(`/login?next=${encodeURIComponent("/reviews/t-401/execution?from=home")}`);
  });

  it("retries a disconnected stream without duplicating prior events", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(sseStream(['id: 1\nevent: running\ndata: {"payload":{}}\n\n']))
      .mockResolvedValueOnce(sseStream([
        'id: 1\nevent: running\ndata: {"payload":{}}\n\n',
        'id: 2\nevent: cancelled\ndata: {"payload":{}}\n\n',
      ]));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useTaskEvents("t-retry"));
    await waitFor(() => expect(result.current.status).toBe("error"));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.events.map((event) => event.seq)).toEqual([1, 2]);
  });
});
