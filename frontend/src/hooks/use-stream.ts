"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { StreamEvent } from "@/lib/api";

/**
 * Collects a streamed reply. Pass `start` any function that returns events,
 * for example `start((signal) => api.chat(message, images, signal))`.
 * Events other than token/error/done go to `onEvent`.
 */
export function useStream(onEvent?: (event: StreamEvent) => void) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const controller = useRef<AbortController | null>(null);

  const stop = useCallback(() => controller.current?.abort(), []);
  useEffect(() => stop, [stop]); // abort if the component unmounts mid-stream

  const start = useCallback(
    async (open: (signal: AbortSignal) => AsyncIterable<StreamEvent>) => {
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      setText("");
      setError(null);
      setIsStreaming(true);
      try {
        for await (const event of open(current.signal)) {
          if (event.type === "token") setText((t) => t + (event.text as string));
          else if (event.type === "error") setError(event.message as string);
          else if (event.type !== "done") onEvent?.(event);
        }
      } catch (e) {
        if (!current.signal.aborted) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (controller.current === current) setIsStreaming(false);
      }
    },
    [onEvent],
  );

  return { text, error, isStreaming, start, stop };
}
