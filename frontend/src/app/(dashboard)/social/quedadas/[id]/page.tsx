"use client";

import type { LatLngTuple } from "leaflet";
import {
  CalendarClock,
  Check,
  Download,
  HelpCircle,
  Loader2,
  MapPin,
  X,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/layout/page-header";
import { errorText } from "@/components/social/person";
import { ErrorState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useCancelMeetup, useMeetup, useMeetupRsvp } from "@/hooks/use-api";
import { authFetch, parseError } from "@/lib/api";
import { formatDistance } from "@/lib/format";
import { attendanceText, meetupWhen } from "@/lib/meetups";
import type { MeetupDetail, MeetupRsvp } from "@/types/api";

const MeetupMap = dynamic(() => import("@/components/meetups/meetup-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-56 w-full md:h-72" />,
});

async function downloadGpx(id: number) {
  const res = await authFetch(`/api/v1/social/meetups/${id}/gpx`);
  if (!res.ok) throw await parseError(res);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download =
    /filename="([^"]+)"/.exec(
      res.headers.get("content-disposition") ?? "",
    )?.[1] ?? "quedada.gpx";
  a.click();
  URL.revokeObjectURL(url);
}

const CHOICES: { value: MeetupRsvp; label: string; icon: typeof Check }[] = [
  { value: "going", label: "Voy", icon: Check },
  { value: "maybe", label: "Quizá", icon: HelpCircle },
  { value: "no", label: "No voy", icon: X },
];

function Answer({ m }: { m: MeetupDetail }) {
  const rsvp = useMeetupRsvp();
  const cancel = useCancelMeetup();
  if (m.status !== "scheduled") return null;
  if (m.is_organizer)
    return (
      <Button
        variant="outline"
        className="min-h-11 md:min-h-9"
        disabled={cancel.isPending}
        onClick={() =>
          cancel.mutate(m.id, {
            onSuccess: () =>
              toast.success("Quedada cancelada. Avisamos a los apuntados."),
            onError: (e) => toast.error(errorText(e)),
          })
        }
      >
        <X aria-hidden /> Cancelar quedada
      </Button>
    );
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="¿Vas?">
      {CHOICES.map(({ value, label, icon: Icon }) => (
        <Button
          key={value}
          variant={m.my_status === value ? "default" : "outline"}
          aria-pressed={m.my_status === value}
          className="min-h-11 md:min-h-9"
          disabled={rsvp.isPending}
          onClick={() =>
            rsvp.mutate(
              { id: m.id, status: value },
              { onError: (e) => toast.error(errorText(e)) },
            )
          }
        >
          <Icon aria-hidden /> {label}
        </Button>
      ))}
    </div>
  );
}

/** Detalle de una quedada: cuándo, dónde, recorrido, quién va y «entrenasteis juntos». */
export default function QuedadaPage() {
  const raw = Number(useParams<{ id: string }>().id);
  const {
    data: m,
    isPending,
    isError,
    refetch,
  } = useMeetup(Number.isFinite(raw) ? raw : null);
  const [busy, setBusy] = useState(false);
  if (isPending) return <Skeleton className="h-[60dvh] w-full" />;
  if (isError || !m)
    return (
      <ErrorState
        message="No se pudo cargar la quedada."
        onRetry={() => refetch()}
      />
    );
  const point: LatLngTuple = [m.meet_lat, m.meet_lon];
  return (
    <section className="space-y-4 md:space-y-6">
      <PageHeader
        title={m.title}
        back={{ href: "/social/quedadas", label: "Quedadas" }}
        subtitle={`Organiza ${m.is_organizer ? "tú" : m.organizer.display_name} · ${
          m.sport === "cycling" ? "Bici" : "Carrera"
        }`}
      />
      <div className="grid gap-4 md:gap-6 lg:grid-cols-2">
        <Card className="shadow-sm">
          <CardContent className="space-y-3 pt-4">
            <MeetupMap
              point={point}
              route={m.geometry as LatLngTuple[] | null}
            />
            <p className="flex items-center gap-1.5 text-sm">
              <MapPin className="size-4 text-muted-foreground" aria-hidden />
              {m.place || "Punto de encuentro en el mapa"}
              <a
                href={`https://www.openstreetmap.org/?mlat=${m.meet_lat}&mlon=${m.meet_lon}#map=17/${m.meet_lat}/${m.meet_lon}`}
                target="_blank"
                rel="noopener noreferrer"
                className="ml-auto text-klyp-accent underline"
              >
                Cómo llegar
              </a>
            </p>
          </CardContent>
        </Card>
        <Card className="shadow-sm">
          <CardHeader className="space-y-2">
            <CardTitle className="flex items-start gap-2 font-heading text-lg">
              <CalendarClock
                className="mt-0.5 size-5 shrink-0 text-klyp-accent"
                aria-hidden
              />
              <span className="first-letter:uppercase">
                {meetupWhen(m.starts_at)}
              </span>
            </CardTitle>
            <div className="flex flex-wrap gap-1">
              {m.status === "cancelled" && (
                <Badge variant="destructive">Cancelada</Badge>
              )}
              {m.status === "past" && <Badge variant="secondary">Pasada</Badge>}
              {m.distance_m && (
                <Badge variant="secondary">
                  {formatDistance(m.distance_m)}
                </Badge>
              )}
              {m.pace && <Badge variant="secondary">{m.pace}</Badge>}
              <Badge variant="outline">
                {m.visibility === "invited" ? "Solo invitados" : "Seguidores"}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <Answer m={m} />
            {m.geometry && (
              <Button
                variant="outline"
                className="min-h-11 md:min-h-9"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await downloadGpx(m.id);
                  } catch (e) {
                    toast.error(errorText(e));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {busy ? (
                  <Loader2 className="animate-spin" aria-hidden />
                ) : (
                  <Download aria-hidden />
                )}
                GPX para el reloj
              </Button>
            )}
            {m.notes && (
              <p className="whitespace-pre-line rounded-lg bg-muted/50 p-3 text-sm">
                {m.notes}
              </p>
            )}
            <div className="space-y-2">
              <h2 className="text-sm font-medium">{attendanceText(m)}</h2>
              <ul className="divide-y">
                {m.attendees.map((a) => (
                  <li
                    key={a.user_id}
                    className="flex min-h-11 items-center gap-2 py-1.5 text-sm"
                  >
                    <Link
                      href={`/u/${a.handle}`}
                      className="min-w-0 flex-1 truncate text-klyp-accent hover:underline"
                    >
                      {a.display_name}
                    </Link>
                    {a.trained && <Badge variant="secondary">🤝 Entrenó</Badge>}
                    <span className="text-xs text-muted-foreground">
                      {a.status === "going" ? "Va" : "Quizá"}
                    </span>
                  </li>
                ))}
              </ul>
              {m.others > 0 && (
                <p className="text-xs text-muted-foreground">
                  y {m.others} {m.others === 1 ? "persona más" : "personas más"}{" "}
                  (solo ves el nombre de quien sigues)
                </p>
              )}
            </div>
            {m.trained_together > 1 && (
              <p className="rounded-lg bg-klyp-accent/10 p-3 text-sm">
                🤝 Entrenasteis juntos: {m.trained_together} personas.
                {m.my_activity_id && (
                  <>
                    {" "}
                    <Link
                      href={`/actividades/${m.my_activity_id}`}
                      className="font-medium text-klyp-accent underline"
                    >
                      Ver tu actividad
                    </Link>
                  </>
                )}
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
