"use client";

import { EyeOff, Users } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Segmented } from "@/components/social/segmented";
import { ErrorState } from "@/components/states";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useSegmentLeaderboard } from "@/hooks/use-api";
import { formatDuration } from "@/lib/format";
import {
  diffText,
  entryName,
  medal,
  monthLabel,
  myRankText,
  percentileText,
} from "@/lib/segments";
import { cn } from "@/lib/utils";
import type {
  SegmentBoardEntry,
  SegmentLeaderboard as Board,
  SegmentPeriod,
  SegmentScope,
} from "@/types/api";

const SCOPES: { value: SegmentScope; label: string }[] = [
  { value: "all", label: "Todos" },
  { value: "friends", label: "Amigos" },
];
const PERIODS: { value: SegmentPeriod; label: string }[] = [
  { value: "all", label: "Siempre" },
  { value: "year", label: "Año" },
  { value: "month", label: "Mes" },
  { value: "week", label: "Semana" },
];

/** Reparto de tiempos (barras) con tu posición marcada. */
function Histogram({ board }: { board: Board }) {
  const max = Math.max(...board.histogram.map((b) => b.count), 1);
  const mine = board.me?.elapsed_s;
  if (board.histogram.length < 2) return null;
  return (
    <figure className="space-y-1">
      <figcaption className="text-xs text-muted-foreground">
        Reparto de tiempos (más rápido a la izquierda)
      </figcaption>
      <div
        className="flex h-20 items-end gap-0.5"
        role="img"
        aria-label={`Reparto de ${board.total} tiempos entre ${formatDuration(
          board.histogram[0].from_s,
        )} y ${formatDuration(board.histogram[board.histogram.length - 1].to_s)}`}
      >
        {board.histogram.map((b) => {
          const here = mine != null && mine >= b.from_s && mine <= b.to_s;
          return (
            <div
              key={b.from_s}
              title={`${formatDuration(b.from_s)}–${formatDuration(b.to_s)}: ${b.count}`}
              className={cn(
                "flex-1 rounded-t-sm",
                here ? "bg-[var(--chart-2)]" : "bg-klyp-accent/40",
              )}
              style={{ height: `${Math.max(4, (b.count / max) * 100)}%` }}
            />
          );
        })}
      </div>
      <div className="flex justify-between text-xs text-muted-foreground tabular-nums">
        <span>{formatDuration(board.histogram[0].from_s)}</span>
        <span>
          {formatDuration(board.histogram[board.histogram.length - 1].to_s)}
        </span>
      </div>
    </figure>
  );
}

/** Leyenda local: quien más veces ha pasado en 90 días (con nombre solo si la sigues). */
function Legend({ board }: { board: Board }) {
  const l = board.legend;
  const mine = board.my_legend_count;
  if (!l) {
    if (!mine) return null;
    return (
      <p className="text-sm text-muted-foreground">
        👑 Aún no hay leyenda local: hacen falta 3 pasadas en 90 días. Llevas{" "}
        {mine}.
      </p>
    );
  }
  const who = l.is_me
    ? "Tú"
    : l.person
      ? l.person.display_name
      : (l.alias ?? "Alguien");
  return (
    <div className="flex items-start gap-3 rounded-lg bg-amber-500/10 p-3 text-sm">
      <span className="text-2xl leading-none" aria-hidden>
        👑
      </span>
      <p>
        <span className="font-medium">Leyenda local: {who}</span>
        <span className="block text-muted-foreground">
          {l.count} pasadas en 90 días
          {!l.is_me &&
            (mine
              ? ` · tú llevas ${mine}, te faltan ${l.count - mine + 1} para quitarle la corona`
              : " · ¿le quitas la corona?")}
        </span>
      </p>
    </div>
  );
}

function Row({ e, best }: { e: SegmentBoardEntry; best: number | null }) {
  const name = entryName(e);
  return (
    <li
      className={cn(
        "flex min-h-11 items-center gap-3 px-2 py-1.5",
        e.is_me && "rounded-lg bg-klyp-accent/10 font-medium",
      )}
    >
      <span className="w-8 text-center tabular-nums">
        {medal(e.rank) ?? `${e.rank}º`}
      </span>
      <span className="min-w-0 flex-1 truncate">
        {e.person ? (
          <Link
            href={`/u/${e.person.handle}`}
            className="text-klyp-accent underline-offset-2 hover:underline"
          >
            {name}
          </Link>
        ) : (
          <span className={cn(!e.is_me && "text-muted-foreground")}>
            {name}
          </span>
        )}
        <span className="ml-2 text-xs text-muted-foreground">
          {monthLabel(e.month)}
        </span>
      </span>
      <span className="text-right tabular-nums">
        <span className="block font-semibold">
          {formatDuration(e.elapsed_s)}
        </span>
        {best != null && e.rank > 1 && (
          <span className="block text-xs text-muted-foreground">
            {diffText(e.elapsed_s - best)}
          </span>
        )}
      </span>
    </li>
  );
}

