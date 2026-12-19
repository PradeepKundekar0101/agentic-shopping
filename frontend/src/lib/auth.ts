"use client";

import { useSyncExternalStore } from "react";

const KEY = "lk_token";
const listeners = new Set<() => void>();

export function getToken(): string | null {
  return typeof window === "undefined" ? null : localStorage.getItem(KEY);
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(KEY, token);
  else localStorage.removeItem(KEY);
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener); // log in or out in another tab
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The login token; `undefined` until the browser has been read (server render and hydration). */
export function useToken(): string | null | undefined {
  return useSyncExternalStore(subscribe, getToken, () => undefined);
}

/** The email inside the token, for display only: the server verifies the signature. */
export function emailOf(token: string): string | null {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload)).email ?? null;
  } catch {
    return null;
  }
}
