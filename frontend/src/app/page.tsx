"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Streamdown } from "streamdown";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useStream } from "@/hooks/use-stream";
import { api } from "@/lib/api";

const MAX_IMAGES = 4; // matches the backend limit

export default function Home() {
  const [message, setMessage] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });
  const reply = useStream();

  const previews = useMemo(() => images.map((f) => URL.createObjectURL(f)), [images]);
  useEffect(() => () => previews.forEach((url) => URL.revokeObjectURL(url)), [previews]);

  const services = health.data
    ? (["anthropic", "supabase", "langfuse"] as const).map((k) => [k, health.data[k]] as const)
    : [];

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 px-6 py-16">
      <header className="flex flex-col gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">Vision Hack</h1>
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

      <Card>
        <CardHeader>
          <CardTitle>Ask Claude</CardTitle>
          <CardDescription>
            Next.js → FastAPI → LangGraph → {health.data?.model ?? "Claude"}. Attach up to{" "}
            {MAX_IMAGES} images.
          </CardDescription>
        </CardHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (message.trim()) reply.start((signal) => api.chat(message, images, signal));
          }}
        >
          <CardContent className="flex flex-col gap-3">
            <Textarea
              aria-label="Message"
              placeholder="Say hello, or ask about an image..."
              value={message}
              onChange={(e) => setMessage(e.target.value)}
            />
            {images.length > 0 && (
              <ul className="flex flex-wrap gap-2" aria-label="Attached images">
                {images.map((file, i) => (
                  <li key={previews[i]} className="relative">
                    {/* eslint-disable-next-line @next/next/no-img-element -- local blob preview */}
                    <img
                      src={previews[i]}
                      alt={file.name}
                      className="size-16 rounded-md border object-cover"
                    />
                    <button
                      type="button"
                      aria-label={`Remove ${file.name}`}
                      onClick={() => setImages(images.filter((_, j) => j !== i))}
                      className="absolute -top-1.5 -right-1.5 flex size-5 items-center justify-center rounded-full bg-foreground text-xs text-background"
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
          <CardFooter className="mt-4 gap-2">
            <input
              ref={fileInput}
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif"
              multiple
              hidden
              onChange={(e) => {
                setImages([...images, ...(e.target.files ?? [])].slice(0, MAX_IMAGES));
                e.target.value = ""; // allow picking the same file again
              }}
            />
            <Button
              type="button"
              variant="outline"
              disabled={images.length >= MAX_IMAGES}
              onClick={() => fileInput.current?.click()}
            >
              Add image
            </Button>
            {/* Distinct keys: if React reused one <button>, it would turn into
                type="submit" mid-click and Stop would resubmit the form. */}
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
          </CardFooter>
        </form>
      </Card>

      {reply.error && (
        <p role="alert" className="text-sm text-destructive">
          {reply.error}
        </p>
      )}
      {reply.text && (
        <Card>
          <CardContent aria-live="polite">
            <Streamdown isAnimating={reply.isStreaming}>{reply.text}</Streamdown>
          </CardContent>
        </Card>
      )}
    </main>
  );
}
