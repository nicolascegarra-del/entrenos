"use client";

import type { LatLngTuple } from "leaflet";
import { ChevronRight, Flag } from "lucide-react";
import Link from "next/link";

import { ChallengeButton } from "@/components/challenges/challenge-dialog";
import { SegmentCreator } from "@/components/segments/segment-creator";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useActivitySegments, useModuleOn, useSocialMe } from "@/hooks/use-api";
import { formatDistance, formatDuration } from "@/lib/format";
import { medal, rankText, segmentSpeed } from "@/lib/segments";
import type { ActivitySegmentEffort } from "@/types/api";

function personalText(e: ActivitySegmentEffort): string {
  if (e.personal_count <= 1) return "Primera vez";
  if (e.is_pr) return "🏅 Récord personal";
  return `${e.personal_rank}º mejor tiempo tuyo de ${e.personal_count}`;
}

/**
 * Tramos recorridos en una actividad tuya: tiempo, récord personal y puesto en la clasificación
 * abierta, con un botón para crear un tramo nuevo sobre este recorrido.
 * Oculta si el módulo «social» está apagado.
 */
export function ActivitySegments({
  activityId,
  points,
  cum,
}: {
  activityId: number;
  points: LatLngTuple[];
  cum: number[];
}) {
  const on = useModuleOn("social");
  const { data: me } = useSocialMe(on);
  const { data: efforts = [], isPending } = useActivitySegments(activityId, on);
  if (!on || isPending) return null;
  const canCreate = !!me?.profile && points.length > 1;
  if (!efforts.length && !canCreate) return null;
  return (
    <Card className="shadow-sm" data-tour="activity-segments">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle className="flex items-center gap-2 font-heading text-lg">
          <Flag className="size-5 text-klyp-accent" aria-hidden /> Tramos
        </CardTitle>
        {canCreate && (
          <div className="flex flex-wrap justify-end gap-2">
            <ChallengeButton source="activity" sourceId={activityId} />
            <SegmentCreator
              activityId={activityId}
              points={points}
              cum={cum}
              hideM={me?.profile?.hide_map_ends_m ?? 300}
            />
          </div>
        )}
      </CardHeader>
      <CardContent>
        {efforts.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Este recorrido aún no pasa por ningún tramo. Crea uno en tu subida o
            recta favorita y compárate con todo KTrain.
          </p>
        ) : (
          <ul className="divide-y">
            {efforts.map((e) => (
              <li key={e.effort_id}>
                <Link
                  href={`/social/tramos/${e.segment.id}`}
                  className="flex min-h-14 items-center gap-3 py-2 hover:bg-muted/50"
                >
                  <span className="w-7 text-center text-xl" aria-hidden>
                    {medal(e.rank) ?? (e.is_pr ? "🏅" : "")}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">
                      {e.segment.name}
                    </span>
                    <span className="block text-xs text-muted-foreground">
                      {formatDistance(e.segment.distance_m)} · {personalText(e)}
                    </span>
                  </span>
                  <span className="text-right">
                    <span className="block font-semibold tabular-nums">
                      {formatDuration(e.elapsed_s)}
                    </span>
                    <span className="block text-xs text-muted-foreground tabular-nums">
                      {segmentSpeed(
                        e.segment.sport,
                        e.segment.distance_m,
                        e.elapsed_s,
                      )}
                    </span>
                  </span>
                  <Badge
                    variant={e.rank <= 3 ? "default" : "secondary"}
                    className="hidden shrink-0 sm:inline-flex"
                  >
                    {rankText(e.rank, e.total)}
                  </Badge>
                  <ChevronRight
                    className="size-4 text-muted-foreground"
                    aria-hidden
                  />
                </Link>
                <p className="pb-2 pl-10 text-xs text-muted-foreground sm:hidden">
                  {rankText(e.rank, e.total)} en KTrain
                </p>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
