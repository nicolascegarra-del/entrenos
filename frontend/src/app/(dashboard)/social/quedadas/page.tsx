"use client";

import { MapPin } from "lucide-react";

import { PageHeader } from "@/components/layout/page-header";
import { MeetupCard } from "@/components/meetups/meetup-card";
import { NewMeetupDialog } from "@/components/meetups/new-meetup-dialog";
import { EmptyState, ErrorState } from "@/components/states";
import { Skeleton } from "@/components/ui/skeleton";
import { useMeetups } from "@/hooks/use-api";
import type { Meetup } from "@/types/api";

function Group({ title, items }: { title: string; items: Meetup[] }) {
  if (!items.length) return null;
  return (
    <section className="space-y-2" aria-label={title}>
      <h2 className="font-heading text-lg font-semibold">{title}</h2>
      <div className="grid gap-3 md:grid-cols-2">
        {items.map((m) => (
          <MeetupCard key={m.id} m={m} />
        ))}
      </div>
    </section>
  );
}

/** Quedadas: entrenos en grupo tuyos, a los que te invitan y de quien sigues. */
export default function QuedadasPage() {
  const { data, isPending, isError, refetch } = useMeetups();
  return (
    <section className="space-y-4 md:space-y-6">
      <PageHeader
        title="Quedadas"
        subtitle="Entrena con tus amigos: día, hora y punto de encuentro"
        hideTitleOnMobile
        actions={<NewMeetupDialog />}
      />
      {isPending ? (
        <div
          className="grid gap-3 md:grid-cols-2"
          role="status"
          aria-label="Cargando quedadas"
        >
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : isError ? (
        <ErrorState
          message="No se pudieron cargar las quedadas."
          onRetry={() => refetch()}
        />
      ) : !data.upcoming.length && !data.past.length ? (
        <EmptyState icon={MapPin} title="Sin quedadas a la vista">
          <p className="max-w-sm text-sm text-muted-foreground">
            Propón un rodaje o una salida en bici: tus seguidores la verán y
            podrán apuntarse. Al terminar, vuestras actividades se enlazan
            solas.
          </p>
          <NewMeetupDialog />
        </EmptyState>
      ) : (
        <>
          <Group title="Próximas" items={data.upcoming} />
          <Group title="Recientes" items={data.past} />
        </>
      )}
    </section>
  );
}
