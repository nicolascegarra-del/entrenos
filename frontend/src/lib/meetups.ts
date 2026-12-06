import type { GroupChallenge, GroupMetric, Meetup } from "@/types/api";

const num = (v: number, digits: number) =>
  v.toLocaleString("es-ES", { maximumFractionDigits: digits });

const WHEN = new Intl.DateTimeFormat("es-ES", {
  weekday: "long",
  day: "numeric",
  month: "long",
  hour: "2-digit",
  minute: "2-digit",
});

/** «sábado, 12 de diciembre, 09:30» (hora local del navegador). */
export function meetupWhen(iso: string): string {
  return WHEN.format(new Date(iso));
}

/** Tu respuesta a una quedada, en palabras. */
export function rsvpText(m: Meetup): string {
  if (m.is_organizer) return "Organizas tú";
  switch (m.my_status) {
    case "going":
      return "Vas";
    case "maybe":
      return "Quizá vas";
    case "no":
      return "No vas";
    case "invited":
      return "Te han invitado";
    default:
      return "Sin responder";
  }
}

/** «3 van · 1 quizá · 2 plazas libres». */
export function attendanceText(m: Meetup): string {
  const parts = [`${m.going} ${m.going === 1 ? "va" : "van"}`];
  if (m.maybe) parts.push(`${m.maybe} quizá`);
  if (m.capacity) {
    const free = Math.max(0, m.capacity - m.going);
    parts.push(
      free === 0
        ? "completa"
        : `${free} ${free === 1 ? "plaza libre" : "plazas libres"}`,
    );
  }
  return parts.join(" · ");
}

export const GROUP_METRICS: {
  value: GroupMetric;
  label: string;
  unit: string;
}[] = [
  { value: "km", label: "Kilómetros", unit: "km" },
  { value: "time", label: "Horas", unit: "h" },
  { value: "elevation", label: "Desnivel", unit: "m" },
  { value: "days", label: "Días activos", unit: "días" },
];

/** Valor de un reto de grupo con su unidad: «123,4 km», «8.200 m», «12 días». */
export function groupValue(metric: GroupMetric, value: number): string {
  const unit = GROUP_METRICS.find((m) => m.value === metric)?.unit ?? "";
  const digits = metric === "km" || metric === "time" ? 1 : 0;
  return `${num(value, digits)} ${unit}`;
}

/** Estado de un reto de grupo, en palabras. */
export function groupStatusText(g: GroupChallenge): string {
  switch (g.status) {
    case "achieved":
      return "🎉 ¡Conseguido!";
    case "failed":
      return `Terminado al ${g.pct} %`;
    case "cancelled":
      return "Cancelado";
    default:
      if (g.my_status === "invited") return "Te han invitado";
      if (g.days_left <= 0) return "Último día";
      return g.days_left === 1 ? "Queda 1 día" : `Quedan ${g.days_left} días`;
  }
}
