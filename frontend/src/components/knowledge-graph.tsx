"use client";

import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import { select } from "d3-selection";
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom";
import { Maximize, Minus, Network, Plus, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { api, type GraphEdge, type GraphNode, type KnowledgeGraph } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Node kinds as the shopper would name them, with their colour and size. Order is the legend's order. */
const KINDS: Record<string, { label: string; color: string; r: number }> = {
  Customer: { label: "You", color: "#000042", r: 20 },
  Session: { label: "Conversation", color: "#4338ca", r: 12 },
  Constraint: { label: "Asked for", color: "#64748b", r: 6 },
  Product: { label: "Frame", color: "#ee7600", r: 8 },
  Brand: { label: "Brand", color: "#0891b2", r: 10 },
  Shape: { label: "Shape", color: "#7c3aed", r: 10 },
  Color: { label: "Colour", color: "#a3a3a3", r: 10 },
  FrameType: { label: "Frame type", color: "#0d9488", r: 10 },
  SizeBand: { label: "Size", color: "#ca8a04", r: 9 },
  FaceProfile: { label: "Face", color: "#db2777", r: 10 },
  Prescription: { label: "Prescription", color: "#2563eb", r: 10 },
  Lens: { label: "Lens", color: "#16a34a", r: 9 },
};
const kindOf = (k: string) => KINDS[k] ?? { label: k, color: "#94a3b8", r: 8 };

/** Relations: how they read in a sentence, and how they are drawn. */
const RELATIONS: Record<string, { label: string; stroke: string; dash?: string; width?: number; length: number }> = {
  FOR: { label: "conversation of", stroke: "#4338ca", length: 130 },
  HAS_CONSTRAINT: { label: "asked for", stroke: "#94a3b8", length: 60 },
  SUPERSEDED_BY: { label: "changed to", stroke: "#94a3b8", dash: "3 3", length: 40 },
  SHOWN: { label: "was shown", stroke: "#ee7600", length: 100 },
  REJECTED: { label: "dropped after a change", stroke: "#dc2626", dash: "5 4", length: 100 },
  CHOSE: { label: "ordered", stroke: "#10b981", width: 2.5, length: 90 },
  PREFERS: { label: "likes", stroke: "#10b981", length: 170 },
  AVOIDS: { label: "avoids", stroke: "#dc2626", dash: "5 4", width: 1.5, length: 170 },
  BOUGHT: { label: "bought", stroke: "#10b981", length: 130 },
  HAS_FACE: { label: "face", stroke: "#db2777", length: 70 },
  HAS_RX: { label: "prescription", stroke: "#2563eb", length: 70 },
  FITS: { label: "fits size", stroke: "#ca8a04", length: 50 },
  SUITS: { label: "suits shape", stroke: "#db2777", dash: "4 3", length: 60 },
  NEEDS: { label: "needs lens", stroke: "#16a34a", length: 50 },
  OF_BRAND: { label: "brand", stroke: "#d4d4d4", length: 80 },
  HAS_SHAPE: { label: "shape", stroke: "#d4d4d4", length: 80 },
  HAS_COLOR: { label: "colour", stroke: "#d4d4d4", length: 80 },
  OF_TYPE: { label: "frame type", stroke: "#d4d4d4", length: 80 },
};
const relationOf = (t: string) => RELATIONS[t] ?? { label: t.toLowerCase(), stroke: "#d4d4d4", length: 60 };

const FIELDS: Record<string, string> = {
  classification: "Type",
  shapes: "Shape",
  colors: "Colour",
  frame_types: "Frame type",
  brands: "Brand",
  gender: "For",
  face: "Face",
  face_shape: "Face shape",
  face_unsure: "Face",
  needs_lens: "Lenses",
  lens_feature: "Lens",
  rx: "Power",
  max_total: "Budget",
  city: "Deliver to",
  within_days: "Within",
  customer_id: "Customer",
  avoid_shapes: "No shape",
  avoid_colors: "No colour",
  avoid_frame_types: "No frame type",
  style_query: "Style",
};

// Colour nodes wear their own colour; unknown words keep the default grey.
const SWATCHES: Record<string, string> = {
  black: "#111111", brown: "#7c4a21", blue: "#2563eb", gold: "#d4a017", silver: "#b8bec7", gunmetal: "#53565a",
  grey: "#8a8f98", gray: "#8a8f98", red: "#dc2626", green: "#16a34a", pink: "#ec4899", purple: "#9333ea",
  violet: "#8b5cf6", white: "#f5f5f5", transparent: "#e2e8f0", crystal: "#e2e8f0", tortoise: "#8b5a2b",
  orange: "#f97316", yellow: "#eab308", copper: "#b87333", rose: "#e8a0a8",
};

type Node = SimulationNodeDatum & GraphNode & { r: number };
type Link = SimulationLinkDatum<Node> & Omit<GraphEdge, "source" | "target">;

function parse(v: unknown): unknown {
  if (typeof v !== "string") return v;
  try {
    return JSON.parse(v);
  } catch {
    return v;
  }
}

function show(v: unknown): string {
  const x = parse(v);
  if (Array.isArray(x)) return x.join(", ");
  if (x === true) return "yes";
  if (x === false) return "no";
  if (x && typeof x === "object") return "given";
  if (typeof x === "string" && /^\d{4}-\d\d-\d\dT/.test(x)) return format(new Date(x), "d MMM yyyy, HH:mm");
  return String(x ?? "");
}

/** "Knowledge graph" in the sidebar: what the assistant's Neo4j memory holds about this shopper. */
export function KnowledgeGraphPanel({ sessionId, trigger }: { sessionId: string | null; trigger: React.ReactElement }) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger render={trigger}>
        <Network aria-hidden />
        <span>Knowledge graph</span>
      </SheetTrigger>
      <SheetContent side="right" className="w-full gap-0 p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-6xl">
        {open && <Explorer sessionId={sessionId} />}
      </SheetContent>
    </Sheet>
  );
}