/**
 * Clasificación de un tramo: tu puesto («5º de 132», top X %), el reparto de tiempos, el top 10 y
 * tus amigos. Los que no sigues salen con alias; nunca con nombre, FC ni recorrido.
 */
export function SegmentLeaderboard({ segmentId }: { segmentId: number }) {
  const [scope, setScope] = useState<SegmentScope>("all");
  const [period, setPeriod] = useState<SegmentPeriod>("all");
  const { data, isPending, isError, refetch } = useSegmentLeaderboard(
    segmentId,
    scope,
    period,
  );
  const meOutsideTop =
    data?.me && !data.top.some((e) => e.is_me) ? data.me : null;
  const friendsOutsideTop =
    data?.friends.filter(
      (f) => !data.top.some((t) => t.person?.user_id === f.person?.user_id),
    ) ?? [];

  return (
    <Card className="shadow-sm">
      <CardHeader className="space-y-3">
        <CardTitle className="font-heading text-lg">Clasificación</CardTitle>
        <div className="flex flex-wrap gap-2">
          <Segmented
            label="Quién"
            value={scope}
            options={SCOPES}
            onChange={setScope}
          />
          <Segmented
            label="Periodo"
            value={period}
            options={PERIODS}
            onChange={setPeriod}
          />
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {isPending ? (
          <Skeleton className="h-48 w-full" />
        ) : isError || !data ? (
          <ErrorState
            message="No se pudo cargar la clasificación."
            onRetry={() => refetch()}
          />
        ) : data.total === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nadie ha pasado por aquí en este periodo. ¡Estrénalo!
          </p>
        ) : (
          <>
            <div className="rounded-lg border p-3" aria-live="polite">
              <p className="font-heading text-xl font-semibold">
                {myRankText(
                  data.me,
                  data.total,
                  data.me_public || scope === "friends",
                )}
              </p>
              {data.me && (
                <p className="text-sm text-muted-foreground">
                  {[
                    `Tu mejor tiempo: ${formatDuration(data.me.elapsed_s)}`,
                    percentileText(data.me.rank, data.total, data.percentile),
                    data.best_s != null && data.me.rank > 1
                      ? `a ${formatDuration(data.me.elapsed_s - data.best_s)} del mejor`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              )}
              {!data.me_public && scope === "all" && (
                <p className="mt-2 flex items-start gap-2 text-xs text-muted-foreground">
                  <EyeOff className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                  <span>
                    No apareces en la clasificación de todos: solo te ven tus
                    amigos. Puedes activarlo en{" "}
                    <Link
                      href="/ajustes/privacidad"
                      className="text-klyp-accent underline"
                    >
                      Privacidad social
                    </Link>
                    .
                  </span>
                </p>
              )}
            </div>

            <Legend board={data} />

            <dl className="grid grid-cols-3 gap-2 text-sm">
              <div>
                <dt className="text-xs text-muted-foreground">Personas</dt>
                <dd className="font-semibold tabular-nums">{data.total}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Mejor</dt>
                <dd className="font-semibold tabular-nums">
                  {formatDuration(data.best_s)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Mediana</dt>
                <dd className="font-semibold tabular-nums">
                  {formatDuration(data.median_s)}
                </dd>
              </div>
            </dl>

            <Histogram board={data} />

            <ol aria-label="Mejores tiempos" className="space-y-0.5">
              {data.top.map((e) => (
                <Row
                  key={`${e.rank}-${entryName(e)}`}
                  e={e}
                  best={data.best_s}
                />
              ))}
              {(meOutsideTop || friendsOutsideTop.length > 0) && (
                <li
                  aria-hidden
                  className="px-2 text-center text-muted-foreground"
                >
                  ⋯
                </li>
              )}
              {[...friendsOutsideTop, ...(meOutsideTop ? [meOutsideTop] : [])]
                .sort((a, b) => a.rank - b.rank)
                .map((e) => (
                  <Row
                    key={`x-${e.rank}-${entryName(e)}`}
                    e={e}
                    best={data.best_s}
                  />
                ))}
            </ol>
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Users className="size-3.5" aria-hidden />
              Solo ves con nombre a quien sigues. El resto, con un alias.
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
