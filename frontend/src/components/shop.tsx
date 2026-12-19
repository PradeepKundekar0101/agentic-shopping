"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, ThumbsDown, ThumbsUp, TriangleAlert, X } from "lucide-react";
import { useRef } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import {
  api,
  type CartOption,
  type ConfirmResult,
  type Line,
  type Outcome,
  type RuleResult,
  type Step,
  type TraceInfo,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const rs = (n: number) => `Rs ${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

function Tick({ ok }: { ok: boolean }) {
  return ok ? (
    <Check aria-label="passed" className="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
  ) : (
    <X aria-label="failed" className="size-3.5 shrink-0 text-destructive" />
  );
}

export function Steps({ steps, streaming }: { steps: Step[]; streaming: boolean }) {
  if (!steps.length && !streaming) return null;
  return (
    <ol className="flex flex-col gap-1 border-l pl-3 text-xs" aria-label="Agent steps">
      {steps.map((s, i) => (
        <li key={i} className="flex items-baseline gap-2">
          <span className="w-32 shrink-0 font-mono text-muted-foreground">{s.step}</span>
          <Badge
            variant={s.status === "ok" ? "secondary" : s.status === "fail" ? "destructive" : "outline"}
          >
            {s.status}
          </Badge>
          <span className="min-w-0 flex-1 text-foreground/80">{s.summary}</span>
          <span className="shrink-0 tabular-nums text-muted-foreground">{s.ms} ms</span>
        </li>
      ))}
      {streaming && (
        <li className="flex items-center gap-2 text-muted-foreground">
          <Spinner /> working…
        </li>
      )}
    </ol>
  );
}

function PriceBreakdown({ line }: { line: Line }) {
  return (
    <p className="text-sm tabular-nums text-muted-foreground">
      Frame {rs(line.frame_price)}
      {line.lens_id && <> + {line.lens_name ?? line.lens_id} {rs(line.lens_price)}</>}
      {line.offer_id && (
        <>
          {" "}
          − {line.offer_id} {rs(line.discount)}
        </>
      )}{" "}
      = <span className="font-semibold text-foreground">{rs(line.total)}</span>
    </p>
  );
}

function ConfirmButton({ cartId }: { cartId: string }) {
  const qc = useQueryClient();
  const key = useRef<string | null>(null); // one key per purchase intent, reused on retry
  const confirm = useMutation({
    mutationFn: () => {
      key.current ??= crypto.randomUUID();
      return api.confirm(cartId, key.current);
    },
    onSuccess: (r) => {
      if (r.status === "review") qc.invalidateQueries({ queryKey: ["review-queue"] });
    },
  });
  const status = confirm.data?.status;
  const label =
    status === "placed" || status === "already_placed"
      ? "Order placed"
      : status === "review"
        ? "Waiting for review"
        : "Place COD order";
  // Only a sold-out or blocked answer may be retried; a placed or reviewed order is final here.
  const final = label !== "Place COD order";
  return (
    <div className="flex flex-col gap-2">
      <Button
        size="sm"
        className="self-start"
        disabled={confirm.isPending || final}
        onClick={() => confirm.mutate()}
      >
        {confirm.isPending && <Spinner />}
        {label}
      </Button>
      {confirm.error && (
        <p role="alert" className="text-sm text-destructive">
          {confirm.error.message}
        </p>
      )}
      {confirm.data && <ConfirmOutcome result={confirm.data} />}
    </div>
  );
}

function ConfirmOutcome({ result }: { result: ConfirmResult }) {
  const placed = result.status === "placed" || result.status === "already_placed";
  return (
    <div
      role="status"
      className={cn(
        "flex flex-col gap-2 rounded-md border p-3 text-sm",
        placed ? "border-emerald-600/40 bg-emerald-600/5" : "border-destructive/40 bg-destructive/5",
      )}
    >
      <p>{result.message}</p>
      {!placed && result.policy?.checks?.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs">
          {result.policy.checks.map((c) => (
            <li key={c.check} className="flex items-start gap-1.5">
              <Tick ok={c.passed} />
              <span className="font-medium">{c.check}</span>
              <span className="text-muted-foreground">{c.detail}</span>
            </li>
          ))}
        </ul>
      )}
      {result.next_best && (
        <div className="flex flex-col gap-2 border-t pt-2">
          <p className="text-xs text-muted-foreground">Next best option:</p>
          <OptionCard option={{ ...result.next_best, rank: 1 }} />
        </div>
      )}
    </div>
  );
}

function OptionCard({ option, rules }: { option: CartOption; rules?: RuleResult[] }) {
  const { line } = option;
  const chosen = !!rules;
  return (
    <div className={cn("flex gap-3 rounded-lg border p-3", chosen && "border-primary/40")}>
      {line.image_url && (
        // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
        <img
          src={line.image_url}
          alt={line.product_name}
          className={cn("shrink-0 rounded-md bg-muted object-contain", chosen ? "h-24 w-40" : "h-14 w-24")}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <p className={cn("font-medium leading-snug", !chosen && "text-sm")}>{line.product_name}</p>
        <p className="text-xs text-muted-foreground">
          {[line.brand_name, line.frame_shape, line.frame_type, line.frame_color, line.frame_size]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <PriceBreakdown line={line} />
        <p className="text-xs text-muted-foreground">
          {line.eta_days != null ? `${line.eta_days} day delivery` : "Delivery date on confirm"} from{" "}
          {line.warehouse_id}
        </p>
        {rules && (
          <ul className="grid gap-1 text-xs sm:grid-cols-2">
            {rules.map((r) => (
              <li key={r.rule} className="flex items-start gap-1.5">
                <Tick ok={r.passed} />
                <span>
                  <span className="font-medium capitalize">{r.rule}</span>{" "}
                  <span className="text-muted-foreground">{r.detail}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        <ConfirmButton cartId={option.cart_id} />
      </div>
    </div>
  );
}

export function OutcomeView({
  outcome,
  onRelax,
}: {
  outcome: Outcome;
  onRelax: (text: string) => void;
}) {
  if (outcome.type === "clarify")
    return (
      <p className="rounded-md border border-dashed p-3 text-sm">
        <span className="font-medium">Question: </span>
        {outcome.question}
      </p>
    );
  if (outcome.type === "no_cart")
    return (
      <div className="flex flex-col gap-2 rounded-md border p-3 text-sm">
        <p>{outcome.reason}</p>
        {Object.keys(outcome.eliminated ?? {}).length > 0 && (
          <p className="text-xs text-muted-foreground">
            Removed by:{" "}
            {Object.entries(outcome.eliminated)
              .map(([rule, n]) => `${rule} ${n}`)
              .join(", ")}
          </p>
        )}
        {outcome.relaxations.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {outcome.relaxations.map((r) => (
              <Button key={r} size="xs" variant="outline" onClick={() => onRelax(r)}>
                {r}
              </Button>
            ))}
          </div>
        )}
      </div>
    );
  const [chosen, ...alternatives] = [...outcome.options].sort((a, b) => a.rank - b.rank);
  return (
    <div className="flex flex-col gap-3">
      {chosen && <OptionCard option={chosen} rules={outcome.gate.rules} />}
      {alternatives.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-muted-foreground">Alternatives</p>
          {alternatives.map((o) => (
            <OptionCard key={o.cart_id} option={o} />
          ))}
        </div>
      )}
      {outcome.coupon_notes.length > 0 && (
        <ul className="text-xs text-muted-foreground">
          {outcome.coupon_notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function TurnFooter({ trace }: { trace: TraceInfo }) {
  const feedback = useMutation({ mutationFn: (v: 1 | -1) => api.feedback(trace.request_id, v) });
  const models = [...new Set(trace.model_calls.map((m) => m.model))];
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t pt-2 text-xs text-muted-foreground">
      <span className="tabular-nums">{trace.latency_ms} ms</span>
      <span className="tabular-nums">Rs {trace.cost_inr.toFixed(4)}</span>
      <span>{models.length ? models.join(", ") : "no model calls"}</span>
      {trace.fallbacks.map((f) => (
        <Badge key={f} variant="outline">
          fallback: {f}
        </Badge>
      ))}
      {trace.injection_flags.length > 0 && (
        <Badge variant="destructive" title={trace.injection_flags.join("\n")}>
          <TriangleAlert /> {trace.injection_flags.length} injected instruction
          {trace.injection_flags.length > 1 ? "s" : ""} dropped
        </Badge>
      )}
      {trace.trace_url && (
        <a
          href={trace.trace_url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline"
        >
          Open trace <ExternalLink className="size-3" />
        </a>
      )}
      <span className="ml-auto flex items-center gap-1">
        {feedback.isSuccess ? (
          <span>Thanks</span>
        ) : (
          <>
            <Button
              size="icon-xs"
              variant="ghost"
              aria-label="Good answer"
              disabled={feedback.isPending}
              onClick={() => feedback.mutate(1)}
            >
              <ThumbsUp />
            </Button>
            <Button
              size="icon-xs"
              variant="ghost"
              aria-label="Bad answer"
              disabled={feedback.isPending}
              onClick={() => feedback.mutate(-1)}
            >
              <ThumbsDown />
            </Button>
          </>
        )}
      </span>
    </div>
  );
}

export function ReviewQueue() {
  const qc = useQueryClient();
  const queue = useQuery({ queryKey: ["review-queue"], queryFn: api.reviewQueue, refetchInterval: 15_000 });
  const decide = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "approve" | "reject" }) => api.decide(id, d),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["review-queue"] }),
  });
  const pending = queue.data?.filter((i) => i.status === "pending") ?? [];
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle>Review queue {pending.length > 0 && <Badge>{pending.length}</Badge>}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2 text-sm">
        {queue.isPending && <Spinner />}
        {queue.isError && <p className="text-destructive">{queue.error.message}</p>}
        {queue.data && pending.length === 0 && (
          <p className="text-muted-foreground">Nothing waiting for a human.</p>
        )}
        {pending.map((item) => (
          <div key={item.id} className="flex flex-col gap-2 rounded-md border p-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="outline">{item.tier}</Badge>
              <span>#{item.id}</span>
              <span>{new Date(item.created_at).toLocaleString()}</span>
            </div>
            <p>
              <span className="font-medium">{item.action.action ?? "action"}</span>{" "}
              <span className="text-muted-foreground">{item.action.cart_id}</span>
            </p>
            <ul className="flex flex-col gap-1 text-xs">
              {item.reasons.map((r) => (
                <li key={r.check} className="flex gap-1.5">
                  <X className="mt-0.5 size-3 shrink-0 text-destructive" aria-label="failed" />
                  <span>
                    <span className="font-medium">{r.check.replace(/^rule:/, "")}</span>{" "}
                    <span className="text-muted-foreground">{r.detail}</span>
                  </span>
                </li>
              ))}
            </ul>
            <div className="flex gap-2">
              <Button
                size="xs"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: item.id, d: "approve" })}
              >
                Approve
              </Button>
              <Button
                size="xs"
                variant="outline"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: item.id, d: "reject" })}
              >
                Reject
              </Button>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
