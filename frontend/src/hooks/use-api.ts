import {
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { ApiError, apiFetch } from "@/lib/api";
import { moduleOn, type ModuleKey, type Modules } from "@/lib/modules";
import type {
  OuraAppSettings,
  OuraAppSettingsInput,
  HealthDay,
  HealthNight,
  OuraStatus,
  DeviceProvider,
  DevicesStatus,
  XiaomiQr,
  RecoverySource,
  RestPeriod,
} from "@/types/api";
import type {
  ActivitySegmentEffort,
  AdminSegment,
  SegmentDetail,
  SegmentItem,
  SegmentLeaderboard,
  SegmentPeriod,
  SegmentPreview,
  SegmentScope,
  SegmentSourceInput,
  SegmentSport,
} from "@/types/api";
import type {
  ActivityVisibility,
  Duel,
  DuelInput,
  DuelLists,
  GroupChallengeDetail,
  GroupChallengeInput,
  GroupChallengeLists,
  MeetupDetail,
  MeetupInput,
  MeetupLists,
  MeetupRsvp,
  WeekSegment,
  ChallengeGhost,
  RouteChallengeDetail,
  RouteChallengeInput,
  RouteChallengeLists,
  FeedPage,
  KudosState,
  Leaderboard,
  LeaderboardMetric,
  LeaderboardPeriod,
  Person,
  PersonRef,
  PublicProfile,
  SocialComment,
  SocialMe,
  SocialProfile,
  SocialProfileInput,
  SocialSport,
  SocialSummary,
} from "@/types/api";
import { patchFeed, toggledKudos, type FeedPages } from "@/lib/social";
import type {
  GeoResult,
  PlannedRouteDetail,
  PlannedRoutePage,
  RoutePlan,
  ActivityReview,
  LatestReview,
  ReviewSettings,
  ImportResult,
  SourcesStatus,
  AppleImport,
  GeoPlace,
  RaceDayPlan,
  CompareResult,
  RouteDetail,
  RouteSummary,
  AchievementsReport,
  AdminSettings,
  AdminSettingsInput,
  EmailSettings,
  EmailSettingsInput,
  AuditRow,
  AuthOptions,
  InvitationCreated,
  SystemStatus,
  UsersPage,
  AiProviderId,
  AiProviderInput,
  AiProviders,
  ConnectState,
  Conversation,
  ConversationBrief,
  InvitationRow,
  Me,
  Profile,
  ProfileInput,
  ActivityDetail,
  ActivityFeedback,
  ActivityPage,
  ActivitySummary,
  DeviceSpan,
  EfficiencyPoint,
  FitnessResponse,
  GarminStatus,
  Gear,
  GearInput,
  InjuryReport,
  NotificationConfig,
  NotificationPrefs,
  GoalReport,
  InsightsResponse,
  PlanPreview,
  TrainingPlanInput,
  TrainingPlanReport,
  PaceCurve,
  ZonesReport,
  ManualTestInput,
  LactateTestInput,
  PerformanceTest,
  TestProtocol,
  ActivityAnalysis,
  CoachMemory,
  CoachSettings,
  PlanProposal,
  MorningCheck,
  WeeklyCheckin,
  MetricDefinition,
  PlannedSession,
  PlannedSessionDetail,
  PlannedSessionInput,
  RaceGoal,
  RaceGoalInput,
  RecordRead,
  SeriesPoint,
  Streams,
  Summary,
  SyncMode,
  SyncSettings,
  TrainingPaces,
  WeekPoint,
} from "@/types/api";

export function useActivities(sport: string | null, q = "") {
  return useInfiniteQuery({
    queryKey: ["activities", sport, q],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "20" });
      if (sport) params.set("sport", sport);
      if (q.trim()) params.set("q", q.trim());
      if (pageParam) params.set("cursor", pageParam);
      return apiFetch<ActivityPage>(`/api/v1/activities?${params}`);
    },
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useSports() {
  return useQuery({
    queryKey: ["sports"],
    queryFn: () => apiFetch<string[]>("/api/v1/activities/sports"),
  });
}

export function useActivity(id: number) {
  return useQuery({
    queryKey: ["activity", id],
    queryFn: () => apiFetch<ActivityDetail>(`/api/v1/activities/${id}`),
  });
}

export function useStreams(id: number, channels: string[], enabled: boolean) {
  return useQuery({
    queryKey: ["streams", id, channels],
    enabled,
    staleTime: Infinity, // las series de una actividad no cambian
    queryFn: () =>
      apiFetch<Streams>(
        `/api/v1/activities/${id}/streams?channels=${channels.join(",")}&max_points=800`,
      ),
  });
}

export function useCatalog() {
  return useQuery({
    queryKey: ["catalog"],
    staleTime: Infinity,
    queryFn: () => apiFetch<MetricDefinition[]>("/api/v1/metrics/catalog"),
  });
}

export function useGarminStatus() {
  return useQuery({
    queryKey: ["garmin-status"],
    queryFn: () => apiFetch<GarminStatus>("/api/v1/garmin/status"),
    // Mientras sincroniza, refresca cada 3 s para mostrar el resultado en cuanto acabe.
    refetchInterval: (query) =>
      query.state.data?.last_run?.status === "running" ? 3000 : false,
  });
}

export function useSyncNow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ queued: boolean }>("/api/v1/garmin/sync", { method: "POST" }),
    onSuccess: async () => {
      // La tarea tarda un instante en crear su SyncRun: espera un poco antes de consultar.
      await new Promise((r) => setTimeout(r, 1500));
      await queryClient.invalidateQueries({ queryKey: ["garmin-status"] });
      await queryClient.invalidateQueries({ queryKey: ["activities"] });
      // La próxima sincronización automática cuenta desde esta.
      await queryClient.invalidateQueries({ queryKey: ["sync-settings"] });
    },
  });
}

// ─── Plan ──────────────────────────────────────────────────────────────────

export function usePlans(dateFrom: string, dateTo: string) {
  return useQuery({
    queryKey: ["plans", dateFrom, dateTo],
    queryFn: () =>
      apiFetch<PlannedSession[]>(
        `/api/v1/plans?date_from=${dateFrom}&date_to=${dateTo}`,
      ),
  });
}

export function useActivitiesInRange(dateFrom: string, dateTo: string) {
  return useQuery({
    queryKey: ["activities-range", dateFrom, dateTo],
    queryFn: () => {
      // Límite de fechas en hora local del navegador, convertido a UTC para la API.
      const from = new Date(`${dateFrom}T00:00:00`).toISOString();
      const to = new Date(`${dateTo}T23:59:59`).toISOString();
      return apiFetch<ActivityPage>(
        `/api/v1/activities?limit=100&date_from=${from}&date_to=${to}`,
      );
    },
  });
}

export function usePlan(id: number) {
  return useQuery({
    queryKey: ["plan", id],
    queryFn: () => apiFetch<PlannedSessionDetail>(`/api/v1/plans/${id}`),
  });
}

export function usePlanCandidates(id: number, enabled: boolean) {
  return useQuery({
    queryKey: ["plan-candidates", id],
    enabled,
    queryFn: () =>
      apiFetch<ActivitySummary[]>(`/api/v1/plans/${id}/candidates`),
  });
}

function useInvalidatePlans() {
  const queryClient = useQueryClient();
  return (detail?: PlannedSessionDetail) => {
    if (detail) queryClient.setQueryData(["plan", detail.id], detail);
    return queryClient.invalidateQueries({ queryKey: ["plans"] });
  };
}

export function useSavePlan(id?: number) {
  const invalidate = useInvalidatePlans();
  return useMutation({
    mutationFn: (body: PlannedSessionInput) =>
      apiFetch<PlannedSessionDetail>(
        id ? `/api/v1/plans/${id}` : "/api/v1/plans",
        {
          method: id ? "PUT" : "POST",
          body: JSON.stringify(body),
        },
      ),
    onSuccess: invalidate,
  });
}

