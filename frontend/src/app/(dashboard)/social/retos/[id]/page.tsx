"use client";

import type { LatLngTuple } from "leaflet";
import {
  Check,
  Download,
  Loader2,
  MapPinned,
  RotateCcw,
  X,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { GhostChart } from "@/components/challenges/ghost-chart";
import { PageHeader } from "@/components/layout/page-header";
import { errorText } from "@/components/social/person";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useChallengeGhost,
  useRematchRouteChallenge,
  useRouteChallenge,
  useRouteChallengeAction,
  useSaveChallengeRoute,
} from "@/hooks/use-api";
import { authFetch, parseError } from "@/lib/api";
import {
  compareText,
  goalText,
  SOURCE_LABEL,
  statusText,
} from "@/lib/challenges";
import { formatDate, formatDistance, formatDuration } from "@/lib/format";
import { segmentSpeed } from "@/lib/segments";
import type { RouteChallengeDetail } from "@/types/api";

const SegmentMap = dynamic(() => import("@/components/segments/segment-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-64 w-full md:h-80" />,
});

async function downloadGpx(id: number) {
  const res = await authFetch(`/api/v1/social/challenges/${id}/gpx`);
  if (!res.ok) throw await parseError(res);
  const name =
    /filename="([^"]+)"/.exec(
      res.headers.get("content-disposition") ?? "",
    )?.[1] ?? "reto.gpx";
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function Score({ ch }: { ch: RouteChallengeDetail }) {
  const diff = compareText(ch.my_best_s, ch.their_best_s);
  const cell = (label: string, s: number | null) => (
    <div className="rounded-lg border p-3">
      <dt className="truncate text-xs text-muted-foreground">{label}</dt>
      <dd className="font-heading text-2xl font-semibold tabular-nums">
        {formatDuration(s)}
      </dd>
      <dd className="text-xs text-muted-foreground tabular-nums">
        {s != null
          ? segmentSpeed(ch.sport, ch.distance_m, s)
          : "Sin tiempo aún"}
      </dd>
    </div>
  );
  return (
    <div className="space-y-2">
      <dl className="grid grid-cols-2 gap-2">
        {cell("Tú", ch.my_best_s)}
        {cell(ch.other.display_name, ch.their_best_s)}
      </dl>
      {diff && <p className="text-sm text-muted-foreground">{diff}</p>}
    </div>
  );
}

function Actions({ ch }: { ch: RouteChallengeDetail }) {
  const router = useRouter();
  const act = useRouteChallengeAction();
  const rematch = useRematchRouteChallenge();
  const save = useSaveChallengeRoute();
  const [busy, setBusy] = useState(false);
  const run = (action: "accept" | "decline" | "cancel", ok: string) =>
    act.mutate(
      { id: ch.id, action },
      {
        onSuccess: () => toast.success(ok),
        onError: (e) => toast.error(errorText(e)),
      },
    );
  return (
    <div className="flex flex-wrap gap-2">
      {ch.status === "pending" && ch.role === "opponent" && (
        <>
          <Button
            className="min-h-11 md:min-h-9"
            disabled={act.isPending}
            onClick={() => run("accept", "¡Reto aceptado! A por ese tiempo.")}
          >
            <Check aria-hidden /> Aceptar
          </Button>
          <Button
            variant="outline"
            className="min-h-11 md:min-h-9"
            disabled={act.isPending}
            onClick={() => run("decline", "Reto rechazado.")}
          >
            <X aria-hidden /> Rechazar
          </Button>
        </>
      )}
      {ch.status === "pending" && ch.role === "challenger" && (
        <Button
          variant="outline"
          className="min-h-11 md:min-h-9"
          disabled={act.isPending}
          onClick={() => run("cancel", "Reto cancelado.")}
        >
          <X aria-hidden /> Cancelar reto
        </Button>
      )}
      {ch.can_rematch && (
        <Button
          className="min-h-11 md:min-h-9"
          disabled={rematch.isPending}
          onClick={() =>
            rematch.mutate(
              { id: ch.id, days: 7 },
              {
                onSuccess: (n) => {
                  toast.success("Revancha enviada.");
                  router.push(`/social/retos/${n.id}`);
                },
                onError: (e) => toast.error(errorText(e)),
              },
            )
          }
        >
          <RotateCcw aria-hidden /> Revancha
        </Button>
      )}
      <Button
        variant="outline"
        className="min-h-11 md:min-h-9"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await downloadGpx(ch.id);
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
      <Button
        variant="outline"
        className="min-h-11 md:min-h-9"
        disabled={save.isPending}
        onClick={() =>
          save.mutate(ch.id, {
            onSuccess: ({ route_id }) =>
              toast.success("Guardado en tus rutas.", {
                action: {
                  label: "Abrir",
                  onClick: () => router.push(`/plan/rutas/${route_id}`),
                },
              }),
            onError: (e) => toast.error(errorText(e)),
          })
        }
      >
        <MapPinned aria-hidden /> Guardar en mis rutas
      </Button>
    </div>
  );
}

/** Detalle de un reto con recorrido: mapa, marcador, acciones y fantasma km a km. */
export default function RetoPage() {
  const raw = Number(useParams<{ id: string }>().id);
  const id = Number.isFinite(raw) ? raw : null;
  const { data: ch, isPending, isError, refetch } = useRouteChallenge(id);
  const ghost = useChallengeGhost(
    id ?? 0,
    !!ch && ch.my_best_s != null && ch.their_best_s != null,
  );
  if (isPending) return <Skeleton className="h-[60dvh] w-full" />;
  if (isError || !ch)
    return (
      <ErrorState
        message="No se pudo cargar el reto."
        onRetry={() => refetch()}
      />
    );
  const points = ch.geometry as LatLngTuple[];
  return (
    <section className="space-y-4 md:space-y-6">
      <PageHeader
        title={ch.name}
        back={{ href: "/social/retos", label: "Retos" }}
        subtitle={[
          SOURCE_LABEL[ch.source],
          ch.sport === "cycling" ? "Bici" : "Carrera",
          formatDistance(ch.distance_m),
          `${ch.role === "challenger" ? "contra" : "de"} ${ch.other.display_name}`,
        ].join(" · ")}
      />
      <div className="grid gap-4 md:gap-6 lg:grid-cols-2">
        <Card className="shadow-sm">
          <CardContent className="space-y-3 pt-4">
            <SegmentMap segment={points} />
            <p className="text-xs text-muted-foreground">
              Cuenta cualquier actividad que siga este recorrido en este
              sentido, desde que se acepta hasta el {formatDate(ch.deadline)}.
            </p>
          </CardContent>
        </Card>
        <Card className="shadow-sm">
          <CardHeader className="space-y-1">
            <CardTitle className="font-heading text-lg">
              {goalText(ch)}
            </CardTitle>
            <p
              className="text-sm font-medium text-klyp-accent"
              aria-live="polite"
            >
              {statusText(ch)}
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            <Score ch={ch} />
            <Actions ch={ch} />
            <p className="text-xs text-muted-foreground">
              ¿Quieres ver su perfil?{" "}
              <Link
                href={`/u/${ch.other.handle}`}
                className="text-klyp-accent underline"
              >
                @{ch.other.handle}
              </Link>
            </p>
          </CardContent>
        </Card>
      </div>
      {ghost.data?.available && (
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="font-heading text-lg">
              Fantasma: tú contra {ch.other.display_name}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <GhostChart
              ghost={ghost.data}
              role={ch.role}
              otherName={ch.other.display_name}
            />
          </CardContent>
        </Card>
      )}
    </section>
  );
}
