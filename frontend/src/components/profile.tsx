"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MapPin, Sparkles, UserRound } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { api, type DeliveryAddress, type Profile } from "@/lib/api";
import { cn } from "@/lib/utils";

export const useProfile = () => useQuery({ queryKey: ["profile"], queryFn: api.profile });

/** The complete address, or null while a part is missing (an order needs all of it). */
export function addressOf(p: Profile | undefined): DeliveryAddress | null {
  if (!p?.full_name || !p.phone || !p.line || !p.city || !p.pincode) return null;
  return { full_name: p.full_name, phone: p.phone, line: p.line, city: p.city, pincode: p.pincode };
}

/** "Profile" at the bottom of the sidebar: who you are and where orders go. */
export function ProfilePanel({ email, trigger }: { email: string | null; trigger: React.ReactElement }) {
  const [open, setOpen] = useState(false);
  const profile = useProfile();
  const [editing, setEditing] = useState(false);
  const address = addressOf(profile.data);
  return (
    <Sheet
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        setEditing(false);
      }}
    >
      <SheetTrigger render={trigger}>
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-lk-indigo-soft text-lk-indigo">
          <UserRound className="size-3.5" aria-hidden />
        </span>
        <span className="flex min-w-0 flex-col text-left">
          <span className="text-sm font-medium text-lk-ink">Profile</span>
          <span className="truncate text-xs text-lk-muted">{profile.data?.full_name ?? email}</span>
        </span>
      </SheetTrigger>
      <SheetContent side="left" className="w-full gap-0 p-0 sm:max-w-md">
        <SheetHeader className="gap-0.5 border-b-[0.5px] border-lk-border px-5 pt-5 pb-4">
          <SheetTitle className="font-heading text-xl font-semibold text-lk-strong">Profile</SheetTitle>
          <SheetDescription className="text-xs text-lk-muted">
            Your details and where your orders are delivered, cash on delivery.
          </SheetDescription>
        </SheetHeader>
        <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-5 py-5">
          <section className="flex flex-col gap-1">
            <h3 className="text-xs font-medium tracking-wider text-lk-faint uppercase">Account</h3>
            <p className="text-sm text-lk-ink">{profile.data?.email ?? email}</p>
          </section>
          <section className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-medium tracking-wider text-lk-faint uppercase">Delivery address</h3>
              {address && !editing && (
                <button
                  type="button"
                  onClick={() => setEditing(true)}
                  className="text-sm font-medium text-lk-indigo underline-offset-4 hover:underline"
                >
                  Edit
                </button>
              )}
            </div>
            {profile.isPending ? (
              <p className="flex items-center gap-2 text-sm text-lk-faint">
                <Spinner /> Loading
              </p>
            ) : profile.isError ? (
              <p role="alert" className="text-sm text-lk-red">
                {profile.error.message}
              </p>
            ) : address && !editing ? (
              <>
                <AddressCard address={address} />
                {profile.data?.source === "assistant" && <FromChatNote />}
              </>
            ) : (
              <>
                {profile.data?.source === "assistant" && <FromChatNote />}
                <AddressForm
                  profile={profile.data}
                  submitLabel="Save address"
                  onSaved={() => setEditing(false)}
                  onCancel={address ? () => setEditing(false) : undefined}
                />
              </>
            )}
          </section>
        </div>
      </SheetContent>
    </Sheet>
  );
}

function FromChatNote() {
  return (
    <p className="flex items-start gap-1.5 text-xs text-lk-muted">
      <Sparkles className="mt-0.5 size-3.5 shrink-0 text-lk-indigo" aria-hidden />
      The assistant filled this in from your chat. Check that it is right.
    </p>
  );
}

export function AddressCard({ address, className }: { address: DeliveryAddress; className?: string }) {
  return (
    <div className={cn("flex items-start gap-3 rounded-lg border-[0.5px] border-lk-border bg-white p-3", className)}>
      <MapPin className="mt-0.5 size-4 shrink-0 text-lk-indigo" aria-hidden />
      <address className="flex flex-col text-sm leading-5 text-lk-ink not-italic">
        <span className="font-medium">{address.full_name}</span>
        <span>{address.line}</span>
        <span>
          {address.city} {address.pincode}
        </span>
        <span className="text-lk-muted">+91 {address.phone}</span>
      </address>
    </div>
  );
}

/** Edits the profile's delivery address. Shared by the Profile panel and the order review. */
export function AddressForm({
  profile,
  submitLabel,
  onSaved,
  onCancel,
}: {
  profile: Profile | undefined;
  submitLabel: string;
  onSaved?: () => void;
  onCancel?: () => void;
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState<DeliveryAddress>({
    full_name: profile?.full_name ?? "",
    phone: profile?.phone ?? "",
    line: profile?.line ?? "",
    city: profile?.city ?? "",
    pincode: profile?.pincode ?? "",
  });
  const save = useMutation({
    mutationFn: () => api.saveProfile(form),
    onSuccess: (p) => {
      qc.setQueryData(["profile"], p);
      onSaved?.();
    },
  });
  const set = (k: keyof DeliveryAddress) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));
  const cities = profile?.cities ?? [];

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Row label="Full name" id="addr-name">
        <Input id="addr-name" autoComplete="name" required minLength={2} value={form.full_name} onChange={set("full_name")} />
      </Row>
      <Row label="Mobile number" id="addr-phone">
        <Input
          id="addr-phone"
          type="tel"
          inputMode="tel"
          autoComplete="tel-national"
          placeholder="10-digit mobile number"
          required
          value={form.phone}
          onChange={set("phone")}
        />
      </Row>
      <Row label="House, street and area" id="addr-line">
        <Input
          id="addr-line"
          autoComplete="street-address"
          required
          minLength={5}
          value={form.line}
          onChange={set("line")}
        />
      </Row>
      <div className="grid grid-cols-2 gap-3">
        <Row label="City" id="addr-city">
          <NativeSelect id="addr-city" required value={form.city} onChange={set("city")} className="w-full">
            <NativeSelectOption value="" disabled>
              Choose a city
            </NativeSelectOption>
            {cities.map((c) => (
              <NativeSelectOption key={c} value={c}>
                {c}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </Row>
        <Row label="Pincode" id="addr-pin">
          <Input
            id="addr-pin"
            inputMode="numeric"
            autoComplete="postal-code"
            required
            maxLength={7}
            value={form.pincode}
            onChange={set("pincode")}
          />
        </Row>
      </div>
      {save.error && (
        <p role="alert" className="text-sm text-lk-red">
          {save.error.message}
        </p>
      )}
      <div className="flex gap-2 pt-1">
        <Button type="submit" className="h-9 font-semibold" disabled={save.isPending}>
          {save.isPending && <Spinner />}
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="outline" className="h-9" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

function Row({ label, id, children }: { label: string; id: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id} className="text-xs text-lk-text">
        {label}
      </Label>
      {children}
    </div>
  );
}