export function useDeletePlan() {
  const invalidate = useInvalidatePlans();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/plans/${id}`, { method: "DELETE" }),
    onSuccess: () => invalidate(),
  });
}

export function useSetMatch(id: number) {
  const invalidate = useInvalidatePlans();
  return useMutation({
    mutationFn: (body: {
      mode: "auto" | "manual";
      activity_id?: number | null;
    }) =>
      apiFetch<PlannedSessionDetail>(`/api/v1/plans/${id}/match`, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });
}

// ─── Progresión ──────────────────────────────────────────────────────────────

export function useFitness(days: number) {
  return useQuery({
    queryKey: ["fitness", days],
    queryFn: () =>
      apiFetch<FitnessResponse>(`/api/v1/progress/fitness?days=${days}`),
  });
}

export function useWeekly(weeks: number) {
  return useQuery({
    queryKey: ["weekly", weeks],
    queryFn: () =>
      apiFetch<WeekPoint[]>(`/api/v1/progress/weekly?weeks=${weeks}`),
  });
}

export function useMetricSeries(key: string, days: number) {
  return useQuery({
    queryKey: ["metric-series", key, days],
    queryFn: () =>
      apiFetch<SeriesPoint[]>(`/api/v1/progress/metric/${key}?days=${days}`),
  });
}

/** Varias series diarias a la vez (gráficos con varias líneas del mismo eje). */
export function useMetricSeriesMany(keys: string[], days: number) {
  return useQueries({
    queries: keys.map((key) => ({
      queryKey: ["metric-series", key, days],
      queryFn: () =>
        apiFetch<SeriesPoint[]>(`/api/v1/progress/metric/${key}?days=${days}`),
    })),
  });
}

export function useEfficiency(days: number) {
  return useQuery({
    queryKey: ["efficiency", days],
    queryFn: () =>
      apiFetch<EfficiencyPoint[]>(`/api/v1/progress/efficiency?days=${days}`),
  });
}

export function useRecords() {
  return useQuery({
    queryKey: ["records"],
    queryFn: () => apiFetch<RecordRead[]>("/api/v1/progress/records"),
  });
}

export function useDevices() {
  return useQuery({
    queryKey: ["devices"],
    staleTime: Infinity,
    queryFn: () => apiFetch<DeviceSpan[]>("/api/v1/devices"),
  });
}

export function useSummary() {
  return useQuery({
    queryKey: ["summary"],
    queryFn: () => apiFetch<Summary>("/api/v1/summary"),
  });
}

// ─── Ajustes ─────────────────────────────────────────────────────────────────

export function useSyncSettings() {
  return useQuery({
    queryKey: ["sync-settings"],
    queryFn: () => apiFetch<SyncSettings>("/api/v1/settings/sync"),
  });
}

export function useSaveSyncSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { mode: SyncMode; interval_min: number }) =>
      apiFetch<SyncSettings>("/api/v1/settings/sync", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["sync-settings"], data),
  });
}

export function usePaceCurve(days: number) {
  return useQuery({
    queryKey: ["pace-curve", days],
    queryFn: () =>
      apiFetch<PaceCurve>(`/api/v1/progress/pace-curve?days=${days}`),
  });
}

export function useZones() {
  return useQuery({
    queryKey: ["zones"],
    queryFn: () => apiFetch<ZonesReport>("/api/v1/progress/zones"),
  });
}

export function useInjuryRisk() {
  return useQuery({
    queryKey: ["injury-risk"],
    queryFn: () => apiFetch<InjuryReport>("/api/v1/progress/injury-risk"),
  });
}

// ─── Material ────────────────────────────────────────────────────────────────

export function useGear() {
  return useQuery({
    queryKey: ["gear"],
    queryFn: () => apiFetch<Gear[]>("/api/v1/gear"),
  });
}

/** Alta (sin id) o edición de unas zapatillas; la API devuelve la lista completa. */
export function useSaveGear() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: number; body: GearInput }) =>
      apiFetch<Gear[]>(id ? `/api/v1/gear/${id}` : "/api/v1/gear", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(["gear"], data);
      queryClient.invalidateQueries({ queryKey: ["injury-risk"] });
      queryClient.invalidateQueries({ queryKey: ["activity"] });
    },
  });
}

export function useDeleteGear() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/gear/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["gear"] });
      queryClient.invalidateQueries({ queryKey: ["injury-risk"] });
    },
  });
}

export function useSetRace(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (isRace: boolean) =>
      apiFetch<{ activity_id: number; is_race: boolean }>(
        `/api/v1/activities/${activityId}/race`,
        { method: "PUT", body: JSON.stringify({ is_race: isRace }) },
      ),
    onSuccess: () => {
      for (const key of [
        "activity",
        "insights",
        "training-paces",
        "zones",
        "goals",
        "goal-report",
        "race-day",
      ])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

export function useSetActivityGear(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (gearId: number | null) =>
      apiFetch<{ activity_id: number; gear_id: number | null }>(
        `/api/v1/activities/${activityId}/gear`,
        { method: "PUT", body: JSON.stringify({ gear_id: gearId }) },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["activity", activityId] });
      queryClient.invalidateQueries({ queryKey: ["gear"] });
    },
  });
}

// ─── Recorridos ──────────────────────────────────────────────────────────────

export function useRoutes() {
  return useQuery({
    queryKey: ["routes"],
    queryFn: () => apiFetch<RouteSummary[]>("/api/v1/routes"),
  });
}

export function useRoute(id: number) {
  return useQuery({
    queryKey: ["routes", id],
    queryFn: () => apiFetch<RouteDetail>(`/api/v1/routes/${id}`),
    enabled: Number.isFinite(id),
  });
}

export function useActivityRoute(activityId: number, enabled = true) {
  return useQuery({
    queryKey: ["routes", "by-activity", activityId],
    queryFn: () =>
      apiFetch<RouteDetail | null>(`/api/v1/routes/by-activity/${activityId}`),
    enabled,
  });
}

export function useCompare(a: number, b: number) {
  return useQuery({
    queryKey: ["compare", a, b],
    queryFn: () =>
      apiFetch<CompareResult>(`/api/v1/routes/compare?a=${a}&b=${b}`),
    enabled: Number.isFinite(a) && Number.isFinite(b) && a !== b,
  });
}

// ─── Otros relojes ───────────────────────────────────────────────────────────

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: () => apiFetch<SourcesStatus>("/api/v1/sources"),
  });
}

/** Última importación del export de Apple Salud; se refresca sola mientras se procesa. */
export function useAppleImport() {
  return useQuery({
    queryKey: ["apple-import"],
    queryFn: () => apiFetch<AppleImport | null>("/api/v1/imports/apple-health"),
    refetchInterval: (query) =>
      ["queued", "processing"].includes(query.state.data?.status ?? "")
        ? 3000
        : false,
  });
}

export function useImportFile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { filename: string; content_b64: string }) =>
      apiFetch<ImportResult>("/api/v1/imports/file", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      for (const key of ["activities", "summary", "insights", "achievements"])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

export function useConnectCoros() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { account: string; password: string }) =>
      apiFetch<SourcesStatus>("/api/v1/sources/coros", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["sources"], data),
  });
}

export function useSyncCoros() {
  return useMutation({
    mutationFn: () =>
      apiFetch<{ queued: boolean }>("/api/v1/sources/coros/sync", {
        method: "POST",
      }),
  });
}

export function useDisconnectCoros() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>("/api/v1/sources/coros", { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sources"] }),
  });
}

export function useIngestToken() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (revoke: boolean) =>
      revoke
        ? apiFetch<void>("/api/v1/sources/health-connect/token", {
            method: "DELETE",
          }).then(() => null)
        : apiFetch<SourcesStatus & { token: string }>(
            "/api/v1/sources/health-connect/token",
            { method: "POST" },
          ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sources"] }),
  });
}

// ─── Logros ──────────────────────────────────────────────────────────────────

export function useAchievements() {
  return useQuery({
    queryKey: ["achievements"],
    queryFn: () => apiFetch<AchievementsReport>("/api/v1/achievements"),
  });
}

export function useSetWeeklyGoal() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sessions: number) =>
      apiFetch<AchievementsReport>("/api/v1/achievements/weekly-goal", {
        method: "PUT",
        body: JSON.stringify({ sessions }),
      }),
    onSuccess: (data) => queryClient.setQueryData(["achievements"], data),
  });
}

// ─── Análisis de entrenos ────────────────────────────────────────────────────

export function useActivityReview(activityId: number) {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["review", activityId],
    enabled: on,
    queryFn: () =>
      apiFetch<ActivityReview | null>(
        `/api/v1/activities/${activityId}/review`,
      ),
    // Mientras la IA escribe, se consulta cada 4 s hasta que esté listo.
    refetchInterval: (query) =>
      query.state.data?.status === "pending" ? 4000 : false,
  });
}

export function useRequestReview(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<ActivityReview>(`/api/v1/activities/${activityId}/review`, {
        method: "POST",
      }),
    onSuccess: (data) => queryClient.setQueryData(["review", activityId], data),
  });
}

export function useLatestReview() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["review", "latest"],
    enabled: on,
    queryFn: () => apiFetch<LatestReview | null>("/api/v1/ai/reviews/latest"),
  });
}

export function useReviewSettings() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["review-settings"],
    enabled: on,
    queryFn: () => apiFetch<ReviewSettings>("/api/v1/ai/review-settings"),
  });
}

export function useSaveReviewSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (
      body: Pick<ReviewSettings, "enabled" | "sports" | "daily_max">,
    ) =>
      apiFetch<ReviewSettings>("/api/v1/ai/review-settings", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["review-settings"], data),
  });
}

// ─── Notificaciones ──────────────────────────────────────────────────────────

export function useNotifications() {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: () => apiFetch<NotificationConfig>("/api/v1/notifications"),
  });
}

function useNotificationsMutation<T>(
  path: string,
  method: "POST" | "PUT" | "DELETE",
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: T) =>
      apiFetch<NotificationConfig>(`/api/v1/notifications${path}`, {
        method,
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["notifications"], data),
  });
}

export const useSaveNotificationPrefs = () =>
  useNotificationsMutation<NotificationPrefs>("/prefs", "PUT");

export const useSubscribePush = () =>
  useNotificationsMutation<{
    endpoint: string;
    keys: { p256dh: string; auth: string };
    user_agent: string;
    timezone: string;
  }>("/subscriptions", "POST");

export const useUnsubscribePush = () =>
  useNotificationsMutation<{ endpoint: string }>(
    "/subscriptions/remove",
    "POST",
  );

export function useRemovePushDevice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/notifications/devices/${id}`, {
        method: "DELETE",
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["notifications"] }),
  });
}

