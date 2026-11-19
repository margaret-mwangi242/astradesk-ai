import { useEffect, useRef, useState } from "react";
import { getToken } from "./api";

export interface LiveEvent { type: string; conversation_id?: string }
export type LiveStatus = "connecting" | "live" | "offline";

const EVENT_NAME = "astradesk:live";

/**
 * Open the workspace event stream (fetch streaming so the token stays in a header)
 * and re-broadcast each event as a window CustomEvent. Reconnects with backoff.
 */
export function useLiveStream(workspaceId: string | undefined): LiveStatus {
  const [status, setStatus] = useState<LiveStatus>("connecting");

  useEffect(() => {
    if (!workspaceId) return;
    let stopped = false;
    let controller: AbortController | null = null;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function connect() {
      if (stopped) return;
      controller = new AbortController();
      setStatus(attempt === 0 ? "connecting" : "offline");
      try {
        const res = await fetch(`/api/workspaces/${workspaceId}/events`, {
          headers: { Authorization: `Bearer ${getToken() ?? ""}`, Accept: "text/event-stream" },
          signal: controller.signal,
        });
        if (res.status === 401 || res.status === 404) { setStatus("offline"); return; } // don't hammer
        if (!res.ok || !res.body) throw new Error(`stream ${res.status}`);
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += value;
          let idx;
          while ((idx = buffer.indexOf("\n\n")) >= 0) {
            const block = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            let name = "message";
            let data = "";
            for (const line of block.split("\n")) {
              if (line.startsWith("event: ")) name = line.slice(7);
              else if (line.startsWith("data: ")) data += line.slice(6);
            }
            if (!data) continue; // heartbeat comment
            if (name === "ready") {
              attempt = 0; setStatus("live");
              // Anything may have changed while disconnected: ask views to refresh.
              window.dispatchEvent(new CustomEvent<LiveEvent>(EVENT_NAME, { detail: { type: "resync" } }));
              continue;
            }
            if (name === "revoked") { stopped = true; setStatus("offline"); return; }
            if (name === "reconnect") continue;
            try { window.dispatchEvent(new CustomEvent<LiveEvent>(EVENT_NAME, { detail: JSON.parse(data) })); }
            catch { /* ignore malformed */ }
          }
        }
      } catch {
        if (stopped) return;
      }
      if (stopped) return;
      attempt += 1;
      setStatus(attempt > 1 ? "offline" : "connecting");
      const delay = Math.min(30000, 1000 * 2 ** Math.min(attempt - 1, 5)) * (0.75 + Math.random() * 0.5);
      timer = setTimeout(connect, attempt === 1 ? 500 : delay);
    }

    connect();
    return () => { stopped = true; controller?.abort(); if (timer) clearTimeout(timer); };
  }, [workspaceId]);

  return status;
}

/** Run `handler` for live events (debounced so bursts trigger one refresh). */
export function useLiveEvent(handler: (e: LiveEvent) => void, debounceMs = 250) {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let pending: LiveEvent[] = [];
    const onEvent = (ev: Event) => {
      pending.push((ev as CustomEvent<LiveEvent>).detail);
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        const batch = pending; pending = [];
        // Deliver each distinct event once.
        const seen = new Set<string>();
        for (const e of batch) {
          const k = `${e.type}|${e.conversation_id ?? ""}`;
          if (!seen.has(k)) { seen.add(k); ref.current(e); }
        }
      }, debounceMs);
    };
    window.addEventListener(EVENT_NAME, onEvent);
    return () => { window.removeEventListener(EVENT_NAME, onEvent); if (timer) clearTimeout(timer); };
  }, [debounceMs]);
}
