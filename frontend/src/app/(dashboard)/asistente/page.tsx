"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  History,
  MessageSquarePlus,
  SendHorizontal,
  Sparkles,
  Square,
  Trash2,
  UserRoundSearch,
  CalendarCheck,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { Consulted } from "@/components/assistant/consulted";
import { CoachEffects } from "@/components/assistant/effects";
import { Markdown } from "@/components/assistant/markdown";
import {
  FailureBubble,
  MessageActions,
  ReplyChips,
} from "@/components/assistant/message-actions";
import { EmptyState } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useAiProviders,
  useCoachSettings,
  useConversation,
  useConversations,
  useDeleteConversation,
} from "@/hooks/use-api";
import { ApiError, apiFetch } from "@/lib/api";
import { ChatStreamError, streamChat, visibleText } from "@/lib/chat-stream";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AiProviderId, CoachEffect, Conversation } from "@/types/api";

const SUGGESTIONS = [
  "Analiza mi último entreno: ritmo, pulso, zonas y vueltas",
  "¿Estoy mejorando el ritmo a igual pulso este último mes?",
  "¿Cómo llego hoy y qué me recomiendas entrenar?",
  "¿Voy bien para mi objetivo? ¿Qué debería mejorar?",
  "¿Cuánto tiempo paso en cada zona de pulso? ¿Hago suficiente rodaje suave?",
];

interface Bubble {
  key: string;
  /** Id del mensaje guardado (no en los provisionales). */
  id?: number;
  feedback?: number | null;
  role: "user" | "assistant";
  content: string;
  /** Datos que consultó el asistente. */
  tools?: string[];
  /** Lo que hizo el entrenador (datos guardados, propuestas del plan). */
  effects?: CoachEffect[];
}

const selectClass =
  "h-11 rounded-md border border-input bg-background px-2 text-sm shadow-xs focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none md:h-9";