export function useTestPush() {
  return useMutation({
    mutationFn: () =>
      apiFetch<{ sent: number; failed: number }>("/api/v1/notifications/test", {
        method: "POST",
      }),
  });
}

export function useInsights(days: number) {
  return useQuery({
    queryKey: ["insights", days],
    queryFn: () =>
      apiFetch<InsightsResponse>(`/api/v1/progress/insights?days=${days}`),
  });
}

// ─── Sensaciones ─────────────────────────────────────────────────────────────

export function useFeedback(activityId: number) {
  return useQuery({
    queryKey: ["feedback", activityId],
    queryFn: () =>
      apiFetch<ActivityFeedback>(`/api/v1/activities/${activityId}/feedback`),
  });
}

export function useSaveFeedback(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      rpe: number | null;
      feeling: number | null;
      notes: string;
    }) =>
      apiFetch<ActivityFeedback>(`/api/v1/activities/${activityId}/feedback`, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["feedback", activityId], data);
      // El RPE cambia la carga de sesiones sin FC: refresca resumen y progresión.
      await queryClient.invalidateQueries({ queryKey: ["summary"] });
      await queryClient.invalidateQueries({ queryKey: ["fitness"] });
      await queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}

// ─── Objetivos ───────────────────────────────────────────────────────────────

export function useGoals() {
  return useQuery({
    queryKey: ["goals"],
    queryFn: () => apiFetch<RaceGoal[]>("/api/v1/goals"),
  });
}

export function useGoalReport(id: number) {
  return useQuery({
    queryKey: ["goal-report", id],
    queryFn: () => apiFetch<GoalReport>(`/api/v1/goals/${id}/report`),
  });
}

export function useSaveGoal(id?: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: RaceGoalInput) =>
      apiFetch<RaceGoal>(id ? `/api/v1/goals/${id}` : "/api/v1/goals", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["goals"] });
      await queryClient.invalidateQueries({ queryKey: ["goal-report"] });
      await queryClient.invalidateQueries({ queryKey: ["race-day"] });
    },
  });
}

export function useRaceDay(id: number) {
  return useQuery({
    queryKey: ["race-day", id],
    queryFn: () => apiFetch<RaceDayPlan>(`/api/v1/goals/${id}/race-day`),
  });
}

export function useGeocode() {
  return useMutation({
    mutationFn: (q: string) =>
      apiFetch<GeoPlace[]>(`/api/v1/goals/geocode?q=${encodeURIComponent(q)}`),
  });
}

/** Subir (texto del .gpx) o quitar (null) el recorrido de la carrera. */
export function useGoalCourse(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (
      body: { gpx: string; name: string } | null,
    ): Promise<RaceGoal | void> =>
      body
        ? apiFetch<RaceGoal>(`/api/v1/goals/${id}/course`, {
            method: "PUT",
            body: JSON.stringify(body),
          })
        : apiFetch<void>(`/api/v1/goals/${id}/course`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["race-day", id] });
      queryClient.invalidateQueries({ queryKey: ["goal-report", id] });
    },
  });
}

export function useDeleteGoal() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/goals/${id}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["goals"] }),
  });
}

export function useGoalCandidates(id: number, enabled: boolean) {
  return useQuery({
    queryKey: ["goal-candidates", id],
    enabled,
    queryFn: () =>
      apiFetch<
        {
          id: number;
          name: string;
          start_time: string;
          distance_m: number;
          duration_s: number;
        }[]
      >(`/api/v1/goals/${id}/candidates`),
  });
}

export function useGoalResult(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (activityId: number | null): Promise<unknown> =>
      activityId == null
        ? apiFetch<void>(`/api/v1/goals/${id}/result`, { method: "DELETE" })
        : apiFetch<RaceGoal>(`/api/v1/goals/${id}/result`, {
            method: "PUT",
            body: JSON.stringify({ activity_id: activityId }),
          }),
    onSuccess: async () => {
      // La calibración afecta a todos los objetivos y a las predicciones de Progresión.
      await queryClient.invalidateQueries({ queryKey: ["goals"] });
      await queryClient.invalidateQueries({ queryKey: ["goal-report"] });
      await queryClient.invalidateQueries({ queryKey: ["insights"] });
    },
  });
}

export function useTrainingPaces() {
  return useQuery({
    queryKey: ["training-paces"],
    staleTime: 10 * 60_000,
    queryFn: () => apiFetch<TrainingPaces>("/api/v1/training-paces"),
  });
}

// ─── Perfil y cuenta ─────────────────────────────────────────────────────────

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    staleTime: Infinity,
    queryFn: () => apiFetch<Me>("/api/v1/auth/me"),
  });
}

/** Marca la configuración guiada como hecha (u omitida) y actualiza `me` sin recargar. */
export function useFinishOnboarding() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>("/api/v1/auth/me/onboarding", {
        method: "PUT",
        body: JSON.stringify({ done: true }),
      }),
    onSuccess: () =>
      queryClient.setQueryData<Me>(["me"], (old) =>
        old ? { ...old, onboarded: true } : old,
      ),
  });
}

export function useProfile() {
  return useQuery({
    queryKey: ["profile"],
    queryFn: () => apiFetch<Profile>("/api/v1/profile"),
  });
}

export function useSaveProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: ProfileInput) =>
      apiFetch<Profile>("/api/v1/profile", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["profile"], data);
      // La edad y el sexo cambian percentiles, FC máx., ajuste por edad y previsiones.
      for (const key of ["insights", "records", "goal-report", "fitness"]) {
        await queryClient.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

// ─── Conexión con Garmin ─────────────────────────────────────────────────────

export function useStartGarminConnect() {
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      apiFetch<{ connect_id: string }>("/api/v1/garmin/connect", {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

export function useConnectState(connectId: string | null) {
  return useQuery({
    queryKey: ["garmin-connect", connectId],
    enabled: !!connectId,
    queryFn: () =>
      apiFetch<ConnectState>(`/api/v1/garmin/connect/${connectId}`),
    // Consulta cada 2 s mientras el worker hace el login.
    refetchInterval: (query) =>
      ["connected", "error", "needs_mfa"].includes(
        query.state.data?.status ?? "",
      )
        ? false
        : 2000,
  });
}

export function useSendMfaCode(connectId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (code: string) =>
      apiFetch<ConnectState>(`/api/v1/garmin/connect/${connectId}/mfa`, {
        method: "POST",
        body: JSON.stringify({ code }),
      }),
    onSuccess: (data) =>
      queryClient.setQueryData(["garmin-connect", connectId], data),
  });
}

export function useDisconnectGarmin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>("/api/v1/garmin/connection", { method: "DELETE" }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["garmin-status"] }),
  });
}

// ─── Administración ──────────────────────────────────────────────────────────

export function useAdminUsers(q: string) {
  return useQuery({
    queryKey: ["admin-users", q],
    queryFn: () =>
      apiFetch<UsersPage>(
        `/api/v1/admin/users?limit=200${q ? `&q=${encodeURIComponent(q)}` : ""}`,
      ),
  });
}

/** Acción sobre un usuario; refresca la lista y el estado del sistema. */
export function useAdminUserAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      path,
      method = "POST",
      body,
    }: {
      path: string;
      method?: string;
      body?: unknown;
    }) =>
      apiFetch<unknown>(`/api/v1/admin/users/${path}`, {
        method,
        body: body === undefined ? undefined : JSON.stringify(body),
      }),
    onSuccess: async () => {
      // app-modules: si el administrador se cambia sus propios módulos, se ve al momento.
      for (const key of [
        "admin-users",
        "admin-system",
        "admin-audit",
        "app-modules",
      ]) {
        await queryClient.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

export function useAdminInvitations() {
  return useQuery({
    queryKey: ["admin-invitations"],
    queryFn: () => apiFetch<InvitationRow[]>("/api/v1/admin/invitations"),
  });
}

export function useInvitationAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      path = "",
      method = "POST",
      body,
    }: {
      path?: string;
      method?: string;
      body?: unknown;
    }) =>
      apiFetch<InvitationCreated | undefined>(
        `/api/v1/admin/invitations${path}`,
        {
          method,
          body: body === undefined ? undefined : JSON.stringify(body),
        },
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-invitations"] });
      await queryClient.invalidateQueries({ queryKey: ["admin-audit"] });
    },
  });
}

