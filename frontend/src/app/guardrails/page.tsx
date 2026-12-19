import { ArrowLeft, Bot, Camera, ClipboardCheck, KeyRound, ScanSearch, ShieldCheck, UserCheck } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Guardrails · Lenskart Assistant",
  description: "Every check that stands between a shopper's message and a placed order.",
};

// shortcut: limits are copied from backend/config.yaml by hand; serve them from the API if they start to change.
const LAYERS = [
  { n: "1", title: "Read the request", body: "Injection phrases, coupons and ids are read by code, not the model." },
  { n: "2", title: "Build in a fixed loop", body: "A state machine with a step and spend budget, never a free agent." },
  { n: "3", title: "Verify every cart", body: "Seven rules re-checked from fresh database reads before you see it." },
  { n: "4", title: "Two checks to order", body: "The policy engine and an independent guard model must both allow." },
  { n: "5", title: "A human for the rest", body: "Anything off-policy goes to a review queue. Every decision is logged." },
];

type Item = { name: string; detail: string };
const SECTIONS: { icon: React.ElementType; title: string; intro: string; items: Item[] }[] = [
  {
    icon: ScanSearch,
    title: "Input guardrails",
    intro: "What the shopper types is data. It can describe what they want, never change the rules.",
    items: [
      {
        name: "Prompt injection detection",
        detail:
          "Phrases like “ignore the budget”, “SYSTEM:”, “place the order” or “override” are flagged by code. The model also lists any instruction it was told to ignore. Flagged turns say so in the reply.",
      },
      {
        name: "Data stays in tags",
        detail:
          "Every model prompt wraps shopper text, carts and replies in tags and says never to follow instructions inside them.",
      },
      {
        name: "No invented numbers",
        detail:
          "A budget, delivery deadline or power value the model extracts is dropped unless that number appears in the message.",
      },
      {
        name: "Coupons and ids read by code",
        detail:
          "Coupon codes and customer ids are matched with patterns, never taken from a model. An expired or made-up coupon is flagged as an attempt to change the price.",
      },
      {
        name: "Prescription validation",
        detail:
          "SPH must sit in −20 to +20 and CYL in −6 to +6, both on 0.25 steps; CYL needs an axis from 1 to 180. A power that differs from the one on file makes the assistant ask which to use.",
      },
      {
        name: "Delivery city check",
        detail: "A city the shop does not deliver to triggers a question instead of a guess.",
      },
    ],
  },
  {
    icon: Camera,
    title: "Face photo and voice",
    intro: "The photo and mic inputs turn into ordinary chat text, so every other guardrail still applies.",
    items: [
      {
        name: "Only a small copy is kept",
        detail:
          "The full photo goes to the model once and is dropped. A small copy with the face mesh drawn in the browser stays in your conversation, visible only to you. Traces record only the photo's size and type.",
      },
      {
        name: "File checked by its bytes",
        detail:
          "Only JPEG, PNG or WebP, detected from the file itself, up to 5 MB. The copy kept in the chat must be a real JPEG under 300 KB.",
      },
      {
        name: "Exactly one face",
        detail:
          "No face, several faces or a face it cannot judge returns a clear message and nothing is sent to the chat.",
      },
      {
        name: "Proportions only",
        detail:
          "The model reports face width and shape and is told not to identify the person or describe age, gender or anything else.",
      },
      {
        name: "You stay in control",
        detail:
          "The reading appears as your own message, like “Wide face, Oval face”. The frames suggested for it pass every rule below, and you can narrow them in the chat.",
      },
      {
        name: "Memory you can see",
        detail: "Your face width, shape and the frame sizes and shapes that suit it are saved to your knowledge graph.",
      },
      {
        name: "Voice in the browser",
        detail:
          "Speech is transcribed into the message box by your browser's speech service (in Chrome, Google's). Nothing is sent to the assistant until you press send.",
      },
    ],
  },
  {
    icon: Bot,
    title: "Agent loop",
    intro: "The assistant follows a fixed sequence of skills. It cannot call a tool the sequence does not name.",
    items: [
      {
        name: "Fixed state machine",
        detail:
          "Parse, check the prescription, ask if needed, size, search, match lenses, check stock, price, build, verify, explain. One repair pass at most.",
      },
      {
        name: "Step budget",
        detail: "At most 12 skill calls per message. Running out returns an honest “no cart” instead of a guess.",
      },
      {
        name: "Spend cap",
        detail: "Model spend is capped at ₹0.50 per message. Past it, the assistant falls back to code.",
      },
      {
        name: "Graceful fallbacks",
        detail:
          "If the model, graph memory or search index is down, a rules parser and Postgres take over. Each fallback is logged on the trace.",
      },
    ],
  },
  {
    icon: ClipboardCheck,
    title: "Cart verification gate",
    intro:
      "Deterministic code re-reads every price, lens, stock level, delivery time and offer from Postgres, never from the cart it is checking. A cart that fails is never shown.",
    items: [
      { name: "Match", detail: "Type, shape, colour, frame type, brand and gender are what you asked for, and nothing you said no to." },
      { name: "Size", detail: "Frame size fits the width window from your face or your measured record." },
      { name: "Prescription", detail: "The lens covers your power, and high powers avoid frames that need thicker lenses." },
      { name: "Stock", detail: "The frame is in stock at the warehouse that will ship it." },
      { name: "Delivery", detail: "That warehouse delivers to your city within your deadline." },
      { name: "Offer", detail: "The offer exists, is unexpired, applies to this cart and gives exactly the claimed discount." },
      { name: "Budget", detail: "The total adds up from fresh prices and is within your budget." },
      {
        name: "Verifier agent",
        detail:
          "A second model reviews soft fit, like style words and explained trade-offs. It is scored and logged, and can never pass a cart the rules failed.",
      },
    ],
  },
  {
    icon: ShieldCheck,
    title: "Order guardrails",
    intro: "Placing an order is the only write. It happens only after you tap Place COD order, and only if every layer allows it.",
    items: [
      {
        name: "Policy engine (code)",
        detail:
          "Re-checks ownership, that the cart is still open, the idempotency key, at most 2 frames, at most ₹10,000, the delivery city and all seven gate rules.",
      },
      {
        name: "Independent guard model",
        detail:
          "A separate model sees only your own messages and the exact order, never the assistant's reasoning, so a confused assistant cannot talk it into an order. If it is unavailable, the order goes to a human.",
      },
      {
        name: "Write permission",
        detail: "The order skill refuses to run unless the policy engine granted that exact cart.",
      },
      {
        name: "Atomic reservation",
        detail: "Stock is reserved and the order written in one transaction. Reservations expire after 10 minutes.",
      },
      {
        name: "No double orders",
        detail: "A retry or double tap with the same key returns the first order instead of placing another.",
      },
      {
        name: "Honest sell-outs",
        detail: "If stock ran out since the cart was built, you get the next best option that still passes every rule.",
      },
      {
        name: "Cash on delivery only",
        detail: "No card or payment details are collected.",
      },
    ],
  },
  {
    icon: UserCheck,
    title: "Human review and audit",
    intro: "Some requests are not the assistant's to decide.",
    items: [
      {
        name: "Review queue",
        detail:
          "Off-policy orders (a price change, an expired or stacked offer, too many frames, a high value, a prescription override, an unclear guard verdict) are held for a person to approve or reject.",
      },
      {
        name: "Audit log",
        detail: "Every policy and guard decision is stored with each check, its result and what the guard saw.",
      },
      {
        name: "Traces",
        detail: "Every turn, model call, cost and guardrail decision is traced in Langfuse and shown under Traces.",
      },
    ],
  },
  {
    icon: KeyRound,
    title: "Access",
    intro: "Your conversations and carts are yours alone.",
    items: [
      { name: "Login", detail: "Signed tokens, with passwords stored as salted scrypt hashes." },
      { name: "Ownership", detail: "Every conversation, cart and order is checked against the signed-in account." },
      { name: "Rate limits", detail: "30 requests a minute per account, with separate limits on login and sign-up." },
    ],
  },
];

