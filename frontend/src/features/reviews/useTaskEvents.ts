import { createParser } from "eventsource-parser";
import { useCallback, useEffect, useRef, useState } from "react";
import { getToken, handleUnauthorized } from "../../api/client";

const TERMINAL_EVENTS = ["completed", "partial", "failed", "cancelled"];

export interface TaskEvent {
  seq: number;
  event: string;
  payload: Record<string, unknown>;
}

export interface TaskEventState {
  events: TaskEvent[];
  status: "connecting" | "open" | "done" | "error";
  agentStatus: Record<string, string>;
  retry: () => void;
}

interface StreamMessage {
  seq: number;
  event: string;
  payload: Record<string, unknown>;
}

/** 任务执行事件流：fetch 流式读取 SSE，终态后关闭；出错可重试。 */
export function useTaskEvents(taskId: string): TaskEventState {
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [status, setStatus] = useState<TaskEventState["status"]>("connecting");
  const [agentStatus, setAgentStatus] = useState<Record<string, string>>({});
  const [attempt, setAttempt] = useState(0);
  const seenSeq = useRef(new Set<number>());
  const activeTask = useRef(taskId);

  const retry = useCallback(() => {
    setAttempt((current) => current + 1);
  }, []);

  useEffect(() => {
    if (activeTask.current !== taskId) {
      activeTask.current = taskId;
      seenSeq.current.clear();
      setEvents([]);
      setAgentStatus({});
    }
    const controller = new AbortController();
    let cancelled = false;
    let terminal = false;
    async function stream() {
      setStatus("connecting");
      try {
        const token = getToken();
        const response = await fetch(`/api/reviews/${taskId}/events`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          signal: controller.signal,
        });
        if (cancelled) return;
        if (response.status === 401) handleUnauthorized();
        if (!response.ok || !response.body) {
          throw new Error(`SSE ${response.status}`);
        }
        setStatus("open");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        const parser = createParser({
          onEvent(message) {
            if (cancelled || terminal) return;
            try {
              const messageData = JSON.parse(message.data) as Record<string, unknown>;
              const payload =
                messageData.payload && typeof messageData.payload === "object"
                  ? (messageData.payload as Record<string, unknown>)
                  : messageData;
              const seq = Number(message.id);
              if (Number.isFinite(seq) && seenSeq.current.has(seq)) {
                return;
              }
              if (Number.isFinite(seq)) {
                seenSeq.current.add(seq);
              }
              const record: StreamMessage = {
                seq,
                event: message.event && message.event !== "message"
                  ? message.event
                  : String(messageData.event ?? ""),
                payload,
              };
              setEvents((current) => [...current, record]);
              if (record.event === "agent_finished") {
                const agent = String(payload.agent ?? "");
                const state = String(payload.status ?? "");
                if (agent && state) {
                  setAgentStatus((current) => ({ ...current, [agent]: state }));
                }
              }
              if (TERMINAL_EVENTS.includes(record.event)) {
                terminal = true;
              }
            } catch {
              // 单条消息损坏不影响后续
            }
          },
        });
        while (!terminal && !cancelled) {
          const { done, value } = await reader.read();
          if (done || cancelled) break;
          parser.feed(decoder.decode(value, { stream: true }));
        }
        if (terminal) await reader.cancel();
        if (!cancelled) setStatus(terminal ? "done" : "error");
      } catch {
        if (!cancelled) setStatus(terminal ? "done" : "error");
      }
    }
    void stream();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [taskId, attempt]);

  return { events, status, agentStatus, retry };
}