export function useAdminSettings() {
  return useQuery({
    queryKey: ["admin-settings"],
    queryFn: () => apiFetch<AdminSettings>("/api/v1/admin/settings"),
  });
}

export function useSaveAdminSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AdminSettingsInput) =>
      apiFetch<AdminSettings>("/api/v1/admin/settings", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["admin-settings"], data);
      await queryClient.invalidateQueries({ queryKey: ["admin-audit"] });
    },
  });
}

// ─── Módulos de la app ───────────────────────────────────────────────────────

/** Módulos activos para tu cuenta (los decide el administrador). Se refrescan cada minuto como mucho. */
export function useModules() {
  return useQuery({
    queryKey: ["app-modules"],
    staleTime: 60_000,
    queryFn: () => apiFetch<Modules>("/api/v1/app/modules"),
  });
}

/** ¿Está activo el módulo? Mientras carga, como estaba (sin parpadeos). */
export function useModuleOn(key: ModuleKey): boolean {
  const { data } = useModules();
  return moduleOn(data, key);
}

/** Admin → Conexiones: credenciales de la app de Oura (el secreto nunca vuelve). */
export function useAdminOuraApp() {
  return useQuery({
    queryKey: ["admin-oura-app"],
    queryFn: () => apiFetch<OuraAppSettings>("/api/v1/admin/oura"),
  });
}

export function useSaveAdminOuraApp() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: OuraAppSettingsInput) =>
      apiFetch<OuraAppSettings>("/api/v1/admin/oura", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["admin-oura-app"], data);
      await queryClient.invalidateQueries({ queryKey: ["oura-status"] });
    },
  });
}

export function useClearAdminOuraApp() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>("/api/v1/admin/oura", { method: "DELETE" }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-oura-app"] });
      await queryClient.invalidateQueries({ queryKey: ["oura-status"] });
    },
  });
}

/** Valor general de los módulos (Admin → Módulos), sin lo fijado para tu cuenta. */
export function useAdminModules() {
  return useQuery({
    queryKey: ["admin-modules"],
    queryFn: () => apiFetch<Modules>("/api/v1/admin/modules"),
  });
}

export function useSaveModules() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<Modules>) =>
      apiFetch<Modules>("/api/v1/admin/modules", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["admin-modules"], data);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["app-modules"] }),
        queryClient.invalidateQueries({ queryKey: ["admin-audit"] }),
      ]);
    },
  });
}

export function useAdminAudit() {
  return useQuery({
    queryKey: ["admin-audit"],
    queryFn: () => apiFetch<AuditRow[]>("/api/v1/admin/audit?limit=100"),
  });
}

export function useAdminSystem() {
  return useQuery({
    queryKey: ["admin-system"],
    refetchInterval: 60_000,
    queryFn: () => apiFetch<SystemStatus>("/api/v1/admin/system"),
  });
}

export function useEmailSettings() {
  return useQuery({
    queryKey: ["admin-email"],
    queryFn: () => apiFetch<EmailSettings>("/api/v1/admin/email"),
  });
}

export function useSaveEmailSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: EmailSettingsInput) =>
      apiFetch<EmailSettings>("/api/v1/admin/email", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(["admin-email"], data);
      // El correo cambia qué se puede hacer: registro sin invitación, recuperar contraseña…
      for (const key of [
        "admin-settings",
        "admin-system",
        "auth-options",
        "admin-audit",
      ]) {
        await queryClient.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

export function useTestEmail() {
  return useMutation({
    mutationFn: (to: string | null) =>
      apiFetch<{ ok: boolean; message: string }>("/api/v1/admin/email/test", {
        method: "POST",
        body: JSON.stringify({ to }),
      }),
  });
}

/** Opciones públicas del login (modo de registro y si hay correo). */
export function useAuthOptions() {
  return useQuery({
    queryKey: ["auth-options"],
    staleTime: 5 * 60_000,
    queryFn: () => apiFetch<AuthOptions>("/api/v1/auth/options", {}, false),
  });
}

// ─── Asistente IA ────────────────────────────────────────────────────────────

export function useAiProviders() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["ai-providers"],
    enabled: on,
    queryFn: () => apiFetch<AiProviders>("/api/v1/ai/providers"),
  });
}

export function useSaveAiProvider(provider: AiProviderId) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AiProviderInput) =>
      apiFetch<AiProviders>(`/api/v1/ai/providers/${provider}`, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["ai-providers"], data),
  });
}

export function useDeleteAiProvider(provider: AiProviderId) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>(`/api/v1/ai/providers/${provider}`, { method: "DELETE" }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["ai-providers"] }),
  });
}

export function useAiModels(provider: AiProviderId) {
  return useMutation({
    mutationFn: (apiKey: string | null) =>
      apiFetch<{ models: string[]; recommended: string[] }>(
        `/api/v1/ai/providers/${provider}/models`,
        { method: "POST", body: JSON.stringify({ api_key: apiKey }) },
      ),
  });
}

export function useTestAiProvider(provider: AiProviderId) {
  return useMutation({
    mutationFn: () =>
      apiFetch<{ ok: boolean; model: string; models: string[] }>(
        `/api/v1/ai/providers/${provider}/test`,
        { method: "POST" },
      ),
  });
}

export function useConversations() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["conversations"],
    enabled: on,
    queryFn: () => apiFetch<ConversationBrief[]>("/api/v1/chat/conversations"),
  });
}

export function useConversation(id: number | null) {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["conversation", id],
    enabled: id != null && on,
    queryFn: () => apiFetch<Conversation>(`/api/v1/chat/conversations/${id}`),
  });
}

export function useDeleteConversation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/chat/conversations/${id}`, { method: "DELETE" }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

// ─── Planes de entrenamiento automáticos ────────────────────────────────────

export function useActivePlan() {
  return useQuery({
    queryKey: ["training-plan"],
    queryFn: () =>
      apiFetch<TrainingPlanReport | null>("/api/v1/training-plans/active"),
  });
}

export function usePlanPreview() {
  return useMutation({
    mutationFn: (body: TrainingPlanInput) =>
      apiFetch<PlanPreview>("/api/v1/training-plans/preview", {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

/** Tras crear, adaptar o cancelar un plan cambian el calendario y el Resumen. */
async function refreshPlanViews(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  for (const key of ["training-plan", "plans", "summary"]) {
    await queryClient.invalidateQueries({ queryKey: [key] });
  }
}

export function useCreatePlan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: TrainingPlanInput) =>
      apiFetch<TrainingPlanReport>("/api/v1/training-plans", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => refreshPlanViews(queryClient),
  });
}

export function useAdaptPlan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<{
        adjustment: { action: string; reason: string } | null;
        plan: TrainingPlanReport;
      }>(`/api/v1/training-plans/${id}/adapt`, { method: "POST" }),
    onSuccess: () => refreshPlanViews(queryClient),
  });
}

export function useCancelPlan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/training-plans/${id}`, { method: "DELETE" }),
    onSuccess: () => refreshPlanViews(queryClient),
  });
}

// ─── Tests de rendimiento ────────────────────────────────────────────────────

/** Lo que cambia al confirmar o borrar un test: zonas, ritmos e indicadores que usan el umbral. */
const TEST_KEYS = [
  "tests",
  "activity-test",
  "zones",
  "training-paces",
  "summary",
  "insights",
];

function useInvalidateTests() {
  const queryClient = useQueryClient();
  return () => {
    for (const key of TEST_KEYS)
      queryClient.invalidateQueries({ queryKey: [key] });
  };
}

export function useTestProtocols() {
  return useQuery({
    queryKey: ["test-protocols"],
    queryFn: () => apiFetch<TestProtocol[]>("/api/v1/tests/protocols"),
    staleTime: 60 * 60_000,
  });
}

export function useTests() {
  return useQuery({
    queryKey: ["tests"],
    queryFn: () => apiFetch<PerformanceTest[]>("/api/v1/tests"),
  });
}

export function useActivityTest(activityId: number) {
  return useQuery({
    queryKey: ["activity-test", activityId],
    queryFn: () =>
      apiFetch<PerformanceTest | null>(`/api/v1/activities/${activityId}/test`),
  });
}

export function useMarkTest(activityId: number) {
  const invalidate = useInvalidateTests();
  return useMutation({
    mutationFn: (protocol: string) =>
      apiFetch<PerformanceTest>(`/api/v1/activities/${activityId}/test`, {
        method: "POST",
        body: JSON.stringify({ protocol }),
      }),
    onSuccess: invalidate,
  });
}

export function useConfirmTest() {
  const invalidate = useInvalidateTests();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<PerformanceTest>(`/api/v1/tests/${id}/confirm`, {
        method: "POST",
      }),
    onSuccess: invalidate,
  });
}

