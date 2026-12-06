"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  compareText,
  goalText,
  SOURCE_LABEL,
  statusText,
} from "@/lib/challenges";
import { formatDistance, formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { RouteChallenge } from "@/types/api";

/** Tarjeta de un reto con recorrido: rival, objetivo, tus tiempos y estado. Abre el detalle. */
export function ChallengeCard({ ch }: { ch: RouteChallenge }) {
  const diff = compareText(ch.my_best_s, ch.their_best_s);
  return (
    <Card
      className={cn(
        "shadow-sm transition-colors hover:bg-muted/40",
        ch.status === "finished" &&
          ch.winner === "me" &&
          "border-klyp-accent/60",
      )}
    >
      <CardContent className="p-0">
        <Link
          href={`/social/retos/${ch.id}`}
          className="flex min-h-11 items-center gap-3 p-3 md:p-4"
        >
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate font-medium">{ch.name}</span>
              <Badge variant="secondary">{SOURCE_LABEL[ch.source]}</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              {ch.role === "challenger" ? "Retas a" : "Te reta"}{" "}
              <span className="font-medium text-foreground">
                {ch.other.display_name}
              </span>{" "}
              · {formatDistance(ch.distance_m)} · {goalText(ch)}
            </p>
            <p className="text-sm tabular-nums">
              <span className="text-muted-foreground">Tú </span>
              {formatDuration(ch.my_best_s)}
              <span className="text-muted-foreground">
                {" "}
                · {ch.other.display_name}{" "}
              </span>
              {formatDuration(ch.their_best_s)}
              {diff && <span className="text-muted-foreground"> · {diff}</span>}
            </p>
            <p className="text-xs font-medium text-klyp-accent">
              {statusText(ch)}
            </p>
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
