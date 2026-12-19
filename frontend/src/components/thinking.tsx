"use client";

import {
  BrainCircuit,
  Check,
  ChevronDown,
  ChevronRight,
  Database,
  Minus,
  Share2,
  ShieldCheck,
  Sparkles,
  Wrench,
  X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import type { Step, ToolCall } from "@/lib/api";

// What each step means to the shopper. Shared with the one-line status in the reply bubble.
export const STEP_LABELS: Record<string, string> = {
  PARSE: "Understanding your request",
  RESOLVE_CUSTOMER: "Looking up your account",
  MEMORY: "Remembering your preferences",
  RX_CHECK: "Checking your prescription",
  SIZE_FIT: "Working out your frame size",
  RETRIEVE: "Searching frames",
  LENS_MATCH: "Matching lenses",
  AVAILABILITY: "Checking stock and delivery",
  PRICE: "Applying offers",
  BUILD_CART: "Building your cart",
  REPAIR: "Retrying without failed options",
  VERIFY: "Double-checking everything",
  REVIEW: "Reviewing the fit",
  EXPLAIN: "Explaining what didn't fit",
};

const KINDS: Record<ToolCall["kind"], { label: string; icon: LucideIcon; tone: string }> = {
  sql: { label: "SQL", icon: Database, tone: "text-sky-700 bg-sky-50 border-sky-200" },
  graph: { label: "Graph", icon: Share2, tone: "text-violet-700 bg-violet-50 border-violet-200" },
  vector: { label: "Vector", icon: Sparkles, tone: "text-amber-700 bg-amber-50 border-amber-200" },
  llm: { label: "LLM", icon: BrainCircuit, tone: "text-emerald-700 bg-emerald-50 border-emerald-200" },
  skill: { label: "Tool", icon: Wrench, tone: "text-lk-text bg-lk-bg-muted border-lk-border" },
  rules: { label: "Rules", icon: ShieldCheck, tone: "text-lk-indigo bg-lk-indigo-soft border-lk-indigo-border" },
};
const SOURCES: ToolCall["kind"][] = ["sql", "graph", "vector", "llm"];

function flatten(calls: ToolCall[]): ToolCall[] {
  return calls.flatMap((c) => [c, ...flatten(c.calls ?? [])]);
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)}s`;
const duration = (ms: number) => (ms < 1000 ? `${ms}ms` : seconds(ms));

/**
 * The agent's working panel: a live timer and its steps as checkpoints, each with the exact tool calls behind it
 * (SQL on Postgres, Cypher on Neo4j, hybrid search on Qdrant, Claude). Open while it works, folded once done.
 */
export function Thinking({
  steps,
  streaming,
  startedAt,
  totalMs,
}: {
  steps: Step[];
  streaming: boolean;
  startedAt?: number;
  totalMs?: number;
}) {
  const [open, setOpen] = useState(streaming);
  const [wasStreaming, setWasStreaming] = useState(streaming);
  if (streaming !== wasStreaming) {
    setWasStreaming(streaming);
    setOpen(streaming); // unfold while working, fold when the answer lands
  }

  const now = useNow(streaming);
  const elapsed = streaming && startedAt ? now - startedAt : (totalMs ?? steps.reduce((n, s) => n + s.ms, 0));
  const all = flatten(steps.flatMap((s) => s.calls ?? []));
  const counts = SOURCES.map((k) => [k, all.filter((c) => c.kind === k).length] as const).filter(([, n]) => n);

  if (!streaming && steps.length === 0) return null;
  return (
    <div className="w-full self-start rounded-xl border-[0.5px] border-lk-border bg-white">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full min-w-0 flex-col gap-1.5 rounded-xl px-3.5 py-2.5 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-lk-indigo-border"
      >
        <span className="flex w-full min-w-0 items-center gap-2">
          {streaming ? (
            <span className="size-2 shrink-0 animate-pulse rounded-full bg-lk-indigo" aria-hidden />
          ) : (
            <Check className="size-3.5 shrink-0 text-lk-green" aria-hidden />
          )}
          <span className={cn("font-medium text-lk-ink", streaming && "shimmer motion-reduce:shimmer-none")}>
            {streaming ? "Thinking" : "Thought"}
          </span>
          <span className="truncate text-lk-muted tabular-nums">
            {streaming ? seconds(elapsed) : `for ${seconds(elapsed)}`}
            {" · "}
            {steps.length} step{steps.length === 1 ? "" : "s"} · {all.length} tool call{all.length === 1 ? "" : "s"}
          </span>
          <ChevronDown
            className={cn("ml-auto size-4 shrink-0 text-lk-faint transition-transform", open && "rotate-180")}
            aria-hidden
          />
        </span>
        {counts.length > 0 && (
          <span className="flex flex-wrap gap-1.5 pl-5">
            {counts.map(([k, n]) => (
              <KindChip key={k} kind={k} count={n} />
            ))}
          </span>
        )}
      </button>

      {open && (
        <ol aria-live="polite" className="flex flex-col border-t-[0.5px] border-lk-border px-3.5 pt-3 pb-1">
          {steps.map((s, i) => (
            <Checkpoint key={`${s.step}-${i}`} step={s} last={!streaming && i === steps.length - 1} />
          ))}
          {streaming && (
            <li className="relative flex gap-3 pb-3">
              <span className="relative z-10 mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border border-lk-indigo-border bg-white">
                <span className="size-1.5 animate-pulse rounded-full bg-lk-indigo" />
              </span>
              <span className="shimmer text-sm text-lk-muted motion-reduce:shimmer-none">Working…</span>
            </li>
          )}
        </ol>
      )}
    </div>
  );
}

function Checkpoint({ step, last }: { step: Step; last: boolean }) {
  const Icon = step.status === "ok" ? Check : step.status === "fail" ? X : Minus;
  return (
    <li className="relative flex gap-3 pb-3">
      {!last && <span className="absolute top-5 bottom-0 left-[7.5px] w-px bg-lk-border" aria-hidden />}
      <span
        className={cn(
          "relative z-10 mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full",
          step.status === "ok" && "bg-lk-green text-white",
          step.status === "fail" && "bg-lk-red text-white",
          step.status === "skip" && "border border-lk-border-2 bg-white text-lk-subtle",
        )}
        aria-label={step.status === "ok" ? "done" : step.status === "fail" ? "failed" : "skipped"}
      >
        <Icon className="size-2.5" strokeWidth={3} />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="truncate text-sm font-medium text-lk-ink">{STEP_LABELS[step.step] ?? step.step}</span>
          <span className="font-mono text-[10px] tracking-wide text-lk-faint">{step.step}</span>
          <span className="ml-auto shrink-0 text-xs text-lk-faint tabular-nums">{duration(step.ms)}</span>
        </div>
        {step.summary && <p className="text-xs leading-relaxed text-lk-muted">{step.summary}</p>}
        {!!step.calls?.length && (
          <ul className="flex flex-col gap-1">
            {step.calls.map((c, i) => (
              <Call key={i} call={c} />
            ))}
          </ul>
        )}
      </div>
    </li>
  );
}

function Call({ call }: { call: ToolCall }) {
  const meta = KINDS[call.kind] ?? KINDS.skill;
  const tokens = (call.input_tokens ?? 0) + (call.output_tokens ?? 0);
  const facts = [
    call.kind === "skill" || call.kind === "rules" ? null : call.name,
    call.model,
    tokens ? `${tokens.toLocaleString()} tok` : null,
    call.rows != null && call.rows >= 0
      ? `${call.rows.toLocaleString()} ${call.kind === "vector" ? "hit" : "row"}${call.rows === 1 ? "" : "s"}`
      : null,
  ].filter(Boolean);
  const preview =
    call.kind === "skill" || call.kind === "rules" ? call.name : (call.query ?? call.why ?? "").split("\n")[0];
  const hasDetail = !!(call.query || call.prompt || call.output || call.error || call.description || call.calls?.length);

  const row = (
    <span className="flex min-w-0 items-center gap-2 text-xs">
      {hasDetail && (
        <ChevronRight
          className="size-3 shrink-0 text-lk-faint transition-transform [details[open]>summary>span>&]:rotate-90"
          aria-hidden
        />
      )}
      <KindChip kind={call.kind} />
      <span className={cn("min-w-0 truncate font-mono text-[11px] text-lk-text", call.status === "fail" && "text-lk-red")}>
        {preview}
      </span>
      <span className="ml-auto flex shrink-0 items-center gap-2 text-lk-faint tabular-nums">
        {facts.length > 0 && <span className="hidden sm:inline">{facts.join(" · ")}</span>}
        <span>{duration(call.ms)}</span>
      </span>
    </span>
  );

  if (!hasDetail) return <li className="pl-5">{row}</li>;
  return (
    <li>
      <details>
        <summary className="cursor-pointer list-none rounded-md py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-lk-indigo-border [&::-webkit-details-marker]:hidden">
          {row}
        </summary>
        <div className="mt-1 mb-2 ml-1.5 flex flex-col gap-2 border-l border-lk-border pl-3.5">
          {call.description && <p className="text-xs text-lk-muted">{call.description}</p>}
          {call.why && <p className="text-xs text-lk-muted">Why: {call.why}</p>}
          {call.query && <Code label={meta.label === "Graph" ? "Cypher" : meta.label === "Vector" ? "Query" : "SQL"} text={call.query} />}
          {!!call.params?.length && <Code label="Params" text={call.params.join("\n")} />}
          {call.prompt && <Code label="Prompt" text={call.prompt} />}
          {call.output && <Code label="Result" text={call.output} />}
          {call.error && <Code label="Error" text={call.error} error />}
          {!!call.calls?.length && (
            <ul className="flex flex-col gap-1">
              {call.calls.map((c, i) => (
                <Call key={i} call={c} />
              ))}
            </ul>
          )}
        </div>
      </details>
    </li>
  );
}

function Code({ label, text, error }: { label: string; text: string; error?: boolean }) {
  return (
    <div className={cn("overflow-hidden rounded-lg border-[0.5px]", error ? "border-lk-red/40" : "border-lk-border")}>
      <div className="border-b-[0.5px] border-lk-border bg-lk-bg-muted px-2.5 py-1 text-[10px] font-medium tracking-wide text-lk-muted uppercase">
        {label}
      </div>
      <pre
        className={cn(
          "max-h-60 overflow-auto bg-lk-card px-2.5 py-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap",
          error ? "text-lk-red" : "text-lk-ink",
        )}
      >
        {text}
      </pre>
    </div>
  );
}

export function KindChip({ kind, count }: { kind: ToolCall["kind"]; count?: number }) {
  const meta = KINDS[kind] ?? KINDS.skill;
  const Icon = meta.icon;
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1 rounded-md border-[0.5px] px-1.5 text-[10px] font-medium",
        meta.tone,
      )}
    >
      <Icon className="size-3" aria-hidden />
      {meta.label}
      {count != null && <span className="tabular-nums opacity-70">×{count}</span>}
    </span>
  );
}

/** Date.now(), refreshed ten times a second while `live`. */
function useNow(live: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const id = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(id);
  }, [live]);
  return now;
}
