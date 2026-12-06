"use client";

import type { LatLngTuple } from "leaflet";
import { Flag, Loader2, Pencil, Star, TriangleAlert } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { Area, AreaChart, ResponsiveContainer, XAxis, YAxis } from "recharts";
import { toast } from "sonner";

import { ChallengeButton } from "@/components/challenges/challenge-dialog";
import { PageHeader } from "@/components/layout/page-header";
import { SegmentLeaderboard } from "@/components/segments/segment-leaderboard";
import { ErrorState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import {
  useReportSegment,
  useSegment,
  useStarSegment,
  useUpdateSegment,
} from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { formatDate, formatDistance, formatDuration } from "@/lib/format";
import { diffText, gradeText, segmentSpeed } from "@/lib/segments";
import type { SegmentDetail } from "@/types/api";

const SegmentMap = dynamic(() => import("@/components/segments/segment-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-64 w-full md:h-80" />,
});

function ElevationProfile({ profile }: { profile: [number, number][] }) {
  if (profile.length < 2) return null;
  const alts = profile.map((p) => p[1]);
  return (
    <div
      className="h-28 w-full"
      role="img"
      aria-label={`Perfil: de ${Math.round(alts[0])} a ${Math.round(alts[alts.length - 1])} m de altitud`}
    >
      <ResponsiveContainer>
        <AreaChart data={profile.map(([d, a]) => ({ d, a }))}>
          <XAxis
            dataKey="d"
            type="number"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(v: number) =>
              `${(v / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} km`
            }
            tick={{ fontSize: 11 }}
          />
          <YAxis
            dataKey="a"
            domain={["dataMin - 5", "dataMax + 5"]}
            width={40}
            tick={{ fontSize: 11 }}
            tickFormatter={(v: number) => `${Math.round(v)}`}
          />
          <Area
            dataKey="a"
            stroke="var(--chart-2)"
            fill="var(--chart-2)"
            fillOpacity={0.2}
            strokeWidth={2}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

function MyEfforts({ seg }: { seg: SegmentDetail }) {
  if (!seg.my_efforts.length) return null;
  const best = Math.min(...seg.my_efforts.map((e) => e.elapsed_s));
  const list = [...seg.my_efforts].reverse();
  return (
    <Card className="shadow-sm">
      <CardHeader>
        <CardTitle className="font-heading text-lg">
          Tus pasadas ({seg.my_efforts.length})
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {list.map((e) => (
            <li key={e.id}>
              <Link
                href={`/actividades/${e.activity_id}`}
                className="flex min-h-11 items-center gap-3 py-1.5 hover:bg-muted/50"
              >
                <span className="flex-1 text-sm">{formatDate(e.date)}</span>
                {e.elapsed_s === best && seg.my_efforts.length > 1 && (
                  <Badge variant="secondary">🏅 Récord</Badge>
                )}
                <span className="text-right tabular-nums">
                  <span className="block font-semibold">
                    {formatDuration(e.elapsed_s)}
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {e.elapsed_s === best
                      ? segmentSpeed(seg.sport, seg.distance_m, e.elapsed_s)
                      : diffText(e.elapsed_s - best)}
                    {e.avg_hr ? ` · ${Math.round(e.avg_hr)} ppm` : ""}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function OwnerActions({ seg }: { seg: SegmentDetail }) {
  const router = useRouter();
  const update = useUpdateSegment(seg.id);
  const [name, setName] = useState(seg.name);
  const [open, setOpen] = useState(false);
  const run = (input: { name?: string; hidden?: boolean }, ok: string) =>
    update.mutate(input, {
      onSuccess: () => {
        toast.success(ok);
        setOpen(false);
        if (input.hidden) router.push("/social/tramos");
      },
      onError: (err) =>
        toast.error(
          err instanceof ApiError ? err.message : "No se pudo guardar.",
        ),
    });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" className="min-h-11 md:min-h-9">
          <Pencil aria-hidden /> Editar
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Editar tramo</DialogTitle>
          <DialogDescription>
            Lo creaste tú. Puedes cambiarle el nombre o retirarlo (no se puede
            deshacer).
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1">
          <Label htmlFor="seg-rename">Nombre</Label>
          <Input
            id="seg-rename"
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <DialogFooter className="gap-2">
          <Button
            variant="destructive"
            className="min-h-11 md:min-h-9"
            disabled={update.isPending}
            onClick={() => {
              if (window.confirm("¿Retirar el tramo? Desaparece para todos."))
                run({ hidden: true }, "Tramo retirado.");
            }}
          >
            Retirar tramo
          </Button>
          <Button
            className="min-h-11 md:min-h-9"
            disabled={update.isPending || name.trim().length < 3}
            onClick={() => run({ name: name.trim() }, "Nombre guardado.")}
          >
            {update.isPending && (
              <Loader2 className="animate-spin" aria-hidden />
            )}
            Guardar
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ReportButton({ id }: { id: number }) {
  const report = useReportSegment(id);
  return (
    <Button
      variant="ghost"
      size="sm"
      className="min-h-11 text-muted-foreground md:min-h-8"
      disabled={report.isPending || report.isSuccess}
      onClick={() => {
        const reason = window.prompt(
          "¿Qué pasa con este tramo? (nombre ofensivo, zona peligrosa…)",
        );
        if (reason?.trim())
          report.mutate(reason.trim(), {
            onSuccess: () => toast.success("Gracias, lo revisaremos."),
          });
      }}
    >
      <TriangleAlert aria-hidden />
      {report.isSuccess ? "Denunciado" : "Denunciar"}
    </Button>
  );
}

export default function SegmentPage() {
  const id = Number(useParams<{ id: string }>().id);
  const { data: seg, isPending, isError, error, refetch } = useSegment(id);
  const star = useStarSegment(id);

  if (isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Cargando tramo">
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  if (isError || !seg)
    return (
      <ErrorState
        message={
          error instanceof ApiError && error.status === 404
            ? "Este tramo no existe o se ha retirado."
            : "No se pudo cargar el tramo."
        }
        onRetry={() => refetch()}
      />
    );

  const points = seg.polyline as LatLngTuple[];
  return (
    <article className="space-y-4 md:space-y-6">
      <PageHeader
        back={{ href: "/social/tramos", label: "Tramos" }}
        title={
          <span className="flex items-center gap-2">
            <Flag className="size-6 shrink-0 text-klyp-accent" aria-hidden />
            {seg.name}
          </span>
        }
        subtitle={[
          seg.sport === "cycling" ? "Bici" : "Carrera",
          formatDistance(seg.distance_m),
          `${Math.round(seg.elev_gain_m)} m +`,
          gradeText(seg.avg_grade),
          seg.source === "auto" ? "recorrido popular" : null,
        ]
          .filter(Boolean)
          .join(" · ")}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button
              variant={seg.starred ? "default" : "outline"}
              className="min-h-11 md:min-h-9"
              aria-pressed={seg.starred}
              disabled={star.isPending}
              onClick={() => star.mutate(!seg.starred)}
            >
              <Star className={seg.starred ? "fill-current" : ""} aria-hidden />
              {seg.starred ? "Con estrella" : "Estrella"}
            </Button>
            <ChallengeButton source="segment" sourceId={seg.id} />
            {seg.can_edit && <OwnerActions seg={seg} />}
          </div>
        }
      />

      <div className="grid gap-4 md:gap-6 lg:grid-cols-2">
        <Card className="shadow-sm">
          <CardContent className="space-y-3 pt-4">
            <SegmentMap segment={points} />
            <ElevationProfile profile={seg.profile} />
            <p className="text-xs text-muted-foreground">
              {seg.people}{" "}
              {seg.people === 1 ? "persona lo ha" : "personas lo han"}{" "}
              recorrido. Cuenta cuando pasas por el inicio y el fin siguiendo el
              trazado, en este sentido.
            </p>
          </CardContent>
        </Card>
        <SegmentLeaderboard segmentId={seg.id} />
      </div>

      <MyEfforts seg={seg} />

      <div className="flex justify-end">
        <ReportButton id={seg.id} />
      </div>
    </article>
  );
}
