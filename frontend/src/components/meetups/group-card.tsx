"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";

import { Card, CardContent } from "@/components/ui/card";
import { groupStatusText, groupValue } from "@/lib/meetups";
import type { GroupChallenge } from "@/types/api";

/** Barra de progreso común de un reto de grupo. */
export function GroupProgress({ g }: { g: GroupChallenge }) {
  return (
    <div className="space-y-1">
      <div
        className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={g.pct}
        aria-label={`Progreso del reto: ${g.pct} %`}
      >
        <div
          className="h-full rounded-full bg-[var(--chart-2)]"
          style={{ width: `${g.pct}%` }}
        />
      </div>
      <p className="flex justify-between text-xs text-muted-foreground tabular-nums">
        <span>
          {groupValue(g.metric, g.total)} de {groupValue(g.metric, g.target)}
        </span>
        <span>{g.pct} %</span>
      </p>
    </div>
  );
}

/** Tarjeta de un reto de grupo con su progreso y estado. */
export function GroupCard({ g }: { g: GroupChallenge }) {
  return (
    <Card className="shadow-sm transition-colors hover:bg-muted/40">
      <CardContent className="p-0">
        <Link
          href={`/social/retos/grupo/${g.id}`}
          className="flex min-h-11 items-center gap-3 p-3 md:p-4"
        >
          <div className="min-w-0 flex-1 space-y-2">
            <div>
              <p className="truncate font-medium">{g.name}</p>
              <p className="text-xs text-muted-foreground">
                {g.members} {g.members === 1 ? "participante" : "participantes"}{" "}
                · {groupStatusText(g)}
              </p>
            </div>
            <GroupProgress g={g} />
          </div>
          <ChevronRight
            className="size-4 shrink-0 text-muted-foreground"
            aria-hidden
          />
        </Link>
      </CardContent>
    </Card>
  );
}
