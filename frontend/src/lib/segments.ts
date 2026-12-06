/**
 * Lógica pura de los tramos: textos de puesto y percentil, medallas, diferencias de tiempo, ritmo
 * medio, nombres para la clasificación y el recorte de una pista entre dos distancias. Sin React.
 */

import { formatDuration } from "./format";
import type { SegmentBoardEntry, SegmentSport } from "@/types/api";

const LOCALE = "es-ES";
const MONTHS = [
  "ene",
  "feb",
  "mar",
  "abr",
  "may",
  "jun",
  "jul",
  "ago",
  "sep",
  "oct",
  "nov",
  "dic",
];

/** Longitudes permitidas de un tramo (las mismas que en el servidor). */
export const SEGMENT_MIN_M = 200;
export const SEGMENT_MAX_M = 50_000;

/** «5º de 132», o «1º» si solo estás tú. */
export function rankText(rank: number, total: number): string {
  return total > 1 ? `${rank}º de ${total.toLocaleString(LOCALE)}` : `${rank}º`;
}

/** «Top 4 %» (o «El mejor» si eres el 1º de varios). */
export function percentileText(
  rank: number,
  total: number,
  percentile: number | null,
): string | null {
  if (total < 2 || percentile == null) return null;
  if (rank === 1) return "El mejor tiempo";
  return `Top ${percentile} %`;
}

/** 🥇🥈🥉 para el podio. */
export function medal(rank: number): string | null {
  return rank === 1 ? "🥇" : rank === 2 ? "🥈" : rank === 3 ? "🥉" : null;
}

/** Diferencia con signo: «+0:12», «−1:05», «=». */
export function diffText(seconds: number): string {
  const s = Math.round(seconds);
  if (s === 0) return "=";
  return `${s > 0 ? "+" : "−"}${formatDuration(Math.abs(s))}`;
}

/** Ritmo (carrera, «4:15 /km») o velocidad (bici, «32,1 km/h») de un tiempo en un tramo. */
export function segmentSpeed(
  sport: SegmentSport,
  distanceM: number,
  elapsedS: number,
): string {
  if (!distanceM || !elapsedS) return "—";
  if (sport === "cycling") {
    const kmh = (distanceM / elapsedS) * 3.6;
    return `${kmh.toLocaleString(LOCALE, { maximumFractionDigits: 1 })} km/h`;
  }
  return `${formatDuration((elapsedS / distanceM) * 1000)} /km`;
}

/** «2026-11» → «nov 2026». */
export function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return m >= 1 && m <= 12 ? `${MONTHS[m - 1]} ${y}` : month;
}

/** Cómo se nombra a cada persona en la clasificación: «Tú», su nombre (si la sigues) o el alias. */
export function entryName(e: SegmentBoardEntry): string {
  if (e.is_me) return "Tú";
  return e.person?.display_name ?? e.alias ?? "Atleta";
}

/** Texto del puesto propio, «serías el…» si no participas en la clasificación abierta. */
export function myRankText(
  me: SegmentBoardEntry | null,
  total: number,
  isPublic: boolean,
): string {
  if (!me) return "Aún no has pasado por este tramo.";
  const text = rankText(me.rank, total);
  return isPublic ? `Vas ${text}` : `Serías ${text}`;
}

/** Pendiente media: «+4,2 %», «−1,0 %» o «llano». */
export function gradeText(grade: number): string {
  if (Math.abs(grade) < 0.5) return "llano";
  const v = Math.abs(grade).toLocaleString(LOCALE, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return `${grade > 0 ? "+" : "−"}${v} %`;
}

/** Distancia acumulada (m) de una pista [lat, lon] por haversine. */
export function cumulative(points: [number, number][]): number[] {
  const out = [0];
  for (let i = 1; i < points.length; i++) {
    out.push(out[i - 1] + haversine(points[i - 1], points[i]));
  }
  return out;
}

export function haversine(a: [number, number], b: [number, number]): number {
  const R = 6_371_000;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]);
  const dLon = toRad(b[1] - a[1]);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

/** Los puntos de la pista entre `startM` y `endM` (para resaltar el tramo en el mapa). */
export function sliceTrack(
  points: [number, number][],
  cum: number[],
  startM: number,
  endM: number,
): [number, number][] {
  return points.filter((_, i) => cum[i] >= startM && cum[i] <= endM);
}

/** Valida la longitud elegida; devuelve el problema en texto o null si vale. */
export function lengthProblem(startM: number, endM: number): string | null {
  const len = endM - startM;
  if (len < SEGMENT_MIN_M) return `Un tramo mide al menos ${SEGMENT_MIN_M} m.`;
  if (len > SEGMENT_MAX_M)
    return `Un tramo mide como mucho ${SEGMENT_MAX_M / 1000} km.`;
  return null;
}
