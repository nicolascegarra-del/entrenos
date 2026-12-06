/**
 * «ahora», «hace 12 min», «hace 3 h», «hace 2 días», «hace 3 meses», «hace 1 año»;
 * «nunca» si no hay fecha (estado de la sincronización, último acceso de un usuario).
 */
export function timeAgo(
  iso: string | null | undefined,
  now: Date = new Date(),
): string {
  if (!iso) return "nunca";
  const diff = Math.max(0, now.getTime() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "ahora";
  if (diff < 3600) return `hace ${Math.floor(diff / 60)} min`;
  if (diff < 86400) return `hace ${Math.floor(diff / 3600)} h`;
  const days = Math.floor(diff / 86400);
  if (days < 30) return `hace ${days} ${days === 1 ? "día" : "días"}`;
  if (days < 365) {
    const months = Math.floor(days / 30);
    return `hace ${months} ${months === 1 ? "mes" : "meses"}`;
  }
  const years = Math.floor(days / 365);
  return `hace ${years} ${years === 1 ? "año" : "años"}`;
}
