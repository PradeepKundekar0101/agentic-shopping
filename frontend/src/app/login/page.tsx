"use client";

import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { api } from "@/lib/api";
import { setToken, useToken } from "@/lib/auth";

export default function LoginPage() {
  const token = useToken();
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  useEffect(() => {
    if (token) router.replace("/");
  }, [token, router]);

  const submit = useMutation({
    mutationFn: () => (mode === "login" ? api.login(email, password) : api.register(email, password)),
    onSuccess: (r) => setToken(r.token),
  });
  const register = mode === "register";

  return (
    <main className="flex flex-1 items-center justify-center bg-lk-card px-4 py-12">
      <div className="flex w-full max-w-sm flex-col gap-6 rounded-xl border-[0.5px] border-lk-border bg-white p-8 shadow-lk">
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium tracking-wider text-lk-faint uppercase">Lenskart Assistant</span>
          <h1 className="font-heading text-[28px] leading-9 font-semibold text-lk-strong">
            {register ? "Create your account" : "Sign in"}
          </h1>
          <p className="text-sm text-lk-muted">
            {register ? "Your conversations and preferences are saved to it." : "Pick up your conversations where you left them."}
          </p>
        </div>
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            submit.mutate();
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="email" className="text-xs text-lk-text">
              Email
            </Label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="password" className="text-xs text-lk-text">
              Password
            </Label>
            <Input
              id="password"
              type="password"
              autoComplete={register ? "new-password" : "current-password"}
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {register && <p className="text-xs text-lk-faint">At least 8 characters.</p>}
          </div>
          {submit.error && (
            <p role="alert" className="text-sm text-lk-red">
              {submit.error.message}
            </p>
          )}
          <Button type="submit" className="h-10 font-semibold" disabled={submit.isPending}>
            {submit.isPending && <Spinner />}
            {register ? "Create account" : "Sign in"}
          </Button>
        </form>
        <p className="text-center text-sm text-lk-muted">
          {register ? "Already have an account?" : "New here?"}{" "}
          <button
            type="button"
            className="font-medium text-lk-indigo underline-offset-4 hover:underline"
            onClick={() => {
              setMode(register ? "login" : "register");
              submit.reset();
            }}
          >
            {register ? "Sign in" : "Create an account"}
          </button>
        </p>
      </div>
    </main>
  );
}
