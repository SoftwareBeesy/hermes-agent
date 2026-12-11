import { useCallback, useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { Button } from "@nous-research/ui/ui/components/button";
import { api, type StatusResponse } from "@/lib/api";

type StatusExtra = StatusResponse & { gateway_busy?: boolean };

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-0.5">
      <dt className="text-text-tertiary">{label}</dt>
      <dd className="truncate text-midground">{value}</dd>
    </div>
  );
}

/** Header button that shows the bot's live status on demand. */
export function BotStatusButton() {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setStatus(await api.getStatus());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao consultar o status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const state =
    status?.gateway_state ?? (status?.gateway_running ? "running" : "stopped");
  const busy = (status as StatusExtra | null)?.gateway_busy;

  return (
    <div className="relative">
      <Button
        ghost
        size="sm"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((value) => !value)}
      >
        <Activity aria-hidden className="mr-1.5 h-3.5 w-3.5" />
        Status
      </Button>

      {open && (
        <div
          role="dialog"
          aria-label="Status do bot"
          className="absolute right-0 top-full z-50 mt-2 w-64 rounded-lg border border-current/20 bg-background-base p-3 text-xs shadow-lg"
        >
          {error ? (
            <p className="text-text-secondary">{error}</p>
          ) : !status ? (
            <p className="text-text-secondary">Carregando…</p>
          ) : (
            <dl className="flex flex-col">
              <Row label="Versão" value={status.version} />
              <Row label="Gateway" value={state} />
              <Row
                label="Ocupado"
                value={busy === undefined ? "—" : busy ? "Sim" : "Não"}
              />
              <Row
                label="Sessões ativas"
                value={String(status.active_sessions)}
              />
              <Row
                label="Heartbeat"
                value={status.gateway_updated_at ?? "—"}
              />
            </dl>
          )}

          <div className="mt-2 flex justify-end">
            <Button ghost size="sm" onClick={() => void load()} disabled={loading}>
              {loading ? "Atualizando…" : "Atualizar"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
