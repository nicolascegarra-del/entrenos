"use client";

import {
  AlertTriangle,
  CalendarMinus,
  CalendarPlus,
  Check,
  Watch,
  X,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  useDecideBatch,
  useDecideProposal,
  useProposals,
  useSendUpcoming,
} from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface BatchItem {
  id: number;
  accion: "create" | "delete" | "update";
  dia: string | null;
  titulo: string | null;
  resumen: string;
}

type State = "pending" | "accepted" | "rejected" | "decided";

const errorText = (e: unknown) =>
  e instanceof ApiError ? e.message : "No se pudo completar.";

/** «mar 09/12» a partir de AAAA-MM-DD (sin desfase de zona horaria). */
function shortDay(iso: string | null): string {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  const weekday = date.toLocaleDateString("es-ES", { weekday: "short" });
  return `${weekday} ${String(d).padStart(2, "0")}/${String(m).padStart(2, "0")}`;
}

/**
 * Lote de sesiones propuestas por el entrenador (una semana o un bloque): aceptar todo, o una a una,
 * y después mandarlas al reloj. Nada cambia en el plan hasta que se acepta.
 */
export function BatchProposal({
  batch,
  summary,
  reason,
  warnings,
  items,
  card = false,
}: {
  batch: string;
  summary: string;
  reason: string;
  warnings?: string[];
  items: BatchItem[];
  /** Tarjeta de Hoy (texto normal); en el chat va más compacta. */
  card?: boolean;
}) {
  const { data: pending } = useProposals();
  const decideAll = useDecideBatch();
  const decideOne = useDecideProposal();
  const send = useSendUpcoming();
  const [local, setLocal] = useState<Record<number, State>>({});
  const busy = decideAll.isPending || decideOne.isPending;

  const stateOf = (id: number): State => {
    if (local[id]) return local[id];
    if (!pending) return "pending";
    return pending.some((p) => p.id === id) ? "pending" : "decided";
  };
  const open = items.filter((i) => stateOf(i.id) === "pending");
  const anyAccepted = items.some((i) =>
    ["accepted", "decided"].includes(stateOf(i.id)),
  );

  const all = (accept: boolean) =>
    decideAll.mutate(
      { batch, accept },
      {
        onSuccess: (rows) => {
          setLocal((prev) => ({
            ...prev,
            ...Object.fromEntries(
              rows.map((r) => [
                r.id,
                r.status === "accepted"
                  ? "accepted"
                  : r.status === "rejected"
                    ? "rejected"
                    : "decided",
              ]),
            ),
          }));
          const skipped = rows.filter((r) => r.status === "expired").length;
          if (accept)
            toast.success(
              skipped
                ? `Plan actualizado (${skipped} ya no se podía aplicar).`
                : "Plan actualizado.",
            );
        },
        onError: (err) => toast.error(errorText(err)),
      },
    );
  const one = (id: number, accept: boolean) =>
    decideOne.mutate(
      { id, accept },
      {
        onSuccess: () =>
          setLocal((prev) => ({
            ...prev,
            [id]: accept ? "accepted" : "rejected",
          })),
        onError: (err) => toast.error(errorText(err)),
      },
    );
  const toWatch = () =>
    send.mutate(undefined, {
      onSuccess: (r) =>
        toast.success(
          r.sent
            ? `Enviadas ${r.sent} sesiones al reloj.`
            : "Tu reloj ya tiene las sesiones al día.",
        ),
      onError: (err) => toast.error(errorText(err)),
    });

  return (
    <div
      className={cn(
        "space-y-2 rounded-lg border border-klyp-accent/50 bg-klyp-accent/5 text-sm",
        card ? "p-3" : "p-2 text-xs",
      )}
    >
      <p className="flex items-start gap-2">
        <CalendarPlus
          className="mt-0.5 size-4 shrink-0 text-klyp-accent"
          aria-hidden
        />
        <span className="min-w-0">
          <span className="block font-medium">
            Tu entrenador propone {summary}
          </span>
          <span className="block text-muted-foreground">{reason}</span>
        </span>
      </p>
      {!!warnings?.length && (
        <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2">
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="size-4 shrink-0" aria-hidden /> Lo propone
            aunque no cumple estas reglas:
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      <ul className="divide-y rounded-md border bg-background">
        {items.map((i) => {
          const state = stateOf(i.id);
          const Icon = i.accion === "delete" ? CalendarMinus : CalendarPlus;
          return (
            <li key={i.id} className="flex items-center gap-2 px-2 py-1.5">
              <Icon
                className={cn(
                  "size-4 shrink-0",
                  i.accion === "delete"
                    ? "text-muted-foreground"
                    : "text-klyp-accent",
                )}
                aria-hidden
              />
              <span className="w-20 shrink-0 whitespace-nowrap text-muted-foreground tabular-nums">
                {shortDay(i.dia)}
              </span>
              <span
                className={cn(
                  "min-w-0 flex-1 truncate",
                  i.accion === "delete" && "line-through",
                  state === "rejected" && "text-muted-foreground",
                )}
                title={i.resumen}
              >
                {i.titulo ?? i.resumen}
              </span>
              {state === "pending" ? (
                <span className="flex shrink-0 gap-1">
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-11 md:size-7"
                    aria-label={`Aceptar ${i.titulo ?? "sesión"}`}
                    disabled={busy}
                    onClick={() => one(i.id, true)}
                  >
                    <Check aria-hidden />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-11 md:size-7"
                    aria-label={`Rechazar ${i.titulo ?? "sesión"}`}
                    disabled={busy}
                    onClick={() => one(i.id, false)}
                  >
                    <X aria-hidden />
                  </Button>
                </span>
              ) : (
                <span className="shrink-0 text-muted-foreground">
                  {state === "accepted"
                    ? "Aceptada"
                    : state === "rejected"
                      ? "Rechazada"
                      : "Respondida"}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        {open.length > 0 ? (
          <>
            <Button
              size="sm"
              className="min-h-11 md:min-h-8"
              disabled={busy}
              onClick={() => all(true)}
            >
              <Check aria-hidden />{" "}
              {open.length === items.length
                ? "Aceptar todo"
                : "Aceptar el resto"}
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="min-h-11 md:min-h-8"
              disabled={busy}
              onClick={() => all(false)}
            >
              <X aria-hidden /> Rechazar
            </Button>
          </>
        ) : (
          anyAccepted && (
            <>
              <Button
                size="sm"
                variant="outline"
                className="min-h-11 md:min-h-8"
                disabled={send.isPending}
                onClick={toWatch}
              >
                <Watch aria-hidden /> Mandar al reloj
              </Button>
              <Link
                href="/plan"
                className="inline-flex min-h-11 items-center rounded-md px-2 font-medium text-klyp-accent hover:bg-muted md:min-h-8"
              >
                Ver en el plan
              </Link>
            </>
          )
        )}
      </div>
    </div>
  );
}
