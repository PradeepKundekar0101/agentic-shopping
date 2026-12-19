export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;
const AUTH: Record<string, string> = API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : {};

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
    headers: { "Content-Type": "application/json", ...AUTH, ...init?.headers },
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
  const res = await ensureOk(
    await fetch(`${API_URL}${path}`, {
      method: "POST",
      ...init,
      headers: { ...AUTH, ...init.headers },
    }),
  );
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
  database: boolean;
  anthropic: boolean;
  langfuse: boolean;
  model: string;
};

export type Line = {
  product_id: string;
  product_name: string;
  brand_name: string | null;
  frame_shape: string | null;
  frame_type: string | null;
  frame_color: string | null;
  frame_size: string | null;
  image_url: string | null;
  frame_price: number;
  lens_id: string | null;
  lens_name: string | null;
  lens_price: number;
  warehouse_id: string;
  eta_days: number | null;
  offer_id: string | null;
  discount: number;
  total: number;
  reasons: Record<string, string>;
};

export type CartOption = { cart_id: string; line: Line; rank: number };
export type RuleResult = { rule: string; passed: boolean; detail: string };

export type Step = {
  type: "step";
  step: string;
  status: "ok" | "fail" | "skip";
  summary: string;
  data: unknown;
  ms: number;
};

export type Outcome =
  | { type: "clarify"; question: string }
  | {
      type: "cart";
      options: CartOption[];
      gate: { passed: boolean; rules: RuleResult[] };
      tier: string;
      requires_confirmation: boolean;
      coupon_notes: string[];
    }
  | { type: "no_cart"; reason: string; relaxations: string[]; eliminated: Record<string, number> };

export type TraceInfo = {
  type: "trace";
  request_id: string;
  trace_id: string | null;
  trace_url: string | null;
  latency_ms: number;
  cost_inr: number;
  model_calls: {
    name: string;
    model: string;
    why: string;
    input_tokens: number;
    output_tokens: number;
    cost_inr: number;
    ms: number;
  }[];
  fallbacks: string[];
  injection_flags: string[];
};

export type ConfirmResult = {
  status: "placed" | "already_placed" | "out_of_stock" | "review" | "blocked";
  order_id?: string;
  message: string;
  policy: { decision: string; tier: string; checks: { check: string; passed: boolean; detail: string }[] };
  next_best?: { cart_id: string; line: Line };
};

export type ReviewItem = {
  id: number;
  tier: string;
  action: { action?: string; cart_id?: string };
  reasons: { check: string; passed: boolean; detail: string }[];
  status: string;
  created_at: string;
  request_id: string | null;
};

const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  health: () => request<Health>("/api/health"),
  chat: (message: string, sessionId: string | null, signal: AbortSignal) =>
    streamEvents("/v1/chat", {
      body: JSON.stringify({ message, session_id: sessionId ?? undefined }),
      headers: { "Content-Type": "application/json" },
      signal,
    }),
  confirm: (cartId: string, idempotencyKey: string) =>
    request<ConfirmResult>(
      `/v1/cart/${encodeURIComponent(cartId)}/confirm`,
      json({ idempotency_key: idempotencyKey }),
    ),
  reviewQueue: () => request<ReviewItem[]>("/v1/review-queue"),
  decide: (id: number, decision: "approve" | "reject") =>
    request<unknown>(`/v1/review-queue/${id}/decide`, json({ decision })),
  feedback: (requestId: string, value: 1 | -1) =>
    request<{ ok: boolean }>("/v1/feedback", json({ request_id: requestId, value })),
};
