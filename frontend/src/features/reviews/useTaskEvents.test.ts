import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, afterEach } from "vitest";
import { useTaskEvents } from "./useTaskEvents";

function sseStream(chunks: string[]): Response {
  const encoder = new TextEncoder();
  let sent = 0;
  return new Response(
    new ReadableStream({
      pull(controller) {
        if (sent < chunks.length) {
          controller.enqueue(encoder.encode(chunks[sent]));
          sent += 1;
        }
      },
    }),
    { status: 200, headers: { "content-type": "text/event-stream" } },
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useTaskEvents", () => {
  it("parses sse events and stops at terminal event", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        sseStream([
          'id: 1\nevent: running\ndata: {"source":"snippet"}\n\n',
          'id: 2\nevent: agent_finished\ndata: {"event":"agent_finished","payload":{"agent":"security","findings_count":1,"status":"completed"}}\n\n',
          'id: 3\nevent: completed\ndata: {"conclusion":"yellow","findings":1}\n\n',
        ]),
      ),
    );

    const { result } = renderHook(() => useTaskEvents("t-1"));

    await waitFor(() => {
      expect(result.current.status).toBe("done");
    });
    expect(result.current.events.map((event) => event.event)).toEqual([
      "running",
      "agent_finished",
      "completed",
    ]);
    expect(result.current.agentStatus.security).toBe("completed");
  });

  it("records agent status from agent_finished payloads", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        sseStream([
          'id: 1\nevent: agent_finished\ndata: {"event":"agent_finished","payload":{"agent":"logic_boundary","findings_count":2,"status":"failed"}}\n\n',
          'id: 2\nevent: failed\ndata: {"reason":"x"}\n\n',
        ]),
      ),
    );

    const { result } = renderHook(() => useTaskEvents("t-2"));

    await waitFor(() => {
      expect(result.current.status).toBe("done");
    });
    expect(result.current.agentStatus.logic_boundary).toBe("failed");
  });

  it("deduplicates events with the same sequence id", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        sseStream([
          'id: 1\nevent: running\ndata: {"event":"running","payload":{"state":"running"}}\n\n',
          'id: 1\nevent: running\ndata: {"event":"running","payload":{"state":"running"}}\n\n',
          'id: 2\nevent: failed\ndata: {"event":"failed","payload":{}}\n\n',
        ]),
      ),
    );

    const { result } = renderHook(() => useTaskEvents("t-4"));
    await waitFor(() => expect(result.current.status).toBe("done"));
    expect(result.current.events.map((event) => event.seq)).toEqual([1, 2]);
  });

  it("surfaces stream errors with retry", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new Error("boom"))
      .mockImplementationOnce(async () => sseStream(['id: 1\nevent: failed\ndata: {}\n\n']));
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useTaskEvents("t-3"));

    await waitFor(() => {
      expect(result.current.status).toBe("error");
    });
    result.current.retry();

    await waitFor(() => {
      expect(result.current.status).toBe("done");
    });
  });
});
