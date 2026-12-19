"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, MessageCircle, ShoppingBag, Sparkles } from "lucide-react";
import { usePathname } from "next/navigation";
import { idFromPath } from "@/components/chat";
import { OutcomeView, ProductSheet, rupees, Section } from "@/components/shop";
import { useShopState } from "@/components/shop-state";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { api, type BarFilters, type CatalogPage, type CatalogProduct, type Filters } from "@/lib/api";
import { cn } from "@/lib/utils";

/** The shop: every frame by default, narrowed by whatever the shopper tells the assistant. */
export function Catalog() {
  const sessionId = idFromPath(usePathname());
  const { picks, setChatOpen } = useShopState();
  const q = useInfiniteQuery({
    queryKey: ["catalog", sessionId],
    queryFn: ({ pageParam }) => api.catalog(sessionId, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const seen = pages.reduce((n, p) => n + p.products.length, 0);
      return seen < last.total ? seen : undefined;
    },
    placeholderData: (prev) => prev, // keep the old grid on screen while the new filters load
  });
  const first = q.data?.pages[0];
  const products = q.data?.pages.flatMap((p) => p.products) ?? [];
  const chips = first ? filterChips(first.constraints, first.sizes) : [];

  const qc = useQueryClient();
  const filters = useMutation({
    mutationFn: async (next: BarFilters) => {
      // No conversation yet: start one, so the assistant hears about these filters too.
      const id = sessionId ?? `S-${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
      await api.setFilters(id, next);
      return id;
    },
    onSuccess: (id) => {
      if (id !== sessionId) window.history.replaceState(null, "", `/c/${encodeURIComponent(id)}`);
      return qc.invalidateQueries({ queryKey: ["catalog"] });
    },
  });
  // Show the shopper's pick at once; the grid follows when the server has it.
  const bar = filters.isPending ? filters.variables : first?.constraints;

  return (
    <div className="flex h-svh min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-2 border-b-[0.5px] border-lk-border px-3">
        <SidebarTrigger className="text-lk-text" />
        <h1 className="text-sm font-medium text-lk-text">Shop</h1>
        {q.isFetching && !q.isFetchingNextPage && <Spinner className="text-lk-faint" />}
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-5 py-6">
          <div className="flex flex-col gap-3">
            <div className="flex items-baseline gap-3">
              <h2 className="font-heading text-[28px] leading-9 font-semibold text-lk-strong">
                {title(first?.constraints)}
              </h2>
              {first && (
                <span className="text-sm text-lk-muted tabular-nums">
                  {first.total.toLocaleString()} {first.total === 1 ? "product" : "products"}
                </span>
              )}
            </div>
            {first && bar && (
              <FilterBar value={bar} options={first.options} onChange={(next) => filters.mutate(next)} />
            )}
            {filters.isError && (
              <p role="alert" className="text-sm text-lk-red">
                Could not apply that filter: {filters.error.message}
              </p>
            )}
            {chips.length > 0 ? (
              <ul className="flex flex-wrap gap-1.5" aria-label="More filters from your conversation">
                {chips.map((c) => (
                  <li
                    key={c}
                    className="rounded-full border-[0.5px] border-lk-indigo-border bg-lk-indigo-soft px-2.5 py-1 text-xs text-lk-indigo"
                  >
                    {c}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-lk-muted">
                Tell the assistant what you want and this list narrows as you talk.
              </p>
            )}
          </div>

          {picks && (
            <section id="assistant-picks" className="flex scroll-mt-6 flex-col gap-3 rounded-xl border-[0.5px] border-lk-indigo-border bg-lk-indigo-soft/40 p-4">
              <h3 className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-semibold text-lk-ink">
                <Sparkles className="size-4 text-lk-indigo" aria-hidden />
                The assistant&apos;s picks for you
                <span className="basis-full pl-6 font-normal text-lk-muted sm:basis-auto sm:pl-0">
                  verified for stock, size, offers and delivery
                </span>
              </h3>
              <OutcomeView outcome={picks} onReply={() => setChatOpen(true)} />
            </section>
          )}

          {q.isPending ? (
            <Grid>
              {Array.from({ length: 8 }, (_, i) => (
                <Skeleton key={i} className="h-56 rounded-[2px]" />
              ))}
            </Grid>
          ) : q.isError ? (
            <p role="alert" className="text-sm text-lk-red">
              Could not load products: {q.error.message}
            </p>
          ) : products.length === 0 ? (
            <p className="text-sm text-lk-muted">
              Nothing in the catalog matches all of these. Ask the assistant to loosen one of them.
            </p>
          ) : (
            <Grid>
              {products.map((p) => (
                <CatalogCard key={p.product_id} p={p} />
              ))}
            </Grid>
          )}

          {q.hasNextPage && (
            <button
              type="button"
              onClick={() => void q.fetchNextPage()}
              disabled={q.isFetchingNextPage}
              className="mx-auto flex h-9 items-center gap-2 rounded-md border-[0.5px] border-lk-border-2 bg-white px-4 text-sm font-medium text-lk-strong hover:bg-lk-bg-muted disabled:opacity-60"
            >
              {q.isFetchingNextPage && <Spinner />}
              Show more
            </button>
          )}
        </div>
      </div>

      {/* Small screens: the chat sits over the shop; this brings it back. */}
      <button
        type="button"
        onClick={() => setChatOpen(true)}
        className="fixed right-4 bottom-4 z-30 flex h-11 items-center gap-2 rounded-full bg-lk-navy px-4 text-sm font-semibold text-white shadow-lk lg:hidden"
      >
        <MessageCircle className="size-4" aria-hidden />
        Ask the assistant
      </button>
    </div>
  );
}

function Grid({ children }: { children: React.ReactNode }) {
  return <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-4">{children}</div>;
}

function CatalogCard({ p }: { p: CatalogProduct }) {
  const price = <span className="text-xl leading-7 font-semibold text-lk-strong tabular-nums">{rupees(p.frame_price)}</span>;
  return (
    <article className="flex flex-col overflow-hidden rounded-[2px] border-[0.5px] border-lk-border bg-lk-card">
      <div className="flex aspect-[2/1] items-center justify-center bg-white">
        {p.image_url && (
          // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
          <img src={p.image_url} alt={p.product_name} loading="lazy" className="size-full object-contain" />
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1 p-3">
        {p.brand_name && <p className="truncate text-[11px] font-medium tracking-wide text-lk-subtle uppercase">{p.brand_name}</p>}
        <h3 className="line-clamp-2 text-sm leading-5 text-lk-text" title={p.product_name}>
          {p.product_name}
        </h3>
        <p className="truncate text-xs text-lk-faint">
          {[p.frame_shape, p.frame_color, p.frame_size && `${p.frame_size} size`].filter(Boolean).join(" · ")}
        </p>
        <p className="mt-auto pt-2 text-base font-semibold text-lk-strong tabular-nums">{rupees(p.frame_price)}</p>
        <div className="flex flex-col gap-2 pt-3">
          <ProductSheet product={p} price={price} footer={(close) => <AddToCart p={p} onAdd={close} />}>
            <Section title="Price">
              <p className="text-sm text-lk-ink">
                {rupees(p.frame_price)} for the frame. Lenses, offers and delivery are added when the assistant builds
                your cart.
              </p>
            </Section>
          </ProductSheet>
          <AddToCart p={p} />
        </div>
      </div>
    </article>
  );
}

/** The assistant builds a verified cart for this frame: lenses, offers, stock and delivery, ready to order. */
function AddToCart({ p, onAdd }: { p: CatalogProduct; onAdd?: () => void }) {
  const { ask, chatBusy } = useShopState();
  return (
    <Button
      className="h-9 w-full rounded-md font-semibold"
      disabled={chatBusy}
      title={chatBusy ? "The assistant is still answering" : undefined}
      onClick={() => {
        ask(`Add ${p.product_name} to my cart`, p.product_id);
        onAdd?.(); // out of the way, so the shopper sees the cart being built
      }}
    >
      <ShoppingBag />
      Add to cart
    </Button>
  );
}

const BUDGETS = [1000, 2000, 3000, 5000];
const TYPES = [
  [null, "All"],
  ["eyeframe", "Eyeglasses"],
  ["sunglasses", "Sunglasses"],
] as const;

/** The same filters the assistant fills from chat: changing one here changes it for the assistant too. */
function FilterBar({
  value,
  options,
  onChange,
}: {
  value: BarFilters;
  options: CatalogPage["options"];
  onChange: (next: BarFilters) => void;
}) {
  const set = (patch: Partial<BarFilters>) =>
    onChange({
      classification: value.classification,
      shapes: value.shapes,
      colors: value.colors,
      frame_types: value.frame_types,
      gender: value.gender,
      max_total: value.max_total,
      ...patch,
    });
  const any =
    value.classification ||
    value.shapes.length ||
    value.colors.length ||
    value.frame_types.length ||
    value.gender ||
    value.max_total;
  const budgets = value.max_total && !BUDGETS.includes(value.max_total) ? [...BUDGETS, value.max_total].sort((a, b) => a - b) : BUDGETS;

  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filters">
      <div className="flex rounded-full border-[0.5px] border-lk-border-2 p-0.5">
        {TYPES.map(([type, label]) => (
          <button
            key={label}
            type="button"
            aria-pressed={value.classification === type}
            onClick={() => set({ classification: type })}
            className={cn(
              "h-7 rounded-full px-3 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none",
              value.classification === type ? "bg-lk-navy font-medium text-white" : "text-lk-text hover:bg-lk-bg-muted",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      <MultiFilter label="Shape" options={options.shapes} value={value.shapes} onChange={(shapes) => set({ shapes })} />
      <MultiFilter label="Colour" options={options.colors} value={value.colors} onChange={(colors) => set({ colors })} />
      <MultiFilter
        label="Frame type"
        options={options.frame_types}
        value={value.frame_types}
        onChange={(frame_types) => set({ frame_types })}
      />
      <OneFilter
        label="Gender"
        value={value.gender}
        choices={[
          ["Men", "Men"],
          ["Women", "Women"],
        ]}
        onChange={(gender) => set({ gender })}
      />
      <OneFilter
        label="Budget"
        value={value.max_total}
        choices={budgets.map((b) => [b, `Under ${rupees(b)}`] as const)}
        onChange={(max_total) => set({ max_total })}
      />
      {any ? (
        <button
          type="button"
          onClick={() =>
            onChange({ classification: null, shapes: [], colors: [], frame_types: [], gender: null, max_total: null })
          }
          className="h-8 rounded-md px-2 text-sm text-lk-indigo underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
        >
          Clear all
        </button>
      ) : null}
    </div>
  );
}

function FilterTrigger({ label, active }: { label: string; active: boolean }) {
  return (
    <DropdownMenuTrigger
      className={cn(
        "flex h-8 items-center gap-1 rounded-full border-[0.5px] px-3 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none",
        active
          ? "border-lk-indigo-border bg-lk-indigo-soft text-lk-indigo"
          : "border-lk-border-2 text-lk-text hover:bg-lk-bg-muted",
      )}
    >
      {label}
      <ChevronDown className="size-3.5 opacity-70" aria-hidden />
    </DropdownMenuTrigger>
  );
}

function MultiFilter({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: string[];
  value: string[];
  onChange: (next: string[]) => void;
}) {
  // The assistant may have saved "brown" where the bar offers "Brown": compare without case.
  const has = (o: string) => value.some((v) => v.toLowerCase() === o.toLowerCase());
  const summary = value.length === 0 ? label : value.length === 1 ? `${label}: ${value[0]}` : `${label} · ${value.length}`;
  return (
    <DropdownMenu>
      <FilterTrigger label={summary} active={value.length > 0} />
      <DropdownMenuContent className="max-h-80 min-w-44">
        {options.map((o) => (
          <DropdownMenuCheckboxItem
            key={o}
            checked={has(o)}
            closeOnClick={false}
            onCheckedChange={(on) =>
              onChange(on ? [...value, o] : value.filter((v) => v.toLowerCase() !== o.toLowerCase()))
            }
          >
            {o}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function OneFilter<T extends string | number>({
  label,
  value,
  choices,
  onChange,
}: {
  label: string;
  value: T | null;
  choices: readonly (readonly [T, string])[];
  onChange: (next: T | null) => void;
}) {
  const current = choices.find(([v]) => v === value)?.[1];
  return (
    <DropdownMenu>
      <FilterTrigger label={current ?? label} active={value != null} />
      <DropdownMenuContent className="min-w-44">
        <DropdownMenuRadioGroup
          value={value == null ? "" : String(value)}
          onValueChange={(v) => onChange(choices.find(([c]) => String(c) === v)?.[0] ?? null)}
        >
          <DropdownMenuRadioItem value="">Any</DropdownMenuRadioItem>
          {choices.map(([v, text]) => (
            <DropdownMenuRadioItem key={String(v)} value={String(v)}>
              {text}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function title(c?: Filters) {
  if (c?.classification === "sunglasses") return "Sunglasses";
  if (c?.classification === "eyeframe") return "Eyeglasses";
  return "Eyeglasses & sunglasses";
}

/** Conversation filters the bar does not show, in the shopper's words. */
function filterChips(c: Filters, sizes: string[]): string[] {
  const no = (xs: string[]) => xs.map((x) => `No ${x.toLowerCase()}`);
  return [
    ...c.brands, // the rest are in the filter bar
    sizes.length > 0 && `${sizes.join(" or ")} size`,
    ...no(c.avoid_shapes),
    ...no(c.avoid_colors),
    ...no(c.avoid_frame_types),
    c.style_query && `Best match for “${c.style_query}”`,
  ].filter((x): x is string => !!x);
}
