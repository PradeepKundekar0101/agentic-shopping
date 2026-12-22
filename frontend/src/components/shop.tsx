"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, ThumbsDown, ThumbsUp, TriangleAlert } from "lucide-react";
import { addDays, format } from "date-fns";
import { Fragment, useRef, useState } from "react";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { AddressCard, AddressForm, addressOf, useProfile } from "@/components/profile";
import { useShopState } from "@/components/shop-state";
import { Spinner } from "@/components/ui/spinner";
import {
  api,
  type CartOption,
  type CatalogProduct,
  type ConfirmResult,
  type Line,
  type Outcome,
  type RuleResult,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

const RULE_LABELS: Record<string, string> = {
  size: "fits your face",
  budget: "in budget",
  stock: "in stock",
  eta: "arrives on time",
  prescription: "suits your prescription",
  offer: "offer applies",
  match: "matches your request",
};

function useConfirm(cartId: string) {
  const key = useRef<string | null>(null); // one key per purchase intent, reused on retry
  return useMutation({
    // acceptWarning: the shopper read the guard model's warning and orders anyway (code rules still apply)
    mutationFn: (acceptWarning: boolean) => {
      key.current ??= crypto.randomUUID();
      return api.confirm(cartId, key.current, acceptWarning);
    },
  });
}
type Confirm = ReturnType<typeof useConfirm>;

function ProductCard({ option, best }: { option: CartOption; best?: boolean }) {
  const { line } = option;
  const subtotal = line.frame_price + line.lens_price;
  // Shared by the card and its drawer, so both show the same order and a second click cannot place another.
  const confirm = useConfirm(option.cart_id);
  return (
    <article className="relative flex w-64 shrink-0 snap-start flex-col overflow-hidden rounded-[2px] border-[0.5px] border-lk-border bg-lk-card">
      <Tags line={line} best={best} />
      <div className="flex aspect-[2/1] items-center justify-center bg-lk-bg-muted">
        {line.image_url && (
          // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
          <img src={line.image_url} alt={line.product_name} className="size-full object-contain" />
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1 p-3">
        <h3 className="line-clamp-2 min-h-14 text-xl leading-7 font-normal text-lk-muted" title={line.product_name}>
          {line.product_name}
        </h3>
        <p className="truncate text-xs text-lk-faint">
          {[line.frame_shape, line.frame_color, line.frame_size && `${line.frame_size} size`]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <p className="mt-1 flex items-baseline gap-2">
          <span className="text-xl leading-7 font-semibold text-lk-strong tabular-nums">{rupees(line.total)}</span>
          {line.discount > 0 && (
            <span className="text-xs font-medium text-lk-subtle line-through tabular-nums">{rupees(subtotal)}</span>
          )}
        </p>
        <p className="text-xs text-lk-muted">
          {line.lens_id ? `Includes ${line.lens_name ?? "lenses"}` : "Frame only"}
          {line.eta_days != null && ` · ${arrives(line.eta_days)}`}
        </p>
        <div className="mt-auto flex flex-col gap-2 pt-3">
          <ProductDetails option={option} best={best} confirm={confirm} />
          <ConfirmButton confirm={confirm} cartId={option.cart_id} />
        </div>
      </div>
      <OrderConfirmDialog option={option} confirm={confirm} />
    </article>
  );
}

/** The order review: what the shopper is buying, why it suits them, what it costs and where it goes. Every order
 * is placed from here, by the shopper's tap. It shares the card's order state, so the two can never place two
 * orders. Opens from the card's button or when the shopper asks in chat to buy this frame. */
function OrderConfirmDialog({ option, confirm }: { option: CartOption; confirm: Confirm }) {
  const { confirmCartId, setConfirmCartId } = useShopState();
  const open = confirmCartId === option.cart_id;
  const { line } = option;
  const profile = useProfile();
  const address = addressOf(profile.data);
  const [changing, setChanging] = useState(false);
  const eta = useQuery({
    queryKey: ["eta", option.cart_id, address?.city],
    queryFn: () => api.cartEta(option.cart_id, address!.city),
    enabled: open && !!address,
  });
  const days = eta.data?.eta_days ?? null;
  const status = confirm.data?.status;
  const placed = status === "placed" || status === "already_placed";
  const done = placed || status === "review";
  const warned = status === "warning";
  const editing = changing || (!address && !profile.isPending);
  const reasons = whyPicked(line).filter((r) => !r.startsWith("Arrives")); // delivery has its own section
  const details = [line.frame_shape, line.frame_color, line.frame_size && `${line.frame_size} size`, line.frame_type]
    .filter(Boolean)
    .join(" · ");

  return (
    <AlertDialog
      open={open}
      onOpenChange={(o) => {
        if (!o) setConfirmCartId(null);
        setChanging(false);
      }}
    >
      <AlertDialogContent className="max-h-[92svh] gap-0 overflow-hidden p-0 data-[size=default]:sm:max-w-lg">
        <AlertDialogHeader className="gap-0.5 border-b-[0.5px] border-lk-border px-5 pt-5 pb-4 text-left sm:place-items-start">
          <AlertDialogTitle className="font-heading text-xl font-semibold text-lk-strong">
            {placed ? "Order placed" : status === "review" ? "Sent for review" : "Review your order"}
          </AlertDialogTitle>
          <AlertDialogDescription className="text-xs text-lk-muted">
            {done ? confirm.data!.message : "Check the frame and where it goes, then place it. You pay when it arrives."}
          </AlertDialogDescription>
        </AlertDialogHeader>

        <div className="flex min-h-0 flex-col gap-5 overflow-y-auto px-5 py-5">
          <section className="flex gap-4">
            <div className="flex aspect-[2/1] w-32 shrink-0 items-center justify-center rounded-md border-[0.5px] border-lk-border bg-white">
              {line.image_url && (
                // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
                <img src={line.image_url} alt="" className="size-full object-contain" />
              )}
            </div>
            <div className="flex min-w-0 flex-col gap-0.5">
              {line.brand_name && (
                <span className="text-[11px] font-medium tracking-wider text-lk-faint uppercase">{line.brand_name}</span>
              )}
              <h3 className="text-sm leading-5 font-semibold text-lk-strong">{line.product_name}</h3>
              <p className="text-xs text-lk-muted">{details}</p>
              <p className="text-xs text-lk-text">
                {line.lens_id ? `With ${line.lens_name ?? "prescription"} lenses` : "Frame only, no lenses"}
              </p>
            </div>
          </section>

          {!done && reasons.length > 0 && (
            <section className="flex flex-col gap-1.5">
              <h4 className="text-xs font-medium tracking-wider text-lk-faint uppercase">Why it suits you</h4>
              <ul className="grid gap-1 text-sm text-lk-ink sm:grid-cols-2">
                {reasons.map((why) => (
                  <li key={why} className="flex items-start gap-1.5">
                    <Check aria-hidden className="mt-0.5 size-3.5 shrink-0 text-lk-green" />
                    <span>{why}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {!done && (
            <dl className="flex flex-col gap-1.5 text-sm">
              <Row label="Frame" value={rupees(line.frame_price)} />
              {line.lens_id && <Row label={line.lens_name ?? "Lenses"} value={rupees(line.lens_price)} />}
              {line.offer_id && (
                <Row label={`Offer ${line.offer_id}`} value={`−${rupees(line.discount)}`} className="text-lk-green" />
              )}
              <Row label="You pay on delivery" value={rupees(line.total)} strong />
            </dl>
          )}

          {!done && (
            <section className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-medium tracking-wider text-lk-faint uppercase">
                  {address ? "Deliver to" : "Where should we deliver it?"}
                </h4>
                {address && !editing && (
                  <button
                    type="button"
                    onClick={() => setChanging(true)}
                    className="text-sm font-medium text-lk-indigo underline-offset-4 hover:underline"
                  >
                    Change
                  </button>
                )}
              </div>
              {profile.isPending ? (
                <p className="flex items-center gap-2 text-sm text-lk-faint">
                  <Spinner /> Loading your address
                </p>
              ) : editing ? (
                <AddressForm
                  profile={profile.data}
                  submitLabel="Deliver here"
                  onSaved={() => {
                    setChanging(false);
                    confirm.reset(); // a new address answers "add your address" and "arrives too late"
                  }}
                  onCancel={address ? () => setChanging(false) : undefined}
                />
              ) : (
                address && <AddressCard address={address} />
              )}
            </section>
          )}

          {!done && address && !editing && (
            <p className="rounded-lg bg-lk-indigo-soft px-3.5 py-3 text-sm leading-6 text-lk-ink">
              <strong className="font-semibold">{line.product_name}</strong> will be delivered to{" "}
              <strong className="font-semibold">{address.full_name}</strong> at {address.line}, {address.city}{" "}
              {address.pincode}
              {days != null ? (
                <>
                  {" "}
                  by <strong className="font-semibold">{format(addDays(new Date(), days), "EEEE, d MMMM")}</strong> (
                  {arrives(days)})
                </>
              ) : eta.isPending ? (
                ""
              ) : (
                " (we can't deliver this frame there yet)"
              )}
              . Pay <strong className="font-semibold">{rupees(line.total)}</strong> in cash when it arrives.
            </p>
          )}

          {warned && <Warning message={confirm.data!.message} className="text-sm" />}
          {confirm.data && !warned && !done && (
            <p role="status" className="text-sm text-lk-red">
              {confirm.data.message}
            </p>
          )}
          {placed && (
            <p role="status" className="flex items-start gap-2 text-sm text-lk-green">
              <Check className="mt-0.5 size-4 shrink-0" />
              Your order is confirmed. Keep {rupees(line.total)} ready in cash for the delivery.
            </p>
          )}
          {confirm.error && (
            <p role="alert" className="text-sm text-lk-red">
              {confirm.error.message}
            </p>
          )}
        </div>
        <AlertDialogFooter className="mx-0 mb-0 border-t-[0.5px] border-lk-border bg-white px-5 py-4">
          <AlertDialogCancel className="h-9">{done ? "Done" : "Not now"}</AlertDialogCancel>
          {!done && (
            <Button
              className="h-9 font-semibold"
              disabled={confirm.isPending || !address || editing || days == null}
              onClick={() => confirm.mutate(warned)}
            >
              {confirm.isPending && <Spinner />}
              {warned ? "Place order anyway" : "Place COD order"} · {rupees(line.total)}
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** The checks this frame passed, in the shopper's words (the line's own reasons are written for engineers). */
function whyPicked(line: Line): string[] {
  const r = line.reasons ?? {};
  return [
    line.frame_size && r.size && !r.size.startsWith("no face") && `${line.frame_size} size, which fits your face`,
    line.lens_id && `${line.lens_name ?? "The lenses"} lenses match your prescription`,
    r.stock && "In stock and ready to ship",
    r.eta && line.eta_days != null && !r.eta.startsWith("no city") && `Arrives in time (${arrives(line.eta_days)})`,
    r.budget?.includes("<=") && "Within your budget",
    line.offer_id && `Offer ${line.offer_id} saves you ${rupees(line.discount)}`,
  ].filter((x): x is string => !!x);
}

const arrives = (days: number) => `arrives in ${days} day${days === 1 ? "" : "s"}`;

function Tags({ line, best, inline }: { line: Line; best?: boolean; inline?: boolean }) {
  return (
    <div
      className={cn(
        "pointer-events-none flex items-start gap-2",
        inline ? "shrink-0" : "absolute inset-x-2 top-2 z-10 justify-between",
      )}
    >
      {line.offer_id ? (
        <span className="rounded-[2px] bg-lk-green px-1.5 py-0.5 text-[11px] font-semibold text-white">
          Save {rupees(line.discount)}
        </span>
      ) : (
        <span />
      )}
      {best && (
        <span className="rounded-[2px] bg-lk-orange px-1.5 py-0.5 text-[11px] font-semibold text-white">
          Best match
        </span>
      )}
    </div>
  );
}

type SheetProduct = Pick<
  CatalogProduct,
  | "product_id"
  | "product_name"
  | "brand_name"
  | "image_url"
  | "frame_shape"
  | "frame_type"
  | "frame_color"
  | "frame_size"
>;

/** The details drawer: catalog facts for any frame. The caller adds its price, its own sections and a footer. */
export function ProductSheet({
  product: item,
  tags,
  price,
  footer,
  children,
}: {
  product: SheetProduct;
  tags?: React.ReactNode;
  price: React.ReactNode;
  footer: React.ReactNode | ((close: () => void) => React.ReactNode);
  children?: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const product = useQuery({
    queryKey: ["product", item.product_id],
    queryFn: () => api.product(item.product_id),
    enabled: open,
    staleTime: Infinity, // catalog facts; price and stock come from the cart line
  });
  const p = product.data;
  const mm = (n: number | null | undefined) => (n == null ? null : `${Number(n)} mm`);
  const specs: [string, string | null | undefined][] = [
    ["Brand", item.brand_name],
    ["Model", p?.model_name],
    ["Collection", p?.collection_group],
    ["Shape", item.frame_shape],
    ["Frame type", item.frame_type],
    ["Colour", item.frame_color],
    ["Size", item.frame_size],
    ["Frame material", p?.frame_material],
    ["Temple material", p?.temple_material],
    ["Gender", p?.product_gender],
    ["Frame width", mm(p?.catalog_frame_width_mm)],
    ["Lens width", mm(p?.catalog_lens_width_mm)],
    ["Bridge", mm(p?.catalog_bridge_mm)],
    ["Temple length", mm(p?.catalog_temple_length_mm)],
  ];

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger
        render={
          <button
            type="button"
            className="h-9 w-full rounded-md border border-lk-strong text-sm font-semibold text-lk-strong transition-colors hover:bg-lk-bg-muted"
          />
        }
      >
        View details
      </SheetTrigger>
      <SheetContent
        // the close button floats over scrolling content: give it its own backdrop
        className="w-full gap-0 border-l-[0.5px] border-lk-border p-0 sm:max-w-md [&_[data-slot=sheet-close]]:z-10 [&_[data-slot=sheet-close]]:rounded-full [&_[data-slot=sheet-close]]:bg-white/90 [&_[data-slot=sheet-close]]:shadow-lk"
      >
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="flex aspect-[2/1] items-center justify-center bg-lk-bg-muted">
            {item.image_url && (
              // eslint-disable-next-line @next/next/no-img-element -- remote catalog image
              <img src={item.image_url} alt={item.product_name} className="size-full object-contain" />
            )}
          </div>
          <SheetHeader className="gap-1 px-5 pt-5 pb-0">
            <div className="flex items-center gap-2">
              {item.brand_name && (
                <span className="mr-auto text-xs font-medium tracking-wider text-lk-faint uppercase">
                  {item.brand_name}
                </span>
              )}
              {tags}
            </div>
            <SheetTitle className="text-xl leading-7 font-semibold text-lk-strong">{item.product_name}</SheetTitle>
            <SheetDescription className="flex items-baseline gap-2 pt-1">{price}</SheetDescription>
          </SheetHeader>

          {children}

          <Section title="Specifications">
            {product.isError && <p className="text-sm text-lk-red">Could not load details: {product.error.message}</p>}
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              {specs.map(([label, value]) =>
                value ? (
                  <Fragment key={label}>
                    <dt className="text-lk-muted">{label}</dt>
                    <dd className="text-lk-ink">{value}</dd>
                  </Fragment>
                ) : null,
              )}
            </dl>
            {product.isPending && (
              <p className="flex items-center gap-2 pt-2 text-xs text-lk-faint">
                <Spinner /> Loading specifications
              </p>
            )}
          </Section>

          {p?.side_image_url && (
            <Section title="Side view">
              <div className="flex aspect-[2/1] items-center justify-center rounded-[2px] bg-lk-bg-muted">
                {/* eslint-disable-next-line @next/next/no-img-element -- remote catalog image */}
                <img
                  src={p.side_image_url}
                  alt={`${item.product_name}, side view`}
                  className="size-full object-contain"
                />
              </div>
            </Section>
          )}
        </div>
        <SheetFooter className="border-t-[0.5px] border-lk-border bg-white px-5 py-4">
          {typeof footer === "function" ? footer(() => setOpen(false)) : footer}
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

function ProductDetails({ option, best, confirm }: { option: CartOption; best?: boolean; confirm: Confirm }) {
  const { line } = option;
  const reasons = whyPicked(line);
  return (
    <ProductSheet
      product={line}
      tags={<Tags line={line} best={best} inline />}
      price={
        <>
          <span className="text-xl leading-7 font-semibold text-lk-strong tabular-nums">{rupees(line.total)}</span>
          {line.discount > 0 && (
            <span className="text-xs font-medium text-lk-subtle line-through tabular-nums">
              {rupees(line.frame_price + line.lens_price)}
            </span>
          )}
        </>
      }
      footer={(close) => <ConfirmButton confirm={confirm} cartId={option.cart_id} onOpen={close} />}
    >
      <Section title="Price">
        <dl className="flex flex-col gap-1.5 text-sm">
          <Row label="Frame" value={rupees(line.frame_price)} />
          {line.lens_id && <Row label={line.lens_name ?? "Lenses"} value={rupees(line.lens_price)} />}
          {line.offer_id && (
            <Row label={`Offer ${line.offer_id}`} value={`−${rupees(line.discount)}`} className="text-lk-green" />
          )}
          <Row label="You pay (cash on delivery)" value={rupees(line.total)} strong />
        </dl>
      </Section>

      <Section title="Delivery">
        <p className="text-sm text-lk-ink">
          {line.eta_days != null ? arrives(line.eta_days).replace(/^a/, "A") : "Delivery date shown when you order"}
        </p>
      </Section>

      {reasons.length > 0 && (
        <Section title="Why we picked it">
          <ul className="flex flex-col gap-1.5 text-sm text-lk-ink">
            {reasons.map((why) => (
              <li key={why} className="flex items-start gap-2">
                <Check aria-hidden className="mt-0.5 size-3.5 shrink-0 text-lk-green" />
                <span>{why}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </ProductSheet>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5 border-t-[0.5px] border-lk-border px-5 py-4 first-of-type:mt-4">
      <h4 className="text-xs font-medium tracking-wider text-lk-faint uppercase">{title}</h4>
      {children}
    </section>
  );
}

function Row({
  label,
  value,
  strong,
  className,
}: {
  label: string;
  value: string;
  strong?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex justify-between gap-4", strong && "border-t-[0.5px] border-lk-border pt-1.5", className)}>
      <dt className={strong ? "font-semibold text-lk-strong" : "text-lk-muted"}>{label}</dt>
      <dd className={cn("tabular-nums", strong ? "font-semibold text-lk-strong" : "text-lk-ink", className)}>
        {value}
      </dd>
    </div>
  );
}

/** Opens the order review; shows the outcome once the order is placed or sent for review. */
function ConfirmButton({ confirm, cartId, onOpen }: { confirm: Confirm; cartId: string; onOpen?: () => void }) {
  const { setConfirmCartId } = useShopState();
  const status = confirm.data?.status;
  const warned = status === "warning";
  const label =
    status === "placed" || status === "already_placed"
      ? "Order placed"
      : status === "review"
        ? "Sent for review"
        : warned
          ? "Place order anyway"
          : "Place COD order";
  // A placed or reviewed order is final here; a warning, sold-out or blocked answer may be tried again.
  const final = status === "placed" || status === "already_placed" || status === "review";
  return (
    <div className="flex flex-col gap-2">
      <Button
        className={cn(
          "h-9 w-full rounded-md font-semibold",
          final && "disabled:opacity-100",
          final && (status === "review" ? "bg-lk-orange" : "bg-lk-green"),
        )}
        disabled={confirm.isPending || final}
        onClick={() => {
          onOpen?.(); // a drawer steps aside for the review
          setConfirmCartId(cartId);
        }}
      >
        {confirm.isPending ? <Spinner /> : final && <Check />}
        {label}
      </Button>
      {confirm.error && (
        <p role="alert" className="text-xs text-lk-red">
          {confirm.error.message}
        </p>
      )}
      {warned && <Warning message={confirm.data!.message} />}
      {confirm.data && !final && !warned && <ConfirmNote result={confirm.data} />}
      {confirm.data && final && <p className="text-xs text-lk-faint">{confirm.data.message}</p>}
    </div>
  );
}

/** The guard model's doubt, as advice: the shopper decides. */
function Warning({ message, className }: { message: string; className?: string }) {
  return (
    <div
      role="status"
      className={cn(
        "flex items-start gap-2 rounded-md border-[0.5px] border-amber-300 bg-amber-50 px-2.5 py-2 text-xs text-amber-900",
        className,
      )}
    >
      <TriangleAlert aria-hidden className="mt-px size-3.5 shrink-0 text-amber-600" />
      <span>
        {message} <span className="text-amber-800/80">Everything else checks out, so it&apos;s your call.</span>
      </span>
    </div>
  );
}

function ConfirmNote({ result }: { result: ConfirmResult }) {
  return (
    <div role="status" className="flex flex-col gap-2 text-xs text-lk-red">
      <p>{result.message}</p>
      {result.next_best && (
        <>
          <p className="text-lk-faint">Next best option:</p>
          <ProductCard option={{ ...result.next_best, rank: 1 }} />
        </>
      )}
    </div>
  );
}

function Checked({ rules }: { rules: RuleResult[] }) {
  const passed = rules
    .filter((r) => r.passed && !(r.rule === "size" && r.detail.includes("face unknown")))
    .map((r) => RULE_LABELS[r.rule] ?? r.rule);
  if (!passed.length) return null;
  return (
    <p className="flex items-start gap-1.5 text-xs text-lk-muted">
      <Check aria-hidden className="mt-0.5 size-3.5 shrink-0 text-lk-green" />
      <span>Checked before showing you: {passed.join(", ")}.</span>
    </p>
  );
}

/** Pill buttons that send their text as the next message. */
export function QuickReplies({ replies, onPick }: { replies: string[]; onPick: (text: string) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {replies.map((r) => (
        <button
          key={r}
          type="button"
          onClick={() => onPick(r)}
          className="rounded-full border-[0.5px] border-lk-indigo-border px-3 py-1.5 text-left text-sm text-lk-indigo transition-colors hover:bg-lk-indigo-soft focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
        >
          {r}
        </button>
      ))}
    </div>
  );
}

export function OutcomeView({ outcome, onReply }: { outcome: Outcome; onReply: (text: string) => void }) {
  if (outcome.type === "clarify")
    // the message already asks the question; offer its answers
    return outcome.choices?.length ? <QuickReplies replies={outcome.choices} onPick={onReply} /> : null;
  if (outcome.type === "no_cart")
    return outcome.relaxations.length > 0 ? <QuickReplies replies={outcome.relaxations} onPick={onReply} /> : null;
  const options = [...outcome.options].sort((a, b) => a.rank - b.rank);
  return (
    <div className="flex flex-col gap-3">
      <div className="-mx-1 flex snap-x gap-3 overflow-x-auto px-1 pb-2" aria-label="Suggested frames">
        {options.map((o, i) => (
          <ProductCard key={o.cart_id} option={o} best={i === 0 && options.length > 1} />
        ))}
      </div>
      <Checked rules={outcome.gate.rules} />
      {outcome.coupon_notes.length > 0 && (
        <ul className="text-xs text-lk-faint">
          {outcome.coupon_notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Feedback({ requestId }: { requestId: string }) {
  const feedback = useMutation({
    mutationFn: (v: 1 | -1) => api.feedback(requestId, v),
  });
  if (feedback.isSuccess) return <span className="text-xs text-lk-faint">Thanks for the feedback</span>;
  return (
    <span className="flex items-center gap-0.5 text-lk-faint">
      <Button
        size="icon-xs"
        variant="ghost"
        aria-label="Helpful"
        disabled={feedback.isPending}
        onClick={() => feedback.mutate(1)}
      >
        <ThumbsUp />
      </Button>
      <Button
        size="icon-xs"
        variant="ghost"
        aria-label="Not helpful"
        disabled={feedback.isPending}
        onClick={() => feedback.mutate(-1)}
      >
        <ThumbsDown />
      </Button>
    </span>
  );
}
