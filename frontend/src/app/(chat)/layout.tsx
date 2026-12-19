"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AppSidebar } from "@/components/app-sidebar";
import { Catalog } from "@/components/catalog";
import { Chat } from "@/components/chat";
import { ShopStateProvider, useShopState } from "@/components/shop-state";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { useToken } from "@/lib/auth";
import { cn } from "@/lib/utils";

// The shop and its chat live in the layout, not the pages: a new conversation moves the URL from / to /c/<id>
// mid-reply, and a layout survives that change where a page would remount and drop the stream.
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  const token = useToken();
  const router = useRouter();
  useEffect(() => {
    if (token === null) router.replace("/login");
  }, [token, router]);
  if (!token) return null; // undefined: not read yet; null: on the way to /login

  return (
    <ShopStateProvider>
      <SidebarProvider>
        <AppSidebar token={token} />
        <SidebarInset className="h-svh flex-row overflow-hidden">
          <Catalog />
          <ChatPanel />
          {children}
        </SidebarInset>
      </SidebarProvider>
    </ShopStateProvider>
  );
}

/** The assistant on the right. On small screens it covers the shop and opens on demand; it is never unmounted,
 * so a reply keeps streaming while the shopper browses. */
function ChatPanel() {
  const { chatOpen, chatFull, setChatFull } = useShopState();
  useEffect(() => {
    if (!chatFull) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setChatFull(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chatFull, setChatFull]);
  return (
    <aside
      aria-label="Assistant"
      className={cn(
        "fixed inset-0 z-40 bg-white lg:flex lg:flex-col",
        chatFull ? "lg:z-50" : "lg:static lg:z-auto lg:w-[420px] lg:shrink-0 lg:border-l-[0.5px] lg:border-lk-border",
        chatOpen ? "flex flex-col" : "hidden",
      )}
    >
      <Chat />
    </aside>
  );
}
