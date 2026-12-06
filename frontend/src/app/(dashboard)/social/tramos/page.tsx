"use client";

import type { LatLngTuple } from "leaflet";
import { ChevronRight, Flag, LocateFixed, Search, Star } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Segmented } from "@/components/social/segmented";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useMySegments, useSegmentsExplore } from "@/hooks/use-api";
import { formatDistance, formatDuration } from "@/lib/format";
import { gradeText } from "@/lib/segments";
import type { SegmentItem, SegmentSport } from "@/types/api";

const ExploreMap = dynamic(() => import("@/components/segments/explore-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-72 w-full md:h-[28rem]" />,
});

const MADRID: LatLngTuple = [40.4168, -3.7038];
type Tab = "cerca" | "mios";
type Bbox = [number, number, number, number];

function SegmentRow({ s }: { s: SegmentItem }) {
  return (
    <li>
      <Link
        href={`/social/tramos/${s.id}`}
        className="flex min-h-14 items-center gap-3 px-1 py-2 hover:bg-muted/50"
      >
        <Flag className="size-5 shrink-0 text-klyp-accent" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5 font-medium">
            <span className="truncate">{s.name}</span>
            {s.legend_me && (
              <span
                role="img"
                aria-label="Eres la leyenda local"
                title="Leyenda local: nadie ha pasado más que tú en 90 días"
              >
                👑
              </span>
            )}
            {s.starred && (
              <Star
                className="size-3.5 shrink-0 fill-amber-400 text-amber-400"
                aria-label="Con estrella"
              />
            )}
          </span>
          <span className="block text-xs text-muted-foreground">
            {s.sport === "cycling" ? "Bici" : "Carrera"} ·{" "}
            {formatDistance(s.distance_m)} · {gradeText(s.avg_grade)} ·{" "}
            {s.people} {s.people === 1 ? "persona" : "personas"}
          </span>
        </span>
        {s.my_best_s != null && (
          <span className="text-right text-sm tabular-nums">
            <span className="block text-xs text-muted-foreground">
              Tu mejor
            </span>
            <span className="font-semibold">{formatDuration(s.my_best_s)}</span>
          </span>
        )}
        <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
      </Link>
    </li>
  );
}

/** Tramos: explorar los de la zona del mapa o por nombre, y los tuyos (creados, con estrella o recorridos). */
export default function TramosPage() {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("cerca");
  const [sport, setSport] = useState<SegmentSport | "all">("all");
  const [q, setQ] = useState("");
  const [bbox, setBbox] = useState<Bbox | null>(null);
  const [center, setCenter] = useState<LatLngTuple | null>(null);
  const [mapKey, setMapKey] = useState(0);
  const mine = useMySegments();
  const explore = useSegmentsExplore(bbox, q, sport);

  // Centro inicial: tu último tramo; si no tienes, Madrid (o tu ubicación si la pides).
  const start = useMemo<LatLngTuple>(() => {
    if (center) return center;
    const s = mine.data?.find((x) => x.start);
    return s?.start ? (s.start as LatLngTuple) : MADRID;
  }, [center, mine.data]);

  const locate = () =>
    navigator.geolocation?.getCurrentPosition((pos) => {
      setCenter([pos.coords.latitude, pos.coords.longitude]);
      setMapKey((k) => k + 1);
    });

  const list = tab === "cerca" ? (explore.data ?? []) : (mine.data ?? []);

  return (
    <div className="space-y-4 md:space-y-6">
      <PageHeader
        title="Tramos"
        subtitle="Compárate con todo KTrain en subidas, rectas y recorridos"
      />

      <div className="flex flex-wrap items-center gap-2">
        <Segmented
          label="Qué tramos"
          value={tab}
          options={[
            { value: "cerca", label: "Explorar" },
            { value: "mios", label: "Míos" },
          ]}
          onChange={setTab}
        />
        {tab === "cerca" && (
          <Segmented
            label="Deporte"
            value={sport}
            options={[
              { value: "all", label: "Todos" },
              { value: "running", label: "Carrera" },
              { value: "cycling", label: "Bici" },
            ]}
            onChange={setSport}
          />
        )}
      </div>

      {tab === "cerca" && (
        <Card className="shadow-sm">
          <CardContent className="space-y-3 pt-4">
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search
                  className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden
                />
                <Input
                  type="search"
                  aria-label="Buscar tramos por nombre"
                  placeholder="Buscar por nombre"
                  value={q}
                  maxLength={60}
                  onChange={(e) => setQ(e.target.value)}
                  className="min-h-11 pl-9"
                />
              </div>
              <Button
                variant="outline"
                className="min-h-11"
                onClick={locate}
                aria-label="Ir a mi ubicación"
              >
                <LocateFixed aria-hidden />
                <span className="hidden sm:inline">Mi ubicación</span>
              </Button>
            </div>
            {!mine.isPending && (
              <ExploreMap
                key={mapKey}
                center={start}
                segments={explore.data ?? []}
                selected={null}
                onBounds={setBbox}
                onPick={(id) => router.push(`/social/tramos/${id}`)}
              />
            )}
            <p className="text-xs text-muted-foreground">
              Mueve el mapa para ver los tramos de otra zona. Para crear uno,
              abre una actividad tuya con GPS y pulsa «Crear tramo».
            </p>
          </CardContent>
        </Card>
      )}

      <Card className="shadow-sm">
        <CardContent className="pt-4">
          {(tab === "cerca" ? explore.isPending && !!bbox : mine.isPending) ? (
            <Skeleton className="h-32 w-full" />
          ) : list.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {tab === "cerca"
                ? "No hay tramos en esta zona todavía. ¡Crea el primero desde una de tus actividades!"
                : "Aún no tienes tramos. Aparecen aquí los que creas, los que marcas con estrella y los que recorres."}
            </p>
          ) : (
            <ul className="divide-y">
              {list.map((s) => (
                <SegmentRow key={s.id} s={s} />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
