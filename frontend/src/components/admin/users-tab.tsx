"use client";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Ban,
  ChevronDown,
  CircleCheck,
  KeyRound,
  LayoutGrid,
  Lock,
  LogOut,
  Search,
  ShieldCheck,
  ShieldOff,
  Trash2,
  UserCheck,
  UserX,
} from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { CopyLink } from "@/components/admin/copy-link";
import { ErrorState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useAdminModules,
  useAdminSettings,
  useAdminUserAction,
  useAdminUsers,
  useMe,
} from "@/hooks/use-api";
import {
  ariaSort,
  DEFAULT_USER_SORT,
  parseSortValue,
  sortValue,
  toggleUserSort,
  USER_SORT_CHOICES,
  type UserSort,
  type UserSortKey,
} from "@/lib/admin-users";
import { ApiError } from "@/lib/api";
import { formatDate, formatDateTime, formatNumber } from "@/lib/format";
import {
  choiceValue,
  effectiveModule,
  MODULE_INFO,
  type ModuleChoice,
  moduleChoice,
  type ModuleKey,
  overridesSummary,
} from "@/lib/modules";
import { timeAgo } from "@/lib/time-ago";
import { cn } from "@/lib/utils";
import type { AdminUserRow, LinkOut } from "@/types/api";

const errorText = (e: unknown) =>
  e instanceof ApiError ? e.message : "No se pudo completar la operación.";

const STATUS_LABEL = {
  active: "Activo",
  unverified: "Sin confirmar email",
  pending: "Pendiente de aprobar",
  disabled: "Desactivado",
} as const;

const GARMIN_LABEL = {
  ok: "Garmin conectado",
  expired: "Garmin caducado",
  none: "Sin Garmin",
} as const;

function ActionButton({
  icon: Icon,
  children,
  onClick,
  destructive,
  disabled,
}: {
  icon: typeof Ban;
  children: React.ReactNode;
  onClick: () => void;
  destructive?: boolean;
  disabled?: boolean;
}) {
  return (
    <Button
      size="sm"
      variant={destructive ? "ghost" : "outline"}
      className={
        destructive
          ? "min-h-11 text-destructive md:min-h-8"
          : "min-h-11 md:min-h-8"
      }
      onClick={onClick}
      disabled={disabled}
    >
      <Icon aria-hidden /> {children}
    </Button>
  );
}

const CHOICES: { value: ModuleChoice; label: string }[] = [
  { value: "general", label: "General" },
  { value: "on", label: "Sí" },
  { value: "off", label: "No" },
];

