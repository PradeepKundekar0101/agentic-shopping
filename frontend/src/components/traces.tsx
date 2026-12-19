"use client";

import { useQuery } from "@tanstack/react-query";
import { formatDistanceToNowStrict } from "date-fns";
import { Activity, ArrowUpRight, ChevronRight, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { api, type Observation, type TraceSummary } from "@/lib/api";
import { cn } from "@/lib/utils";

const OUTCOMES: Record<string, { label: string; dot: string; bar: string }> = {
  cart: { label: "Cart", dot: "bg-lk-green", bar: "bg-lk-green" },
  clarify: { label: "Asked", dot: "bg-lk-indigo", bar: "bg-lk-indigo" },
  no_valid_cart: { label: "No cart", dot: "bg-lk-orange", bar: "bg-lk-orange" },
  error: { label: "Error", dot: "bg-lk-red", bar: "bg-lk-red" },
};
const outcomeOf = (o: string | null) => OUTCOMES[o ?? ""] ?? { label: o ?? "Unknown", dot: "bg-lk-faint", bar: "bg-lk-faint" };

// Langfuse observation types, coloured like the tool kinds in the thinking panel.
const TYPES: Record<string, string> = {
  AGENT: "bg-lk-navy",
  GENERATION: "bg-emerald-500",
  RETRIEVER: "bg-violet-500",
  TOOL: "bg-sky-500",
  EVALUATOR: "bg-lk-indigo",
  SPAN: "bg-lk-border-2",
};

const usd = (n: number) => (n === 0 ? "$0" : n < 0.01 ? `$${n.toFixed(5)}` : `$${n.toFixed(3)}`);
const ms = (n: number | null) => (n == null ? "-" : n < 1000 ? `${n}ms` : `${(n / 1000).toFixed(2)}s`);

function percentile(xs: number[], p: number) {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.ceil((p / 100) * s.length) - 1)];
}

/** "Traces" in the sidebar: a dashboard of the agent's Langfuse traces for this shopper. */
export function TracesPanel({ sessionId, trigger }: { sessionId: string | null; trigger: React.ReactElement }) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger render={trigger}>
        <Activity aria-hidden />
        <span>Traces</span>
      </SheetTrigger>
      <SheetContent side="right" className="w-full gap-0 p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-5xl">
        {open && <Dashboard sessionId={sessionId} />}
      </SheetContent>
    </Sheet>
  );
}