function Explorer({ sessionId }: { sessionId: string | null }) {
  const [scope, setScope] = useState<"session" | "all">(sessionId ? "session" : "all");
  const filter = scope === "session" ? sessionId : null;
  const q = useQuery({ queryKey: ["graph", filter], queryFn: () => api.graph(filter), retry: false });
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions }); // titles for conversation nodes
  const titles = useMemo(
    () => new Map(sessions.data?.map((s) => [`Session:${s.session_id}`, s.title]) ?? []),
    [sessions.data],
  );
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);

  const g = q.data;
  const title = (n: GraphNode) => nodeTitle(n, g?.me, titles);
  const counts = useMemo(() => {
    const c = new Map<string, number>();
    g?.nodes.forEach((n) => c.set(n.kind, (c.get(n.kind) ?? 0) + 1));
    return c;
  }, [g]);
  const remembered = (g?.nodes.length ?? 0) > 1;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SheetHeader className="gap-3 border-b-[0.5px] border-lk-border px-5 pt-5 pb-4">
        <div className="flex flex-col gap-0.5 pr-8">
          <SheetTitle className="font-heading text-xl font-semibold text-lk-strong">Knowledge graph</SheetTitle>
          <SheetDescription className="text-xs text-lk-muted">
            What the assistant remembers about you in its Neo4j memory: your conversations, what you asked for, the
            frames it showed you, and the likes and dislikes it carries into your next conversation.
          </SheetDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div role="radiogroup" aria-label="Which memory" className="flex rounded-lg bg-lk-bg-muted p-0.5 text-xs">
            {(
              [
                ["session", "This conversation"],
                ["all", "Everything"],
              ] as const
            ).map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={scope === v}
                disabled={v === "session" && !sessionId}
                onClick={() => {
                  setScope(v);
                  setSelected(null);
                }}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition-colors disabled:opacity-40",
                  scope === v ? "bg-white text-lk-ink shadow-sm" : "text-lk-muted hover:text-lk-ink",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          {g && (
            <span className="text-xs text-lk-faint tabular-nums">
              {g.nodes.length} nodes · {g.edges.length} links
            </span>
          )}
          <button
            type="button"
            onClick={() => void q.refetch()}
            disabled={q.isFetching}
            aria-label="Refresh"
            title="Refresh"
            className="ml-auto flex size-7 items-center justify-center rounded-md text-lk-muted hover:bg-lk-bg-muted disabled:opacity-50"
          >
            <RefreshCw className={cn("size-3.5", q.isFetching && "animate-spin")} />
          </button>
        </div>
      </SheetHeader>

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="relative min-h-80 flex-1 overflow-hidden bg-[radial-gradient(circle,#e5e5e5_1px,transparent_1px)] bg-[size:22px_22px]">
          {q.isPending ? (
            <p className="flex h-full items-center justify-center gap-2 text-sm text-lk-faint">
              <Spinner /> Reading the graph
            </p>
          ) : q.isError ? (
            <p role="alert" className="flex h-full items-center justify-center px-6 text-center text-sm text-lk-red">
              {q.error.message}
            </p>
          ) : !remembered ? (
            <div className="flex h-full flex-col items-center justify-center gap-1 px-6 text-center">
              <p className="text-sm font-medium text-lk-ink">Nothing remembered yet</p>
              <p className="max-w-sm text-sm text-lk-muted">
                Tell the assistant what you like. Each answer adds what you asked for and what it showed you here.
              </p>
            </div>
          ) : (
            <>
              <Canvas
                graph={g!}
                hidden={hidden}
                selected={selected}
                onSelect={setSelected}
                title={title}
              />
              <Legend
                counts={counts}
                hidden={hidden}
                onToggle={(k) =>
                  setHidden((h) => {
                    const next = new Set(h);
                    if (next.has(k)) next.delete(k);
                    else next.add(k);
                    return next;
                  })
                }
              />
            </>
          )}
        </div>
        {g && remembered && (
          <Details graph={g} selected={selected} onSelect={setSelected} title={title} />
        )}
      </div>
    </div>
  );
}

