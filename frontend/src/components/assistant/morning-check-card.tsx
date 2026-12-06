"use client";

import { Check, FlaskConical, RotateCcw, Sunrise } from "lucide-react";
import Link from "next/link";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useAiProviders,
  useDecideMorning,
  useDecideProposal,
  useMorningCheck,
} from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import {
  DECISION_LABEL,
  hasMorningContent,
  isPending,
  proposalOutcome,
} from "@/lib/morning-check";
import { cn } from "@/lib/utils";

const errorText = (err: unknown) =>
  err instanceof ApiError ? err.message : "No se pudo completar.";

/**
 * Hoy: el chequeo de la mañana del entrenador (mantener, suavizar, cambiar o descansar) con Aceptar / Mantener,
 * y el test de recalibrado si las zonas son viejas. Sin IA configurada o sin nada que decir, no se muestra.
 */
export function MorningCheckCard() {
  const { data: ai } = useAiProviders();
  const hasAi = !!ai?.providers.some((p) => p.configured && p.enabled);
  const { data, isPending: loading, isError, refetch } = useMorningCheck();
  const decide = useDecideMorning();
  const decideTest = useDecideProposal();

  if (!hasAi) return null;
  if (loading)
    return (
      <Skeleton
        className="h-28 w-full rounded-lg"
        aria-label="Cargando el chequeo de la mañana"
      />
    );
  if (isError)
    return (
      <div
        role="alert"
        className="flex min-h-11 items-center justify-between gap-3 rounded-lg border border-destructive/40 p-3 text-sm"
      >
        <span className="text-muted-foreground">
          No se pudo cargar el chequeo de la mañana.
        </span>
        <Button
          size="sm"
          variant="outline"
          className="min-h-11 md:min-h-8"
          onClick={() => refetch()}
        >
          <RotateCcw aria-hidden /> Reintentar
        </Button>
      </div>
    );
  if (!data || !hasMorningContent(data)) return null; // vacío: sin chequeo hoy

  const proposal = data.proposal;
  const pending = isPending(proposal);
  const outcome = proposalOutcome(proposal);
  const test = isPending(data.test_proposal) ? data.test_proposal : null;
  const act = (action: "accept" | "keep") =>
    decide.mutate(action, {
      onSuccess: () =>
        toast.success(
          action === "accept"
            ? "Sesión de hoy actualizada."
            : "Mantienes la sesión.",
        ),
      onError: (err) => toast.error(errorText(err)),
    });
  const actTest = (accept: boolean) =>
    test &&
    decideTest.mutate(
      { id: test.id, accept },
      {
        onSuccess: () =>
          toast.success(accept ? "Test añadido al plan." : "Test descartado."),
        onError: (err) => toast.error(errorText(err)),
      },
    );

  return (
    <section
      aria-label="Chequeo de la mañana"
      className={cn(
        "space-y-3 rounded-lg border p-3 text-sm shadow-sm md:p-4",
        pending
          ? "border-klyp-accent/50 bg-klyp-accent/5 dark:bg-klyp-accent/10"
          : "bg-card",
      )}
    >
      {data.decision && (
        <div className="flex items-start gap-3">
          <Sunrise
            className="mt-0.5 size-5 shrink-0 text-klyp-accent"
            aria-hidden
          />
          <div className="min-w-0 flex-1 space-y-1">
            <h2 className="flex flex-wrap items-center gap-2 font-heading font-semibold">
              Chequeo de la mañana
              <span className="rounded-md bg-klyp-pale px-2 py-0.5 text-xs font-medium text-klyp-navy dark:bg-klyp-navy-light dark:text-white">
                {DECISION_LABEL[data.decision]}
              </span>
            </h2>
            {data.message && (
              <p className="text-foreground md:text-base">{data.message}</p>
            )}
            {pending && proposal && (
              <p className="text-xs text-muted-foreground">
                {proposal.summary}
              </p>
            )}
            {outcome && (
              <p className="text-xs text-muted-foreground">{outcome}</p>
            )}
          </div>
        </div>
      )}
      {pending && (
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button
            className="min-h-11 w-full sm:w-auto md:min-h-9"
            disabled={decide.isPending}
            onClick={() => act("accept")}
          >
            <Check aria-hidden /> Aceptar
          </Button>
          <Button
            variant="outline"
            className="min-h-11 w-full sm:w-auto md:min-h-9"
            disabled={decide.isPending}
            onClick={() => act("keep")}
          >
            Mantener
          </Button>
        </div>
      )}
      {test && (
        <div
          className={cn(
            "flex flex-col gap-2 sm:flex-row sm:items-center",
            data.decision && "border-t pt-3",
          )}
        >
          <p className="flex min-w-0 flex-1 items-start gap-3">
            <FlaskConical
              className="mt-0.5 size-5 shrink-0 text-klyp-accent"
              aria-hidden
            />
            <span className="min-w-0">
              <span className="block font-medium">
                {data.decision
                  ? "Toca recalibrar tus zonas"
                  : "Chequeo de la mañana: toca recalibrar tus zonas"}
              </span>
              <span className="block text-muted-foreground">
                {test.reason.split(". ")[0]}.{" "}
                {test.session_day && (
                  <Link
                    href={`/plan/${test.planned_session_id}`}
                    className="text-klyp-accent underline-offset-2 hover:underline"
                  >
                    Propuesto el {formatDate(test.session_day)}
                  </Link>
                )}
              </span>
            </span>
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              className="min-h-11 flex-1 sm:flex-none md:min-h-8"
              disabled={decideTest.isPending}
              onClick={() => actTest(true)}
            >
              <Check aria-hidden /> Aceptar
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="min-h-11 flex-1 sm:flex-none md:min-h-8"
              disabled={decideTest.isPending}
              onClick={() => actTest(false)}
            >
              Ahora no
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
