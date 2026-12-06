import type { MorningCheck, MorningDecision, PlanProposal } from "@/types/api";

/** Etiqueta corta de cada decisión del chequeo de la mañana. */
export const DECISION_LABEL: Record<MorningDecision, string> = {
  mantener: "Mantener",
  suavizar: "Suavizar",
  cambiar: "Cambiar",
  descansar: "Descansar",
};

/** ¿Hay algo que enseñar en Hoy? (un chequeo hecho o un test de recalibrado pendiente). */
export function hasMorningContent(check: MorningCheck | undefined): boolean {
  return !!check && (check.decision !== null || isPending(check.test_proposal));
}

export function isPending(p: PlanProposal | null | undefined): boolean {
  return p?.status === "pending";
}

/** Texto tras responder a la propuesta del chequeo (null si sigue pendiente o no hay). */
export function proposalOutcome(p: PlanProposal | null): string | null {
  if (!p || p.status === "pending") return null;
  if (p.status === "accepted")
    return "Hecho: la sesión de hoy ya está cambiada.";
  if (p.status === "rejected") return "Mantienes la sesión prevista.";
  return null;
}

/** Ids de las propuestas que ya enseña la tarjeta (para no repetirlas en los avisos del entrenador). */
export function shownProposalIds(check: MorningCheck | undefined): number[] {
  if (!check) return [];
  return [check.proposal, check.test_proposal]
    .filter((p): p is PlanProposal => isPending(p))
    .map((p) => p.id);
}