function nodeTitle(n: GraphNode, me: string | undefined, titles: Map<string, string>): string {
  const p = n.props;
  if (n.kind === "Customer") return n.id === me ? "You" : `Customer ${p.id}`;
  if (n.kind === "Session") return titles.get(n.id) ?? "Conversation";
  if (n.kind === "Constraint" && p.field === "face_unsure") return "Face: not sure";
  if (n.kind === "Constraint") return `${FIELDS[p.field as string] ?? p.field}: ${show(p.value)}`;
  if (n.kind === "FaceProfile") return [p.proportion, p.shape].filter(Boolean).join(" · ") || "Face";
  if (n.kind === "Prescription") return "Prescription";
  return String(p.name ?? p.id ?? n.id);
}

function Legend({
  counts,
  hidden,
  onToggle,
}: {
  counts: Map<string, number>;
  hidden: Set<string>;
  onToggle: (kind: string) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Show or hide kinds"
      className="absolute top-3 left-3 flex max-w-[calc(100%-1.5rem)] flex-wrap gap-1.5"
    >
      {Object.keys(KINDS)
        .filter((k) => counts.has(k) && k !== "Customer")
        .map((k) => {
          const on = !hidden.has(k);
          return (
            <button
              key={k}
              type="button"
              aria-pressed={on}
              onClick={() => onToggle(k)}
              className={cn(
                "flex h-7 items-center gap-1.5 rounded-full border-[0.5px] bg-white/90 px-2.5 text-xs shadow-sm backdrop-blur transition-opacity focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none",
                on ? "border-lk-border-2 text-lk-ink" : "border-lk-border text-lk-faint opacity-60",
              )}
            >
              <span
                aria-hidden
                className={cn("size-2.5 rounded-full", !on && "opacity-40")}
                style={{ background: KINDS[k].color }}
              />
              {KINDS[k].label}
              <span className="text-lk-faint tabular-nums">{counts.get(k)}</span>
            </button>
          );
        })}
    </div>
  );
}