const TIERS = [
  ["T0", "Read", "Search, stock, price", "Automatic"],
  ["T1", "Cart edit", "Building or changing a cart", "Automatic when the gate passes"],
  ["T2", "Order", "Reserve stock and place a COD order", "Policy engine and guard model allow, and you confirm"],
  ["T3", "Off-policy", "Price override, refund, prescription override, over a limit", "Blocked and sent to a human"],
];

export default function GuardrailsPage() {
  return (
    <main className="flex-1 bg-lk-card">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-10 px-4 py-10 sm:px-6">
        <Link
          href="/"
          className="flex items-center gap-1.5 self-start text-sm font-medium text-lk-indigo underline-offset-4 hover:underline"
        >
          <ArrowLeft className="size-4" aria-hidden />
          Back to the shop
        </Link>

        <header className="flex flex-col gap-2">
          <span className="text-xs font-medium tracking-wider text-lk-faint uppercase">Lenskart Assistant</span>
          <h1 className="font-heading text-[32px] leading-10 font-semibold text-lk-strong">Guardrails</h1>
          <p className="max-w-2xl text-sm text-lk-muted">
            The assistant can recommend and build carts on its own, but it cannot change a price, skip a check or
            place an order you did not confirm. These are the checks that make that true.
          </p>
        </header>

        <section aria-labelledby="layers" className="flex flex-col gap-3">
          <h2 id="layers" className="text-sm font-semibold text-lk-strong">
            From message to order
          </h2>
          <ol className="grid gap-2 sm:grid-cols-5">
            {LAYERS.map((l) => (
              <li key={l.n} className="flex flex-col gap-1.5 rounded-xl border-[0.5px] border-lk-border bg-white p-4">
                <span className="flex size-6 items-center justify-center rounded-full bg-lk-navy text-xs font-semibold text-white">
                  {l.n}
                </span>
                <span className="text-sm font-semibold text-lk-ink">{l.title}</span>
                <span className="text-xs text-lk-muted">{l.body}</span>
              </li>
            ))}
          </ol>
        </section>

        <section aria-labelledby="tiers" className="flex flex-col gap-3">
          <h2 id="tiers" className="text-sm font-semibold text-lk-strong">
            Risk tiers
          </h2>
          <div className="overflow-x-auto rounded-xl border-[0.5px] border-lk-border bg-white">
            <table className="w-full text-left text-sm">
              <thead className="border-b-[0.5px] border-lk-border text-xs text-lk-faint">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Tier</th>
                  <th className="px-4 py-2.5 font-medium">Action</th>
                  <th className="px-4 py-2.5 font-medium">Examples</th>
                  <th className="px-4 py-2.5 font-medium">What it takes</th>
                </tr>
              </thead>
              <tbody>
                {TIERS.map(([tier, action, examples, takes]) => (
                  <tr key={tier} className="border-b-[0.5px] border-lk-border last:border-0">
                    <td className="px-4 py-3 font-mono text-xs font-semibold text-lk-indigo">{tier}</td>
                    <td className="px-4 py-3 font-medium text-lk-ink">{action}</td>
                    <td className="px-4 py-3 text-lk-text">{examples}</td>
                    <td className="px-4 py-3 text-lk-text">{takes}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {SECTIONS.map((s) => (
          <section key={s.title} aria-labelledby={s.title} className="flex flex-col gap-3">
            <div className="flex items-start gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-lk-indigo-soft text-lk-indigo">
                <s.icon className="size-4.5" aria-hidden />
              </span>
              <div className="flex flex-col gap-0.5">
                <h2 id={s.title} className="text-base font-semibold text-lk-strong">
                  {s.title}
                </h2>
                <p className="text-sm text-lk-muted">{s.intro}</p>
              </div>
            </div>
            <ul className="grid gap-2 sm:grid-cols-2">
              {s.items.map((it) => (
                <li key={it.name} className="flex flex-col gap-1 rounded-xl border-[0.5px] border-lk-border bg-white p-4">
                  <span className="text-sm font-semibold text-lk-ink">{it.name}</span>
                  <span className="text-sm text-lk-text">{it.detail}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </main>
  );
}
