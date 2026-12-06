import { describe, expect, it } from "vitest";

import {
  adminUsersPath,
  ariaSort,
  DEFAULT_USER_SORT,
  parseSortValue,
  sortValue,
  toggleUserSort,
  USER_SORT_CHOICES,
} from "./admin-users";

describe("orden de usuarios del panel de admin", () => {
  it("la misma columna invierte el sentido y otra empieza por lo más reciente", () => {
    const bySeen = toggleUserSort(DEFAULT_USER_SORT, "last_seen");
    expect(bySeen).toEqual({ sort: "last_seen", order: "desc" });
    expect(toggleUserSort(bySeen, "last_seen")).toEqual({
      sort: "last_seen",
      order: "asc",
    });
    expect(
      toggleUserSort({ sort: "last_seen", order: "asc" }, "created"),
    ).toEqual({ sort: "created", order: "desc" });
  });

  it("aria-sort solo en la columna activa", () => {
    const s = { sort: "last_seen", order: "asc" } as const;
    expect(ariaSort(s, "last_seen")).toBe("ascending");
    expect(ariaSort(s, "created")).toBe("none");
    expect(ariaSort(DEFAULT_USER_SORT, "created")).toBe("descending");
  });

  it("las opciones del selector se leen y escriben igual", () => {
    for (const c of USER_SORT_CHOICES)
      expect(sortValue(parseSortValue(c.value))).toBe(c.value);
    expect(parseSortValue("email:asc")).toEqual(DEFAULT_USER_SORT);
    expect(parseSortValue("")).toEqual(DEFAULT_USER_SORT);
  });

  it("la ruta solo lleva el orden si no es el de por defecto", () => {
    expect(adminUsersPath("")).toBe("/api/v1/admin/users?limit=200");
    expect(
      adminUsersPath("ana@x.es", { sort: "last_seen", order: "desc" }),
    ).toBe(
      "/api/v1/admin/users?limit=200&q=ana%40x.es&sort=last_seen&order=desc",
    );
  });
});