function Dashboard({ sessionId }: { sessionId: string | null }) {
  const [scope, setScope] = useState<"session" | "all">(sessionId ? "session" : "all");
  const filter = scope === "session" ? sessionId : null;
  const list = useQuery({ queryKey: ["traces", filter], queryFn: () => api.traces(filter), retry: false });
  const traces = list.data?.traces ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked && traces.some((t) => t.trace_id === picked) ? picked : (traces[0]?.trace_id ?? null);
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions }); // shared with the sidebar: titles
  const titles = new Map(sessions.data?.map((x) => [x.session_id, x.title]));
  // One group per conversation, newest conversation first (the list is newest first, and a Map keeps that order).
  const groups = [...Map.groupBy(traces, (t) => t.session_id ?? t.trace_id).values()];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SheetHeader className="gap-3 border-b-[0.5px] border-lk-border px-5 pt-5 pb-4">
        <div className="flex flex-col gap-0.5 pr-8">
          <SheetTitle className="font-heading text-xl font-semibold text-lk-strong">Traces</SheetTitle>
          <SheetDescription className="text-xs text-lk-muted">
            Every agent turn as recorded in Langfuse, grouped by conversation: latency, model cost, tokens and the
            full span tree.
          </SheetDescription>
        </div>
        <div className="flex items-center gap-2">
          <div role="radiogroup" aria-label="Which turns" className="flex rounded-lg bg-lk-bg-muted p-0.5 text-xs">
            {(
              [
                ["session", "This conversation"],
                ["all", "All conversations"],
              ] as const
            ).map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={scope === v}
                disabled={v === "session" && !sessionId}
                onClick={() => setScope(v)}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium text-lk-muted transition-colors disabled:opacity-40",
                  scope === v && "bg-white text-lk-ink shadow-sm",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => void list.refetch()}
            aria-label="Refresh"
            className="ml-auto flex size-7 items-center justify-center rounded-md text-lk-muted hover:bg-lk-bg-muted hover:text-lk-ink"
          >
            <RefreshCw className={cn("size-3.5", list.isFetching && "animate-spin")} />
          </button>
        </div>
      </SheetHeader>

      {list.isPending ? (
        <p className="flex items-center gap-2 p-5 text-sm text-lk-muted">
          <Spinner /> Loading traces from Langfuse
        </p>
      ) : list.isError ? (
        <p role="alert" className="p-5 text-sm text-lk-red">
          {list.error.message}
        </p>
      ) : traces.length === 0 ? (
        <p className="p-5 text-sm text-lk-muted">
          No traces yet. Langfuse takes a few seconds to ingest a new turn, so refresh in a moment.
        </p>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:overflow-hidden">
          <Kpis traces={traces} />
          <div className="flex min-h-0 flex-1 flex-col border-t-[0.5px] border-lk-border lg:flex-row">
            <ol className="shrink-0 border-lk-border lg:w-[340px] lg:overflow-y-auto lg:border-r-[0.5px]">
              {groups.map((g) => (
                <Conversation
                  key={g[0].trace_id}
                  title={titles.get(g[0].session_id ?? "") ?? g[g.length - 1].input ?? g[0].name}
                  traces={g}
                  selected={selected}
                  onPick={setPicked}
                />
              ))}
            </ol>
            <div className="min-w-0 flex-1 border-t-[0.5px] border-lk-border lg:overflow-y-auto lg:border-t-0">
              {selected && <TraceView key={selected} traceId={selected} />}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Kpis({ traces }: { traces: TraceSummary[] }) {
  const lat = traces.map((t) => t.latency_ms).filter((x): x is number => x != null);
  const cost = traces.reduce((n, t) => n + t.cost_usd, 0);
  const tokens = traces.reduce((n, t) => n + t.tokens, 0);
  const byOutcome = Object.entries(
    traces.reduce<Record<string, number>>((m, t) => ({ ...m, [t.outcome ?? "?"]: (m[t.outcome ?? "?"] ?? 0) + 1 }), {}),
  ).sort((a, b) => b[1] - a[1]);
  const carts = traces.filter((t) => t.outcome === "cart").length;
  const tiles: [string, string][] = [
    ["Turns", String(traces.length)],
    ["Median latency", ms(percentile(lat, 50))],
    ["p95 latency", ms(percentile(lat, 95))],
    ["Model cost", usd(cost)],
    ["Tokens", tokens.toLocaleString()],
    ["Cart rate", `${Math.round((carts / traces.length) * 100)}%`],
  ];
  return (
    <div className="flex shrink-0 flex-col gap-3 px-5 py-4">
      <dl className="grid grid-cols-3 gap-px overflow-hidden rounded-xl border-[0.5px] border-lk-border bg-lk-border sm:grid-cols-6">
        {tiles.map(([k, v]) => (
          <div key={k} className="flex flex-col gap-0.5 bg-white px-3 py-2.5">
            <dt className="text-[11px] text-lk-muted">{k}</dt>
            <dd className="text-base font-semibold text-lk-strong tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-1.5">
        <div className="flex h-1.5 overflow-hidden rounded-full bg-lk-bg-muted" aria-hidden>
          {byOutcome.map(([o, n]) => (
            <span key={o} className={outcomeOf(o).bar} style={{ width: `${(n / traces.length) * 100}%` }} />
          ))}
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-lk-muted">
          {byOutcome.map(([o, n]) => (
            <li key={o} className="flex items-center gap-1.5">
              <span className={cn("size-1.5 rounded-full", outcomeOf(o).dot)} />
              {outcomeOf(o).label} <span className="tabular-nums">{n}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** One conversation: its totals, then its turns (newest first). */
function Conversation({
  title,
  traces,
  selected,
  onPick,
}: {
  title: string;
  traces: TraceSummary[];
  selected: string | null;
  onPick: (traceId: string) => void;
}) {
  const time = traces.reduce((n, t) => n + (t.latency_ms ?? 0), 0);
  const cost = traces.reduce((n, t) => n + t.cost_usd, 0);
  return (
    <li>
      <details open className="group/conv">
        <summary className="flex cursor-pointer list-none items-start gap-1.5 border-b-[0.5px] border-lk-border bg-lk-card px-5 py-2.5 outline-none hover:bg-lk-bg-muted focus-visible:bg-lk-bg-muted [&::-webkit-details-marker]:hidden">
          <ChevronRight
            className="mt-0.5 size-3.5 shrink-0 text-lk-faint transition-transform group-open/conv:rotate-90"
            aria-hidden
          />
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="truncate text-sm font-medium text-lk-strong">{title}</span>
            <span className="flex items-center gap-2 text-[11px] text-lk-muted tabular-nums">
              <span>
                {traces.length} turn{traces.length === 1 ? "" : "s"}
              </span>
              <span>{ms(time)}</span>
              <span>{usd(cost)}</span>
              <span className="ml-auto">
                {formatDistanceToNowStrict(new Date(traces[0].start_time), { addSuffix: true })}
              </span>
            </span>
          </span>
        </summary>
        <ol>
          {traces.map((t) => (
            <TraceRow key={t.trace_id} t={t} active={t.trace_id === selected} onPick={() => onPick(t.trace_id)} />
          ))}
        </ol>
      </details>
    </li>
  );
}

function TraceRow({ t, active, onPick }: { t: TraceSummary; active: boolean; onPick: () => void }) {
  const o = outcomeOf(t.outcome);
  return (
    <li>
      <button
        type="button"
        aria-current={active || undefined}
        onClick={onPick}
        className={cn(
          "flex w-full flex-col gap-1 border-b-[0.5px] border-lk-border py-3 pr-5 pl-10 text-left outline-none hover:bg-lk-card focus-visible:bg-lk-card",
          active && "bg-lk-indigo-soft hover:bg-lk-indigo-soft",
        )}
      >
        <span className="line-clamp-2 text-sm text-lk-ink">{t.input || t.name}</span>
        <span className="flex items-center gap-2 text-[11px] text-lk-muted tabular-nums">
          <span className="flex items-center gap-1">
            <span className={cn("size-1.5 rounded-full", o.dot)} />
            {o.label}
          </span>
          <span>{ms(t.latency_ms)}</span>
          <span>{usd(t.cost_usd)}</span>
          <span className="ml-auto">{formatDistanceToNowStrict(new Date(t.start_time), { addSuffix: true })}</span>
        </span>
      </button>
    </li>
  );
}

function TraceView({ traceId }: { traceId: string }) {
  const q = useQuery({ queryKey: ["trace", traceId], queryFn: () => api.trace(traceId), retry: false });
  if (q.isPending)
    return (
      <p className="flex items-center gap-2 p-5 text-sm text-lk-muted">
        <Spinner /> Loading trace
      </p>
    );
  if (q.isError)
    return (
      <p role="alert" className="p-5 text-sm text-lk-red">
        {q.error.message}
      </p>
    );
  const t = q.data;
  const root = t.observations.find((o) => !o.parent_id);
  const start = root?.offset_ms ?? 0;
  // The root ends when the answer is sent; the verifier agent's review runs after it, so the scale is the last end.
  const total = Math.max(1, t.latency_ms ?? 0, ...t.observations.map((o) => (o.offset_ms ?? 0) - start + (o.latency_ms ?? 0)));
  const cost = t.observations.reduce((n, o) => n + o.cost_usd, 0);
  const tokens = t.observations.reduce((n, o) => n + o.input_tokens + o.output_tokens, 0);
  const depth = depths(t.observations);
  const rows = ordered(t.observations);

  return (
    <div className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="font-mono text-[11px] text-lk-faint">{t.trace_id}</span>
          <span className="text-xs text-lk-muted tabular-nums">
            {new Date(t.start_time).toLocaleString()} · {ms(t.latency_ms)} · {usd(cost)} · {tokens.toLocaleString()}{" "}
            tokens · {t.observations.length} spans
          </span>
        </div>
        {t.url && (
          <a
            href={t.url}
            target="_blank"
            rel="noreferrer"
            className="flex items-center gap-1 text-xs font-medium text-lk-indigo underline-offset-4 hover:underline"
          >
            Open in Langfuse <ArrowUpRight className="size-3" />
          </a>
        )}
      </div>

      {t.scores.length > 0 && (
        <section className="flex flex-col gap-2">
          <h3 className="text-[11px] font-medium tracking-wide text-lk-muted uppercase">Scores</h3>
          <ul className="flex flex-wrap gap-1.5">
            {t.scores.map((s, i) => (
              <li
                key={i}
                className="flex items-center gap-1.5 rounded-md border-[0.5px] border-lk-border bg-lk-card px-2 py-1 text-xs"
              >
                <span className="text-lk-muted">{s.name}</span>
                <span className="font-medium text-lk-ink tabular-nums">
                  {typeof s.value === "number" ? +s.value.toFixed(4) : s.value}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="flex flex-col gap-2">
        <h3 className="text-[11px] font-medium tracking-wide text-lk-muted uppercase">Timeline</h3>
        <ol className="flex flex-col overflow-hidden rounded-xl border-[0.5px] border-lk-border">
          {rows.map((o) => (
            <Span key={o.id} o={o} depth={depth.get(o.id) ?? 0} total={total} rootStart={start} />
          ))}
        </ol>
      </section>
    </div>
  );
}

function Span({ o, depth, total, rootStart }: { o: Observation; depth: number; total: number; rootStart: number }) {
  const left = Math.max(0, ((o.offset_ms ?? 0) - rootStart) / total) * 100;
  const width = Math.max(0.6, ((o.latency_ms ?? 0) / total) * 100);
  const failed = o.level === "ERROR";
  return (
    <li className="border-b-[0.5px] border-lk-border last:border-b-0">
      <details className="group/span">
        <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_4rem] items-center gap-3 px-3 py-2 text-xs outline-none hover:bg-lk-card focus-visible:bg-lk-card [&::-webkit-details-marker]:hidden">
          <span className="flex min-w-0 items-center gap-1.5" style={{ paddingLeft: depth * 12 }}>
            <ChevronRight
              className="size-3 shrink-0 text-lk-faint transition-transform group-open/span:rotate-90"
              aria-hidden
            />
            <span className={cn("size-2 shrink-0 rounded-sm", TYPES[o.type] ?? TYPES.SPAN)} aria-hidden />
            <span className={cn("truncate font-mono text-[11px] text-lk-ink", failed && "text-lk-red")}>{o.name}</span>
            <span className="shrink-0 text-[10px] text-lk-faint">{o.type.toLowerCase()}</span>
          </span>
          <span className="relative h-2 rounded-full bg-lk-bg-muted" aria-hidden>
            <span
              className={cn("absolute inset-y-0 rounded-full", failed ? "bg-lk-red" : (TYPES[o.type] ?? TYPES.SPAN))}
              style={{ left: `${Math.min(left, 99.4)}%`, width: `${Math.min(width, 100 - Math.min(left, 99.4))}%` }}
            />
          </span>
          <span className="text-right text-lk-muted tabular-nums">{ms(o.latency_ms)}</span>
        </summary>
        <div className="flex flex-col gap-2 bg-lk-card px-3 pt-1 pb-3">
          <p className="text-[11px] text-lk-muted tabular-nums">
            starts at +{ms((o.offset_ms ?? 0) - rootStart)}
            {o.model && ` · ${o.model}`}
            {o.input_tokens + o.output_tokens > 0 && ` · ${o.input_tokens} in / ${o.output_tokens} out tokens`}
            {o.cost_usd > 0 && ` · ${usd(o.cost_usd)}`}
            {o.status_message && ` · ${o.status_message}`}
          </p>
          {o.input && <Io label="Input" text={o.input} />}
          {o.output && <Io label="Output" text={o.output} />}
          {!o.input && !o.output && <p className="text-[11px] text-lk-faint">No input or output recorded.</p>}
        </div>
      </details>
    </li>
  );
}

function Io({ label, text }: { label: string; text: string }) {
  let pretty = text;
  try {
    pretty = JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    // not JSON (or cut short by the backend): show it as is
  }
  return (
    <div className="overflow-hidden rounded-lg border-[0.5px] border-lk-border bg-white">
      <div className="border-b-[0.5px] border-lk-border px-2.5 py-1 text-[10px] font-medium tracking-wide text-lk-muted uppercase">
        {label}
      </div>
      <pre className="max-h-64 overflow-auto px-2.5 py-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-lk-ink">
        {pretty}
      </pre>
    </div>
  );
}

/** Depth of each span in the tree, for indenting. */
function depths(obs: Observation[]) {
  const parent = new Map(obs.map((o) => [o.id, o.parent_id]));
  const out = new Map<string, number>();
  for (const o of obs) {
    let d = 0;
    for (let p = o.parent_id; p && parent.has(p) && d < 20; p = parent.get(p) ?? null) d++;
    out.set(o.id, d);
  }
  return out;
}

/** Depth-first, children by start time: each span sits right under its parent. */
function ordered(obs: Observation[]) {
  const ids = new Set(obs.map((o) => o.id));
  const kids = new Map<string | null, Observation[]>();
  for (const o of obs) {
    const key = o.parent_id && ids.has(o.parent_id) ? o.parent_id : null;
    kids.set(key, [...(kids.get(key) ?? []), o]);
  }
  const out: Observation[] = [];
  const walk = (id: string | null) => {
    for (const o of kids.get(id) ?? []) {
      out.push(o);
      walk(o.id);
    }
  };
  walk(null);
  return out;
}
