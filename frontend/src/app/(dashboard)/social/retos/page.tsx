"use client";

import { Route as RouteIcon } from "lucide-react";
import Link from "next/link";

import { ChallengeCard } from "@/components/challenges/challenge-card";
import { PageHeader } from "@/components/layout/page-header";
import { EmptyState, ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useRouteChallenges } from "@/hooks/use-api";
import type { RouteChallenge } from "@/types/api";

function Group({ title, items }: { title: string; items: RouteChallenge[] }) {
  if (!items.length) return null;
  return (
    <section className="space-y-2" aria-label={title}>
      <h2 className="font-heading text-lg font-semibold">
        {title}{" "}
        <span className="text-sm font-normal text-muted-foreground">
          ({items.length})
        </span>
      </h2>
      <div className="grid gap-3 md:grid-cols-2">
        {items.map((ch) => (
          <ChallengeCard key={ch.id} ch={ch} />
        ))}
      </div>
    </section>
  );
}

/** Retos con recorrido: «bate mi tiempo» en una ruta, un entreno o un tramo. */
export default function RetosPage() {
  const { data, isPending, isError, refetch } = useRouteChallenges();
  const empty =
    data &&
    !data.incoming.length &&
    !data.outgoing.length &&
    !data.active.length &&
    !data.history.length;
  return (
    <section className="space-y-4 md:space-y-6">
      <PageHeader
        title="Retos con recorrido"
        subtitle="Manda un recorrido a un amigo y a ver quién lo hace más rápido"
        hideTitleOnMobile
      />
      {isPending ? (
        <div
          className="grid gap-3 md:grid-cols-2"
          role="status"
          aria-label="Cargando retos"
        >
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : isError ? (
        <ErrorState
          message="No se pudieron cargar los retos."
          onRetry={() => refetch()}
        />
      ) : empty ? (
        <EmptyState icon={RouteIcon} title="Sin retos con recorrido">
          <p className="max-w-sm text-sm text-muted-foreground">
            Abre un entreno con GPS, una de tus rutas o un tramo y pulsa «Retar
            con este recorrido». Tu amigo tendrá que batir tu tiempo.
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            <Button asChild variant="outline" className="min-h-11">
              <Link href="/actividades">Mis actividades</Link>
            </Button>
            <Button asChild variant="outline" className="min-h-11">
              <Link href="/social/tramos">Tramos</Link>
            </Button>
          </div>
        </EmptyState>
      ) : (
        <>
          <Group title="Te han retado" items={data.incoming} />
          <Group title="En juego" items={data.active} />
          <Group title="Enviados" items={data.outgoing} />
          <Group title="Historial" items={data.history} />
        </>
      )}
    </section>
  );
}
