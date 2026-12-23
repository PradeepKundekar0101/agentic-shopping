"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowUp, Maximize2, Mic, Minimize2, Square, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { FacePhoto, type FaceScan } from "@/components/face-photo";
import { Feedback, OutcomeView, QuickReplies, rupees } from "@/components/shop";
import { useShopState } from "@/components/shop-state";
import { Spinner } from "@/components/ui/spinner";
import { Thinking } from "@/components/thinking";
import { useStream } from "@/hooks/use-stream";
import { api, type CartOption, type Outcome, type Step, type StoredTurn, type StreamEvent, type TraceInfo } from "@/lib/api";
import { cn } from "@/lib/utils";

type Turn = {
  key: string;
  text: string;
  image?: string; // a face photo with its mesh, as a data URL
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
          choices: r.choices ?? [],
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
    image: r.image,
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
      if (e.type === "message") {
        // the turn is saved by now; the stream itself ends later, after the review
        void qc.invalidateQueries({ queryKey: ["sessions"] });
        void qc.invalidateQueries({ queryKey: ["catalog"] }); // the shop follows the new filters
        void qc.invalidateQueries({ queryKey: ["profile"] }); // the assistant may have saved delivery details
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
    [sessionId, setConfirmCartId, qc],
  );
  const reply = useStream(onEvent);
  const { stop } = reply;
  useEffect(() => stop, [visit, stop]); // leaving a conversation stops its reply

  // The reply is in once its message arrives; the stream then stays open for the after-the-answer review, which
  // must not keep the shopper from sending the next message.
  const answering = reply.isStreaming && turns[turns.length - 1]?.message === undefined;

  const send = (raw: string, productId?: string, image?: string) => {
    const text = raw.trim();
    if (!text || answering) return;
    setTurns((ts) => [...ts, { key: crypto.randomUUID(), text, image, steps: [], startedAt: Date.now() }]);
    if (text === draft.trim()) setDraft(""); // a shop button or a photo must not eat what the shopper is typing
    void reply.start((signal) => api.chat(text, sessionId, signal, productId, image));
  };

  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions }); // shared with the sidebar
  const shown = [...(history.data?.turns.map(fromStored) ?? []), ...turns];
  const lastTurn = turns[turns.length - 1];
  const { setPicks, setChatOpen, chatOpen, chatFull, setChatFull, senderRef, setChatBusy } = useShopState(); // chatOpen: a hidden panel cannot scroll
  useEffect(() => {
    senderRef.current = send;
  });
  useEffect(() => setChatBusy(answering), [answering, setChatBusy]);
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
              streaming={answering}
              onStop={reply.stop}
              onPhoto={(scan) => send(scan.message, undefined, scan.image)}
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
                    streaming={latest && answering}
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
                streaming={answering}
                onStop={reply.stop}
                onPhoto={(scan) => send(scan.message, undefined, scan.image)}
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
      {turn.image ? (
        <div className="flex max-w-[85%] flex-col gap-1 self-end rounded-xl bg-lk-indigo-soft p-1.5">
          {/* eslint-disable-next-line @next/next/no-img-element -- a data URL made in the browser */}
          <img src={turn.image} alt="Your face photo, mapped" className="w-56 rounded-lg" />
          <p className="px-2 py-1 text-sm whitespace-pre-wrap text-lk-ink">{turn.text}</p>
        </div>
      ) : (
        <p className="max-w-[85%] self-end rounded-xl bg-lk-indigo-soft px-3.5 py-2.5 text-sm whitespace-pre-wrap text-lk-ink">
          {turn.text}
        </p>
      )}
      <div className="flex flex-col gap-3">
        <Thinking steps={turn.steps} streaming={streaming} startedAt={turn.startedAt} totalMs={turn.latencyMs} />
        {(turn.message || error || turn.failed) && (
          <div className="max-w-[85%] self-start rounded-xl border-[0.5px] border-lk-border bg-white px-3.5 py-2.5 text-sm text-lk-ink">
            {turn.message && (
              <p className="whitespace-pre-wrap">
                <Bolded text={turn.message} />
              </p>
            )}
            {(error || turn.failed) && (
              <p role="alert" className="text-lk-red">
                {error ?? "Something went wrong with this request. Please try again."}
              </p>
            )}
          </div>
        )}
        {turn.outcome?.type === "cart" ? (
          <>
            <ChatPicks options={turn.outcome.options} />
            {onReply && !!turn.outcome.choices?.length && (
              <QuickReplies replies={turn.outcome.choices} onPick={onReply} />
            )}
          </>
        ) : (
          turn.outcome && onReply && <OutcomeView outcome={turn.outcome} onReply={onReply} />
        )}
        {turn.requestId && !streaming && <Feedback requestId={turn.requestId} />}
      </div>
    </div>
  );
}

/** The assistant marks key facts (frame, price, offer, delivery) as **bold**. Only that markup is read, so a reply
 * can never inject HTML. */
