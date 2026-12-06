import { describe, expect, it } from "vitest";

import type { MorningCheck, PlanProposal } from "@/types/api";

import {
  hasMorningContent,
  proposalOutcome,
  shownProposalIds,
} from "./morning-check";

const proposal = (
  id: number,
  status: PlanProposal["status"] = "pending",
): PlanProposal => ({
  id,
  planned_session_id: 10 + id,
  action: "update",
  batch_id: null,
  session_title: "Series 6×1000",
  session_day: "2026-12-06",
  summary: "Series 6×1000: pasa a «Rodaje suave 45'»",
  reason: "Tu HRV está un 18 % por debajo de lo normal.",
  change: {},
  status,
  created_at: "2026-12-06T07:00:00Z",
});

const check = (over: Partial<MorningCheck> = {}): MorningCheck => ({
  day: "2026-12-06",
  decision: null,
  message: null,
  proposal: null,
  test_proposal: null,
  ...over,
});

describe("morning-check", () => {
  it("vacío cuando no hay chequeo ni test pendiente", () => {
    expect(hasMorningContent(undefined)).toBe(false);
    expect(hasMorningContent(check())).toBe(false);
    expect(
      hasMorningContent(check({ test_proposal: proposal(2, "rejected") })),
    ).toBe(false);
  });

  it("se enseña con decisión o con test de recalibrado pendiente", () => {
    expect(hasMorningContent(check({ decision: "mantener" }))).toBe(true);
    expect(hasMorningContent(check({ test_proposal: proposal(2) }))).toBe(true);
  });

  it("explica el resultado tras aceptar o mantener", () => {
    expect(proposalOutcome(proposal(1))).toBeNull();
    expect(proposalOutcome(proposal(1, "accepted"))).toMatch(/cambiada/);
    expect(proposalOutcome(proposal(1, "rejected"))).toMatch(/Mantienes/);
  });

  it("no repite en los avisos lo que ya enseña la tarjeta", () => {
    const c = check({
      decision: "cambiar",
      proposal: proposal(1),
      test_proposal: proposal(2),
    });
    expect(shownProposalIds(c)).toEqual([1, 2]);
    expect(
      shownProposalIds(check({ proposal: proposal(1, "accepted") })),
    ).toEqual([]);
  });
});
