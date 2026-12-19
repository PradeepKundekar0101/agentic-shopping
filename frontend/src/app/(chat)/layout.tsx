"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AppSidebar } from "@/components/app-sidebar";
import { Chat } from "@/components/chat";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { useToken } from "@/lib/auth";

// The chat lives in the layout, not the pages: a new conversation moves the URL from / to /c/<id> mid-reply,
// and a layout survives that change where a page would remount and drop the stream.
export default function ChatLayout({ children }: { children: React.ReactNode }) {
  const token = useToken();
  const router = useRouter();
  useEffect(() => {
    if (token === null) router.replace("/login");
  }, [token, router]);
  if (!token) return null; // undefined: not read yet; null: on the way to /login

  return (
    <SidebarProvider>
      <AppSidebar token={token} />
      <SidebarInset>
        <Chat />
        {children}
      </SidebarInset>
    </SidebarProvider>
  );
}
