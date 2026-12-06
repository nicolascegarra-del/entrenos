/** Orden de la lista de usuarios del panel de administración (lo aplica el servidor). */
export type UserSortKey = "created" | "last_seen";
export type SortOrder = "asc" | "desc";

export interface UserSort {
  sort: UserSortKey;
  order: SortOrder;
}

/** Orden por defecto: pendientes primero y luego por fecha de alta, más recientes antes. */
export const DEFAULT_USER_SORT: UserSort = { sort: "created", order: "desc" };

/** Opciones del selector de orden (móvil); el valor es «columna:sentido». */
export const USER_SORT_CHOICES: { value: string; label: string }[] = [
  { value: "created:desc", label: "Alta más reciente" },
  { value: "created:asc", label: "Alta más antigua" },
  { value: "last_seen:desc", label: "Último acceso más reciente" },
  { value: "last_seen:asc", label: "Último acceso más antiguo" },
];

export const sortValue = (s: UserSort) => `${s.sort}:${s.order}`;

/** «last_seen:asc» → orden; cualquier valor desconocido vuelve al orden por defecto. */
export function parseSortValue(value: string): UserSort {
  const [sort, order] = value.split(":");
  if (
    (sort === "created" || sort === "last_seen") &&
    (order === "asc" || order === "desc")
  )
    return { sort, order };
  return DEFAULT_USER_SORT;
}

/**
 * Pulsar una cabecera: la misma columna invierte el sentido; otra columna empieza
 * por lo más reciente (desc), que es lo que suele buscarse.
 */
export function toggleUserSort(
  current: UserSort,
  column: UserSortKey,
): UserSort {
  if (current.sort === column)
    return { sort: column, order: current.order === "desc" ? "asc" : "desc" };
  return { sort: column, order: "desc" };
}

/** Valor de aria-sort de una cabecera de columna ordenable. */
export function ariaSort(
  current: UserSort,
  column: UserSortKey,
): "ascending" | "descending" | "none" {
  if (current.sort !== column) return "none";
  return current.order === "asc" ? "ascending" : "descending";
}

/** Ruta de la API con búsqueda y orden. */
export function adminUsersPath(
  q: string,
  s: UserSort = DEFAULT_USER_SORT,
): string {
  const params = new URLSearchParams({ limit: "200" });
  if (q) params.set("q", q);
  if (
    s.sort !== DEFAULT_USER_SORT.sort ||
    s.order !== DEFAULT_USER_SORT.order
  ) {
    params.set("sort", s.sort);
    params.set("order", s.order);
  }
  return `/api/v1/admin/users?${params.toString()}`;
}
