import { getToken, setToken } from "@/lib/auth";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

function auth(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Throws with the backend's `detail` message when the response is not ok. */
export async function ensureOk(res: Response): Promise<Response> {
  if (res.ok) return res;
  if (res.status === 401 && getToken()) setToken(null); // expired or revoked: back to the login page
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...auth(),
      ...init?.headers,
    },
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
export async function* streamEvents(path: string, init: RequestInit): AsyncGenerator<StreamEvent> {
  const res = await ensureOk(
    await fetch(`${API_URL}${path}`, {
      method: "POST",
      ...init,
      headers: { ...auth(), ...init.headers },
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

/** One tool call the agent made: a skill, or a query against Postgres, Neo4j, Qdrant or Claude. */
export type ToolCall = {
  kind: "skill" | "sql" | "graph" | "vector" | "llm" | "rules";
  name: string;
  status: "ok" | "fail";
  ms: number;
  calls: ToolCall[];
  description?: string;
  query?: string;
  params?: string[];
  rows?: number;
  output?: string;
  error?: string;
  model?: string;
  why?: string;
  prompt?: string;
  input_tokens?: number;
  output_tokens?: number;
  cost_inr?: number;
};

export type Step = {
  type: "step";
  step: string;
  status: "ok" | "fail" | "skip";
  summary: string;
  data: unknown;
  ms: number;
  calls?: ToolCall[]; // turns stored before tool calls were recorded have none
};

export type Outcome =
  | { type: "clarify"; question: string; choices: string[] }
  | {
      type: "cart";
      options: CartOption[];
      gate: { passed: boolean; rules: RuleResult[] };
      tier: string;
      requires_confirmation: boolean;
      coupon_notes: string[];
      /** The shopper asked in chat to buy this cart: open its confirmation (never places it by itself). */
      confirm_cart_id?: string | null;
      /** Ways to narrow picks made from the face alone. */
      choices?: string[];
    }
  | {
      type: "no_cart";
      reason: string;
      relaxations: string[];
      eliminated: Record<string, number>;
    };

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
  /** warning: the guard model thinks it may not match the request; the shopper can still order it. */
  /** need_address: no complete delivery address yet; late: the address's city misses the asked-for date. */
  status: "placed" | "already_placed" | "out_of_stock" | "review" | "blocked" | "warning" | "need_address" | "late";
  delivery?: DeliveryAddress & { eta_days: number };
  order_id?: string;
  message: string;
  policy: {
    decision: string;
    tier: string;
    checks: { check: string; passed: boolean; detail: string }[];
  };
  next_best?: { cart_id: string; line: Line };
};

export type AuthResult = { token: string; user: { id: string; email: string } };

/** A catalog row, for the details drawer. Measurements are in millimetres. */
export type Product = {
  product_id: string;
  product_name: string;
  brand_name: string | null;
  model_name: string | null;
  collection_group: string | null;
  product_gender: string | null;
  frame_shape: string | null;
  frame_type: string | null;
  frame_material: string | null;
  temple_material: string | null;
  frame_color: string | null;
  frame_size: string | null;
  image_url: string | null;
  side_image_url: string | null;
  catalog_lens_width_mm: number | null;
  catalog_bridge_mm: number | null;
  catalog_temple_length_mm: number | null;
  catalog_frame_width_mm: number | null;
};

export type SessionSummary = {
  session_id: string;
  title: string;
  updated_at: string;
};

/** A stored turn: `result` holds what the stream sent (outcome, message, options, gate, ...). */
export type StoredTurn = {
  request_id: string;
  text: string;
  outcome: "cart" | "no_valid_cart" | "clarify" | "error" | null;
  result: {
    message?: string;
    options?: CartOption[];
    gate?: { passed: boolean; rules: RuleResult[] };
    coupon_notes?: string[];
    reason?: string;
    relaxations?: string[];
    eliminated?: Record<string, number>;
    error?: string;
    choices?: string[];
    image?: string; // the shopper's face photo with its mesh, sent with this turn
    steps?: Step[];
    latency_ms?: number;
  } | null;
};

/** A Langfuse trace of one agent turn, as listed by the backend. Cost is in USD, as Langfuse reports it. */
export type TraceSummary = {
  trace_id: string;
  name: string;
  session_id: string | null;
  request_id: string | null;
  start_time: string;
  latency_ms: number | null;
  level: string;
  input: string | null;
  outcome: string | null;
  message: string | null;
  cost_usd: number;
  tokens: number;
  model_calls: number;
};

export type Observation = {
  id: string;
  parent_id: string | null;
  name: string;
  type: string;
  start_time: string;
  offset_ms: number | null;
  latency_ms: number | null;
  level: string;
  status_message: string | null;
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  input: string | null;
  output: string | null;
};

export type TraceDetail = {
  trace_id: string;
  name: string;
  session_id: string | null;
  start_time: string;
  latency_ms: number | null;
  url: string | null;
  scores: { name: string; value: number | string; data_type: string; comment: string | null }[];
  observations: Observation[];
};

/** A catalog row in the shop grid. Price is the frame alone; lenses, offers and stock come with a cart. */
export type CatalogProduct = {
  product_id: string;
  product_name: string;
  brand_name: string | null;
  classification: "eyeframe" | "sunglasses";
  product_gender: string | null;
  frame_shape: string | null;
  frame_type: string | null;
  frame_color: string | null;
  frame_size: string | null;
  image_url: string | null;
  frame_price: number;
};

/** The conversation's current filters, as the agent parsed them (backend Constraints). */
export type Filters = {
  classification: "eyeframe" | "sunglasses" | null;
  shapes: string[];
  colors: string[];
  frame_types: string[];
  brands: string[];
  gender: "Men" | "Women" | null;
  face: string | null;
  max_total: number | null;
  avoid_shapes: string[];
  avoid_colors: string[];
  avoid_frame_types: string[];
  style_query: string | null;
};

export type CatalogPage = {
  total: number;
  products: CatalogProduct[];
  ranked_by: string | null;
  sizes: string[];
  constraints: Filters;
  /** What the filter bar offers, from the catalog's own vocabulary. */
  options: { shapes: string[]; colors: string[]; frame_types: string[] };
};

/** Where an order goes. The profile holds it; the assistant can fill it from what the shopper types. */
export type DeliveryAddress = { full_name: string; phone: string; line: string; city: string; pincode: string };
export type Profile = { [K in keyof DeliveryAddress]: string | null } & {
  email: string | null;
  source: "shopper" | "assistant" | null; // who last changed it
  updated_at: string | null;
  cities: string[]; // the cities we deliver to
};

/** The shopper's slice of the Neo4j context graph. Node ids are "<Label>:<id or name>". */
export type GraphNode = { id: string; kind: string; props: Record<string, unknown> };
export type GraphEdge = { source: string; target: string; type: string; props: Record<string, unknown> };
export type KnowledgeGraph = { me: string; nodes: GraphNode[]; edges: GraphEdge[] };

/** The filter bar's fields: the ones the assistant also fills from chat. */
export type BarFilters = Pick<Filters, "classification" | "shapes" | "colors" | "frame_types" | "gender" | "max_total">;

const json = (body: unknown): RequestInit => ({
  method: "POST",
  body: JSON.stringify(body),
});

export const api = {
  register: (email: string, password: string) => request<AuthResult>("/v1/auth/register", json({ email, password })),
  login: (email: string, password: string) => request<AuthResult>("/v1/auth/login", json({ email, password })),
  sessions: () => request<SessionSummary[]>("/v1/sessions"),
  product: (id: string) => request<Product>(`/v1/products/${encodeURIComponent(id)}`),
  session: (id: string) => request<{ turns: StoredTurn[] }>(`/v1/session/${encodeURIComponent(id)}`),
  chat: (message: string, sessionId: string | null, signal: AbortSignal, productId?: string, image?: string) =>
    streamEvents("/v1/chat", {
      body: JSON.stringify({
        message,
        session_id: sessionId ?? undefined,
        ask_face: true,
        product_id: productId,
        image,
      }),
      headers: { "Content-Type": "application/json" },
      signal,
    }),
  confirm: (cartId: string, idempotencyKey: string, acceptWarning: boolean) =>
    request<ConfirmResult>(
      `/v1/cart/${encodeURIComponent(cartId)}/confirm`,
      json({ idempotency_key: idempotencyKey, accept_warning: acceptWarning }),
    ),
  profile: () => request<Profile>("/v1/profile"),
  saveProfile: (address: DeliveryAddress) =>
    request<Profile>("/v1/profile", { ...json(address), method: "PUT" }),
  cartEta: (cartId: string, city: string) =>
    request<{ city: string | null; eta_days: number | null }>(
      `/v1/cart/${encodeURIComponent(cartId)}/eta?city=${encodeURIComponent(city)}`,
    ),
  catalog: (sessionId: string | null, offset: number) =>
    request<CatalogPage>(
      `/v1/catalog?limit=24&offset=${offset}${sessionId ? `&session_id=${encodeURIComponent(sessionId)}` : ""}`,
    ),
  setFilters: (sessionId: string, filters: BarFilters) =>
    request<Filters>(`/v1/session/${encodeURIComponent(sessionId)}/filters`, {
      ...json(filters),
      method: "PUT",
    }),
  graph: (sessionId: string | null) =>
    request<KnowledgeGraph>(`/v1/graph${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ""}`),
  traces: (sessionId: string | null) =>
    request<{ traces: TraceSummary[] }>(
      `/v1/observability/traces${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ""}`,
    ),
  trace: (traceId: string) => request<TraceDetail>(`/v1/observability/traces/${encodeURIComponent(traceId)}`),
  /** Reads face width and shape from a photo; returns the chat message to send. The photo is not stored. */
  face: async (photo: Blob): Promise<{ message: string }> => {
    const form = new FormData();
    form.append("photo", photo, "face.jpg");
    const res = await fetch(`${API_URL}/v1/face`, { method: "POST", body: form, headers: auth() });
    return (await ensureOk(res)).json();
  },
  feedback: (requestId: string, value: 1 | -1) =>
    request<{ ok: boolean }>("/v1/feedback", json({ request_id: requestId, value })),
};
