"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { OutcomeView, ReviewQueue, Steps, TurnFooter } from "@/components/shop";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useStream } from "@/hooks/use-stream";
import { api, type Outcome, type Step, type StreamEvent, type TraceInfo } from "@/lib/api";

type Turn = {
  id: number;
  text: string;
  steps: Step[];
  message?: string;
  outcome?: Outcome;
  trace?: TraceInfo;
};

const EXAMPLE = "black rectangle frames for a wide face, under Rs 2,000, blue-cut lenses, delivered to Pune by Friday";

export default function Home() {
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });

  // Every event belongs to the newest turn: only one request streams at a time.
  const onEvent = useCallback((e: StreamEvent) => {
    if (e.type === "session") {
      setSessionId(e.session_id as string);
      return;
    }
    setTurns((ts) => {
      const last = { ...ts[ts.length - 1] };
      if (e.type === "step") last.steps = [...last.steps, e as Step];
      else if (e.type === "message") last.message = e.text as string;
      else if (e.type === "trace") last.trace = e as TraceInfo;
      else if (e.type === "clarify" || e.type === "cart" || e.type === "no_cart") last.outcome = e as Outcome;
      else return ts;
      return [...ts.slice(0, -1), last];
    });
  }, []);
  const reply = useStream(onEvent);

  const send = (text: string) => {
    if (!text.trim() || reply.isStreaming) return;
    setTurns((ts) => [...ts, { id: ts.length, text, steps: [] }]);
    setMessage("");
    reply.start((signal) => api.chat(text, sessionId, signal));
  };

  const services = health.data
    ? (["anthropic", "database", "langfuse"] as const).map((k) => [k, health.data[k]] as const)
    : [];

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 pt-12">
      <header className="flex flex-col gap-3">
        <div className="flex items-baseline justify-between gap-4">
          <h1 className="text-3xl font-semibold tracking-tight">Lenskart shopping agent</h1>
          {sessionId && (
            <Button
              size="sm"
              variant="ghost"
              disabled={reply.isStreaming}
              onClick={() => {
                setSessionId(null);
                setTurns([]);
              }}
            >
              New session
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {health.isPending && <Spinner />}
          {health.isError && <Badge variant="destructive">API offline</Badge>}
          {health.data && <Badge>API online</Badge>}
          {services.map(([name, ok]) => (
            <Badge key={name} variant={ok ? "secondary" : "outline"}>
              {name}: {ok ? "configured" : "missing"}
            </Badge>
          ))}
        </div>
      </header>

      <section className="flex flex-1 flex-col gap-6" aria-label="Conversation" aria-live="polite">
        {turns.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Describe what you want in any language. For example:{" "}
            <button
              type="button"
              className="text-left text-foreground underline underline-offset-4"
              onClick={() => setMessage(EXAMPLE)}
            >
              {EXAMPLE}
            </button>
          </p>
        )}
        {turns.map((t, i) => {
          const streaming = reply.isStreaming && i === turns.length - 1;
          return (
            <div key={t.id} className="flex flex-col gap-3">
              <p className="self-end rounded-lg bg-primary px-3 py-2 text-sm text-primary-foreground">
                {t.text}
              </p>
              <Card size="sm">
                <CardContent className="flex flex-col gap-3">
                  <Steps steps={t.steps} streaming={streaming} />
                  {t.message && <p className="text-sm">{t.message}</p>}
                  {t.outcome && <OutcomeView outcome={t.outcome} onRelax={setMessage} />}
                  {i === turns.length - 1 && reply.error && (
                    <p role="alert" className="text-sm text-destructive">
                      {reply.error}
                    </p>
                  )}
                  {t.trace && <TurnFooter trace={t.trace} />}
                </CardContent>
              </Card>
            </div>
          );
        })}
      </section>

      <ReviewQueue />

      <form
        className="sticky bottom-0 flex gap-2 border-t bg-background py-4"
        onSubmit={(e) => {
          e.preventDefault();
          send(message);
        }}
      >
        <Textarea
          aria-label="Message"
          placeholder={sessionId ? "Change anything, e.g. “nahi, brown chahiye”" : "What are you looking for?"}
          className="min-h-10 flex-1"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(message);
            }
          }}
        />
        {/* Distinct keys: a reused <button> turning into type="submit" mid-click would resubmit. */}
        {reply.isStreaming ? (
          <Button key="stop" type="button" variant="secondary" onClick={reply.stop}>
            <Spinner />
            Stop
          </Button>
        ) : (
          <Button key="send" type="submit" disabled={!message.trim()}>
            Send
          </Button>
        )}
      </form>
    </main>
  );
}