export function useDeleteTest() {
  const invalidate = useInvalidateTests();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/tests/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
}

export function useCreateManualTest() {
  const invalidate = useInvalidateTests();
  return useMutation({
    mutationFn: (body: ManualTestInput) =>
      apiFetch<PerformanceTest>("/api/v1/tests", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });
}

export function useCreateLactateTest() {
  const invalidate = useInvalidateTests();
  return useMutation({
    mutationFn: (body: LactateTestInput) =>
      apiFetch<PerformanceTest>("/api/v1/tests/lactate", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });
}

export function useTestPrefs() {
  return useQuery({
    queryKey: ["test-prefs"],
    queryFn: () =>
      apiFetch<{ lactate_tests: boolean }>("/api/v1/tests/preferences"),
  });
}

export function useSaveTestPrefs() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { lactate_tests: boolean }) =>
      apiFetch<{ lactate_tests: boolean }>("/api/v1/tests/preferences", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["test-prefs"], data),
  });
}

// ─── Enviar entrenos al reloj ────────────────────────────────────────────────

export interface WorkoutSettings {
  auto: boolean;
  garmin_connected: boolean;
  coros_connected: boolean;
  days: number;
}

export function useWorkoutSettings() {
  const on = useModuleOn("reloj");
  return useQuery({
    queryKey: ["workout-settings"],
    enabled: on,
    queryFn: () => apiFetch<WorkoutSettings>("/api/v1/workouts/settings"),
  });
}

export function useSaveWorkoutSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (auto: boolean) =>
      apiFetch<WorkoutSettings>("/api/v1/workouts/settings", {
        method: "PUT",
        body: JSON.stringify({ auto }),
      }),
    onSuccess: (data) => queryClient.setQueryData(["workout-settings"], data),
  });
}

/** Enviar (o quitar) una sesión de Garmin Connect. */
export function useGarminWorkout(planId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (remove: boolean) =>
      apiFetch<{ garmin_status: string; garmin_error: string }>(
        `/api/v1/plans/${planId}/garmin`,
        { method: remove ? "DELETE" : "POST" },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plan", planId] });
      queryClient.invalidateQueries({ queryKey: ["plans"] });
    },
  });
}

export function useSendUpcoming() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ sent: number; unchanged: number; error: number }>(
        "/api/v1/workouts/send-upcoming",
        { method: "POST" },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plans"] });
      queryClient.invalidateQueries({ queryKey: ["plan"] });
    },
  });
}

/** Enviar (o actualizar) una sesión en el calendario de COROS. */
export function useCorosWorkout(planId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ coros_status: string; coros_error: string }>(
        `/api/v1/plans/${planId}/coros`,
        { method: "POST" },
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plan", planId] });
      queryClient.invalidateQueries({ queryKey: ["plans"] });
    },
  });
}

export function useSyncCorosOfficial() {
  return useMutation({
    mutationFn: () =>
      apiFetch<{ queued: boolean }>("/api/v1/sources/coros-official/sync", {
        method: "POST",
      }),
  });
}

export function useActivityAnalysis(activityId: number) {
  return useQuery({
    queryKey: ["activity-analysis", activityId],
    queryFn: () =>
      apiFetch<ActivityAnalysis>(`/api/v1/activities/${activityId}/analysis`),
  });
}

/** Borrar una o varias actividades (no vuelven con la sincronización). */
export function useDeleteActivities() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) =>
      apiFetch<{ deleted: number }>("/api/v1/activities/delete", {
        method: "POST",
        body: JSON.stringify({ ids }),
      }),
    onSuccess: () => {
      for (const key of [
        "activities",
        "summary",
        "insights",
        "achievements",
        "plans",
        "zones",
        "fitness",
      ])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

// ─── Entrenador IA ───────────────────────────────────────────────────────────

export function useCoachSettings() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["coach-settings"],
    enabled: on,
    queryFn: () => apiFetch<CoachSettings>("/api/v1/coach/settings"),
  });
}

export function useSaveCoachSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { health_consent?: boolean; weekly_review?: boolean }) =>
      apiFetch<CoachSettings>("/api/v1/coach/settings", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(["coach-settings"], data);
      queryClient.invalidateQueries({ queryKey: ["coach-memories"] });
    },
  });
}

export function useCoachMemories() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["coach-memories"],
    enabled: on,
    queryFn: () => apiFetch<CoachMemory[]>("/api/v1/coach/memories"),
  });
}

/** Añadir (sin id), corregir (con id) o borrar (remove) un dato de la ficha. */
export function useSaveCoachMemory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (m: {
      id?: number;
      category?: string;
      content?: string;
      remove?: boolean;
    }): Promise<void> => {
      if (m.remove) {
        await apiFetch<void>(`/api/v1/coach/memories/${m.id}`, {
          method: "DELETE",
        });
        return;
      }
      await apiFetch<CoachMemory>(
        m.id ? `/api/v1/coach/memories/${m.id}` : "/api/v1/coach/memories",
        {
          method: m.id ? "PUT" : "POST",
          body: JSON.stringify({ category: m.category, content: m.content }),
        },
      );
    },
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["coach-memories"] }),
  });
}

export function useCheckin() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["coach-checkin"],
    enabled: on,
    queryFn: () => apiFetch<WeeklyCheckin | null>("/api/v1/coach/checkin"),
    refetchInterval: (query) =>
      query.state.data?.status === "processing" ? 2500 : false,
  });
}

export function useOpenCheckin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<WeeklyCheckin>("/api/v1/coach/checkin", { method: "POST" }),
    onSuccess: (data) => queryClient.setQueryData(["coach-checkin"], data),
  });
}

export function useAnswerCheckin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; answers: Record<string, number | string> }) =>
      apiFetch<WeeklyCheckin>(`/api/v1/coach/checkin/${v.id}/answers`, {
        method: "POST",
        body: JSON.stringify(v.answers),
      }),
    onSuccess: (data) => queryClient.setQueryData(["coach-checkin"], data),
  });
}

export function useProposals() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["coach-proposals"],
    enabled: on,
    queryFn: () => apiFetch<PlanProposal[]>("/api/v1/coach/proposals"),
  });
}

/** ¿El entrenador tiene algo pendiente (revisión semanal o propuesta)? Para el punto de aviso del menú. */
export function useCoachBadge(): boolean {
  const ia = useModuleOn("ia");
  const { data: ai } = useAiProviders();
  const hasAi = !!ai?.providers.some((p) => p.configured && p.enabled);
  const { data: checkin } = useCheckin();
  const { data: proposals } = useProposals();
  return ia && hasAi && (checkin?.status === "pending" || !!proposals?.length);
}

