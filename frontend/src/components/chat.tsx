"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowUp, Maximize2, Minimize2, Square, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Feedback, OutcomeView, QuickReplies } from "@/components/shop";
import { useShopState } from "@/components/shop-state";
import { Spinner } from "@/components/ui/spinner";
import { Thinking } from "@/components/thinking";
import { useStream } from "@/hooks/use-stream";
import { api, type Outcome, type Step, type StoredTurn, type StreamEvent, type TraceInfo } from "@/lib/api";

type Turn = {
  key: string;
  text: string;
  steps: Step[];
  message?: string;
  outcome?: Outcome;
  requestId?: string;
  failed?: boolean;
  startedAt?: number; // for the live timer
  latencyMs?: number;
};

const EXAMPLES = [
  "Black rectangle frames for a wide face, under ₹2,000, blue-cut lenses, delivered to Pune by Friday",
  "Round metal frames in gold for women",
  "Mujhe office ke liye halke frames chahiye, budget 1500",
];

function fromStored(t: StoredTurn): Turn {
  const r = t.result ?? {};
  const outcome: Outcome | undefined =
    t.outcome === "cart" && r.options
      ? {
          type: "cart",
          options: r.options,
          gate: r.gate ?? { passed: true, rules: [] },
          tier: "T2",
          requires_confirmation: true,
          coupon_notes: r.coupon_notes ?? [],
        }
      : t.outcome === "clarify"
        ? {
            type: "clarify",
            question: r.message ?? "",
            choices: r.choices ?? [],
          }
        : t.outcome === "no_valid_cart"
          ? {
              type: "no_cart",
              reason: r.reason ?? "",
              relaxations: r.relaxations ?? [],
              eliminated: r.eliminated ?? {},
            }
          : undefined;
  return {
    key: t.request_id,
    text: t.text,
    steps: r.steps ?? [],
    latencyMs: r.latency_ms,
    message: r.message,
    outcome,
    requestId: t.request_id,
    failed: t.outcome === "error",
  };
}

export function idFromPath(pathname: string): string | null {
  return pathname.startsWith("/c/") ? decodeURIComponent(pathname.slice(3)) : null;
}

