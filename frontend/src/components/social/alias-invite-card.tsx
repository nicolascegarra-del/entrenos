"use client";

import { AtSign } from "lucide-react";
import { useEffect, useState } from "react";

import { SocialSetupForm } from "@/components/social/social-setup";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useMe, useModuleOn, useSocialMe } from "@/hooks/use-api";
import {
  aliasInviteKey,
  showAliasInvite,
  snoozeUntil,
} from "@/lib/alias-invite";

function readSnooze(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null; // modo privado o almacenamiento bloqueado: el aviso sale igual
  }
}

/**
 * Aviso de Hoy para quien aún no tiene @: lo crea ahí mismo en un diálogo y, en cuanto
 * lo guarda, el aviso desaparece (el perfil social ya existe). «Ahora no» lo pospone.
 */
export function AliasInviteCard() {
  const on = useModuleOn("social");
  const { data } = useSocialMe(on);
  const { data: me } = useMe();
  const key = me ? aliasInviteKey(me.id) : null;
  const [open, setOpen] = useState(false);
  // localStorage solo existe en el navegador: se lee tras montar para no romper la hidratación.
  const [snoozed, setSnoozed] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    if (key) setSnoozed(readSnooze(key));
  }, [key]);

  const visible =
    snoozed !== undefined &&
    showAliasInvite({
      moduleOn: on,
      hasProfile: data ? data.profile !== null : undefined,
      snoozedUntil: snoozed,
    });
  // Al guardar, el perfil aparece y la tarjeta se va, pero el diálogo debe poder cerrarse solo.
  if (!visible && !open) return null;

  const later = () => {
    const until = snoozeUntil();
    try {
      if (key) window.localStorage.setItem(key, until);
    } catch {
      // sin almacenamiento: se esconde solo hasta recargar
    }
    setSnoozed(until);
  };

  return (
    <>
      {visible && (
        <Card className="border-klyp-accent/40 shadow-sm">
          <CardContent className="flex flex-col gap-3 sm:flex-row sm:items-center">
            <div className="flex min-w-0 flex-1 items-start gap-3">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-klyp-pale text-klyp-accent dark:bg-muted">
                <AtSign className="size-5" aria-hidden />
              </span>
              <div className="min-w-0">
                <p className="font-medium">
                  Crea tu @ para que tus amigos te encuentren
                </p>
                <p className="text-sm text-muted-foreground">
                  Sin él no apareces al buscar y no puedes seguir a nadie. Solo
                  tarda un momento.
                </p>
              </div>
            </div>
            <div className="flex shrink-0 gap-2">
              <Button
                variant="ghost"
                className="min-h-11 flex-1 sm:flex-none md:min-h-9"
                onClick={later}
              >
                Ahora no
              </Button>
              <Button
                className="min-h-11 flex-1 sm:flex-none md:min-h-9"
                onClick={() => setOpen(true)}
              >
                Crear mi @
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle className="font-heading">Crea tu @</DialogTitle>
            <DialogDescription>
              Así te verán tus amigos y te podrán seguir. Todo se puede cambiar
              después en Amigos → Personas.
            </DialogDescription>
          </DialogHeader>
          <SocialSetupForm
            submitLabel="Crear mi @"
            onDone={() => setOpen(false)}
          />
        </DialogContent>
      </Dialog>
    </>
  );
}
