"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut, ShieldCheck, SquarePen } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Button } from "@/components/ui/button";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSkeleton,
  useSidebar,
} from "@/components/ui/sidebar";
import { idFromPath } from "@/components/chat";
import { KnowledgeGraphPanel } from "@/components/knowledge-graph";
import { ProfilePanel } from "@/components/profile";
import { TracesPanel } from "@/components/traces";
import { api } from "@/lib/api";
import { emailOf, setToken } from "@/lib/auth";

export function AppSidebar({ token }: { token: string }) {
  const qc = useQueryClient();
  const pathname = usePathname();
  const { setOpenMobile } = useSidebar();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions });
  const close = () => setOpenMobile(false);

  return (
    <Sidebar>
      <SidebarHeader className="gap-3 p-3">
        <span className="px-2 font-heading text-xl font-semibold text-lk-navy">Lenskart</span>
        <Button
          variant="outline"
          className="justify-start gap-2 border-[0.5px] border-lk-border bg-white font-medium text-lk-strong"
          render={<Link href="/" onClick={close} />}
          nativeButton={false}
        >
          <SquarePen />
          New chat
        </Button>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup className="pb-0">
          <SidebarMenu>
            <SidebarMenuItem>
              <TracesPanel
                sessionId={idFromPath(pathname)}
                trigger={<SidebarMenuButton className="text-lk-text" />}
              />
            </SidebarMenuItem>
            <SidebarMenuItem>
              <KnowledgeGraphPanel
                sessionId={idFromPath(pathname)}
                trigger={<SidebarMenuButton className="text-lk-text" />}
              />
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton className="text-lk-text" render={<Link href="/guardrails" onClick={close} />}>
                <ShieldCheck aria-hidden />
                <span>Guardrails</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel className="text-xs text-lk-faint">Conversations</SidebarGroupLabel>
          <SidebarMenu>
            {sessions.isPending &&
              Array.from({ length: 4 }, (_, i) => (
                <SidebarMenuItem key={i}>
                  <SidebarMenuSkeleton />
                </SidebarMenuItem>
              ))}
            {sessions.isError && <p className="px-2 text-xs text-lk-red">{sessions.error.message}</p>}
            {sessions.data?.length === 0 && <p className="px-2 text-xs text-lk-faint">No conversations yet.</p>}
            {sessions.data?.map((s) => {
              const href = `/c/${encodeURIComponent(s.session_id)}`;
              return (
                <SidebarMenuItem key={s.session_id}>
                  <SidebarMenuButton
                    isActive={pathname === href}
                    render={<Link href={href} onClick={close} title={s.title} />}
                    className="text-lk-text data-active:font-medium data-active:text-lk-ink"
                  >
                    <span className="truncate">{s.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              );
            })}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="border-t-[0.5px] border-lk-border p-3">
        <div className="flex items-center gap-2">
          <ProfilePanel
            email={emailOf(token)}
            trigger={
              <button
                type="button"
                className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md p-1.5 text-left transition-colors hover:bg-lk-bg-muted focus-visible:ring-2 focus-visible:ring-lk-indigo-border focus-visible:outline-none"
              />
            }
          />
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label="Log out"
            title="Log out"
            onClick={() => {
              setToken(null);
              qc.clear(); // the next account must not see this one's conversations
            }}
          >
            <LogOut />
          </Button>
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}
