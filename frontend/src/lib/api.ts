export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Throws with the backend's `detail` message when the response is not ok. */
export async function ensureOk(res: Response): Promise<Response> {
  if (res.ok) return res;
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  return (await ensureOk(res)).json();
}

/** Events sent by the backend's `sse_response` (backend/app/streaming.py). */
export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "error"; message: string }
  | { type: "done" }
  | { type: string; [key: string]: unknown };

/** POSTs to a streaming endpoint and yields each Server-Sent Event as it arrives. */
export async function* streamEvents(
  path: string,
  init: RequestInit,
): AsyncGenerator<StreamEvent> {
  const res = await ensureOk(await fetch(`${API_URL}${path}`, { method: "POST", ...init }));
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop()!; // the last part may be incomplete
    for (const part of parts) {
      if (part.startsWith("data: ")) yield JSON.parse(part.slice(6));
    }
  }
}

export type Health = {
  status: string;
  supabase: boolean;
  anthropic: boolean;
  langfuse: boolean;
  model: string;
};

export const api = {
  health: () => request<Health>("/api/health"),
  chat: (message: string, images: File[], signal: AbortSignal) => {
    const body = new FormData();
    body.append("message", message);
    images.forEach((image) => body.append("images", image));
    return streamEvents("/api/chat", { body, signal });
  },
};
