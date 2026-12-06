"use client";

import { CalendarClock, ChevronRight, MapPin, Users } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { formatDistance } from "@/lib/format";
import { attendanceText, meetupWhen, rsvpText } from "@/lib/meetups";
import { cn } from "@/lib/utils";
import type { Meetup } from "@/types/api";

/** Tarjeta de una quedada: título, cuándo, dónde, quién organiza y cuántos van. */
export function MeetupCard({ m }: { m: Meetup }) {
  const off = m.status !== "scheduled";
  return (
    <Card
      className={cn(
        "shadow-sm transition-colors hover:bg-muted/40",
        off && "opacity-75",
      )}
    >
      <CardContent className="p-0">
        <Link
          href={`/social/quedadas/${m.id}`}
          className="flex min-h-11 items-center gap-3 p-3 md:p-4"
        >
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate font-medium">{m.title}</span>
              {m.status === "cancelled" && (
                <Badge variant="destructive">Cancelada</Badge>
              )}
              {m.my_status === "invited" && <Badge>Invitación</Badge>}
            </div>
            <p className="flex items-center gap-1.5 text-sm first-letter:uppercase">
              <CalendarClock
                className="size-4 shrink-0 text-muted-foreground"
                aria-hidden
              />
              <span className="first-letter:uppercase">
                {meetupWhen(m.starts_at)}
              </span>
            </p>
            {m.place && (
              <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
                <MapPin className="size-4 shrink-0" aria-hidden />
                <span className="truncate">{m.place}</span>
              </p>
            )}
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Users className="size-4 shrink-0" aria-hidden />
              {[
                `Organiza ${m.is_organizer ? "tú" : m.organizer.display_name}`,
                attendanceText(m),
                m.distance_m ? formatDistance(m.distance_m) : null,
                m.pace || null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p className="text-xs font-medium text-klyp-accent">
              {rsvpText(m)}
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