/** Módulos de una cuenta: seguir el valor general o fijar activado / desactivado. */
function UserModules({
  u,
  disabled,
  onChange,
}: {
  u: AdminUserRow;
  disabled: boolean;
  onChange: (key: ModuleKey, choice: ModuleChoice) => void;
}) {
  const { data: general } = useAdminModules();
  return (
    <ul className="divide-y rounded-md border bg-muted/30">
      {MODULE_INFO.map(({ key, label }) => {
        const current = moduleChoice(u.modules, key);
        const on = effectiveModule(general, u.modules, key);
        return (
          <li
            key={key}
            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
          >
            <div className="min-w-0">
              <p id={`um-${u.id}-${key}`} className="text-sm font-medium">
                {label}
              </p>
              <p className="text-xs text-muted-foreground">
                {on ? "Activo" : "Apagado"}
                {current === "general" &&
                  general &&
                  ` · valor general (${general[key] ? "sí" : "no"})`}
              </p>
            </div>
            <div
              role="radiogroup"
              aria-labelledby={`um-${u.id}-${key}`}
              className="inline-flex rounded-md border bg-background p-0.5"
            >
              {CHOICES.map((c) => (
                <button
                  key={c.value}
                  type="button"
                  role="radio"
                  aria-checked={current === c.value}
                  disabled={disabled}
                  onClick={() => current !== c.value && onChange(key, c.value)}
                  className={cn(
                    "min-h-11 min-w-11 rounded px-2.5 text-xs font-medium transition-colors disabled:opacity-60 md:min-h-8",
                    current === c.value
                      ? "bg-klyp-navy text-white dark:bg-klyp-accent"
                      : "text-muted-foreground hover:bg-muted",
                  )}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** Último acceso en relativo («hace 3 días»), con la fecha exacta al pasar el ratón. */
function LastSeen({ iso }: { iso: string | null }) {
  if (!iso) return <span className="text-muted-foreground">nunca</span>;
  return (
    <time dateTime={iso} title={formatDateTime(iso)}>
      {timeAgo(iso)}
    </time>
  );
}

function UserBadges({ u, isMe }: { u: AdminUserRow; isMe: boolean }) {
  const summary = overridesSummary(u.modules);
  return (
    <>
      {isMe && <Badge variant="outline">Tú</Badge>}
      {u.is_admin && (
        <Badge>
          <ShieldCheck aria-hidden /> Admin
        </Badge>
      )}
      <Badge
        variant={
          u.status === "active"
            ? "secondary"
            : u.status === "pending"
              ? "default"
              : "destructive"
        }
      >
        {STATUS_LABEL[u.status]}
      </Badge>
      <Badge variant="outline">
        {u.tier === "basic" ? "Básica" : "Completa"}
      </Badge>
      {u.inactivity_warned_at && (
        <Badge variant="destructive">Avisada por inactividad</Badge>
      )}
      {u.locked && (
        <Badge variant="destructive">
          <Lock aria-hidden /> Bloqueado
        </Badge>
      )}
      {summary && (
        <Badge
          variant="outline"
          className="h-auto max-w-full shrink justify-start rounded-lg text-left whitespace-normal"
        >
          {summary}
        </Badge>
      )}
    </>
  );
}

function SyncText({ u }: { u: AdminUserRow }) {
  return (
    <span
      className={u.last_sync?.status === "error" ? "text-destructive" : ""}
      title={u.last_sync?.error ?? undefined}
    >
      Sync{" "}
      {u.last_sync
        ? `${formatDateTime(u.last_sync.at)}${u.last_sync.status === "error" ? " (error)" : ""}`
        : "nunca"}
    </span>
  );
}

function AiText({ u }: { u: AdminUserRow }) {
  return (
    <span>
      IA 30 d: {u.ai_questions_30d} preguntas
      {u.ai_tokens_30d > 0 &&
        ` · ${formatNumber(u.ai_tokens_30d / 1000, 1)} k tokens`}
    </span>
  );
}

/** Botones de gestión de una cuenta, sus módulos y el enlace de contraseña generado. */
function UserActions({
  u,
  isMe,
  emailEnabled,
}: {
  u: AdminUserRow;
  isMe: boolean;
  emailEnabled: boolean;
}) {
  const action = useAdminUserAction();
  const [link, setLink] = useState<LinkOut | null>(null);
  const [showModules, setShowModules] = useState(false);
  const run = (
    path: string,
    ok: string,
    opts: { method?: string; body?: unknown; confirm?: string } = {},
  ) => {
    if (opts.confirm && !window.confirm(opts.confirm)) return;
    action.mutate(
      { path, method: opts.method, body: opts.body },
      {
        onSuccess: (data) => {
          if (path.endsWith("/reset-link")) setLink(data as LinkOut);
          toast.success(ok);
        },
        onError: (err) => toast.error(errorText(err)),
      },
    );
  };

  const resetLink = () => {
    const sendEmail =
      emailEnabled &&
      window.confirm(
        `¿Enviar también el enlace por email a ${u.email}? (Cancelar = solo generarlo para copiarlo)`,
      );
    run(`${u.id}/reset-link`, "Enlace generado.", {
      body: { send_email: sendEmail },
    });
  };

  const remove = () => {
    const typed = window.prompt(
      `Se borrarán la cuenta de ${u.email} y TODOS sus datos. No se puede deshacer.\n\nEscribe su email para confirmar:`,
    );
    if (typed == null) return;
    run(`${u.id}?confirm=${encodeURIComponent(typed)}`, "Usuario borrado.", {
      method: "DELETE",
    });
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {u.status === "pending" ? (
          <>
            <ActionButton
              icon={UserCheck}
              onClick={() => run(`${u.id}/approve`, "Solicitud aprobada.")}
            >
              Aprobar
            </ActionButton>
            <ActionButton
              icon={UserX}
              destructive
              onClick={() =>
                run(`${u.id}/reject`, "Solicitud rechazada.", {
                  confirm: `¿Rechazar la solicitud de ${u.email}? Se borrará.`,
                })
              }
            >
              Rechazar
            </ActionButton>
          </>
        ) : (
          <>
            <ActionButton
              icon={u.is_admin ? ShieldOff : ShieldCheck}
              disabled={action.isPending}
              onClick={() =>
                run(
                  `${u.id}`,
                  u.is_admin
                    ? "Ya no es administrador."
                    : "Ahora es administrador.",
                  {
                    method: "PATCH",
                    body: { is_admin: !u.is_admin },
                    confirm: u.is_admin
                      ? `¿Quitar los permisos de administrador a ${u.email}?`
                      : `¿Hacer administrador a ${u.email}? Podrá gestionar usuarios e invitaciones.`,
                  },
                )
              }
            >
              {u.is_admin ? "Quitar admin" : "Hacer admin"}
            </ActionButton>
            {!isMe && (
              <ActionButton
                icon={u.status === "active" ? Ban : CircleCheck}
                onClick={() =>
                  run(
                    `${u.id}`,
                    u.status === "active"
                      ? "Usuario desactivado."
                      : "Usuario activado.",
                    {
                      method: "PATCH",
                      body: {
                        status: u.status === "active" ? "disabled" : "active",
                      },
                      confirm:
                        u.status === "active"
                          ? `¿Desactivar a ${u.email}? No podrá entrar ni sincronizar hasta que lo actives.`
                          : undefined,
                    },
                  )
                }
              >
                {u.status === "active" ? "Desactivar" : "Activar"}
              </ActionButton>
            )}
            <ActionButton
              icon={ArrowUpDown}
              onClick={() =>
                run(
                  `${u.id}`,
                  u.tier === "basic"
                    ? "Ahora tiene cuenta Completa."
                    : "Ahora tiene cuenta Básica.",
                  {
                    method: "PATCH",
                    body: { tier: u.tier === "basic" ? "full" : "basic" },
                  },
                )
              }
            >
              {u.tier === "basic" ? "Pasar a Completa" : "Pasar a Básica"}
            </ActionButton>
            <ActionButton
              icon={LayoutGrid}
              onClick={() => setShowModules((v) => !v)}
            >
              {showModules ? "Ocultar módulos" : "Módulos"}
            </ActionButton>
            {u.status === "active" && (
              <ActionButton icon={KeyRound} onClick={resetLink}>
                Enlace de contraseña
              </ActionButton>
            )}
            {u.locked && (
              <ActionButton
                icon={Lock}
                onClick={() => run(`${u.id}/unlock`, "Desbloqueado.")}
              >
                Desbloquear
              </ActionButton>
            )}
            <ActionButton
              icon={LogOut}
              onClick={() =>
                run(`${u.id}/logout`, "Sesiones cerradas.", {
                  confirm: `¿Cerrar todas las sesiones de ${u.email}?`,
                })
              }
            >
              Cerrar sesiones
            </ActionButton>
            {!isMe && (
              <ActionButton icon={Trash2} destructive onClick={remove}>
                Borrar
              </ActionButton>
            )}
          </>
        )}
      </div>
      {showModules && u.status !== "pending" && (
        <UserModules
          u={u}
          disabled={action.isPending}
          onChange={(key, choice) =>
            run(
              `${u.id}`,
              `${MODULE_INFO.find((m) => m.key === key)?.label}: ${
                choice === "general"
                  ? "vuelve al valor general"
                  : choice === "on"
                    ? "activado para esta cuenta"
                    : "desactivado para esta cuenta"
              }.`,
              {
                method: "PATCH",
                body: { modules: { [key]: choiceValue(choice) } },
              },
            )
          }
        />
      )}
      {link && (
        <CopyLink
          link={link.link}
          expiresAt={link.expires_at}
          emailed={link.emailed}
          onClose={() => setLink(null)}
        />
      )}
    </div>
  );
}

/** Tarjeta de un usuario (móvil y tablet). */
function UserCard({
  u,
  isMe,
  emailEnabled,
}: {
  u: AdminUserRow;
  isMe: boolean;
  emailEnabled: boolean;
}) {
  return (
    <li className="space-y-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 truncate font-medium">{u.email}</span>
        <UserBadges u={u} isMe={isMe} />
      </div>
      <p className="text-sm">
        <span className="text-muted-foreground">Último acceso: </span>
        <span className="font-medium">
          <LastSeen iso={u.last_seen_at} />
        </span>
      </p>
      <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-muted-foreground sm:grid-cols-3">
        <li>
          <span>Alta {formatDate(u.created_at)}</span>
        </li>
        <li>
          <span className={u.garmin === "expired" ? "text-destructive" : ""}>
            {GARMIN_LABEL[u.garmin]}
          </span>
        </li>
        <li>
          <SyncText u={u} />
        </li>
        <li>
          <span>{formatNumber(u.activities)} actividades</span>
        </li>
        <li className="col-span-2 sm:col-span-1">
          <AiText u={u} />
        </li>
      </ul>
      <UserActions u={u} isMe={isMe} emailEnabled={emailEnabled} />
    </li>
  );
}

/** Cabecera de columna que ordena la lista (el orden lo aplica el servidor). */
function SortHead({
  column,
  sort,
  onSort,
  children,
}: {
  column: UserSortKey;
  sort: UserSort;
  onSort: (s: UserSort) => void;
  children: React.ReactNode;
}) {
  const state = ariaSort(sort, column);
  const Icon =
    state === "ascending"
      ? ArrowUp
      : state === "descending"
        ? ArrowDown
        : ArrowUpDown;
  return (
    <TableHead aria-sort={state}>
      <button
        type="button"
        onClick={() => onSort(toggleUserSort(sort, column))}
        className="inline-flex items-center gap-1 rounded font-medium hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        {children}
        <Icon
          aria-hidden
          className={cn("size-3.5", state === "none" && "opacity-40")}
        />
      </button>
    </TableHead>
  );
}

/** Fila de la tabla (escritorio); «Gestionar» despliega las acciones debajo. */
function UserRow({
  u,
  isMe,
  emailEnabled,
}: {
  u: AdminUserRow;
  isMe: boolean;
  emailEnabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const detailId = `user-actions-${u.id}`;
  return (
    <>
      <TableRow className={cn(open && "border-b-0")}>
        <TableCell className="max-w-72 whitespace-normal">
          <p className="truncate font-medium" title={u.email}>
            {u.email}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <UserBadges u={u} isMe={isMe} />
          </div>
        </TableCell>
        <TableCell className="font-medium">
          <LastSeen iso={u.last_seen_at} />
        </TableCell>
        <TableCell>{formatDate(u.created_at)}</TableCell>
        <TableCell className="text-xs whitespace-normal text-muted-foreground">
          <p className={u.garmin === "expired" ? "text-destructive" : ""}>
            {GARMIN_LABEL[u.garmin]}
          </p>
          <p>
            <SyncText u={u} />
          </p>
        </TableCell>
        <TableCell className="text-right tabular-nums">
          {formatNumber(u.activities)}
        </TableCell>
        <TableCell className="text-right tabular-nums">
          <span
            title={
              u.ai_tokens_30d > 0
                ? `${formatNumber(u.ai_tokens_30d / 1000, 1)} k tokens`
                : undefined
            }
          >
            {u.ai_questions_30d}
          </span>
        </TableCell>
        <TableCell className="text-right">
          <Button
            size="sm"
            variant="ghost"
            aria-expanded={open}
            aria-controls={detailId}
            onClick={() => setOpen((v) => !v)}
          >
            Gestionar
            <ChevronDown
              aria-hidden
              className={cn("transition-transform", open && "rotate-180")}
            />
          </Button>
        </TableCell>
      </TableRow>
      {open && (
        <TableRow id={detailId} className="bg-muted/30 hover:bg-muted/30">
          <TableCell colSpan={7} className="whitespace-normal">
            <UserActions u={u} isMe={isMe} emailEnabled={emailEnabled} />
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

/** Usuarios: buscar, ordenar por alta o último acceso, permisos, estado, sesiones y borrado. */
export function UsersTab() {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<UserSort>(DEFAULT_USER_SORT);
  const { data, isPending, isError, isFetching, refetch } = useAdminUsers(
    query,
    sort,
  );
  const { data: me } = useMe();
  const { data: settings } = useAdminSettings();
  const emailEnabled = !!settings?.email_enabled;

  return (
    <div className="space-y-3">
      <form
        className="flex gap-2"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(q.trim());
        }}
      >
        <label htmlFor="buscar-usuario" className="sr-only">
          Buscar por email
        </label>
        <Input
          id="buscar-usuario"
          type="search"
          placeholder="Buscar por email…"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            if (!e.target.value) setQuery("");
          }}
          className="h-11 md:h-9"
        />
        <Button type="submit" variant="outline" className="min-h-11 md:min-h-9">
          <Search aria-hidden /> Buscar
        </Button>
      </form>
      {isPending ? (
        <Skeleton className="h-40" />
      ) : isError ? (
        <ErrorState
          message="No se pudieron cargar los usuarios."
          onRetry={() => refetch()}
        />
      ) : !data.items.length ? (
        <p className="py-6 text-center text-sm text-muted-foreground">
          No hay usuarios{query ? " con ese email" : ""}.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted-foreground" aria-live="polite">
              {data.total} usuario{data.total === 1 ? "" : "s"}
              {isFetching && " · actualizando…"}
            </p>
            <div className="flex items-center gap-2 text-sm xl:hidden">
              <label htmlFor="orden-usuarios" className="text-muted-foreground">
                Ordenar
              </label>
              <select
                id="orden-usuarios"
                className="h-11 rounded-md border border-input bg-background px-2 md:h-9"
                value={sortValue(sort)}
                onChange={(e) => setSort(parseSortValue(e.target.value))}
              >
                {USER_SORT_CHOICES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <ul className="space-y-2 xl:hidden">
            {data.items.map((u) => (
              <UserCard
                key={u.id}
                u={u}
                isMe={u.id === me?.id}
                emailEnabled={emailEnabled}
              />
            ))}
          </ul>
          <div className="hidden rounded-lg border xl:block">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Usuario</TableHead>
                  <SortHead column="last_seen" sort={sort} onSort={setSort}>
                    Último acceso
                  </SortHead>
                  <SortHead column="created" sort={sort} onSort={setSort}>
                    Alta
                  </SortHead>
                  <TableHead>Garmin y sync</TableHead>
                  <TableHead className="text-right">Actividades</TableHead>
                  <TableHead className="text-right">
                    <abbr title="Preguntas a la IA en los últimos 30 días">
                      IA 30 d
                    </abbr>
                  </TableHead>
                  <TableHead>
                    <span className="sr-only">Acciones</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((u) => (
                  <UserRow
                    key={u.id}
                    u={u}
                    isMe={u.id === me?.id}
                    emailEnabled={emailEnabled}
                  />
                ))}
              </TableBody>
            </Table>
          </div>
        </>
      )}
    </div>
  );
}
