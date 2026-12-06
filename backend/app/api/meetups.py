"""
API de quedadas y retos de grupo (módulo «social»). La lógica vive en `services/meetups.py` y
`services/group_challenges.py`.
"""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field, model_validator

from app.api.deps import CurrentUser, SessionDep, require_module
from app.api.social import _E404, _E409P, _run
from app.core.rate_limit import limiter
from app.services import group_challenges as groups
from app.services import meetups as svc

router = APIRouter(prefix="/social", tags=["quedadas"], dependencies=[Depends(require_module("social"))])

Sport = Literal["running", "cycling"]


# ─── Quedadas ────────────────────────────────────────────────────────────────


class PersonOut(BaseModel):
    user_id: int
    display_name: str
    handle: str


class MeetupOut(BaseModel):
    id: int
    title: str
    sport: Sport
    starts_at: str
    place: str
    distance_m: int | None
    pace: str
    capacity: int | None
    visibility: Literal["followers", "invited"]
    status: Literal["scheduled", "cancelled", "past"]
    organizer: PersonOut
    is_organizer: bool
    my_status: Literal["invited", "going", "maybe", "no"] | None
    going: int
    maybe: int


class AttendeeOut(PersonOut):
    status: Literal["going", "maybe"]
    trained: bool = Field(description="Su actividad se ha enlazado a la quedada")


class MeetupDetail(MeetupOut):
    meet_lat: float = Field(description="Punto de encuentro (redondeado a ~100 m)")
    meet_lon: float
    geometry: list[list[float]] | None
    notes: str
    attendees: list[AttendeeOut] = Field(description="Organizador, tú y a quien sigues")
    others: int = Field(description="Resto de asistentes, sin nombre")
    trained_together: int
    my_activity_id: int | None


class MeetupLists(BaseModel):
    upcoming: list[MeetupOut]
    past: list[MeetupOut]


class MeetupIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    sport: Sport
    starts_at: datetime
    meet_lat: float = Field(ge=-90, le=90)
    meet_lon: float = Field(ge=-180, le=180)
    place: str = Field(default="", max_length=160)
    route_id: int | None = None
    segment_id: int | None = None
    pace: str = Field(default="", max_length=60)
    capacity: int | None = Field(default=None, ge=2, le=200)
    visibility: Literal["followers", "invited"] = "followers"
    notes: str = Field(default="", max_length=800)
    invitees: list[int] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _one_course(self) -> "MeetupIn":
        if self.route_id is not None and self.segment_id is not None:
            raise ValueError("Elige una ruta o un tramo, no los dos.")
        return self


class RsvpIn(BaseModel):
    status: Literal["going", "maybe", "no"]


_E400 = {400: {"description": "`BAD_DATE`, `BAD_NAME`, `BAD_INVITE` o `NO_GPS`"}}
_E409M = {409: {"description": "`MEETUP_FULL`, `MEETUP_CLOSED` o `MEETUP_ORGANIZER`"}}


@router.get("/meetups", summary="Quedadas próximas y de los últimos 30 días")
def list_meetups(session: SessionDep, user: CurrentUser) -> MeetupLists:
    return svc.list_for(session, user.id)


@router.post("/meetups", summary="Crear una quedada", status_code=status.HTTP_201_CREATED,
             responses={**_E404, **_E400, **_E409P, 429: {"description": "`MEETUP_LIMIT`"}})  # fmt: skip
@limiter.limit("20/minute")
def create_meetup(request: Request, body: MeetupIn, session: SessionDep, user: CurrentUser) -> MeetupDetail:
    return _run(svc.create, session, user.id, body.model_dump())


@router.get("/meetups/{meetup_id}", summary="Detalle de una quedada", responses=_E404)
def meetup_detail(meetup_id: int, session: SessionDep, user: CurrentUser) -> MeetupDetail:
    return _run(svc.detail, session, user.id, meetup_id)


@router.post("/meetups/{meetup_id}/rsvp", summary="Voy, quizá o no voy", responses={**_E404, **_E409M})
def rsvp(meetup_id: int, body: RsvpIn, session: SessionDep, user: CurrentUser) -> MeetupDetail:
    return _run(svc.rsvp, session, user.id, meetup_id, body.status)


@router.post("/meetups/{meetup_id}/cancel", summary="Cancelar una quedada (quien organiza)",
             responses={**_E404, **_E409M, 403: {"description": "`NOT_OWNER`"}})  # fmt: skip
def cancel_meetup(meetup_id: int, session: SessionDep, user: CurrentUser) -> MeetupDetail:
    return _run(svc.cancel, session, user.id, meetup_id)


@router.get("/meetups/{meetup_id}/gpx", summary="Recorrido de la quedada en GPX",
            responses={**_E404, 200: {"content": {"application/gpx+xml": {}}}})  # fmt: skip
def meetup_gpx(meetup_id: int, session: SessionDep, user: CurrentUser) -> Response:
    name, data = _run(svc.gpx, session, user.id, meetup_id)
    safe = "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")[:40] or "quedada"
    return Response(
        data, media_type="application/gpx+xml", headers={"Content-Disposition": f'attachment; filename="{safe}.gpx"'}
    )


# ─── Retos de grupo ──────────────────────────────────────────────────────────

Metric = Literal["km", "time", "elevation", "days"]


class GroupOut(BaseModel):
    id: int
    name: str
    metric: Metric
    sport: Literal["all", "running", "cycling"]
    target: float = Field(description="En km, horas, metros o días según `metric`")
    total: float
    pct: int
    start_date: str
    end_date: str
    days_left: int
    status: Literal["active", "achieved", "failed", "cancelled"]
    my_status: Literal["invited", "joined", "declined"] | None
    is_creator: bool
    members: int


class Contribution(PersonOut):
    status: Literal["invited", "joined"]
    value: float
    is_me: bool


class GroupDetail(GroupOut):
    contributions: list[Contribution]


class GroupLists(BaseModel):
    invited: list[GroupOut]
    active: list[GroupOut]
    finished: list[GroupOut]


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    metric: Metric
    sport: Literal["all", "running", "cycling"] = "all"
    target: float = Field(gt=0, le=1_000_000)
    start_date: date
    end_date: date
    invitees: list[int] = Field(min_length=1, max_length=50)


@router.get("/group-challenges", summary="Mis retos de grupo")
def list_groups(session: SessionDep, user: CurrentUser) -> GroupLists:
    return groups.list_for(session, user.id)


@router.post("/group-challenges", summary="Crear un reto de grupo", status_code=status.HTTP_201_CREATED,
             responses={**_E400, **_E409P, 429: {"description": "`GROUP_LIMIT`"}})  # fmt: skip
@limiter.limit("20/minute")
def create_group(request: Request, body: GroupIn, session: SessionDep, user: CurrentUser) -> GroupDetail:
    return _run(groups.create, session, user.id, body.model_dump())


@router.get("/group-challenges/{challenge_id}", summary="Detalle y aportación de cada uno", responses=_E404)
def group_detail(challenge_id: int, session: SessionDep, user: CurrentUser) -> GroupDetail:
    return _run(groups.detail, session, user.id, challenge_id)


@router.post(
    "/group-challenges/{challenge_id}/{action}",
    summary="Unirse, rechazar, salir o cancelar",
    responses={**_E404, 409: {"description": "`GROUP_STATE`"}, 403: {"description": "Solo quien lo creó"}},
)
def group_action(
    challenge_id: int,
    action: Literal["join", "decline", "leave", "cancel"],
    session: SessionDep,
    user: CurrentUser,
) -> GroupDetail:
    return _run(groups.respond, session, user.id, challenge_id, action)