export function useDecideProposal() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; accept: boolean }) =>
      apiFetch<PlanProposal>(
        `/api/v1/coach/proposals/${v.id}/${v.accept ? "accept" : "reject"}`,
        { method: "POST" },
      ),
    onSuccess: () => {
      for (const key of ["coach-proposals", "coach-morning", "plans", "plan"])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

/** Chequeo de la mañana de hoy (decisión del entrenador y su propuesta). */
export function useMorningCheck() {
  const on = useModuleOn("ia");
  return useQuery({
    queryKey: ["coach-morning"],
    enabled: on,
    queryFn: () => apiFetch<MorningCheck>("/api/v1/coach/morning-check"),
  });
}

/** Aceptar (aplica el cambio) o mantener (rechaza la propuesta) en el chequeo de la mañana. */
export function useDecideMorning() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (action: "accept" | "keep") =>
      apiFetch<MorningCheck>(`/api/v1/coach/morning-check/${action}`, {
        method: "POST",
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(["coach-morning"], data);
      for (const key of ["coach-proposals", "plans", "plan", "summary"])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

/** Aceptar o rechazar de una vez todas las propuestas pendientes de un lote. */
export function useDecideBatch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (v: { batch: string; accept: boolean }) =>
      apiFetch<PlanProposal[]>(
        `/api/v1/coach/proposals/batch/${encodeURIComponent(v.batch)}/${v.accept ? "accept" : "reject"}`,
        { method: "POST" },
      ),
    onSuccess: () => {
      for (const key of ["coach-proposals", "plans", "plan"])
        queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

// ─── Rutas planificadas ──────────────────────────────────────────────────────

export interface RoutePointsInput {
  mode: string;
  points: { lat: number; lon: number }[];
}

/** Calcular una ruta sin guardarla (el editor la recalcula al mover los puntos). */
export function usePlanRoute() {
  return useMutation({
    mutationFn: (body: RoutePointsInput) =>
      apiFetch<RoutePlan>("/api/v1/planned-routes/plan", {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

export function usePlannedRoutes() {
  const on = useModuleOn("rutas");
  return useQuery({
    queryKey: ["planned-routes"],
    enabled: on,
    queryFn: () =>
      apiFetch<PlannedRoutePage>("/api/v1/planned-routes?limit=100"),
  });
}

export function usePlannedRoute(id: number | null) {
  const on = useModuleOn("rutas");
  return useQuery({
    queryKey: ["planned-route", id],
    enabled: id != null && on,
    queryFn: () => apiFetch<PlannedRouteDetail>(`/api/v1/planned-routes/${id}`),
  });
}

export function useSaveRoute() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: RoutePointsInput & { id?: number; name: string }) =>
      apiFetch<PlannedRouteDetail>(
        id ? `/api/v1/planned-routes/${id}` : "/api/v1/planned-routes",
        { method: id ? "PUT" : "POST", body: JSON.stringify(body) },
      ),
    onSuccess: (route) => {
      queryClient.setQueryData(["planned-route", route.id], route);
      void queryClient.invalidateQueries({ queryKey: ["planned-routes"] });
    },
  });
}

export function useDeleteRoute() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<void>(`/api/v1/planned-routes/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["planned-routes"] });
      void queryClient.invalidateQueries({ queryKey: ["plans"] });
    },
  });
}

/** Asociar (o quitar) la ruta de una sesión del plan. */
export function useSetSessionRoute() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      planId,
      routeId,
    }: {
      planId: number;
      routeId: number | null;
    }) =>
      apiFetch<{ planned_route_id: number | null }>(
        `/api/v1/plans/${planId}/route`,
        {
          method: "PUT",
          body: JSON.stringify({ planned_route_id: routeId }),
        },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["plans"] });
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
      void queryClient.invalidateQueries({ queryKey: ["planned-route"] });
    },
  });
}

export function geocodePlace(q: string) {
  return apiFetch<GeoResult[]>(
    `/api/v1/planned-routes/geocode?q=${encodeURIComponent(q)}`,
  );
}

/** Valorar una respuesta del entrenador (1 útil, -1 no útil, 0 quitar). */
export function useMessageFeedback() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, value }: { id: number; value: -1 | 0 | 1 }) =>
      apiFetch<{ feedback: number | null }>(
        `/api/v1/chat/messages/${id}/feedback`,
        {
          method: "PUT",
          body: JSON.stringify({ value }),
        },
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["conversation"] }),
  });
}

// ─── Oura Ring ───────────────────────────────────────────────────────────────
// Sin dependencias del modo entrenador (sujeto) ni del sistema de módulos salvo `useOuraEnabled`,
// para poder llevarlo tal cual a ramas que no los tienen.

/**
 * ¿Se ofrece Oura en la interfaz? Único sitio que mira el módulo `oura`; en una rama sin módulos
 * basta con devolver `true` (la tarjeta ya enseña «pendiente de configurar» sin credenciales).
 */
export function useOuraEnabled(): boolean {
  return useModuleOn("oura");
}

/** Estado de la conexión con Oura; se refresca solo mientras importa el histórico. */
export function useOuraStatus(enabled = true) {
  return useQuery({
    queryKey: ["oura-status"],
    enabled,
    retry: 1,
    queryFn: () => apiFetch<OuraStatus>("/api/v1/sources/oura"),
    refetchInterval: (q) =>
      q.state.data?.history.status === "running" ? 5000 : false,
  });
}

/** Lo que cambia al tocar Oura: su estado y todo lo de salud que se pinta con sus datos. */
function invalidateOura(queryClient: ReturnType<typeof useQueryClient>) {
  for (const key of [
    "oura-status",
    "sources",
    "health-night",
    "health-day",
    "rest-periods",
    "metric-series",
    "summary",
  ])
    void queryClient.invalidateQueries({ queryKey: [key] });
}

/** URL de autorización de Oura (el navegador se va a la web de Oura). */
export function ouraConnectUrl() {
  return apiFetch<{ url: string }>("/api/v1/sources/oura/connect");
}

export function useSyncOura() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ queued: boolean }>("/api/v1/sources/oura/sync", {
        method: "POST",
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["oura-status"] }),
  });
}

/** Desconectar Oura; con `purge` borra también los datos que trajo. */
export function useDisconnectOura() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (purge: boolean) =>
      apiFetch<void>(`/api/v1/sources/oura?purge=${purge}`, {
        method: "DELETE",
      }),
    onSuccess: () => invalidateOura(queryClient),
  });
}

export function useSetRecoverySource() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (source: RecoverySource) =>
      apiFetch<{ recovery_source: RecoverySource }>(
        "/api/v1/settings/recovery-source",
        { method: "PUT", body: JSON.stringify({ source }) },
      ),
    onSuccess: () => invalidateOura(queryClient),
  });
}

/** Un 404 de salud es «sin datos de ese día», no un error. */
async function orNull<T>(p: Promise<T>): Promise<T | null> {
  try {
    return await p;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

/** La noche que termina el día `day` (YYYY-MM-DD). */
export function useHealthNight(day: string, enabled = true) {
  return useQuery({
    queryKey: ["health-night", day],
    enabled,
    queryFn: () => orNull(apiFetch<HealthNight>(`/api/v1/health/night/${day}`)),
  });
}

export function useHealthDay(day: string, enabled = true) {
  return useQuery({
    queryKey: ["health-day", day],
    enabled,
    queryFn: () => orNull(apiFetch<HealthDay>(`/api/v1/health/day/${day}`)),
  });
}

/** Periodos de modo descanso que tocan el rango (ambos días incluidos). */
export function useRestPeriods(from: string, to: string, enabled = true) {
  return useQuery({
    queryKey: ["rest-periods", from, to],
    enabled,
    retry: 1,
    staleTime: 5 * 60_000,
    queryFn: () =>
      apiFetch<RestPeriod[]>(
        `/api/v1/health/rest-periods?date_from=${from}&date_to=${to}`,
      ),
  });
}

/** Suunto, Amazfit y Xiaomi; se refresca solo mientras un QR de Xiaomi espera a aprobarse. */
export function useBrandAccounts() {
  return useQuery({
    queryKey: ["brand-accounts"],
    retry: 1,
    queryFn: () => apiFetch<DevicesStatus>("/api/v1/sources/devices"),
    refetchInterval: (q) =>
      q.state.data?.connections.some((c) => c.status === "pending")
        ? 3000
        : false,
  });
}

/** Conectar Suunto o Amazfit con email y contraseña (no se guarda). */
export function useConnectDevice(provider: "suunto" | "zepp") {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { account: string; password: string }) =>
      apiFetch<DevicesStatus>(`/api/v1/sources/devices/${provider}`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => queryClient.setQueryData(["brand-accounts"], data),
  });
}

/** Pide el QR de Xiaomi; la conexión queda pendiente hasta que se aprueba en el móvil. */
export function useXiaomiQr() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (region: string) =>
      apiFetch<XiaomiQr>("/api/v1/sources/devices/xiaomi/qr", {
        method: "POST",
        body: JSON.stringify({ region }),
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["brand-accounts"] }),
  });
}

/** Samsung: empieza el inicio de sesión en su web (devuelve la página a abrir). */
export function useSamsungStart() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ login_url: string }>("/api/v1/sources/devices/samsung/start", {
        method: "POST",
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["brand-accounts"] }),
  });
}

/** Samsung: termina el inicio de sesión con el enlace «ms-app://…» copiado. */
export function useSamsungFinish() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (redirect: string) =>
      apiFetch<DevicesStatus>("/api/v1/sources/devices/samsung/finish", {
        method: "POST",
        body: JSON.stringify({ redirect }),
      }),
    onSuccess: (data) => queryClient.setQueryData(["brand-accounts"], data),
  });
}

export function useSyncDevice(provider: DeviceProvider) {
  return useMutation({
    mutationFn: () =>
      apiFetch<{ queued: boolean }>(
        `/api/v1/sources/devices/${provider}/sync`,
        { method: "POST" },
      ),
  });
}

export function useDisconnectDevice(provider: DeviceProvider) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<void>(`/api/v1/sources/devices/${provider}`, {
        method: "DELETE",
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["brand-accounts"] }),
  });
}

// ─── Parte social (Amigos) ───────────────────────────────────────────────────

const SOCIAL = "/api/v1/social";

/** Vuelve a pedir todo lo social (feed, personas, clasificación…) tras seguir, bloquear, etc. */
function invalidateSocial(queryClient: ReturnType<typeof useQueryClient>) {
  return queryClient.invalidateQueries({
    predicate: (q) => String(q.queryKey[0]).startsWith("social-"),
  });
}

/** Tu perfil social y contadores; `profile` null = aún no te has dado de alta. */
export function useSocialMe(enabled = true) {
  return useQuery({
    queryKey: ["social-me"],
    enabled,
    queryFn: () => apiFetch<SocialMe>(`${SOCIAL}/me`),
  });
}

/** Crea o edita tu perfil social (409 `HANDLE_TAKEN` si el @ ya existe). */
export function useSaveSocialProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SocialProfileInput) =>
      apiFetch<SocialProfile>(`${SOCIAL}/me`, {
        method: "PUT",
        body: JSON.stringify(input),
      }),
    onSuccess: (profile) => {
      queryClient.setQueryData<SocialMe>(["social-me"], (old) => ({
        counts: old?.counts ?? {
          followers: 0,
          following: 0,
          pending_requests: 0,
        },
        profile,
      }));
      invalidateSocial(queryClient);
    },
  });
}

export function usePeopleSearch(q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: ["social-search", term],
    enabled: term.length >= 2,
    queryFn: () =>
      apiFetch<Person[]>(
        `${SOCIAL}/users/search?${new URLSearchParams({ q: term })}`,
      ),
  });
}

export function useSocialUser(handle: string) {
  return useQuery({
    queryKey: ["social-user", handle],
    enabled: !!handle,
    queryFn: () =>
      apiFetch<PublicProfile>(`${SOCIAL}/users/${encodeURIComponent(handle)}`),
  });
}

/** Mutación social simple que, al acabar, refresca todo lo social. */
function useSocialAction<TVars, TOut = void>(
  fn: (vars: TVars) => Promise<TOut>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => invalidateSocial(queryClient),
  });
}

export const useFollow = () =>
  useSocialAction((userId: number) =>
    apiFetch<{ status: "pending" | "accepted" }>(`${SOCIAL}/follow/${userId}`, {
      method: "POST",
    }),
  );

/** Dejar de seguir o cancelar una solicitud pendiente. */
export const useUnfollow = () =>
  useSocialAction((userId: number) =>
    apiFetch<void>(`${SOCIAL}/follow/${userId}`, { method: "DELETE" }),
  );

export function useFollowRequests(enabled = true) {
  return useQuery({
    queryKey: ["social-requests"],
    enabled,
    queryFn: () => apiFetch<Person[]>(`${SOCIAL}/requests`),
  });
}

export const useAnswerRequest = () =>
  useSocialAction(({ userId, accept }: { userId: number; accept: boolean }) =>
    apiFetch<void>(
      `${SOCIAL}/requests/${userId}/${accept ? "accept" : "reject"}`,
      { method: "POST" },
    ),
  );

export function useFollowers(enabled = true) {
  return useQuery({
    queryKey: ["social-followers"],
    enabled,
    queryFn: () => apiFetch<Person[]>(`${SOCIAL}/followers`),
  });
}

export function useFollowing(enabled = true) {
  return useQuery({
    queryKey: ["social-following"],
    enabled,
    queryFn: () => apiFetch<Person[]>(`${SOCIAL}/following`),
  });
}

export const useRemoveFollower = () =>
  useSocialAction((userId: number) =>
    apiFetch<void>(`${SOCIAL}/followers/${userId}`, { method: "DELETE" }),
  );

export const useBlock = () =>
  useSocialAction(({ userId, block }: { userId: number; block: boolean }) =>
    apiFetch<void>(`${SOCIAL}/block/${userId}`, {
      method: block ? "POST" : "DELETE",
    }),
  );

export function useBlocked(enabled = true) {
  return useQuery({
    queryKey: ["social-blocked"],
    enabled,
    queryFn: () => apiFetch<Person[]>(`${SOCIAL}/blocked`),
  });
}

/** Feed paginado por fecha (`before`), con scroll infinito. */
export function useSocialFeed(enabled = true) {
  return useInfiniteQuery({
    queryKey: ["social-feed"],
    enabled,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "20" });
      if (pageParam) params.set("before", pageParam);
      return apiFetch<FeedPage>(`${SOCIAL}/feed?${params}`);
    },
    getNextPageParam: (last) => last.next_before,
  });
}

/** Aplica un cambio a una actividad allí donde salga en caché: feed y perfiles públicos. */
function patchActivityEverywhere(
  queryClient: ReturnType<typeof useQueryClient>,
  activityId: number,
  patch: Parameters<typeof patchFeed>[2],
) {
  queryClient.setQueriesData<FeedPages>({ queryKey: ["social-feed"] }, (d) =>
    patchFeed(d, activityId, patch),
  );
  queryClient.setQueriesData<PublicProfile>(
    { queryKey: ["social-user"] },
    (d) =>
      d && {
        ...d,
        recent: d.recent.map((i) =>
          i.activity_id === activityId ? { ...i, ...patch(i) } : i,
        ),
      },
  );
}

/** 👏 con actualización optimista: se ve al momento y se deshace si la API falla. */
export function useToggleKudos() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, give }: { id: number; give: boolean }) =>
      apiFetch<KudosState>(`${SOCIAL}/activities/${id}/kudos`, {
        method: give ? "POST" : "DELETE",
      }),
    onMutate: async ({ id }) => {
      await queryClient.cancelQueries({ queryKey: ["social-feed"] });
      patchActivityEverywhere(queryClient, id, toggledKudos);
    },
    onError: (_e, { id }) =>
      // Deshacer: alternar otra vez devuelve el estado de antes.
      patchActivityEverywhere(queryClient, id, toggledKudos),
    onSuccess: (state, { id }) => {
      patchActivityEverywhere(queryClient, id, () => state);
      queryClient.invalidateQueries({ queryKey: ["social-kudos", id] });
    },
  });
}

export function useKudosList(activityId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["social-kudos", activityId],
    enabled,
    queryFn: () =>
      apiFetch<PersonRef[]>(`${SOCIAL}/activities/${activityId}/kudos`),
  });
}

export function useComments(activityId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["social-comments", activityId],
    enabled,
    queryFn: () =>
      apiFetch<SocialComment[]>(`${SOCIAL}/activities/${activityId}/comments`),
  });
}

export function useAddComment(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) =>
      apiFetch<SocialComment>(`${SOCIAL}/activities/${activityId}/comments`, {
        method: "POST",
        body: JSON.stringify({ body }),
      }),
    onSuccess: (comment) => {
      queryClient.setQueryData<SocialComment[]>(
        ["social-comments", activityId],
        (old) => [...(old ?? []), comment],
      );
      patchActivityEverywhere(queryClient, activityId, (i) => ({
        comments_count: i.comments_count + 1,
      }));
    },
  });
}

export function useDeleteComment(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (commentId: number) =>
      apiFetch<void>(`${SOCIAL}/comments/${commentId}`, { method: "DELETE" }),
    onSuccess: (_r, commentId) => {
      queryClient.setQueryData<SocialComment[]>(
        ["social-comments", activityId],
        (old) => old?.filter((c) => c.id !== commentId),
      );
      patchActivityEverywhere(queryClient, activityId, (i) => ({
        comments_count: Math.max(0, i.comments_count - 1),
      }));
    },
  });
}

/** «Visible para seguidores» o «Solo yo» en una actividad tuya. */
export function useSetActivityVisibility(activityId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (visibility: ActivityVisibility) =>
      apiFetch<{ visibility: ActivityVisibility }>(
        `/api/v1/activities/${activityId}/visibility`,
        { method: "PUT", body: JSON.stringify({ visibility }) },
      ),
    onSuccess: ({ visibility }) => {
      patchActivityEverywhere(queryClient, activityId, () => ({ visibility }));
      queryClient.setQueryData<ActivityDetail>(
        ["activity", activityId],
        (old) => old && { ...old, visibility },
      );
      queryClient.invalidateQueries({ queryKey: ["social-leaderboard"] });
    },
  });
}

export function useLeaderboard(
  period: LeaderboardPeriod,
  metric: LeaderboardMetric,
  sport: SocialSport,
) {
  return useQuery({
    queryKey: ["social-leaderboard", period, metric, sport],
    queryFn: () =>
      apiFetch<Leaderboard>(
        `${SOCIAL}/leaderboard?${new URLSearchParams({ period, metric, sport })}`,
      ),
  });
}

export function useDuels(enabled = true) {
  return useQuery({
    queryKey: ["social-duels"],
    enabled,
    queryFn: () => apiFetch<DuelLists>(`${SOCIAL}/duels`),
  });
}

export const useCreateDuel = () =>
  useSocialAction((input: DuelInput) =>
    apiFetch<Duel>(`${SOCIAL}/duels`, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );

export const useDuelAction = () =>
  useSocialAction(
    ({ id, action }: { id: number; action: "accept" | "decline" | "cancel" }) =>
      apiFetch<Duel>(`${SOCIAL}/duels/${id}/${action}`, { method: "POST" }),
  );

/** Tu tramo de la semana (null si no hay tramos cerca de donde entrenas). */
export function useWeekSegment(enabled: boolean) {
  return useQuery({
    queryKey: ["social-week-segment"],
    enabled,
    staleTime: 5 * 60_000,
    queryFn: () => apiFetch<WeekSegment | null>("/api/v1/segments/week"),
  });
}

// ─── Quedadas y retos de grupo ───────────────────────────────────────────────

export function useMeetups(enabled = true) {
  return useQuery({
    queryKey: ["social-meetups"],
    enabled,
    queryFn: () => apiFetch<MeetupLists>(`${SOCIAL}/meetups`),
  });
}

export function useMeetup(id: number | null) {
  return useQuery({
    queryKey: ["social-meetup", id],
    enabled: id != null,
    queryFn: () => apiFetch<MeetupDetail>(`${SOCIAL}/meetups/${id}`),
  });
}

export const useCreateMeetup = () =>
  useSocialAction((input: MeetupInput) =>
    apiFetch<MeetupDetail>(`${SOCIAL}/meetups`, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );

export const useMeetupRsvp = () =>
  useSocialAction(({ id, status }: { id: number; status: MeetupRsvp }) =>
    apiFetch<MeetupDetail>(`${SOCIAL}/meetups/${id}/rsvp`, {
      method: "POST",
      body: JSON.stringify({ status }),
    }),
  );

export const useCancelMeetup = () =>
  useSocialAction((id: number) =>
    apiFetch<MeetupDetail>(`${SOCIAL}/meetups/${id}/cancel`, {
      method: "POST",
    }),
  );

export function useGroupChallenges(enabled = true) {
  return useQuery({
    queryKey: ["social-group-challenges"],
    enabled,
    queryFn: () => apiFetch<GroupChallengeLists>(`${SOCIAL}/group-challenges`),
  });
}

export function useGroupChallenge(id: number | null) {
  return useQuery({
    queryKey: ["social-group-challenge", id],
    enabled: id != null,
    queryFn: () =>
      apiFetch<GroupChallengeDetail>(`${SOCIAL}/group-challenges/${id}`),
  });
}

export const useCreateGroupChallenge = () =>
  useSocialAction((input: GroupChallengeInput) =>
    apiFetch<GroupChallengeDetail>(`${SOCIAL}/group-challenges`, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );

export const useGroupChallengeAction = () =>
  useSocialAction(
    ({
      id,
      action,
    }: {
      id: number;
      action: "join" | "decline" | "leave" | "cancel";
    }) =>
      apiFetch<GroupChallengeDetail>(
        `${SOCIAL}/group-challenges/${id}/${action}`,
        { method: "POST" },
      ),
  );

// ─── Retos con recorrido ─────────────────────────────────────────────────────

const CHALLENGES = `${SOCIAL}/challenges`;

export function useRouteChallenges(enabled = true) {
  return useQuery({
    queryKey: ["social-route-challenges"],
    enabled,
    queryFn: () => apiFetch<RouteChallengeLists>(CHALLENGES),
  });
}

export function useRouteChallenge(id: number | null) {
  return useQuery({
    queryKey: ["social-route-challenge", id],
    enabled: id != null,
    queryFn: () => apiFetch<RouteChallengeDetail>(`${CHALLENGES}/${id}`),
  });
}

/** Las dos mejores pasadas alineadas (solo cuando las dos personas tienen tiempo). */
export function useChallengeGhost(id: number, enabled: boolean) {
  return useQuery({
    queryKey: ["social-route-challenge-ghost", id],
    enabled,
    queryFn: () => apiFetch<ChallengeGhost>(`${CHALLENGES}/${id}/ghost`),
  });
}

export const useCreateRouteChallenge = () =>
  useSocialAction((input: RouteChallengeInput) =>
    apiFetch<RouteChallengeDetail>(CHALLENGES, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );

export const useRouteChallengeAction = () =>
  useSocialAction(
    ({ id, action }: { id: number; action: "accept" | "decline" | "cancel" }) =>
      apiFetch<RouteChallengeDetail>(`${CHALLENGES}/${id}/${action}`, {
        method: "POST",
      }),
  );

export const useRematchRouteChallenge = () =>
  useSocialAction(({ id, days }: { id: number; days: number }) =>
    apiFetch<RouteChallengeDetail>(`${CHALLENGES}/${id}/rematch`, {
      method: "POST",
      body: JSON.stringify({ days }),
    }),
  );

/** Copia el recorrido del reto a «Mis rutas» (para mandarlo al reloj desde el plan). */
export function useSaveChallengeRoute() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      apiFetch<{ route_id: number }>(`${CHALLENGES}/${id}/save-route`, {
        method: "POST",
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["planned-routes"] }),
  });
}

/** Resumen para Hoy (puesto entre amigos y duelo activo). */
export function useSocialSummary(enabled: boolean) {
  return useQuery({
    queryKey: ["social-summary"],
    enabled,
    staleTime: 60_000,
    queryFn: () => apiFetch<SocialSummary>(`${SOCIAL}/summary`),
  });
}

// ─── Tramos ──────────────────────────────────────────────────────────────────

const SEGMENTS = "/api/v1/segments";

/** Vuelve a pedir todo lo de tramos (listas, detalle, clasificaciones, tramos de actividades). */
function invalidateSegments(queryClient: ReturnType<typeof useQueryClient>) {
  return queryClient.invalidateQueries({
    predicate: (q) => String(q.queryKey[0]).startsWith("segment"),
  });
}

/** Tramos de la zona visible del mapa (bbox = [minLat, minLon, maxLat, maxLon]) o por nombre. */
export function useSegmentsExplore(
  bbox: [number, number, number, number] | null,
  q: string,
  sport: SegmentSport | "all",
) {
  const params = new URLSearchParams();
  if (bbox) params.set("bbox", bbox.map((v) => v.toFixed(5)).join(","));
  if (q.trim()) params.set("q", q.trim());
  if (sport !== "all") params.set("sport", sport);
  return useQuery({
    queryKey: ["segments-explore", params.toString()],
    enabled: !!bbox || !!q.trim(),
    placeholderData: (prev) => prev,
    queryFn: () => apiFetch<SegmentItem[]>(`${SEGMENTS}?${params}`),
  });
}

export function useMySegments() {
  return useQuery({
    queryKey: ["segments-mine"],
    queryFn: () => apiFetch<SegmentItem[]>(`${SEGMENTS}/mine`),
  });
}

export function useSegment(id: number) {
  return useQuery({
    queryKey: ["segment", id],
    enabled: Number.isFinite(id),
    queryFn: () => apiFetch<SegmentDetail>(`${SEGMENTS}/${id}`),
  });
}

export function useSegmentLeaderboard(
  id: number,
  scope: SegmentScope,
  period: SegmentPeriod,
) {
  return useQuery({
    queryKey: ["segment-board", id, scope, period],
    enabled: Number.isFinite(id),
    placeholderData: (prev) => prev,
    queryFn: () =>
      apiFetch<SegmentLeaderboard>(
        `${SEGMENTS}/${id}/leaderboard?${new URLSearchParams({ scope, period })}`,
      ),
  });
}

/** Tramos recorridos en una actividad (con récord personal y puesto). */
export function useActivitySegments(activityId: number, enabled = true) {
  return useQuery({
    queryKey: ["segments-activity", activityId],
    enabled,
    queryFn: () =>
      apiFetch<ActivitySegmentEffort[]>(
        `/api/v1/activities/${activityId}/segments`,
      ),
  });
}

/** Previsualización de un tramo (sin guardarlo): distancia, desnivel y si ya existe. */
export function useSegmentPreview(
  input: SegmentSourceInput | null,
  enabled = true,
) {
  return useQuery({
    queryKey: ["segment-preview", input],
    enabled: enabled && !!input && input.end_m > input.start_m,
    placeholderData: (prev) => prev,
    retry: false,
    queryFn: () =>
      apiFetch<SegmentPreview>(`${SEGMENTS}/preview`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
  });
}

export function useCreateSegment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SegmentSourceInput & { name: string }) =>
      apiFetch<SegmentDetail>(SEGMENTS, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    onSuccess: () => invalidateSegments(queryClient),
  });
}

export function useUpdateSegment(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { name?: string; hidden?: boolean }) =>
      apiFetch(`${SEGMENTS}/${id}`, {
        method: "PATCH",
        body: JSON.stringify(input),
      }),
    onSuccess: () => invalidateSegments(queryClient),
  });
}

export function useStarSegment(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (on: boolean) =>
      apiFetch<{ starred: boolean }>(`${SEGMENTS}/${id}/star`, {
        method: on ? "PUT" : "DELETE",
      }),
    onSuccess: () => invalidateSegments(queryClient),
  });
}

export function useReportSegment(id: number) {
  return useMutation({
    mutationFn: (reason: string) =>
      apiFetch(`${SEGMENTS}/${id}/report`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
  });
}

export function useAdminSegments(status: "all" | "active" | "hidden") {
  return useQuery({
    queryKey: ["segments-admin", status],
    queryFn: () =>
      apiFetch<AdminSegment[]>(
        `/api/v1/admin/segments${status === "all" ? "" : `?status=${status}`}`,
      ),
  });
}

export function useAdminSegmentStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: "active" | "hidden" }) =>
      apiFetch<AdminSegment>(`/api/v1/admin/segments/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }),
    onSuccess: () => invalidateSegments(queryClient),
  });
}
