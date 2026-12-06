"""
API de retos con recorrido (módulo «social»): mandar a un amigo una ruta, el recorrido de un entreno o un
tramo y competir en él, con fantasma km a km. La lógica vive en `services/route_challenges.py`.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, SessionDep, require_module
from app.api.social import _E404, _E409P, _run
from app.core.rate_limit import limiter
from app.services import route_challenges as svc

router = APIRouter(prefix="/social/challenges", tags=["retos"], dependencies=[Depends(require_module("social"))])

Status = Literal["pending", "active", "finished", "declined", "cancelled", "expired"]


class OtherOut(BaseModel):
    user_id: int
    display_name: str
    handle: str


class ChallengeOut(BaseModel):
    id: int
    name: str
    sport: Literal["running", "cycling"]
    source: Literal["activity", "route", "segment"]
    distance_m: int
    mode: Literal["beat_time", "fastest"]
    target_s: float | None = Field(description="Tiempo a batir (modo `beat_time`)")
    deadline: str
    days_left: int
    status: Status
    role: Literal["challenger", "opponent"]
    other: OtherOut
    my_best_s: float | None
    their_best_s: float | None
    winner: Literal["me", "other"] | None
    created_at: str


class ChallengeDetail(ChallengeOut):
    geometry: list[list[float]] = Field(description="[lat, lon] del recorrido congelado")
    can_rematch: bool


class ChallengeLists(BaseModel):
    incoming: list[ChallengeOut]
    outgoing: list[ChallengeOut]
    active: list[ChallengeOut]
    history: list[ChallengeOut]


class CreateIn(BaseModel):
    opponent_id: int
    source: Literal["activity", "route", "segment"]
    source_id: int
    days: int = Field(default=7, ge=1, le=svc.MAX_DAYS)


class RematchIn(BaseModel):
    days: int = Field(default=7, ge=1, le=svc.MAX_DAYS)


class GhostPoint(BaseModel):
    distance_m: int
    gap_s: float = Field(description="> 0: el retado iba por detrás del retador en ese punto")


class GhostSplit(BaseModel):
    km: int
    challenger: float | None
    opponent: float | None
    diff: float | None


class GhostOut(BaseModel):
    available: bool
    distance_m: int
    points: list[GhostPoint]
    splits: list[GhostSplit]


class SavedRoute(BaseModel):
    route_id: int


_E400 = {400: {"description": "`BAD_LENGTH`, `NO_GPS` o `NO_TIME`"}}
_E409 = {409: {"description": "`CHALLENGE_STATE` o `CHALLENGE_LIMIT`"}}


@router.get("", summary="Mis retos con recorrido", description="Recibidos, enviados, en marcha y los 30 últimos.")
def list_challenges(session: SessionDep, user: CurrentUser) -> ChallengeLists:
    return svc.list_for(session, user.id)


@router.post(
    "",
    summary="Retar a alguien con un recorrido",
    description="Origen: una actividad tuya (tu tiempo es el objetivo), una ruta planificada o un tramo.",
    status_code=status.HTTP_201_CREATED,
    responses={**_E404, **_E400, **_E409P, **_E409, 403: {"description": "`NOT_FRIENDS`"}},
)
@limiter.limit("20/minute")
def create(request: Request, body: CreateIn, session: SessionDep, user: CurrentUser) -> ChallengeDetail:
    return _run(svc.create, session, user.id, body.opponent_id, body.source, body.source_id, body.days)


@router.get("/{challenge_id}", summary="Detalle de un reto", responses=_E404)
def detail(challenge_id: int, session: SessionDep, user: CurrentUser) -> ChallengeDetail:
    return _run(svc.detail, session, user.id, challenge_id)


@router.get("/{challenge_id}/ghost", summary="Fantasma: las dos mejores pasadas alineadas", responses=_E404)
def ghost(challenge_id: int, session: SessionDep, user: CurrentUser) -> GhostOut:
    return _run(svc.ghost, session, user.id, challenge_id)


@router.get(
    "/{challenge_id}/gpx",
    summary="Descargar el recorrido en GPX",
    responses={**_E404, 200: {"content": {"application/gpx+xml": {}}}},
)
def gpx(challenge_id: int, session: SessionDep, user: CurrentUser) -> Response:
    name, data = _run(svc.gpx, session, user.id, challenge_id)
    safe = "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")[:40] or "reto"
    return Response(
        data, media_type="application/gpx+xml", headers={"Content-Disposition": f'attachment; filename="{safe}.gpx"'}
    )


@router.post("/{challenge_id}/save-route", summary="Guardar el recorrido en Mis rutas", responses=_E404,
             status_code=status.HTTP_201_CREATED)  # fmt: skip
def save_route(challenge_id: int, session: SessionDep, user: CurrentUser) -> SavedRoute:
    return SavedRoute(route_id=_run(svc.save_route, session, user.id, challenge_id))


@router.post("/{challenge_id}/rematch", summary="Revancha con el mismo recorrido",
             status_code=status.HTTP_201_CREATED, responses={**_E404, **_E409})  # fmt: skip
@limiter.limit("20/minute")
def rematch(
    request: Request, challenge_id: int, session: SessionDep, user: CurrentUser, body: RematchIn | None = None
) -> ChallengeDetail:
    return _run(svc.rematch, session, user.id, challenge_id, body.days if body else 7)


# Después de las rutas fijas (/save-route, /rematch): si no, las capturaría esta.
@router.post("/{challenge_id}/{action}", summary="Aceptar, rechazar o cancelar un reto",
             responses={**_E404, **_E409})  # fmt: skip
def act(
    challenge_id: int, action: Literal["accept", "decline", "cancel"], session: SessionDep, user: CurrentUser
) -> ChallengeDetail:
    return _run(svc.action, session, user.id, challenge_id, action)