function Bolded({ text }: { text: string }) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) =>
    i % 2 ? (
      <strong key={i} className="font-semibold text-lk-strong">
        {part}
      </strong>
    ) : (
      part
    ),
  );
}

/** The verified picks, small, in the chat; the full cards (and ordering) stay pinned at the top of the shop. */
function ChatPicks({ options }: { options: CartOption[] }) {
  const { setChatOpen, setChatFull } = useShopState();
  const toShop = () => {
    setChatOpen(false);
    setChatFull(false);
    document.getElementById("assistant-picks")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const sorted = [...options].sort((a, b) => a.rank - b.rank);
  return (
    <div className="flex flex-col gap-2">
      <ul className="-mx-1 flex snap-x gap-2 overflow-x-auto px-1 pb-1" aria-label="Verified picks">
        {sorted.map(({ cart_id, line }) => (
          <li key={cart_id} className="w-36 shrink-0 snap-start">
            <button
              type="button"
              onClick={toShop}
              title={line.product_name}
              className="flex w-full flex-col overflow-hidden rounded-lg border-[0.5px] border-lk-border bg-white text-left transition-shadow hover:shadow-lk focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
            >
              <span className="flex aspect-[2/1] items-center justify-center bg-lk-bg-muted">
                {line.image_url && (
                  // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
                  <img src={line.image_url} alt="" className="size-full object-contain" />
                )}
              </span>
              <span className="flex flex-col gap-0.5 p-2">
                <span className="line-clamp-2 min-h-8 text-xs leading-4 text-lk-ink">{line.product_name}</span>
                <span className="text-xs text-lk-faint">{line.frame_shape}</span>
                <span className="text-sm font-semibold text-lk-strong tabular-nums">{rupees(line.total)}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={toShop}
        className="flex items-center gap-1.5 self-start rounded-md text-xs font-medium text-lk-indigo underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
      >
        <ArrowLeft className="size-3.5" aria-hidden />
        Order from the {options.length} verified pick{options.length === 1 ? "" : "s"} pinned at the top of the shop
      </button>
    </div>
  );
}

function Composer({
  value,
  onChange,
  onSend,
  onStop,
  onPhoto,
  streaming,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: (text: string) => void;
  onPhoto: (scan: FaceScan) => void;
  onStop: () => void;
  streaming: boolean;
  placeholder: string;
}) {
  const dictation = useDictation(value, onChange);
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
        {dictation.supported && (
          <button
            type="button"
            aria-label={dictation.listening ? "Stop dictation" : "Speak your message"}
            aria-pressed={dictation.listening}
            title={dictation.listening ? "Stop dictation" : "Speak your message"}
            onClick={dictation.toggle}
            className={cn(
              "flex size-9 shrink-0 items-center justify-center rounded-full",
              dictation.listening
                ? "animate-pulse bg-lk-red/10 text-lk-red"
                : "text-lk-muted hover:bg-lk-bg-muted hover:text-lk-strong",
            )}
          >
            <Mic className="size-4" />
          </button>
        )}
        <FacePhoto onFace={onPhoto} disabled={streaming} />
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
      {dictation.error ? (
        <p role="alert" className="px-2 text-xs text-lk-red">
          {dictation.error}
        </p>
      ) : (
        <p className="px-2 text-xs text-lk-faint">
          {dictation.listening
            ? "Listening… tap the mic again when you are done."
            : "Orders are cash on delivery and are only placed when you confirm."}
        </p>
      )}
    </form>
  );
}

// The Web Speech API is not in TypeScript's DOM types yet; this is the part we use.
type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
};
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | undefined {
  if (typeof window === "undefined") return undefined;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

const DICTATION_ERRORS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser to speak your message.",
  "service-not-allowed": "Microphone access is blocked. Allow it in your browser to speak your message.",
  "no-speech": "I didn't hear anything. Tap the mic and try again.",
  "audio-capture": "No microphone found.",
  network: "Speech recognition needs an internet connection.",
};

/** Mic input: what the shopper says is written into the message box live, after anything already typed. */
function useDictation(value: string, onChange: (v: string) => void) {
  const [supported] = useState(() => !!recognitionCtor());
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recognition | null>(null);
  useEffect(() => () => rec.current?.stop(), []);

  const toggle = () => {
    if (rec.current) return rec.current.stop();
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    const r = new Ctor();
    r.lang = "en-IN"; // Indian English, which also copes with Hinglish
    r.continuous = true;
    r.interimResults = true;
    const before = value.trimEnd();
    r.onresult = (e) => {
      const said = Array.from(e.results, (res) => res[0].transcript).join("").trim();
      onChange(before && said ? `${before} ${said}` : before || said);
    };
    r.onerror = (e) => e.error !== "aborted" && setError(DICTATION_ERRORS[e.error] ?? "Speech recognition stopped.");
    r.onend = () => {
      rec.current = null;
      setListening(false);
    };
    rec.current = r;
    setError(null);
    setListening(true);
    r.start();
  };

  return { supported, listening, error, toggle };
}