export function Chat() {
  const qc = useQueryClient();
  const routeId = idFromPath(usePathname());
  const [draft, setDraft] = useState("");
  const [sessionId, setSessionId] = useState(routeId);
  const [startedHere, setStartedHere] = useState<string | null>(null); // a conversation this view created
  const [turns, setTurns] = useState<Turn[]>([]); // turns sent from this view
  const [shownRoute, setShownRoute] = useState(routeId);
  const [visit, setVisit] = useState(0);

  // The URL changed. If it is not the id we just gave our own new conversation, the shopper opened another one.
  if (routeId !== shownRoute) {
    setShownRoute(routeId);
    if (routeId !== sessionId) {
      setSessionId(routeId);
      setTurns([]);
      setDraft("");
      setVisit((v) => v + 1);
    }
  }

  const history = useQuery({
    queryKey: ["session", sessionId],
    queryFn: () => api.session(sessionId!),
    enabled: !!sessionId && sessionId !== startedHere,
    refetchOnWindowFocus: false, // turns sent from here are appended locally; a refetch would repeat them
    retry: false,
  });

  const { setConfirmCartId } = useShopState();
  // Every event belongs to the newest turn: only one request streams at a time.
  const onEvent = useCallback(
    (e: StreamEvent) => {
      if (e.type === "session") {
        const id = e.session_id as string;
        if (id !== sessionId) {
          setStartedHere(id);
          setSessionId(id);
          window.history.replaceState(null, "", `/c/${encodeURIComponent(id)}`);
        }
        return;
      }
      setTurns((ts) => {
        const last = { ...ts[ts.length - 1] };
        if (e.type === "step") last.steps = [...last.steps, e as Step];
        else if (e.type === "message") last.message = e.text as string;
        else if (e.type === "trace") {
          last.requestId = (e as TraceInfo).request_id;
          last.latencyMs = (e as TraceInfo).latency_ms;
        }
        else if (e.type === "clarify" || e.type === "cart" || e.type === "no_cart") {
          last.outcome = e as Outcome;
          // Only a reply streaming now opens it: reopening an old conversation must not pop a purchase dialog.
          if (e.type === "cart" && e.confirm_cart_id) setConfirmCartId(e.confirm_cart_id as string);
        }
        else return ts;
        return [...ts.slice(0, -1), last];
      });
    },
    [sessionId, setConfirmCartId],
  );
  const reply = useStream(onEvent);
  const { stop } = reply;
  useEffect(() => stop, [visit, stop]); // leaving a conversation stops its reply

  const send = (raw: string, productId?: string) => {
    const text = raw.trim();
    if (!text || reply.isStreaming) return;
    setTurns((ts) => [...ts, { key: crypto.randomUUID(), text, steps: [], startedAt: Date.now() }]);
    if (!productId) setDraft(""); // a shop button must not eat what the shopper is typing
    void reply
      .start((signal) => api.chat(text, sessionId, signal, productId))
      .then(() => {
        void qc.invalidateQueries({ queryKey: ["sessions"] });
        void qc.invalidateQueries({ queryKey: ["catalog"] }); // the shop follows the new filters
      });
  };

  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions }); // shared with the sidebar
  const shown = [...(history.data?.turns.map(fromStored) ?? []), ...turns];
  const lastTurn = turns[turns.length - 1];
  const { setPicks, setChatOpen, chatOpen, chatFull, setChatFull, senderRef, setChatBusy } = useShopState(); // chatOpen: a hidden panel cannot scroll
  useEffect(() => {
    senderRef.current = send;
  });
  useEffect(() => setChatBusy(reply.isStreaming), [reply.isStreaming, setChatBusy]);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [shown.length, lastTurn?.steps.length, lastTurn?.outcome, lastTurn?.message, chatOpen]);

  // The newest answer decides what is pinned in the shop: a cart pins its picks, anything else clears them.
  const latest = [...shown].reverse().find((t) => t.outcome)?.outcome;
  const picks = latest?.type === "cart" ? latest : null;
  useEffect(() => setPicks(picks), [picks, setPicks]); // the provider ignores the same carts arriving again

  // A conversation the shop's filters started has no turns yet: still the welcome screen.
  const empty = shown.length === 0 && (!sessionId || history.isSuccess);
  const title = sessions.data?.find((s) => s.session_id === sessionId)?.title ?? shown[0]?.text;

  return (
    <div className="flex h-svh min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-2 border-b-[0.5px] border-lk-border px-4">
        <div className="flex min-w-0 flex-1 flex-col">
          <span className="text-sm font-semibold text-lk-ink">Assistant</span>
          {title && <span className="truncate text-xs text-lk-muted">{title}</span>}
        </div>
        <button
          type="button"
          aria-label={chatFull ? "Exit full screen" : "Full screen"}
          title={chatFull ? "Exit full screen (Esc)" : "Full screen"}
          onClick={() => setChatFull(!chatFull)}
          className="hidden size-8 items-center justify-center rounded-md text-lk-muted hover:bg-lk-bg-muted lg:flex"
        >
          {chatFull ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
        </button>
        <button
          type="button"
          aria-label="Back to the shop"
          onClick={() => setChatOpen(false)}
          className="flex size-8 items-center justify-center rounded-md text-lk-muted hover:bg-lk-bg-muted lg:hidden"
        >
          <X className="size-4" />
        </button>
      </header>

      {empty ? (
        <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-end gap-5 px-4 pb-4">
          <div className="flex flex-col gap-1.5">
            <h2 className="font-heading text-2xl font-semibold text-lk-strong">Find your next pair</h2>
            <p className="text-sm text-lk-muted">
              Describe the frames you want: shape, colour, budget, lenses and where to deliver. The shop narrows as
              you talk. Any language works.
            </p>
          </div>
          <QuickReplies replies={EXAMPLES} onPick={send} />
          <div className="flex w-full flex-col">
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={send}
              streaming={reply.isStreaming}
              onStop={reply.stop}
              placeholder="What are you looking for?"
            />
          </div>
        </div>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
              {history.isPending && history.fetchStatus === "fetching" && (
                <p className="flex items-center gap-2 text-xs text-lk-faint">
                  <Spinner /> Loading conversation
                </p>
              )}
              {history.isError && (
                <p role="alert" className="text-sm text-lk-red">
                  Could not open this conversation: {history.error.message}.{" "}
                  <Link href="/" className="text-lk-indigo underline-offset-4 hover:underline">
                    Start a new one
                  </Link>
                </p>
              )}
              {shown.map((t, i) => {
                const latest = i === shown.length - 1;
                return (
                  <TurnView
                    key={t.key}
                    turn={t}
                    streaming={latest && reply.isStreaming}
                    error={latest ? reply.error : null}
                    onReply={latest ? send : undefined}
                  />
                );
              })}
              <div ref={end} />
            </div>
          </div>
          <div className="shrink-0 pb-4">
            <div className="mx-auto w-full max-w-3xl px-4">
              <Composer
                value={draft}
                onChange={setDraft}
                onSend={send}
                streaming={reply.isStreaming}
                onStop={reply.stop}
                placeholder="Change anything, e.g. “nahi, brown chahiye”"
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function TurnView({
  turn,
  streaming,
  error,
  onReply,
}: {
  turn: Turn;
  streaming: boolean;
  error: string | null;
  onReply?: (text: string) => void; // only the newest turn offers replies: older questions are answered
}) {
  return (
    <div className="flex flex-col gap-3">
      <p className="max-w-[85%] self-end rounded-xl bg-lk-indigo-soft px-3.5 py-2.5 text-sm whitespace-pre-wrap text-lk-ink">
        {turn.text}
      </p>
      <div className="flex flex-col gap-3">
        <Thinking steps={turn.steps} streaming={streaming} startedAt={turn.startedAt} totalMs={turn.latencyMs} />
        {(turn.message || error || turn.failed) && (
          <div className="max-w-[85%] self-start rounded-xl border-[0.5px] border-lk-border bg-white px-3.5 py-2.5 text-sm text-lk-ink">
            {turn.message && <p className="whitespace-pre-wrap">{turn.message}</p>}
            {(error || turn.failed) && (
              <p role="alert" className="text-lk-red">
                {error ?? "Something went wrong with this request. Please try again."}
              </p>
            )}
          </div>
        )}
        {turn.outcome?.type === "cart" ? (
          <PicksNote count={turn.outcome.options.length} />
        ) : (
          turn.outcome && onReply && <OutcomeView outcome={turn.outcome} onReply={onReply} />
        )}
        {turn.requestId && !streaming && <Feedback requestId={turn.requestId} />}
      </div>
    </div>
  );
}

function PicksNote({ count }: { count: number }) {
  const { setChatOpen, setChatFull } = useShopState();
  return (
    <button
      type="button"
      onClick={() => {
        setChatOpen(false);
        setChatFull(false);
        document.getElementById("assistant-picks")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }}
      className="flex items-center gap-1.5 self-start rounded-md text-xs font-medium text-lk-indigo underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
    >
      <ArrowLeft className="size-3.5" aria-hidden />
      {count} verified pick{count === 1 ? "" : "s"} pinned at the top of the shop
    </button>
  );
}

function Composer({
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: (text: string) => void;
  onStop: () => void;
  streaming: boolean;
  placeholder: string;
}) {
  return (
    <form
      className="flex w-full flex-col gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        onSend(value);
      }}
    >
      <div className="flex items-end gap-2 rounded-xl border-[0.5px] border-lk-border bg-white p-2 shadow-lk focus-within:border-lk-indigo-border">
        <textarea
          aria-label="Message"
          rows={1}
          placeholder={placeholder}
          className="max-h-48 min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-lk-ink outline-none [field-sizing:content] placeholder:text-lk-faint"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onSend(value);
            }
          }}
        />
        {/* Distinct keys: a reused <button> turning into type="submit" mid-click would resubmit. */}
        {streaming ? (
          <button
            key="stop"
            type="button"
            aria-label="Stop"
            onClick={onStop}
            className="flex size-9 shrink-0 items-center justify-center rounded-full border border-lk-strong text-lk-strong"
          >
            <Square className="size-3.5 fill-current" />
          </button>
        ) : (
          <button
            key="send"
            type="submit"
            aria-label="Send"
            disabled={!value.trim()}
            className="flex size-9 shrink-0 items-center justify-center rounded-full bg-lk-navy text-white transition-opacity disabled:opacity-30"
          >
            <ArrowUp className="size-4" />
          </button>
        )}
      </div>
      <p className="px-2 text-xs text-lk-faint">Orders are cash on delivery and are only placed when you confirm.</p>
    </form>
  );
}
