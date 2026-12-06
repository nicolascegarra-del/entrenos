import { describe, expect, it } from "vitest";

import {
  ALIAS_INVITE_SNOOZE_DAYS,
  aliasInviteKey,
  showAliasInvite,
  snoozeUntil,
} from "./alias-invite";

describe("aviso «Crea tu @»", () => {
  const now = new Date("2026-12-06T12:00:00Z");
  const base = { moduleOn: true, hasProfile: false, snoozedUntil: null, now };

  it("sale a quien no tiene @ y desaparece al crearlo", () => {
    expect(showAliasInvite(base)).toBe(true);
    expect(showAliasInvite({ ...base, hasProfile: true })).toBe(false);
  });

  it("no sale con Amigos apagado ni mientras carga o si falla", () => {
    expect(showAliasInvite({ ...base, moduleOn: false })).toBe(false);
    expect(showAliasInvite({ ...base, hasProfile: undefined })).toBe(false);
  });

  it("«Ahora no» lo esconde unos días y luego vuelve", () => {
    const until = snoozeUntil(now);
    expect(new Date(until).getTime() - now.getTime()).toBe(
      ALIAS_INVITE_SNOOZE_DAYS * 86_400_000,
    );
    expect(showAliasInvite({ ...base, snoozedUntil: until })).toBe(false);
    const later = new Date(new Date(until).getTime() + 1000);
    expect(showAliasInvite({ ...base, snoozedUntil: until, now: later })).toBe(
      true,
    );
  });

  it("un valor guardado roto no bloquea el aviso", () => {
    expect(showAliasInvite({ ...base, snoozedUntil: "basura" })).toBe(true);
  });

  it("se pospone por usuario", () => {
    expect(aliasInviteKey(7)).not.toBe(aliasInviteKey(8));
  });
});
