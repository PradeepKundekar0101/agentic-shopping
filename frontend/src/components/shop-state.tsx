"use client";

import { createContext, useCallback, useContext, useState } from "react";
import type { Outcome } from "@/lib/api";

export type CartOutcome = Extract<Outcome, { type: "cart" }>;

type ShopState = {
  /** The verified carts from the conversation's latest recommendation, pinned above the grid. */
  picks: CartOutcome | null;
  setPicks: (picks: CartOutcome | null) => void;
  /** Small screens: the chat covers the shop, so it opens and closes. */
  chatOpen: boolean;
  setChatOpen: (open: boolean) => void;
  /** Large screens: the chat can take over the whole window. */
  chatFull: boolean;
  setChatFull: (full: boolean) => void;
};

const Ctx = createContext<ShopState | null>(null);

export function ShopStateProvider({ children }: { children: React.ReactNode }) {
  const [picks, setPicksState] = useState<CartOutcome | null>(null);
  const setPicks = useCallback(
    (next: CartOutcome | null) => setPicksState((prev) => (cartIds(prev) === cartIds(next) ? prev : next)),
    [],
  );
  const [chatOpen, setChatOpen] = useState(false);
  const [chatFull, setChatFull] = useState(false);
  return (
    <Ctx.Provider value={{ picks, setPicks, chatOpen, setChatOpen, chatFull, setChatFull }}>{children}</Ctx.Provider>
  );
}

export function useShopState() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useShopState needs a ShopStateProvider");
  return s;
}

const cartIds = (c: CartOutcome | null) => c?.options.map((o) => o.cart_id).join() ?? "";
