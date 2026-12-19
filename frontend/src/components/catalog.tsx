"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { MessageCircle, Sparkles } from "lucide-react";
import { usePathname } from "next/navigation";
import { idFromPath } from "@/components/chat";
import { OutcomeView, rupees } from "@/components/shop";
import { useShopState } from "@/components/shop-state";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { api, type CatalogProduct, type Filters } from "@/lib/api";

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
            {chips.length > 0 ? (
              <ul className="flex flex-wrap gap-1.5" aria-label="Filters from your conversation">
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
      </div>
    </article>
  );
}

function title(c?: Filters) {
  if (c?.classification === "sunglasses") return "Sunglasses";
  if (c?.classification === "eyeframe") return "Eyeglasses";
  return "Eyeglasses & sunglasses";
}

/** The conversation's filters in the shopper's words. */
function filterChips(c: Filters, sizes: string[]): string[] {
  const no = (xs: string[]) => xs.map((x) => `No ${x.toLowerCase()}`);
  return [
    ...c.shapes,
    ...c.colors,
    ...c.frame_types,
    ...c.brands,
    c.gender && `For ${c.gender.toLowerCase()}`,
    c.max_total && `Under ${rupees(c.max_total)}`,
    sizes.length > 0 && `${sizes.join(" or ")} size`,
    ...no(c.avoid_shapes),
    ...no(c.avoid_colors),
    ...no(c.avoid_frame_types),
    c.style_query && `Best match for “${c.style_query}”`,
  ].filter((x): x is string => !!x);
}
