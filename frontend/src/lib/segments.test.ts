import { describe, expect, it } from "vitest";

import {
  cumulative,
  diffText,
  entryName,
  gradeText,
  lengthProblem,
  medal,
  monthLabel,
  myRankText,
  percentileText,
  rankText,
  segmentSpeed,
  sliceTrack,
} from "./segments";
import type { SegmentBoardEntry } from "@/types/api";

const entry = (over: Partial<SegmentBoardEntry>): SegmentBoardEntry => ({
  rank: 5,
  elapsed_s: 271,
  month: "2026-11",
  is_me: false,
  person: null,
  alias: "Atleta 4821",
  ...over,
});

describe("puesto y percentil", () => {
  it("cuando hay varias personas, entonces «5º de 132»", () => {
    expect(rankText(5, 132)).toBe("5º de 132");
    expect(rankText(1, 1)).toBe("1º");
    expect(rankText(3, 1500)).toBe(
      "3º de 1500".replace("1500", (1500).toLocaleString("es-ES")),
    );
  });

  it("cuando eres el primero, entonces «El mejor tiempo»; si no, el top", () => {
    expect(percentileText(1, 10, 10)).toBe("El mejor tiempo");
    expect(percentileText(5, 132, 4)).toBe("Top 4 %");
    expect(percentileText(1, 1, 100)).toBeNull();
  });

  it("cuando no participas, entonces «Serías…»", () => {
    expect(myRankText(entry({ is_me: true }), 132, false)).toBe(
      "Serías 5º de 132",
    );
    expect(myRankText(entry({ is_me: true }), 132, true)).toBe("Vas 5º de 132");
    expect(myRankText(null, 3, true)).toMatch(/Aún no/);
  });

  it("medallas solo para el podio", () => {
    expect([1, 2, 3, 4].map(medal)).toEqual(["🥇", "🥈", "🥉", null]);
  });
});

describe("textos", () => {
  it("nombre: tú, tu amigo o el alias", () => {
    expect(entryName(entry({ is_me: true }))).toBe("Tú");
    expect(
      entryName(
        entry({
          alias: null,
          person: { user_id: 2, display_name: "Ana", handle: "ana" },
        }),
      ),
    ).toBe("Ana");
    expect(entryName(entry({}))).toBe("Atleta 4821");
  });

  it("diferencias, meses, pendiente y ritmo", () => {
    expect(diffText(12)).toBe("+0:12");
    expect(diffText(-65)).toBe("−1:05");
    expect(diffText(0.2)).toBe("=");
    expect(monthLabel("2026-11")).toBe("nov 2026");
    expect(gradeText(4.24)).toBe("+4,2 %");
    expect(gradeText(-0.2)).toBe("llano");
    expect(segmentSpeed("running", 1000, 255)).toBe("4:15 /km");
    expect(segmentSpeed("cycling", 1000, 100)).toBe("36 km/h");
  });
});

describe("pista", () => {
  const pts: [number, number][] = [0, 1, 2, 3, 4].map((i) => [
    40 + i * 0.001,
    -3,
  ]);

  it("distancia acumulada y recorte entre dos distancias", () => {
    const cum = cumulative(pts);
    expect(cum[4]).toBeGreaterThan(440);
    expect(cum[4]).toBeLessThan(450);
    expect(sliceTrack(pts, cum, 100, 340)).toHaveLength(3);
  });

  it("longitud entre 200 m y 50 km", () => {
    expect(lengthProblem(0, 150)).toMatch(/al menos/);
    expect(lengthProblem(0, 60_000)).toMatch(/como mucho/);
    expect(lengthProblem(1000, 2000)).toBeNull();
  });
});
