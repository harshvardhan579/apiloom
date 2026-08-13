"use client";

import { KeyRound, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type {
  Connection,
  ConnectionAuthType,
  ConnectionCreate,
  ConnectionUpdate,
} from "@/lib/types";

export function ConnectionForm({
  connection = null,
  pending = false,
  error = null,
  onCancel,
  onSubmit,
}: {
  connection?: Connection | null;
  pending?: boolean;
  error?: string | null;
  onCancel?: () => void;
  onSubmit: (payload: ConnectionCreate | ConnectionUpdate) => void;
}) {
  const editing = Boolean(connection);
  const [name, setName] = useState("");
  const [origin, setOrigin] = useState("");
  const [authType, setAuthType] = useState<ConnectionAuthType>("BEARER");
  const [headerName, setHeaderName] = useState("");
  const [secret, setSecret] = useState("");

  useEffect(() => {
    setName(connection?.name ?? "");
    setOrigin(connection?.allowed_origin ?? "");
    setAuthType(connection?.auth_type ?? "BEARER");
    setHeaderName(connection?.header_name ?? "");
    setSecret("");
  }, [connection]);

  return (
    <form
      className="mt-5 space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (editing) {
          const update: ConnectionUpdate = {
            name: name.trim(),
            allowed_origin: origin.trim(),
          };
          if (authType === "API_KEY") update.header_name = headerName.trim();
          if (secret) update.secret = secret;
          onSubmit(update);
          return;
        }
        onSubmit({
          name: name.trim(),
          allowed_origin: origin.trim(),
          auth_type: authType,
          header_name: authType === "API_KEY" ? headerName.trim() : null,
          secret,
        });
      }}
    >
      <div>
        <label htmlFor="connection-name" className="mb-1.5 block text-xs font-medium text-zinc-300">Connection name</label>
        <Input id="connection-name" value={name} required maxLength={200} onChange={(event) => setName(event.target.value)} placeholder="GitHub staging" />
      </div>
      <div>
        <label htmlFor="connection-origin" className="mb-1.5 block text-xs font-medium text-zinc-300">Allowed origin</label>
        <Input id="connection-origin" value={origin} required onChange={(event) => setOrigin(event.target.value)} placeholder="https://api.example.com" />
        <p className="mt-1.5 text-[10px] leading-4 text-zinc-600">Credentials are sent only to this exact scheme, host, and port. Paths and wildcards are not allowed.</p>
      </div>
      <div>
        <label htmlFor="connection-auth-type" className="mb-1.5 block text-xs font-medium text-zinc-300">Authentication type</label>
        <select
          id="connection-auth-type"
          value={authType}
          disabled={editing}
          onChange={(event) => setAuthType(event.target.value as ConnectionAuthType)}
          className="h-10 w-full rounded-lg border border-white/10 bg-[#090b11] px-3 text-sm text-zinc-100 outline-none focus:border-violet-400/50 focus:ring-2 focus:ring-violet-500/10 disabled:opacity-60"
        >
          <option value="BEARER">Bearer token</option>
          <option value="API_KEY">API key header</option>
        </select>
      </div>
      {authType === "API_KEY" && (
        <div>
          <label htmlFor="connection-header-name" className="mb-1.5 block text-xs font-medium text-zinc-300">Header name</label>
          <Input id="connection-header-name" value={headerName} required onChange={(event) => setHeaderName(event.target.value)} placeholder="X-API-Key" />
        </div>
      )}
      <div>
        <label htmlFor="connection-secret" className="mb-1.5 flex items-center gap-2 text-xs font-medium text-zinc-300">
          <KeyRound className="size-3.5 text-violet-300" /> {editing ? "Replacement secret" : "Secret"}
        </label>
        <Input
          id="connection-secret"
          type="password"
          value={secret}
          required={!editing}
          autoComplete="new-password"
          onChange={(event) => setSecret(event.target.value)}
          placeholder={editing ? "Leave blank to keep the current secret" : "Enter secret"}
        />
        <p className="mt-1.5 flex items-start gap-1.5 text-[10px] leading-4 text-zinc-600">
          <ShieldCheck className="mt-0.5 size-3 shrink-0 text-emerald-400/70" />
          {editing ? "The current secret is never loaded into this form. Entering a value rotates it." : "APILoom encrypts this value before storage and never returns it to the browser."}
        </p>
      </div>
      {error && <div role="alert" className="rounded-lg border border-rose-400/15 bg-rose-400/[.05] px-3 py-2 text-xs text-rose-300">{error}</div>}
      <div className="flex justify-end gap-2 border-t border-white/[.06] pt-4">
        {onCancel && <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>}
        <Button type="submit" variant="primary" disabled={pending || !name.trim() || !origin.trim() || (!editing && !secret) || (authType === "API_KEY" && !headerName.trim())}>
          {pending ? "Saving…" : editing ? "Save connection" : "Encrypt and save"}
        </Button>
      </div>
    </form>
  );
}
