"use client";

import { Handshake, Loader2, Plus } from "lucide-react";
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
import { useCreateGroupChallenge, useFollowing } from "@/hooks/use-api";
import { GROUP_METRICS } from "@/lib/meetups";
import type { GroupMetric, SocialSport } from "@/types/api";

const SELECT =
  "h-11 w-full rounded-md border border-input bg-background px-3 text-base md:h-9 md:text-sm";

const iso = (d: Date) => {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

/** Crear un reto de grupo cooperativo: meta común, fechas y amigos (os seguís mutuamente). */
export function NewGroupDialog() {
  const router = useRouter();
  const today = new Date();
  const monthEnd = new Date(today.getFullYear(), today.getMonth() + 1, 0);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [metric, setMetric] = useState<GroupMetric>("km");
  const [sport, setSport] = useState<SocialSport>("all");
  const [target, setTarget] = useState("500");
  const [start, setStart] = useState(iso(today));
  const [end, setEnd] = useState(iso(monthEnd));
  const [invitees, setInvitees] = useState<number[]>([]);
  const following = useFollowing(open);
  const create = useCreateGroupChallenge();
  const friends = (following.data ?? []).filter(
    (p) => p.follow_status === "accepted" && p.follows_me && !p.blocked,
  );
  const unit = GROUP_METRICS.find((m) => m.value === metric)?.unit;
  const ok =
    name.trim().length >= 3 &&
    Number(target) > 0 &&
    invitees.length > 0 &&
    end >= start;

  const submit = () =>
    create.mutate(
      {
        name: name.trim(),
        metric,
        sport,
        target: Number(target),
        start_date: start,
        end_date: end,
        invitees,
      },
      {
        onSuccess: (g) => {
          toast.success("Reto de grupo creado. Te avisamos cuando se unan.");
          setOpen(false);
          router.push(`/social/retos/grupo/${g.id}`);
        },
        onError: (e) => toast.error(errorText(e, "No se pudo crear.")),
      },
    );

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" className="min-h-11 md:min-h-9">
          <Plus aria-hidden /> Reto de grupo
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Handshake className="size-5 text-klyp-accent" aria-hidden /> Reto
            de grupo
          </DialogTitle>
          <DialogDescription>
            Una meta común entre amigos: lo de todos suma. Cuentan las
            actividades que no son «Solo yo».
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="gr-name">Nombre</Label>
            <Input
              id="gr-name"
              value={name}
              maxLength={80}
              placeholder="500 km en diciembre"
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gr-metric">Qué sumamos</Label>
            <select
              id="gr-metric"
              className={SELECT}
              value={metric}
              onChange={(e) => setMetric(e.target.value as GroupMetric)}
            >
              {GROUP_METRICS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="gr-target">Meta ({unit})</Label>
            <Input
              id="gr-target"
              type="number"
              inputMode="decimal"
              min={1}
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gr-start">Desde</Label>
            <Input
              id="gr-start"
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gr-end">Hasta</Label>
            <Input
              id="gr-end"
              type="date"
              value={end}
              min={start}
              onChange={(e) => setEnd(e.target.value)}
            />
          </div>
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="gr-sport">Deporte</Label>
            <select
              id="gr-sport"
              className={SELECT}
              value={sport}
              onChange={(e) => setSport(e.target.value as SocialSport)}
            >
              <option value="all">Todos</option>
              <option value="running">Carrera</option>
              <option value="cycling">Bici</option>
            </select>
          </div>
        </div>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Amigos</legend>
          {following.isPending ? (
            <Skeleton className="h-11 w-full" />
          ) : friends.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Necesitas amigos que te sigan y a los que sigas.
            </p>
          ) : (
            <div className="flex max-h-40 flex-wrap gap-1 overflow-y-auto">
              {friends.map((p) => {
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
        <DialogFooter>
          <Button
            className="min-h-11 w-full sm:w-auto"
            disabled={!ok || create.isPending}
            onClick={submit}
          >
            {create.isPending && (
              <Loader2 className="animate-spin" aria-hidden />
            )}
            Crear reto
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