function ConversationList({
  current,
  onPick,
}: {
  current: number | null;
  onPick: (id: number | null) => void;
}) {
  const { data, isPending } = useConversations();
  const remove = useDeleteConversation();
  return (
    <div className="flex min-h-0 flex-col gap-2">
      <Button
        variant="outline"
        className="min-h-11 justify-start md:min-h-9"
        onClick={() => onPick(null)}
      >
        <MessageSquarePlus aria-hidden /> Nueva conversación
      </Button>
      {isPending ? (
        <Skeleton className="h-24" />
      ) : !data?.length ? (
        <p className="px-1 text-sm text-muted-foreground">
          Aún no hay conversaciones.
        </p>
      ) : (
        <ul className="space-y-1 overflow-y-auto">
          {data.map((c) => (
            <li key={c.id} className="group flex items-center gap-1">
              <button
                type="button"
                onClick={() => onPick(c.id)}
                aria-current={c.id === current ? "true" : undefined}
                className={cn(
                  "min-h-11 min-w-0 flex-1 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted",
                  c.id === current && "bg-muted font-medium",
                )}
              >
                <span className="block truncate">{c.title}</span>
                <span className="block text-xs text-muted-foreground">
                  {formatDateTime(c.updated_at)}
                </span>
              </button>
              <Button
                variant="ghost"
                size="icon"
                className="size-11 shrink-0 text-muted-foreground md:size-9"
                aria-label={`Borrar «${c.title}»`}
                onClick={() => {
                  if (!window.confirm("¿Borrar esta conversación?")) return;
                  remove.mutate(c.id, {
                    onSuccess: () => c.id === current && onPick(null),
                  });
                }}
              >
                <Trash2 className="size-4" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function AssistantChat() {
  const router = useRouter();
  const params = useSearchParams();
  const queryClient = useQueryClient();
  const { data: ai, isPending: loadingAi } = useAiProviders();
  const [conversationId, setConversationId] = useState<number | null>(() => {
    const c = Number(params.get("c"));
    return Number.isInteger(c) && c > 0 ? c : null;
  });
  const { data: conversation, isFetching } = useConversation(conversationId);
  const [pending, setPending] = useState<Bubble[]>([]);
  const [input, setInput] = useState(params.get("q") ?? "");
  const [provider, setProvider] = useState<AiProviderId | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [failure, setFailure] = useState<{
    message: string;
    partial: boolean;
  } | null>(null);
  // Entrevista inicial: se pide con ?modo=entrevista y dura hasta que el entrenador la da por terminada.
  const [interview, setInterview] = useState(
    params.get("modo") === "entrevista",
  );
  const { data: coachSettings } = useCoachSettings();
  const interviewStarted = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const active = ai?.providers.filter((p) => p.configured && p.enabled) ?? [];
  const chosen =
    provider ??
    active.find((p) => p.is_default)?.provider ??
    active[0]?.provider;

  const saved: Bubble[] =
    conversation?.messages.map((m) => ({
      key: `m${m.id}`,
      id: m.id,
      feedback: m.feedback,
      role: m.role,
      content: m.content,
      tools: m.tools ?? [],
      effects: m.effects ?? [],
    })) ?? [];
  // Con «Otra respuesta» / «Reintentar», la respuesta anterior se oculta mientras llega la nueva.
  const shownSaved =
    regenerating && saved[saved.length - 1]?.role === "assistant"
      ? saved.slice(0, -1)
      : saved;
  const bubbles = [...shownSaved, ...pending];
  const lastAssistant = [...saved]
    .reverse()
    .find((b) => b.role === "assistant");
  const lastIsAssistant =
    saved.length > 0 && saved[saved.length - 1].role === "assistant";

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [bubbles.length, pending]);

  const pick = (id: number | null) => {
    abortRef.current?.abort();
    setPending([]);
    setFailure(null);
    setConversationId(id);
    setHistoryOpen(false);
    router.replace(id ? `/asistente?c=${id}` : "/asistente");
  };

  const send = async (
    text: string,
    forceInterview = false,
    regenerate = false,
  ) => {
    const message = text.trim();
    if ((!message && !regenerate) || streaming) return;
    if (!regenerate) setInput("");
    setFailure(null);
    setRegenerating(regenerate);
    setStreaming(true);
    setPending([
      ...(regenerate
        ? []
        : [{ key: "u-pending", role: "user" as const, content: message }]),
      { key: "a-pending", role: "assistant", content: "", tools: [] },
    ]);
    const controller = new AbortController();
    abortRef.current = controller;
    let currentId = conversationId;
    try {
      await streamChat(
        {
          message,
          conversation_id: conversationId,
          provider: chosen,
          mode: interview || forceInterview ? "interview" : null,
          regenerate,
        },
        {
          onMeta: (meta) => {
            currentId = meta.conversation_id;
          },
          onDelta: (delta) =>
            setPending((prev) =>
              prev.map((b) =>
                b.key === "a-pending"
                  ? { ...b, content: b.content + delta }
                  : b,
              ),
            ),
          onEffect: (effect) => {
            if (effect.tipo === "entrevista") {
              setInterview(false);
              queryClient.invalidateQueries({ queryKey: ["coach-settings"] });
            }
            if (effect.tipo === "memoria")
              queryClient.invalidateQueries({ queryKey: ["coach-memories"] });
            if (effect.tipo === "propuesta" || effect.tipo === "propuesta_lote")
              queryClient.invalidateQueries({ queryKey: ["coach-proposals"] });
            setPending((prev) =>
              prev.map((b) =>
                b.key === "a-pending"
                  ? { ...b, effects: [...(b.effects ?? []), effect] }
                  : b,
              ),
            );
          },
          onTool: (label) =>
            setPending((prev) =>
              prev.map((b) =>
                b.key === "a-pending"
                  ? { ...b, tools: [...(b.tools ?? []), label] }
                  : b,
              ),
            ),
        },
        controller.signal,
      );
    } catch (err) {
      // El fallo se enseña dentro del chat, con Reintentar (y Continuar si llegó a escribir algo).
      if (!controller.signal.aborted)
        setFailure({
          message:
            err instanceof ApiError || err instanceof Error
              ? err.message
              : "No se pudo obtener respuesta.",
          partial: err instanceof ChatStreamError && err.partialId != null,
        });
    } finally {
      setStreaming(false);
      abortRef.current = null;
      if (currentId) {
        // Se carga la conversación guardada antes de quitar las burbujas provisionales (sin parpadeo).
        await queryClient
          .fetchQuery({
            queryKey: ["conversation", currentId],
            queryFn: () =>
              apiFetch<Conversation>(`/api/v1/chat/conversations/${currentId}`),
            staleTime: 0,
          })
          .catch(() => undefined);
        if (currentId !== conversationId) {
          setConversationId(currentId);
          router.replace(`/asistente?c=${currentId}`);
        }
      }
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["ai-providers"] });
      setPending([]);
      setRegenerating(false);
    }
  };

  // ?modo=entrevista en una conversación nueva: el entrenador empieza a preguntar.
  useEffect(() => {
    if (
      !interview ||
      interviewStarted.current ||
      conversationId ||
      !active.length
    )
      return;
    interviewStarted.current = true;
    void send("Hagamos la entrevista inicial para que me conozcas.", true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [interview, conversationId, active.length]);

  // ?q=…&auto=1 (desde Hoy, una actividad, una sesión o Progreso): se envía sola en una conversación nueva.
  const autoSent = useRef(false);
  useEffect(() => {
    const q = params.get("q");
    if (
      autoSent.current ||
      params.get("auto") !== "1" ||
      !q ||
      conversationId ||
      !active.length
    )
      return;
    autoSent.current = true;
    void send(q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId, active.length]);

  if (loadingAi) return <Skeleton className="h-64 w-full" />;

  if (!active.length) {
    return (
      <EmptyState icon={Sparkles} title="Conecta un asistente de IA">
        <p className="max-w-sm text-sm text-muted-foreground">
          Añade tu clave de ChatGPT, Gemini o Claude en{" "}
          <Link
            href="/ajustes/asistente"
            className="font-medium text-klyp-accent underline"
          >
            Ajustes
          </Link>{" "}
          y podrás preguntar sobre tus entrenamientos.
        </p>
      </EmptyState>
    );
  }

  return (
    <div className="lg:grid lg:grid-cols-[16rem_1fr] lg:gap-6">
      <aside className="hidden lg:block">
        <ConversationList current={conversationId} onPick={pick} />
      </aside>

      {/* Alto disponible: pantalla menos cabecera, título y barra inferior (móvil). */}
      <div className="flex h-[calc(100dvh-9.5rem-env(safe-area-inset-top)-env(safe-area-inset-bottom))] min-h-80 flex-col md:h-[calc(100dvh-11rem-env(safe-area-inset-top)-env(safe-area-inset-bottom))] rounded-lg border bg-card shadow-sm lg:h-[calc(100dvh-9rem)]">
        <div className="flex flex-wrap items-center gap-2 border-b p-2">
          <Sheet open={historyOpen} onOpenChange={setHistoryOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="sm" className="min-h-11 lg:hidden">
                <History aria-hidden /> Conversaciones
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-80 p-4">
              <SheetTitle>Conversaciones</SheetTitle>
              <ConversationList current={conversationId} onPick={pick} />
            </SheetContent>
          </Sheet>
          <span className="hidden truncate text-sm font-medium lg:block">
            {conversation?.title ?? "Nueva conversación"}
          </span>
          {interview && (
            <span className="rounded-full bg-klyp-accent/10 px-2 py-0.5 text-xs font-medium text-klyp-accent">
              Entrevista
            </span>
          )}
          <Button
            asChild
            data-tour="weekly-review"
            variant="ghost"
            size="sm"
            className="min-h-11 md:min-h-8"
          >
            <Link href="/asistente/semana">
              <CalendarCheck aria-hidden /> Revisión semanal
            </Link>
          </Button>
          {/* Con una sola IA no hay nada que elegir: así la barra cabe en el móvil. */}
          {active.length > 1 && (
            <label className="ml-auto flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
              <span className="sr-only sm:not-sr-only">Asistente</span>
              <select
                className={cn(
                  selectClass,
                  "w-40 max-w-full min-w-0 truncate sm:w-auto",
                )}
                value={chosen}
                onChange={(e) => setProvider(e.target.value as AiProviderId)}
                disabled={streaming}
              >
                {active.map((p) => (
                  <option key={p.provider} value={p.provider}>
                    {p.label.split(" ")[0]} · {p.model}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div
          className="flex-1 space-y-3 overflow-y-auto p-3 md:p-4"
          aria-live="polite"
        >
          {conversationId && isFetching && !conversation ? (
            <Skeleton className="h-24" />
          ) : bubbles.length === 0 ? (
            // min-h-full (no h-full) y shrink-0: si no cabe, se desplaza en vez de encoger y solaparse.
            <div className="flex min-h-full flex-col items-center justify-center gap-4 py-2 text-center [&>*]:shrink-0">
              <Sparkles className="size-8 text-klyp-accent" aria-hidden />
              <div>
                <p className="font-heading text-lg font-semibold">
                  Pregúntame por tus entrenamientos
                </p>
                <p className="text-sm text-muted-foreground">
                  Consulto todos tus datos sincronizados (cada entreno con sus
                  vueltas, pulso y zonas, tu progresión, salud, plan y
                  objetivos) y te explico en qué me baso.
                </p>
              </div>
              {coachSettings && !coachSettings.interview_done && (
                <button
                  type="button"
                  data-tour="interview"
                  onClick={() => {
                    setInterview(true);
                    interviewStarted.current = true;
                    void send(
                      "Hagamos la entrevista inicial para que me conozcas.",
                      true,
                    );
                  }}
                  className="flex min-h-11 w-full max-w-md items-center gap-3 rounded-lg border border-klyp-accent/50 bg-klyp-accent/5 p-3 text-left text-sm hover:bg-klyp-accent/10"
                >
                  <UserRoundSearch
                    className="size-5 shrink-0 text-klyp-accent"
                    aria-hidden
                  />
                  <span>
                    <span className="block font-medium">
                      Empieza por la entrevista inicial (5 min)
                    </span>
                    <span className="block text-muted-foreground">
                      Te hago unas preguntas (historial, lesiones,
                      disponibilidad…) para entrenarte como un entrenador
                      personal. Lo guardo en tu ficha y lo puedes editar.
                    </span>
                  </span>
                </button>
              )}
              <ul className="flex max-w-xl flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((s) => (
                  <li key={s}>
                    <button
                      type="button"
                      onClick={() => send(s)}
                      className="min-h-11 rounded-full border px-3 py-1.5 text-sm hover:bg-muted md:min-h-8"
                    >
                      {s}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            bubbles.map((b) => (
              <div
                key={b.key}
                className={cn(
                  "max-w-[90%] rounded-lg px-3 py-2 text-sm md:max-w-[75%]",
                  b.role === "user"
                    ? "ml-auto bg-klyp-accent text-white"
                    : "bg-muted",
                )}
              >
                {b.role === "assistant" ? (
                  <>
                    <Consulted
                      labels={b.tools ?? []}
                      working={b.key === "a-pending" && streaming}
                    />
                    {b.content && <Markdown text={visibleText(b.content)} />}
                    <CoachEffects effects={b.effects} />
                    {b.id != null && (
                      <MessageActions
                        id={b.id}
                        feedback={b.feedback}
                        last={b.id === lastAssistant?.id && lastIsAssistant}
                        disabled={streaming}
                        onRegenerate={() => send("", false, true)}
                      />
                    )}
                  </>
                ) : (
                  <p className="whitespace-pre-wrap">{b.content}</p>
                )}
              </div>
            ))
          )}
          {!streaming && failure && (
            <FailureBubble
              message={failure.message}
              partial={failure.partial}
              disabled={streaming}
              onRetry={() => send("", false, true)}
              onContinue={() => send("Continúa donde lo dejaste.")}
            />
          )}
          {!streaming && !failure && lastIsAssistant && lastAssistant && (
            <ReplyChips
              effects={lastAssistant.effects}
              disabled={streaming}
              onPick={(t) => send(t)}
            />
          )}
          <div ref={endRef} />
        </div>

        <form
          className="border-t p-2"
          onSubmit={(e) => {
            e.preventDefault();
            void send(input);
          }}
        >
          <div className="flex items-end gap-2">
            <label htmlFor="pregunta" className="sr-only">
              Tu pregunta
            </label>
            <textarea
              data-tour="chat-input"
              id="pregunta"
              rows={1}
              value={input}
              maxLength={2000}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send(input);
                }
              }}
              placeholder="Escribe tu pregunta…"
              className="max-h-32 min-h-11 flex-1 resize-none rounded-md border border-input bg-background px-3 py-2.5 text-base shadow-xs focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none md:text-sm"
            />
            {streaming ? (
              <Button
                type="button"
                size="icon"
                variant="outline"
                className="size-11"
                aria-label="Detener"
                onClick={() => abortRef.current?.abort()}
              >
                <Square className="size-4" />
              </Button>
            ) : (
              <Button
                type="submit"
                size="icon"
                className="size-11"
                aria-label="Enviar"
                disabled={!input.trim()}
              >
                <SendHorizontal className="size-4" />
              </Button>
            )}
          </div>
          <p className="mt-1 px-1 text-[11px] text-muted-foreground">
            Respuestas generadas por IA con tus datos; pueden equivocarse y no
            son consejo médico.
            {ai && ` Hoy: ${ai.used_today}/${ai.daily_limit}.`}
          </p>
        </form>
      </div>
    </div>
  );
}

/** Chat con el asistente de IA sobre los entrenamientos del usuario. */
export default function AsistentePage() {
  return (
    <section className="space-y-3 md:space-y-4">
      <h1 className="flex items-center gap-2 font-heading text-2xl font-bold max-lg:sr-only md:text-3xl">
        <Sparkles className="size-6 text-klyp-accent" aria-hidden />
        Tu entrenador
      </h1>
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <AssistantChat />
      </Suspense>
    </section>
  );
}
