"use client";

import { ChevronRight, Flag } from "lucide-react";
import Link from "next/link";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useWeekSegment } from "@/hooks/use-api";
import { formatDistance, formatDuration } from "@/lib/format";
import { entryName, gradeText, medal } from "@/lib/segments";
import { cn } from "@/lib/utils";

/** Reto de la tarjeta: bajar tu mejor tiempo, el mejor de la semana o simplemente estrenarlo. */
function challengeText(myBest: number | null, weekBest: number | null) {
  if (myBest != null)
    return `¿Lo bajas de ${formatDuration(myBest)} esta semana?`;
  if (weekBest != null)
    return `El mejor de la semana va en ${formatDuration(weekBest)}. ¿Te atreves?`;
  return "Nadie lo ha hecho aún esta semana. ¡Estrénalo!";
}

/**
 * Hoy: tu tramo de la semana (el más concurrido cerca de donde entrenas) con su clasificación
 * semanal. No sale si no hay tramos cerca o el módulo está apagado.
 */
export function WeekSegmentCard({ enabled }: { enabled: boolean }) {
  const { data } = useWeekSegment(enabled);
  if (!enabled || !data) return null;
  const s = data.segment;
  return (
    <Card className="shadow-sm" data-tour="week-segment">
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="flex min-w-0 items-center gap-2 font-heading text-lg">
          <Flag className="size-5 shrink-0 text-klyp-accent" aria-hidden />
          <span className="truncate">Tramo de la semana</span>
        </CardTitle>
        <Link
          href={`/social/tramos/${s.id}`}
          className="inline-flex min-h-11 shrink-0 items-center gap-1 text-sm text-klyp-accent hover:underline md:min-h-8"
        >
          Ver <ChevronRight className="size-4" aria-hidden />
        </Link>
      </CardHeader>
      <CardContent className="space-y-3">
        <div>
          <p className="font-medium">
            {s.name}{" "}
            {s.legend_me && <span aria-label="Eres la leyenda local">👑</span>}
          </p>
          <p className="text-xs text-muted-foreground">
            {formatDistance(s.distance_m)} · {gradeText(s.avg_grade)} ·{" "}
            {data.days_left === 0
              ? "último día"
              : `quedan ${data.days_left} ${data.days_left === 1 ? "día" : "días"}`}
          </p>
        </div>
        {data.week_rank != null ? (
          <p className="text-sm">
            <span className="text-2xl font-semibold tabular-nums">
              {data.week_rank}º
            </span>{" "}
            <span className="text-muted-foreground">
              de {data.week_total} esta semana ·{" "}
              {formatDuration(data.my_week_s)}
            </span>
          </p>
        ) : (
          <p className="text-sm">
            {challengeText(data.my_best_s, data.week_best_s)}
          </p>
        )}
        {data.top.length > 0 && (
          <ol aria-label="Mejores de la semana" className="space-y-0.5 text-sm">
            {data.top.map((e) => (
              <li
                key={`${e.rank}-${entryName(e)}`}
                className={cn(
                  "flex items-center gap-2 rounded-md px-1.5 py-1",
                  e.is_me && "bg-klyp-accent/10 font-medium",
                )}
              >
                <span className="w-7 text-center tabular-nums">
                  {medal(e.rank) ?? `${e.rank}º`}
                </span>
                <span className="min-w-0 flex-1 truncate">{entryName(e)}</span>
                <span className="tabular-nums">
                  {formatDuration(e.elapsed_s)}
                </span>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
