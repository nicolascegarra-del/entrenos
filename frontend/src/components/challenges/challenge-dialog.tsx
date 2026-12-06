"use client";

import { Loader2, Route as RouteIcon } from "lucide-react";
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
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useCreateRouteChallenge,
  useFollowing,
  useModuleOn,
  useSocialMe,
} from "@/hooks/use-api";
import type { RouteChallengeSource } from "@/types/api";

const DAYS = [3, 7, 14, 30];

const EXPLAIN: Record<RouteChallengeSource, string> = {
  activity:
    "Tu tiempo en este recorrido es el que hay que batir. Tu amigo verá el trazado, sin el principio ni el final (donde vives).",
  route:
    "Ruta sin tiempo: el más rápido de los dos antes del plazo gana. Podéis descargarla en GPX para el reloj.",
  segment:
    "Si ya tienes tiempo en el tramo, hay que batirlo; si no, gana el más rápido de los dos.",
};

/**
 * Botón «Retar con este recorrido» y su diálogo: eliges a un amigo y el plazo.
 * No se muestra si el módulo social está apagado o aún no tienes perfil social.
 */
export function ChallengeButton({
  source,
  sourceId,
  className,
}: {
  source: RouteChallengeSource;
  sourceId: number;
  className?: string;
}) {
  const on = useModuleOn("social");
  const { data: me } = useSocialMe(on);
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<number | "">("");
  const [days, setDays] = useState(7);
  const following = useFollowing(open);
  const create = useCreateRouteChallenge();
  const router = useRouter();
  if (!on || !me?.profile) return null;
  // Igual que en los duelos: gente que sigues (aceptado). El servidor exige además que te siga o sea pública.
  const friends = (following.data ?? []).filter(
    (p) => p.follow_status === "accepted" && !p.blocked,
  );

  const submit = () => {
    if (chosen === "") return;
    create.mutate(
      { opponent_id: chosen, source, source_id: sourceId, days },
      {
        onSuccess: (ch) => {
          toast.success("Reto enviado. Te avisamos cuando lo acepte.");
          setOpen(false);
          router.push(`/social/retos/${ch.id}`);
        },
        onError: (e) => toast.error(errorText(e, "No se pudo crear el reto.")),
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          variant="outline"
          className={className ?? "min-h-11 md:min-h-9"}
        >
          <RouteIcon aria-hidden /> Retar con este recorrido
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <RouteIcon className="size-5 text-klyp-accent" aria-hidden /> Retar
            con este recorrido
          </DialogTitle>
          <DialogDescription>{EXPLAIN[source]}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="rch-friend">Amigo</Label>
            {following.isPending ? (
              <Skeleton className="h-11 w-full" />
            ) : following.isError ? (
              <p className="text-sm text-destructive" role="alert">
                No se pudo cargar a quién sigues.
              </p>
            ) : friends.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                Aún no sigues a nadie. Busca a tus amigos en Personas.
              </p>
            ) : (
              <select
                id="rch-friend"
                className="h-11 w-full rounded-md border border-input bg-background px-3 text-base md:h-9 md:text-sm"
                value={chosen}
                onChange={(e) =>
                  setChosen(e.target.value ? Number(e.target.value) : "")
                }
              >
                <option value="">Elige a quién retar</option>
                {friends.map((p) => (
                  <option key={p.user_id} value={p.user_id}>
                    {p.display_name} (@{p.handle})
                  </option>
                ))}
              </select>
            )}
          </div>
          <fieldset className="space-y-1.5">
            <legend className="text-sm font-medium">Plazo</legend>
            <div className="flex flex-wrap gap-1">
              {DAYS.map((d) => (
                <Button
                  key={d}
                  type="button"
                  size="sm"
                  variant={days === d ? "default" : "outline"}
                  aria-pressed={days === d}
                  className="min-h-11 min-w-16 md:min-h-8"
                  onClick={() => setDays(d)}
                >
                  {d} días
                </Button>
              ))}
            </div>
          </fieldset>
        </div>
        <DialogFooter>
          <Button
            className="min-h-11 w-full sm:w-auto"
            disabled={chosen === "" || create.isPending}
            onClick={submit}
          >
            {create.isPending && (
              <Loader2 className="animate-spin" aria-hidden />
            )}
            Enviar reto
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
