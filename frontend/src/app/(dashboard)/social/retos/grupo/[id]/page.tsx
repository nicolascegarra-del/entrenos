"use client";

import { Check, LogOut, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";

import { PageHeader } from "@/components/layout/page-header";
import { GroupProgress } from "@/components/meetups/group-card";
import { errorText } from "@/components/social/person";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useGroupChallenge, useGroupChallengeAction } from "@/hooks/use-api";
import { formatDate } from "@/lib/format";
import { groupStatusText, groupValue } from "@/lib/meetups";
import { cn } from "@/lib/utils";
import type { GroupChallengeDetail } from "@/types/api";

function Actions({ g }: { g: GroupChallengeDetail }) {
  const act = useGroupChallengeAction();
  if (g.status !== "active") return null;
  const run = (action: "join" | "decline" | "leave" | "cancel", ok: string) =>
    act.mutate(
      { id: g.id, action },
      {
        onSuccess: () => toast.success(ok),
        onError: (e) => toast.error(errorText(e)),
      },
    );
  return (
    <div className="flex flex-wrap gap-2">
      {g.my_status === "invited" && (
        <>
          <Button
            className="min-h-11 md:min-h-9"
            disabled={act.isPending}
            onClick={() => run("join", "¡Te has unido! A sumar.")}
          >
            <Check aria-hidden /> Unirme
          </Button>
          <Button
            variant="outline"
            className="min-h-11 md:min-h-9"
            disabled={act.isPending}
            onClick={() => run("decline", "Invitación rechazada.")}
          >
            <X aria-hidden /> No, gracias
          </Button>
        </>
      )}
      {g.my_status === "joined" && !g.is_creator && (
        <Button
          variant="outline"
          className="min-h-11 md:min-h-9"
          disabled={act.isPending}
          onClick={() => run("leave", "Has salido del reto.")}
        >
          <LogOut aria-hidden /> Salir del reto
        </Button>
      )}
      {g.is_creator && (
        <Button
          variant="outline"
          className="min-h-11 md:min-h-9"
          disabled={act.isPending}
          onClick={() => run("cancel", "Reto cancelado.")}
        >
          <X aria-hidden /> Cancelar reto
        </Button>
      )}
    </div>
  );
}

/** Reto de grupo: progreso común y aportación de cada participante. */
export default function RetoGrupoPage() {
  const raw = Number(useParams<{ id: string }>().id);
  const {
    data: g,
    isPending,
    isError,
    refetch,
  } = useGroupChallenge(Number.isFinite(raw) ? raw : null);
  if (isPending) return <Skeleton className="h-[50dvh] w-full" />;
  if (isError || !g)
    return (
      <ErrorState
        message="No se pudo cargar el reto."
        onRetry={() => refetch()}
      />
    );
  const best = Math.max(...g.contributions.map((c) => c.value), 0);
  return (
    <section className="space-y-4 md:space-y-6">
      <PageHeader
        title={g.name}
        back={{ href: "/social/retos", label: "Retos" }}
        subtitle={`Entre todos, ${groupValue(g.metric, g.target)} · del ${formatDate(
          g.start_date,
        )} al ${formatDate(g.end_date)}`}
      />
      <div className="grid gap-4 md:gap-6 lg:grid-cols-2">
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="font-heading text-lg" aria-live="polite">
              {groupStatusText(g)}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <GroupProgress g={g} />
            <Actions g={g} />
          </CardContent>
        </Card>
        <Card className="shadow-sm">
          <CardHeader>
            <CardTitle className="font-heading text-lg">
              Aportación de cada uno
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2">
              {g.contributions.map((c) => (
                <li key={c.user_id} className="space-y-1">
                  <div className="flex items-center gap-2 text-sm">
                    <Link
                      href={`/u/${c.handle}`}
                      className={cn(
                        "min-w-0 flex-1 truncate hover:underline",
                        c.is_me && "font-medium",
                      )}
                    >
                      {c.is_me ? `${c.display_name} (tú)` : c.display_name}
                    </Link>
                    <span className="tabular-nums">
                      {c.status === "invited"
                        ? "Invitado"
                        : groupValue(g.metric, c.value)}
                    </span>
                  </div>
                  {c.status === "joined" && (
                    <div className="h-1.5 rounded-full bg-muted" aria-hidden>
                      <div
                        className="h-full rounded-full bg-klyp-accent"
                        style={{
                          width: `${best ? (c.value / best) * 100 : 0}%`,
                        }}
                      />
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
