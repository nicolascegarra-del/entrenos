import { formatDuration } from "@/lib/format";
import type { ChallengeGhost, RouteChallenge } from "@/types/api";

/** Qué hay que hacer en el reto, visto por ti: «Bate 10:00», «Defiende tu 10:00», «El más rápido gana». */
export function goalText(ch: RouteChallenge): string {
  if (ch.mode === "fastest") return "El más rápido gana";
  const t = formatDuration(ch.target_s);
  return ch.role === "opponent" ? `Bate ${t}` : `Defiende tu ${t}`;
}

/** Estado en palabras: plazo, resultado o por qué terminó sin jugarse. */
export function statusText(ch: RouteChallenge): string {
  switch (ch.status) {
    case "pending":
      return ch.role === "opponent"
        ? "Te ha retado"
        : `Esperando a ${ch.other.display_name}`;
    case "active":
      if (ch.days_left <= 0) return "Último día";
      return ch.days_left === 1 ? "Queda 1 día" : `Quedan ${ch.days_left} días`;
    case "finished":
      if (ch.winner === "me") return "🏆 Has ganado";
      if (ch.winner === "other") return `Ha ganado ${ch.other.display_name}`;
      return "Sin ganador";
    case "declined":
      return "Rechazado";
    case "cancelled":
      return "Cancelado";
    case "expired":
      return "Caducado sin aceptar";
  }
}

/** Diferencia entre tu mejor tiempo y el de la otra persona («12 s más rápido», «1:05 más lento»). */
export function compareText(
  mine: number | null,
  theirs: number | null,
): string | null {
  if (mine == null || theirs == null) return null;
  const d = Math.round(mine - theirs);
  if (d === 0) return "Empatados";
  const abs = Math.abs(d);
  const amount = abs < 60 ? `${abs} s` : formatDuration(abs);
  return d < 0 ? `${amount} más rápido` : `${amount} más lento`;
}

/**
 * Serie del fantasma desde tu punto de vista: `lead_s` > 0 = ibas por delante en ese punto.
 * El servidor da `gap_s` > 0 cuando el retado iba por detrás del retador.
 */
export function ghostSeries(
  ghost: ChallengeGhost,
  role: RouteChallenge["role"],
): { km: number; lead_s: number }[] {
  const sign = role === "challenger" ? 1 : -1;
  return ghost.points.map((p) => ({
    km: p.distance_m / 1000,
    lead_s: sign * p.gap_s,
  }));
}

/** Resumen del fantasma: dónde fue la mayor ventaja de cada uno y cómo acabó. */
export function ghostSummary(
  series: { km: number; lead_s: number }[],
  otherName: string,
): string | null {
  if (series.length < 2) return null;
  const end = series[series.length - 1].lead_s;
  const best = series.reduce((a, b) => (b.lead_s > a.lead_s ? b : a));
  const worst = series.reduce((a, b) => (b.lead_s < a.lead_s ? b : a));
  const km = (v: number) =>
    v.toLocaleString("es-ES", { maximumFractionDigits: 1 });
  const parts: string[] = [];
  if (worst.lead_s < -1)
    parts.push(
      `${otherName} llegó a sacarte ${formatDuration(-worst.lead_s)} (km ${km(worst.km)})`,
    );
  if (best.lead_s > 1)
    parts.push(
      `tu mayor ventaja fue de ${formatDuration(best.lead_s)} (km ${km(best.km)})`,
    );
  const close =
    Math.round(end) === 0
      ? "Llegasteis a la vez."
      : end > 0
        ? `Acabaste ${formatDuration(end)} por delante.`
        : `Acabaste ${formatDuration(-end)} por detrás.`;
  if (!parts.length) return close;
  const first = parts.join("; ");
  return `${first[0].toUpperCase()}${first.slice(1)}. ${close}`;
}

export const SOURCE_LABEL: Record<RouteChallenge["source"], string> = {
  activity: "Entreno",
  route: "Ruta",
  segment: "Tramo",
};
