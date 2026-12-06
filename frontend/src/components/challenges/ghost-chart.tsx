"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ghostSeries, ghostSummary } from "@/lib/challenges";
import { formatDuration } from "@/lib/format";
import type { ChallengeGhost, RouteChallenge } from "@/types/api";

const km = (v: number) =>
  `${v.toLocaleString("es-ES", { maximumFractionDigits: 1 })} km`;
const lead = (v: number) =>
  Math.round(v) === 0
    ? "A la par"
    : `${v > 0 ? "Tú, " : ""}${formatDuration(Math.abs(v))} ${v > 0 ? "por delante" : "por detrás"}`;

/**
 * Fantasma: ventaja o desventaja (s) frente a la otra persona a lo largo del recorrido.
 * Por encima de la línea de 0 ibas por delante. Debajo, una tabla de parciales por km.
 */
export function GhostChart({
  ghost,
  role,
  otherName,
}: {
  ghost: ChallengeGhost;
  role: RouteChallenge["role"];
  otherName: string;
}) {
  const series = ghostSeries(ghost, role);
  const summary = ghostSummary(series, otherName);
  const mine = (s: ChallengeGhost["splits"][number]) =>
    role === "challenger" ? s.challenger : s.opponent;
  const theirs = (s: ChallengeGhost["splits"][number]) =>
    role === "challenger" ? s.opponent : s.challenger;
  return (
    <div className="space-y-3">
      {summary && <p className="text-sm">{summary}</p>}
      <div
        className="h-48 w-full md:h-56"
        role="img"
        aria-label={`Ventaja a lo largo del recorrido. ${summary ?? ""}`}
      >
        <ResponsiveContainer>
          <AreaChart data={series} margin={{ top: 8, right: 8, left: 0 }}>
            <CartesianGrid
              vertical={false}
              stroke="var(--border)"
              strokeDasharray="2 4"
            />
            <XAxis
              dataKey="km"
              type="number"
              domain={["dataMin", "dataMax"]}
              tickFormatter={km}
              tick={{ fontSize: 11 }}
            />
            <YAxis
              width={44}
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) =>
                `${v > 0 ? "+" : ""}${Math.round(v)} s`
              }
            />
            <ReferenceLine y={0} stroke="var(--muted-foreground)" />
            <Tooltip
              formatter={(v) => [lead(Number(v)), "Ventaja"]}
              labelFormatter={(v) => km(Number(v))}
              contentStyle={{
                background: "var(--popover)",
                border: "1px solid var(--border)",
                borderRadius: 8,
                fontSize: 12,
              }}
            />
            <Area
              dataKey="lead_s"
              stroke="var(--chart-2)"
              fill="var(--chart-2)"
              fillOpacity={0.15}
              strokeWidth={2}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <p className="text-xs text-muted-foreground">
        Por encima de 0 ibas por delante de {otherName}; por debajo, por detrás.
      </p>
      {ghost.splits.length > 0 && (
        <table className="w-full text-sm tabular-nums">
          <caption className="sr-only">Parciales por kilómetro</caption>
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="py-1 font-normal">Km</th>
              <th className="py-1 font-normal">Tú</th>
              <th className="py-1 font-normal">{otherName}</th>
              <th className="py-1 text-right font-normal">Diferencia</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {ghost.splits.map((s) => {
              const a = mine(s);
              const b = theirs(s);
              const d = a != null && b != null ? a - b : null;
              return (
                <tr key={s.km}>
                  <td className="py-1.5">{s.km}</td>
                  <td className="py-1.5">{formatDuration(a)}</td>
                  <td className="py-1.5">{formatDuration(b)}</td>
                  <td
                    className={
                      "py-1.5 text-right " +
                      (d == null || Math.round(d) === 0
                        ? "text-muted-foreground"
                        : d < 0
                          ? "font-medium"
                          : "text-muted-foreground")
                    }
                  >
                    {d == null
                      ? "—"
                      : Math.round(d) === 0
                        ? "="
                        : `${d < 0 ? "−" : "+"}${Math.abs(Math.round(d))} s`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
