/**
 * Aviso «Crea tu @» de Hoy: invita a quien aún no tiene perfil social a crearlo, para que
 * sus amigos le encuentren al buscar. «Ahora no» lo esconde unos días en este dispositivo.
 */

/**
 * Clave de localStorage con la fecha (ISO) hasta la que el aviso queda escondido; va por
 * usuario para que «Ahora no» de una persona no se lo esconda a otra en el mismo navegador.
 */
export const aliasInviteKey = (userId: number) =>
  `ktrain.alias-invite.snoozed-until.${userId}`;

/** Días que «Ahora no» esconde el aviso. */
export const ALIAS_INVITE_SNOOZE_DAYS = 7;

/** Hasta cuándo esconder el aviso si se pulsa «Ahora no» en `now`. */
export function snoozeUntil(now: Date = new Date()): string {
  return new Date(
    now.getTime() + ALIAS_INVITE_SNOOZE_DAYS * 86_400_000,
  ).toISOString();
}

/**
 * ¿Se muestra el aviso? Solo con Amigos activo, el perfil social ya cargado y sin @
 * (si la consulta falla o carga, no sale), y si no se pospuso o ya pasó el plazo.
 */
export function showAliasInvite({
  moduleOn,
  hasProfile,
  snoozedUntil,
  now = new Date(),
}: {
  moduleOn: boolean;
  hasProfile: boolean | undefined;
  snoozedUntil: string | null;
  now?: Date;
}): boolean {
  if (!moduleOn || hasProfile !== false) return false;
  if (!snoozedUntil) return true;
  const until = new Date(snoozedUntil).getTime();
  return Number.isNaN(until) || until <= now.getTime();
}
