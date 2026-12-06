import { describe, expect, it } from "vitest";

import {
  compareText,
  ghostSeries,
  ghostSummary,
  goalText,
  statusText,
} from "@/lib/challenges";
import type { RouteChallenge } from "@/types/api";

const base: RouteChallenge = {
  id: 1,
  name: "Recta del río",
  sport: "running",
  source: "activity",
  distance_m: 2400,
  mode: "beat_time",
  target_s: 600,
  deadline: "2026-12-13",
  days_left: 3,
  status: "active",
  role: "opponent",
  other: { user_id: 2, display_name: "Ana", handle: "ana" },
  my_best_s: null,
  their_best_s: 600,
  winner: null,
  created_at: "2026-12-06T10:00:00Z",
};

describe("goalText", () => {
  it("cuando eres el retado entonces «Bate» el tiempo", () => {
    expect(goalText(base)).toBe("Bate 10:00");
  });
  it("cuando eres el retador entonces «Defiende tu»", () => {
    expect(goalText({ ...base, role: "challenger" })).toBe("Defiende tu 10:00");
  });
  it("cuando es el más rápido entonces sin tiempo", () => {
    expect(goalText({ ...base, mode: "fastest", target_s: null })).toBe(
      "El más rápido gana",
    );
  });
});

describe("statusText", () => {
  it("cuando activo entonces días que quedan", () => {
    expect(statusText(base)).toBe("Quedan 3 días");
    expect(statusText({ ...base, days_left: 1 })).toBe("Queda 1 día");
    expect(statusText({ ...base, days_left: 0 })).toBe("Último día");
  });
  it("cuando terminado entonces ganador", () => {
    expect(statusText({ ...base, status: "finished", winner: "me" })).toBe(
      "🏆 Has ganado",
    );
    expect(statusText({ ...base, status: "finished", winner: "other" })).toBe(
      "Ha ganado Ana",
    );
  });
  it("cuando pendiente entonces según el papel", () => {
    expect(statusText({ ...base, status: "pending" })).toBe("Te ha retado");
    expect(statusText({ ...base, status: "pending", role: "challenger" })).toBe(
      "Esperando a Ana",
    );
  });
});

describe("compareText", () => {
  it("cuando falta un tiempo entonces null", () => {
    expect(compareText(null, 600)).toBeNull();
  });
  it("cuando eres más rápido o más lento entonces la diferencia", () => {
    expect(compareText(588, 600)).toBe("12 s más rápido");
    expect(compareText(665, 600)).toBe("1:05 más lento");
    expect(compareText(600, 600)).toBe("Empatados");
  });
});

describe("ghostSeries y ghostSummary", () => {
  const ghost = {
    available: true,
    distance_m: 2000,
    splits: [],
    points: [
      { distance_m: 0, gap_s: 0 },
      { distance_m: 1000, gap_s: 15 },
      { distance_m: 2000, gap_s: -20 },
    ],
  };
  it("cuando eres el retado entonces el signo se invierte (positivo = vas delante)", () => {
    expect(ghostSeries(ghost, "opponent").map((p) => p.lead_s)).toEqual([
      -0, -15, 20,
    ]);
    expect(ghostSeries(ghost, "challenger")[1]).toEqual({ km: 1, lead_s: 15 });
  });
  it("cuando remontas entonces lo cuenta", () => {
    const text = ghostSummary(ghostSeries(ghost, "opponent"), "Ana");
    expect(text).toBe(
      "Ana llegó a sacarte 0:15 (km 1); tu mayor ventaja fue de 0:20 (km 2). Acabaste 0:20 por delante.",
    );
  });
});
