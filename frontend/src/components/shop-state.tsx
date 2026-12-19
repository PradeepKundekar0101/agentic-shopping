"use client";

import { createContext, useCallback, useContext, useRef, useState } from "react";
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
  /** Sends a message to the assistant from the shop, e.g. "Add to cart". The chat registers its sender here. */
  ask: (text: string, productId?: string) => void;
  senderRef: React.RefObject<((text: string, productId?: string) => void) | null>;
  /** The assistant is answering; it takes one message at a time. */
  chatBusy: boolean;
  setChatBusy: (busy: boolean) => void;
  /** The cart whose order confirmation is open, after the shopper asked in chat to buy it. */
  confirmCartId: string | null;
  setConfirmCartId: (cartId: string | null) => void;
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
  const [chatBusy, setChatBusy] = useState(false);
  const [confirmCartId, setConfirmCartId] = useState<string | null>(null);
  const senderRef = useRef<((text: string, productId?: string) => void) | null>(null);
  const ask = useCallback((text: string, productId?: string) => {
    setChatOpen(true); // small screens: show the reply coming in
    senderRef.current?.(text, productId);
  }, []);
  return (
    <Ctx.Provider
      value={{ picks, setPicks, chatOpen, setChatOpen, chatFull, setChatFull, ask, senderRef, chatBusy, setChatBusy,
        confirmCartId, setConfirmCartId }}
    >
      {children}
    </Ctx.Provider>
  );
}

export function useShopState() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useShopState needs a ShopStateProvider");
  return s;
}

const cartIds = (c: CartOutcome | null) => c?.options.map((o) => o.cart_id).join() ?? "";
