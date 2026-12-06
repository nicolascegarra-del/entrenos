"use client";

import type { LatLngTuple } from "leaflet";
import { Flag, Loader2, Plus, TriangleAlert } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { useCreateSegment, useSegmentPreview } from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { formatDistance } from "@/lib/format";
import { gradeText, lengthProblem, sliceTrack } from "@/lib/segments";
import type { SegmentSourceInput } from "@/types/api";

const SegmentMap = dynamic(() => import("@/components/segments/segment-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-56 w-full md:h-72" />,
});

const STEP = 10;

/** El valor se queda quieto `ms` antes de cambiar (no pedir una vista previa en cada paso del deslizador). */
function useDebounced<T>(value: T, ms = 350): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/**
 * Crear un tramo sobre un recorrido propio (actividad o ruta): se eligen inicio y fin con dos
 * deslizadores, se ve el trozo resaltado en el mapa y el servidor calcula distancia, desnivel y si ya
 * existe uno igual. Los extremos no pueden caer en la zona oculta del mapa (`hideM`).
 */
export function SegmentCreator({
  activityId,
  routeId,
  points,
  cum,
  hideM = 0,
}: {
  activityId?: number;
  routeId?: number;
  points: LatLngTuple[];
  /** Distancia acumulada (m) de cada punto, la misma que usa el servidor. */
  cum: number[];
  hideM?: number;
}) {
  const router = useRouter();
  const total = cum.length ? cum[cum.length - 1] : 0;
  const lo = Math.min(hideM, total);
  const hi = Math.max(lo, total - hideM);
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(
    () => Math.round(Math.max(lo, total * 0.25) / STEP) * STEP,
  );
  const [end, setEnd] = useState(
    () =>
      Math.round(Math.min(hi, Math.max(lo, total * 0.25) + 1000) / STEP) * STEP,
  );
  const [name, setName] = useState("");
  const problem = lengthProblem(start, end);
  const input = useMemo<SegmentSourceInput>(
    () => ({
      ...(activityId ? { activity_id: activityId } : { route_id: routeId }),
      start_m: start,
      end_m: end,
    }),
    [activityId, routeId, start, end],
  );
  const debounced = useDebounced(input);
  const preview = useSegmentPreview(debounced, open && !problem);
  const create = useCreateSegment();
  const highlight = useMemo(
    () => sliceTrack(points as [number, number][], cum, start, end),
    [points, cum, start, end],
  );

  if (hi - lo < 200) return null; // recorrido demasiado corto para un tramo

  const serverError =
    preview.error instanceof ApiError ? preview.error.message : null;
  const duplicate = preview.data?.duplicate ?? null;
  const nameOk = name.trim().length >= 3;

  const submit = () => {
    create.mutate(
      { ...input, name: name.trim() },
      {
        onSuccess: (seg) => {
          toast.success("Tramo creado. Buscando quién más lo ha recorrido…");
          setOpen(false);
          router.push(`/social/tramos/${seg.id}`);
        },
        onError: (err) =>
          toast.error(
            err instanceof ApiError
              ? err.message
              : "No se pudo crear el tramo.",
          ),
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" className="min-h-11 md:min-h-9">
          <Plus aria-hidden /> Crear tramo
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Flag className="size-5 text-klyp-accent" aria-hidden /> Crear un
            tramo
          </DialogTitle>
          <DialogDescription>
            Elige dónde empieza y dónde acaba. Cualquiera que pase por él
            aparecerá en su clasificación.
            {hideM > 0 &&
              ` Los primeros y últimos ${hideM} m no se pueden usar: protegen dónde vives.`}
          </DialogDescription>
        </DialogHeader>

        <SegmentMap
          segment={highlight}
          track={points}
          follow
          className="h-56 w-full rounded-lg md:h-72"
        />

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="seg-start">Inicio: {formatDistance(start)}</Label>
            <input
              id="seg-start"
              type="range"
              min={lo}
              max={hi}
              step={STEP}
              value={start}
              onChange={(e) =>
                setStart(Math.min(Number(e.target.value), end - STEP))
              }
              className="h-11 w-full accent-[var(--chart-2)]"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="seg-end">Fin: {formatDistance(end)}</Label>
            <input
              id="seg-end"
              type="range"
              min={lo}
              max={hi}
              step={STEP}
              value={end}
              onChange={(e) =>
                setEnd(Math.max(Number(e.target.value), start + STEP))
              }
              className="h-11 w-full accent-[var(--chart-2)]"
            />
          </div>
        </div>

        <div aria-live="polite" className="min-h-12 text-sm">
          {problem ? (
            <p className="text-destructive">{problem}</p>
          ) : serverError ? (
            <p className="text-destructive">{serverError}</p>
          ) : preview.data ? (
            <dl className="grid grid-cols-3 gap-2">
              <div>
                <dt className="text-xs text-muted-foreground">Distancia</dt>
                <dd className="font-semibold tabular-nums">
                  {formatDistance(preview.data.distance_m)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Desnivel +</dt>
                <dd className="font-semibold tabular-nums">
                  {Math.round(preview.data.elev_gain_m)} m
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Pendiente</dt>
                <dd className="font-semibold tabular-nums">
                  {gradeText(preview.data.avg_grade)}
                </dd>
              </div>
            </dl>
          ) : (
            <Skeleton className="h-10 w-full" />
          )}
          {duplicate && (
            <p className="mt-2 flex items-start gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-2">
              <TriangleAlert
                className="mt-0.5 size-4 shrink-0 text-amber-600"
                aria-hidden
              />
              <span>
                Ya existe este tramo:{" "}
                <Link
                  href={`/social/tramos/${duplicate.id}`}
                  className="font-medium text-klyp-accent underline"
                >
                  {duplicate.name}
                </Link>
                . Usa ese para competir con más gente.
              </span>
            </p>
          )}
        </div>

        <div className="space-y-1">
          <Label htmlFor="seg-name">Nombre</Label>
          <Input
            id="seg-name"
            value={name}
            maxLength={80}
            placeholder="Subida al castillo"
            onChange={(e) => setName(e.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            Lo verá todo el mundo. Nada de nombres de personas ni direcciones.
          </p>
        </div>

        <DialogFooter>
          <Button
            onClick={submit}
            className="min-h-11 w-full sm:w-auto"
            disabled={
              !nameOk ||
              !!problem ||
              !!serverError ||
              !!duplicate ||
              !preview.data ||
              create.isPending
            }
          >
            {create.isPending && (
              <Loader2 className="animate-spin" aria-hidden />
            )}
            Crear tramo
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
