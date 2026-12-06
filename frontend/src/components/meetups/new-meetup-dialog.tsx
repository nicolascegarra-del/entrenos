"use client";

import type { LatLngTuple } from "leaflet";
import { Loader2, LocateFixed, MapPin, Plus } from "lucide-react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { errorText } from "@/components/social/person";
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
import {
  useCreateMeetup,
  useFollowers,
  useModuleOn,
  usePlannedRoutes,
} from "@/hooks/use-api";
import { formatDistance } from "@/lib/format";
import type { SegmentSport } from "@/types/api";

const MeetupMap = dynamic(() => import("@/components/meetups/meetup-map"), {
  ssr: false,
  loading: () => <Skeleton className="h-56 w-full md:h-72" />,
});

const SELECT =
  "h-11 w-full rounded-md border border-input bg-background px-3 text-base md:h-9 md:text-sm";

/** «2026-12-13T09:00» para un input datetime-local: el próximo sábado a las 9:00. */
function nextSaturday(): string {
  const d = new Date();
  d.setDate(d.getDate() + ((6 - d.getDay() + 7) % 7 || 7));
  d.setHours(9, 0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T09:00`;
}

/**
 * Crear una quedada: título, cuándo, punto de encuentro (un toque en el mapa), ruta opcional,
 * ritmo, plazas y quién la ve (tus seguidores o solo invitados).
 */
export function NewMeetupDialog() {
  const router = useRouter();
  const rutasOn = useModuleOn("rutas");
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [sport, setSport] = useState<SegmentSport>("running");
  const [when, setWhen] = useState(nextSaturday);
  const [point, setPoint] = useState<LatLngTuple | null>(null);
  const [place, setPlace] = useState("");
  const [routeId, setRouteId] = useState<number | "">("");
  const [pace, setPace] = useState("");
  const [capacity, setCapacity] = useState("");
  const [visibility, setVisibility] = useState<"followers" | "invited">(
    "followers",
  );
  const [invitees, setInvitees] = useState<number[]>([]);
  const [notes, setNotes] = useState("");
  const routes = usePlannedRoutes();
  const followers = useFollowers(open);
  const create = useCreateMeetup();
  const fans = (followers.data ?? []).filter((p) => p.follows_me && !p.blocked);
  const route = routes.data?.items.find((r) => r.id === routeId);
  const ok =
    title.trim().length >= 3 &&
    !!point &&
    !!when &&
    (visibility === "followers" || invitees.length > 0);

  const locate = () =>
    navigator.geolocation?.getCurrentPosition(
      (pos) => setPoint([pos.coords.latitude, pos.coords.longitude]),
      () => toast.error("No se pudo obtener tu ubicación."),
      { enableHighAccuracy: true, timeout: 10_000 },
    );

  const submit = () => {
    if (!point) return;
    create.mutate(
      {
        title: title.trim(),
        sport,
        starts_at: new Date(when).toISOString(),
        meet_lat: point[0],
        meet_lon: point[1],
        place: place.trim(),
        route_id: routeId === "" ? null : routeId,
        pace: pace.trim(),
        capacity: capacity ? Number(capacity) : null,
        visibility,
        notes: notes.trim(),
        invitees,
      },
      {
        onSuccess: (m) => {
          toast.success("Quedada creada.");
          setOpen(false);
          router.push(`/social/quedadas/${m.id}`);
        },
        onError: (e) => toast.error(errorText(e, "No se pudo crear.")),
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button className="min-h-11 md:min-h-9">
          <Plus aria-hidden /> Nueva quedada
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <MapPin className="size-5 text-klyp-accent" aria-hidden /> Nueva
            quedada
          </DialogTitle>
          <DialogDescription>
            Queda con tus amigos para entrenar juntos. El punto de encuentro se
            guarda aproximado (unos 100 m): elige un sitio público.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="mt-title">Título</Label>
            <Input
              id="mt-title"
              value={title}
              maxLength={120}
              placeholder="Rodaje suave del sábado"
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="mt-when">Cuándo</Label>
            <Input
              id="mt-when"
              type="datetime-local"
              value={when}
              onChange={(e) => setWhen(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="mt-sport">Deporte</Label>
            <select
              id="mt-sport"
              className={SELECT}
              value={sport}
              onChange={(e) => setSport(e.target.value as SegmentSport)}
            >
              <option value="running">Carrera</option>
              <option value="cycling">Bici</option>
            </select>
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Label>Punto de encuentro (toca el mapa)</Label>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 md:min-h-8"
              onClick={locate}
            >
              <LocateFixed aria-hidden /> Mi ubicación
            </Button>
          </div>
          <MeetupMap
            point={point}
            route={
              route
                ? (route.preview.map((p) => [p[0], p[1]]) as LatLngTuple[])
                : null
            }
            onPick={setPoint}
          />
          <Input
            aria-label="Nombre del sitio"
            value={place}
            maxLength={120}
            placeholder="Nombre del sitio (p. ej. «Fuente del parque»)"
            onChange={(e) => setPlace(e.target.value)}
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          {rutasOn && (
            <div className="space-y-1 sm:col-span-3">
              <Label htmlFor="mt-route">Ruta (opcional)</Label>
              <select
                id="mt-route"
                className={SELECT}
                value={routeId}
                onChange={(e) =>
                  setRouteId(e.target.value ? Number(e.target.value) : "")
                }
              >
                <option value="">Sin ruta</option>
                {(routes.data?.items ?? []).map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({formatDistance(r.distance_m)})
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="space-y-1">
            <Label htmlFor="mt-pace">Ritmo</Label>
            <Input
              id="mt-pace"
              value={pace}
              maxLength={40}
              placeholder={sport === "cycling" ? "25 km/h" : "5:30 /km"}
              onChange={(e) => setPace(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="mt-cap">Plazas</Label>
            <Input
              id="mt-cap"
              type="number"
              inputMode="numeric"
              min={2}
              max={200}
              value={capacity}
              placeholder="Sin límite"
              onChange={(e) => setCapacity(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="mt-vis">Quién la ve</Label>
            <select
              id="mt-vis"
              className={SELECT}
              value={visibility}
              onChange={(e) =>
                setVisibility(e.target.value as "followers" | "invited")
              }
            >
              <option value="followers">Mis seguidores</option>
              <option value="invited">Solo invitados</option>
            </select>
          </div>
        </div>

        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">
            Invitar{visibility === "invited" ? "" : " (opcional)"}
          </legend>
          {followers.isPending ? (
            <Skeleton className="h-11 w-full" />
          ) : fans.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Aún no te sigue nadie: solo puedes invitar a tus seguidores.
            </p>
          ) : (
            <div className="flex max-h-40 flex-wrap gap-1 overflow-y-auto">
              {fans.map((p) => {
                const on = invitees.includes(p.user_id);
                return (
                  <Button
                    key={p.user_id}
                    type="button"
                    size="sm"
                    variant={on ? "default" : "outline"}
                    aria-pressed={on}
                    className="min-h-11 md:min-h-8"
                    onClick={() =>
                      setInvitees((xs) =>
                        on
                          ? xs.filter((x) => x !== p.user_id)
                          : [...xs, p.user_id],
                      )
                    }
                  >
                    {p.display_name}
                  </Button>
                );
              })}
            </div>
          )}
        </fieldset>

        <div className="space-y-1">
          <Label htmlFor="mt-notes">Notas</Label>
          <textarea
            id="mt-notes"
            value={notes}
            maxLength={500}
            rows={3}
            placeholder="Llevad frontal, hay tramo de tierra…"
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-base md:text-sm"
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>

        <DialogFooter>
          <Button
            className="min-h-11 w-full sm:w-auto"
            disabled={!ok || create.isPending}
            onClick={submit}
          >
            {create.isPending && (
              <Loader2 className="animate-spin" aria-hidden />
            )}
            Crear quedada
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