function Canvas({
  graph,
  hidden,
  selected,
  onSelect,
  title,
}: {
  graph: KnowledgeGraph;
  hidden: Set<string>;
  selected: string | null;
  onSelect: (id: string | null) => void;
  title: (n: GraphNode) => string;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const zoomer = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const sim = useRef<Simulation<Node, Link> | null>(null);
  const placed = useRef(new Map<string, Node>()); // positions survive refetches and kind toggles
  const fitted = useRef(false);
  const touched = useRef(false); // the shopper zoomed or panned: stop re-framing for them
  const [view, setView] = useState<ZoomTransform>(zoomIdentity);
  const viewRef = useRef(view);
  const [, setTick] = useState(0);
  const [hover, setHover] = useState<string | null>(null);
  const [nodes, setNodes] = useState<Node[]>([]);
  const [links, setLinks] = useState<Link[]>([]);

  const fit = () => {
    const el = svg.current;
    const ns = sim.current?.nodes() ?? [];
    if (!el || !zoomer.current || ns.length === 0) return;
    const xs = ns.map((n) => n.x ?? 0);
    const ys = ns.map((n) => n.y ?? 0);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const { width, height } = el.getBoundingClientRect();
    const k = Math.min(1.2, (0.85 * width) / Math.max(x1 - x0, 1), (0.8 * height) / Math.max(y1 - y0, 1));
    const t = zoomIdentity.translate(width / 2 - (k * (x0 + x1)) / 2, height / 2 - (k * (y0 + y1)) / 2 + 16).scale(k);
    select(el).call(zoomer.current.transform, t);
  };
  const fitRef = useRef(fit);
  useEffect(() => {
    fitRef.current = fit;
  });

  useEffect(() => {
    const el = svg.current!;
    const z = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.15, 5])
      // nodes drag themselves; the background pans
      .filter((e: Event) => !(e.target as Element).closest?.("[data-node]") && !(e as MouseEvent).button)
      .on("zoom", (e: { transform: ZoomTransform; sourceEvent: Event | null }) => {
        if (e.sourceEvent) touched.current = true;
        viewRef.current = e.transform;
        setView(e.transform);
      });
    zoomer.current = z;
    select(el).call(z).on("dblclick.zoom", null);
    return () => void select(el).on(".zoom", null);
  }, []);

  useEffect(() => {
    const keep = (n: GraphNode) => !hidden.has(n.kind) || n.id === graph.me;
    const ns: Node[] = graph.nodes.filter(keep).map((n) => {
      const old = placed.current.get(n.id);
      return { ...n, r: kindOf(n.kind).r, x: old?.x, y: old?.y, vx: old?.vx, vy: old?.vy };
    });
    const ids = new Set(ns.map((n) => n.id));
    const ls: Link[] = graph.edges
      .filter((e) => ids.has(e.source) && ids.has(e.target))
      .map((e) => ({ ...e }));
    const me = ns.find((n) => n.id === graph.me);
    if (me) [me.fx, me.fy] = [0, 0]; // the shopper sits in the middle of their own memory
    placed.current = new Map(ns.map((n) => [n.id, n]));

    let frame = 0;
    const s = forceSimulation<Node, Link>(ns)
      .force(
        "link",
        forceLink<Node, Link>(ls)
          .id((n) => n.id)
          .distance((l) => relationOf(l.type).length)
          .strength((l) => (RELATIONS[l.type]?.stroke === "#d4d4d4" ? 0.25 : 0.7)),
      )
      .force("charge", forceManyBody<Node>().strength((n) => -140 - n.r * 22))
      .force("collide", forceCollide<Node>((n) => n.r + 14))
      .force("x", forceX(0).strength(0.03))
      .force("y", forceY(0).strength(0.03))
      .on("tick", () => {
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => setTick((t) => t + 1));
      })
      .on("end", () => {
        if (!touched.current) fitRef.current(); // the early frame was a guess; frame the settled layout
      });
    sim.current = s;
    setNodes(ns);
    setLinks(ls);
    // Frame the graph early instead of waiting for the layout to settle completely.
    const early = setTimeout(() => {
      if (!fitted.current) {
        fitted.current = true;
        fitRef.current();
      }
    }, 700);
    return () => {
      s.stop();
      cancelAnimationFrame(frame);
      clearTimeout(early);
    };
  }, [graph, hidden]);

  // Hovering (or selecting) a node lights up it and its neighbours; everything else steps back.
  const focus = hover ?? selected;
  const near = useMemo(() => {
    if (!focus) return null;
    const s = new Set([focus]);
    for (const l of links) {
      const [a, b] = [(l.source as Node).id, (l.target as Node).id];
      if (a === focus) s.add(b);
      if (b === focus) s.add(a);
    }
    return s;
  }, [focus, links]);

  const drag = useRef<{ node: Node; x: number; y: number; moved: boolean } | null>(null);
  const toGraph = (e: React.PointerEvent) => {
    const rect = svg.current!.getBoundingClientRect();
    return viewRef.current.invert([e.clientX - rect.left, e.clientY - rect.top]);
  };
  const onDown = (e: React.PointerEvent, node: Node) => {
    e.stopPropagation();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    drag.current = { node, x: e.clientX, y: e.clientY, moved: false };
  };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 3) return; // a click, not a drag
    if (!d.moved) {
      d.moved = true;
      sim.current?.alphaTarget(0.25).restart();
    }
    [d.node.fx, d.node.fy] = toGraph(e);
  };
  const onUp = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    (e.currentTarget as Element).releasePointerCapture(e.pointerId);
    if (!d.moved) return onSelect(d.node.id === selected ? null : d.node.id);
    sim.current?.alphaTarget(0);
    if (d.node.id !== graph.me) [d.node.fx, d.node.fy] = [null, null];
  };

  const zoomBy = (k: number) => svg.current && zoomer.current && select(svg.current).call(zoomer.current.scaleBy, k);
  const showLabel = (n: Node) => n.r >= 10 || view.k > 2 || near?.has(n.id) || n.id === selected;

  return (
    <>
      <svg
        ref={svg}
        className="size-full cursor-grab touch-none select-none active:cursor-grabbing"
        role="img"
        aria-label={`Knowledge graph with ${nodes.length} nodes and ${links.length} links`}
        onClick={(e) => e.target === svg.current && onSelect(null)}
      >
        <defs>
          <marker id="kg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M0 0L10 5L0 10z" fill="#94a3b8" />
          </marker>
        </defs>
        <g transform={view.toString()}>
          {links.map((l) => {
            const [a, b] = [l.source as Node, l.target as Node];
            const rel = relationOf(l.type);
            const lit = !near || (near.has(a.id) && near.has(b.id) && (a.id === focus || b.id === focus));
            const weight = typeof l.props.weight === "number" ? l.props.weight : 0;
            // stop the line at the target's edge so arrows and dashes read cleanly
            const dx = (b.x ?? 0) - (a.x ?? 0);
            const dy = (b.y ?? 0) - (a.y ?? 0);
            const len = Math.hypot(dx, dy) || 1;
            const [x2, y2] = [(b.x ?? 0) - (dx / len) * (b.r + 2), (b.y ?? 0) - (dy / len) * (b.r + 2)];
            return (
              <g key={`${a.id}-${l.type}-${b.id}`} className="transition-opacity duration-200" opacity={lit ? 1 : 0.08}>
                <line
                  x1={a.x}
                  y1={a.y}
                  x2={x2}
                  y2={y2}
                  stroke={rel.stroke}
                  strokeOpacity={near && lit ? 0.95 : 0.55}
                  strokeWidth={(rel.width ?? 1) + Math.min(weight, 3) * 0.8}
                  strokeDasharray={rel.dash}
                  markerEnd={l.type === "SUPERSEDED_BY" ? "url(#kg-arrow)" : undefined}
                />
                {near && lit && near.size <= 7 && ( // a busy node's links are listed in the panel instead
                  <text
                    x={((a.x ?? 0) + x2) / 2}
                    y={((a.y ?? 0) + y2) / 2}
                    textAnchor="middle"
                    dy={-4}
                    className="fill-lk-muted text-[9px] [paint-order:stroke] stroke-white stroke-[3px]"
                  >
                    {rel.label}
                  </text>
                )}
              </g>
            );
          })}
          {nodes.map((n) => {
            const k = kindOf(n.kind);
            const me = n.id === graph.me;
            const swatch = n.kind === "Color" ? SWATCHES[String(n.props.name).toLowerCase()] : undefined;
            const faded = near && !near.has(n.id);
            const stale = n.kind === "Constraint" && n.props.active === false;
            const isSelected = n.id === selected;
            return (
              <g
                key={n.id}
                data-node
                transform={`translate(${n.x ?? 0},${n.y ?? 0})`}
                className="cursor-pointer outline-none transition-opacity duration-200"
                opacity={faded ? 0.15 : stale ? 0.55 : 1}
                role="button"
                tabIndex={0}
                aria-label={`${k.label}: ${title(n)}`}
                aria-pressed={isSelected}
                onPointerDown={(e) => onDown(e, n)}
                onPointerMove={onMove}
                onPointerUp={onUp}
                onPointerEnter={() => setHover(n.id)}
                onPointerLeave={() => setHover((h) => (h === n.id ? null : h))}
                onFocus={() => setHover(n.id)}
                onBlur={() => setHover(null)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(isSelected ? null : n.id);
                  }
                }}
              >
                {(isSelected || me) && (
                  <circle r={n.r + 6} fill={k.color} fillOpacity={me ? 0.1 : 0.15} className={cn(me && "animate-pulse")} />
                )}
                <circle
                  r={n.r}
                  fill={stale ? "white" : (swatch ?? k.color)}
                  stroke={stale ? k.color : "white"}
                  strokeWidth={me ? 3 : stale ? 1.5 : 2}
                  className="drop-shadow-[0_1px_2px_rgba(0,0,66,0.25)]"
                />
                {n.kind === "Color" && <circle r={n.r} fill="none" stroke="#d4d4d4" strokeWidth={0.75} />}
                {me && (
                  <text textAnchor="middle" dy={4} className="fill-white text-[11px] font-semibold">
                    You
                  </text>
                )}
                {!me && showLabel(n) && (
                  <text
                    textAnchor="middle"
                    y={n.r + 13}
                    className={cn(
                      "[paint-order:stroke] stroke-white stroke-[4px] text-[10.5px]",
                      n.r >= 10 || isSelected ? "fill-lk-ink font-medium" : "fill-lk-muted",
                    )}
                  >
                    {clip(title(n), n.kind === "Session" ? 28 : 34)}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>
      <div className="absolute right-3 bottom-3 flex flex-col overflow-hidden rounded-lg border-[0.5px] border-lk-border-2 bg-white/90 shadow-lk backdrop-blur">
        <Control label="Zoom in" onClick={() => zoomBy(1.3)}>
          <Plus />
        </Control>
        <Control label="Zoom out" onClick={() => zoomBy(1 / 1.3)}>
          <Minus />
        </Control>
        <Control label="Fit to screen" onClick={() => fit()}>
          <Maximize />
        </Control>
      </div>
      <p className="pointer-events-none absolute bottom-3 left-3 hidden text-[11px] text-lk-faint sm:block">
        Drag to move · scroll to zoom · click a node for details
      </p>
    </>
  );
}

function Control({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="flex size-8 items-center justify-center text-lk-muted transition-colors not-last:border-b-[0.5px] not-last:border-lk-border hover:bg-lk-bg-muted hover:text-lk-ink [&_svg]:size-3.5"
    >
      {children}
    </button>
  );
}

const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

function Details({
  graph,
  selected,
  onSelect,
  title,
}: {
  graph: KnowledgeGraph;
  selected: string | null;
  onSelect: (id: string) => void;
  title: (n: GraphNode) => string;
}) {
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const node = selected ? byId.get(selected) : null;

  return (
    <aside className="flex max-h-72 min-h-0 shrink-0 flex-col overflow-y-auto border-t-[0.5px] border-lk-border bg-white lg:max-h-none lg:w-80 lg:border-t-0 lg:border-l-[0.5px]">
      {node ? (
        <NodeDetails node={node} graph={graph} byId={byId} onSelect={onSelect} title={title} />
      ) : (
        <div className="flex flex-col gap-4 p-5">
          <div className="flex flex-col gap-1">
            <h3 className="text-sm font-semibold text-lk-ink">How to read it</h3>
            <p className="text-sm text-lk-muted">
              You are in the middle. Conversations hang off you, each with what you asked for and the frames it
              showed. Green lines are what you like, red dashed lines what you avoid: the assistant uses both in
              every new conversation.
            </p>
          </div>
          <ul className="flex flex-col gap-2 text-xs text-lk-text">
            {["PREFERS", "AVOIDS", "SHOWN", "REJECTED", "CHOSE", "SUPERSEDED_BY", "SUITS"].map((t) => (
              <li key={t} className="flex items-center gap-2.5">
                <svg width="28" height="8" aria-hidden className="shrink-0">
                  <line
                    x1="0"
                    y1="4"
                    x2="28"
                    y2="4"
                    stroke={RELATIONS[t].stroke}
                    strokeWidth={(RELATIONS[t].width ?? 1) + 0.5}
                    strokeDasharray={RELATIONS[t].dash}
                  />
                </svg>
                {RELATIONS[t].label}
              </li>
            ))}
          </ul>
          <p className="text-xs text-lk-faint">Hollow &ldquo;asked for&rdquo; nodes were changed later in the chat.</p>
        </div>
      )}
    </aside>
  );
}

function NodeDetails({
  node,
  graph,
  byId,
  onSelect,
  title,
}: {
  node: GraphNode;
  graph: KnowledgeGraph;
  byId: Map<string, GraphNode>;
  onSelect: (id: string) => void;
  title: (n: GraphNode) => string;
}) {
  const k = kindOf(node.kind);
  const me = node.id === graph.me;
  const links = graph.edges.flatMap((e) =>
    e.source === node.id
      ? [{ rel: relationOf(e.type).label, other: e.target, out: true, props: e.props }]
      : e.target === node.id
        ? [{ rel: relationOf(e.type).label, other: e.source, out: false, props: e.props }]
        : [],
  );
  const props = Object.entries(node.props).filter(
    ([key, v]) => v !== null && v !== "" && !["id", "name", "request_id", "superseded_by", "source_session"].includes(key),
  );

  return (
    <div className="flex flex-col gap-4 p-5">
      <div className="flex flex-col gap-1.5">
        <span
          className="flex w-fit items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium"
          style={{ background: `${k.color}14`, color: k.color === "#a3a3a3" ? "#525252" : k.color }}
        >
          <span className="size-2 rounded-full" style={{ background: k.color }} aria-hidden />
          {me ? "You" : k.label}
        </span>
        <h3 className="text-base leading-6 font-semibold text-lk-strong">{title(node)}</h3>
        {node.kind === "Constraint" && node.props.active === false && (
          <p className="text-xs text-lk-orange">Changed later in the conversation</p>
        )}
      </div>

      {props.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
          {props.map(([key, v]) => (
            <div key={key} className="contents">
              <dt className="text-lk-muted capitalize">{(FIELDS[key] ?? key).replaceAll("_", " ")}</dt>
              <dd className="break-words text-lk-ink">{show(v)}</dd>
            </div>
          ))}
        </dl>
      )}

      <div className="flex flex-col gap-2">
        <h4 className="text-xs font-medium tracking-wider text-lk-faint uppercase">
          Connections <span className="tabular-nums">{links.length}</span>
        </h4>
        <ul className="flex flex-col gap-0.5">
          {links.map((l, i) => {
            const other = byId.get(l.other);
            if (!other) return null;
            const ok = kindOf(other.kind);
            return (
              <li key={`${l.other}-${l.rel}-${i}`}>
                <button
                  type="button"
                  onClick={() => onSelect(other.id)}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors hover:bg-lk-bg-muted focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
                >
                  <span className="size-2 shrink-0 rounded-full" style={{ background: ok.color }} aria-hidden />
                  <span className="shrink-0 text-lk-faint">{l.out ? l.rel : `← ${l.rel}`}</span>
                  <span className="truncate text-lk-ink">{other.id === graph.me ? "You" : title(other)}</span>
                  {typeof l.props.weight === "number" && (
                    <span className="ml-auto shrink-0 text-lk-faint tabular-nums">×{l.props.weight}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
