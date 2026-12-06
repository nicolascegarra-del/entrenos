"""
API de tramos (módulo «social»): explorar, crear, clasificación abierta y anónima, estrellas y denuncias.
La lógica y los permisos viven en `services/segments.py`.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field, model_validator

from app.api.deps import CurrentUser, SessionDep, require_module
from app.api.social import _E404, _E409P, _run
from app.api.users import AdminUser
from app.core.rate_limit import limiter
from app.services import segment_week
from app.services import segments as svc

router = APIRouter(prefix="/segments", tags=["tramos"], dependencies=[Depends(require_module("social"))])
activity_router = APIRouter(
    prefix="/activities", tags=["actividades"], dependencies=[Depends(require_module("social"))]
)
admin_router = APIRouter(prefix="/admin/segments", tags=["administración"])

Sport = Literal["running", "cycling"]


# ─── Esquemas ────────────────────────────────────────────────────────────────


class SegmentBrief(BaseModel):
    id: int
    name: str
    sport: Sport
    distance_m: int
    elev_gain_m: float
    avg_grade: float
    source: Literal["user", "auto"]
    start: list[float] | None


class SegmentItem(SegmentBrief):
    polyline: list[list[float]]
    people: int = Field(description="Personas distintas que lo han recorrido")
    my_best_s: float | None
    my_count: int
    starred: bool
    mine: bool = Field(description="Lo he creado yo")
    legend_me: bool = Field(default=False, description="Soy la leyenda local (más pasadas en 90 días)")


class MyEffort(BaseModel):
    id: int
    activity_id: int
    elapsed_s: float
    avg_hr: float | None
    date: str


class SegmentDetail(SegmentItem):
    profile: list[list[float]] = Field(description="[distancia_m, altitud] a lo largo del tramo")
    can_edit: bool
    my_efforts: list[MyEffort]


class PersonRef(BaseModel):
    user_id: int
    display_name: str
    handle: str


class BoardEntry(BaseModel):
    rank: int
    elapsed_s: float
    month: str = Field(description="YYYY-MM (nunca la fecha y hora exactas)")
    is_me: bool
    person: PersonRef | None = Field(description="Solo para las personas que sigues")
    alias: str | None = Field(description="«Atleta 4821» para el resto (estable en este tramo)")


class LegendOut(BaseModel):
    count: int = Field(description="Pasadas en los últimos 90 días")
    is_me: bool
    person: PersonRef | None = Field(description="Solo si la sigues")
    alias: str | None


class Bin(BaseModel):
    from_s: int
    to_s: int
    count: int


class LeaderboardOut(BaseModel):
    segment_id: int
    scope: Literal["all", "friends"]
    period: Literal["all", "year", "month", "week"]
    total: int
    best_s: float | None
    median_s: float | None
    histogram: list[Bin]
    top: list[BoardEntry]
    friends: list[BoardEntry]
    me: BoardEntry | None
    percentile: int | None = Field(description="Top X % (1 = el mejor)")
    me_public: bool = Field(description="Si participo en la clasificación abierta (si no, «serías el…»)")
    legend: LegendOut | None = Field(description="Leyenda local: quien más ha pasado en 90 días (mín. 3)")
    my_legend_count: int = Field(description="Mis pasadas en los últimos 90 días")


class SourceIn(BaseModel):
    activity_id: int | None = None
    route_id: int | None = Field(default=None, description="Ruta planificada propia")
    start_m: float = Field(ge=0, le=1_000_000)
    end_m: float = Field(ge=0, le=1_000_000)

    @model_validator(mode="after")
    def _one_source(self) -> "SourceIn":
        if (self.activity_id is None) == (self.route_id is None):
            raise ValueError("Indica una actividad o una ruta, no las dos.")
        if self.end_m <= self.start_m:
            raise ValueError("El fin del tramo debe ir después del inicio.")
        return self


class PreviewOut(BaseModel):
    sport: Sport
    polyline: list[list[float | None]]
    distance_m: float
    elev_gain_m: float
    avg_grade: float
    duplicate: SegmentBrief | None = Field(description="Tramo igual que ya existe (mejor usar ese)")


class CreateIn(SourceIn):
    name: str = Field(min_length=1, max_length=160)


class UpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    hidden: bool | None = Field(default=None, description="Ocultar el tramo (definitivo)")


class ReportIn(BaseModel):
    reason: str = Field(min_length=1, max_length=400)


class StarOut(BaseModel):
    starred: bool


class ActivityEffort(BaseModel):
    effort_id: int
    segment: SegmentBrief
    elapsed_s: float
    avg_hr: float | None = Field(description="Solo para el dueño de la actividad")
    personal_rank: int
    personal_count: int
    is_pr: bool
    rank: int = Field(description="Puesto en la clasificación abierta")
    total: int


class AdminSegment(SegmentBrief):
    status: Literal["active", "hidden"]
    reports: int = 0
    created_at: str | None = None


class AdminStatusIn(BaseModel):
    status: Literal["active", "hidden"]


_E400 = {400: {"description": "`BAD_LENGTH`, `PRIVATE_ZONE`, `NO_GPS` o `BAD_NAME`"}}


# ─── Endpoints ───────────────────────────────────────────────────────────────


@router.get("", summary="Explorar tramos en la zona del mapa o por nombre",
            description="`bbox`: min_lat,min_lon,max_lat,max_lon. Los más recorridos primero.")  # fmt: skip
@limiter.limit("60/minute")
def explore(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    bbox: Annotated[str | None, Query(pattern=r"^-?[\d.]+,-?[\d.]+,-?[\d.]+,-?[\d.]+$")] = None,
    q: Annotated[str, Query(max_length=60)] = "",
    sport: Sport | None = None,
) -> list[SegmentItem]:
    box = None
    if bbox:
        min_lat, min_lon, max_lat, max_lon = (float(v) for v in bbox.split(","))
        box = (min_lat, max_lat, min_lon, max_lon)
    return svc.explore(session, user.id, box, q, sport)


@router.get("/mine", summary="Mis tramos: creados, con estrella o recorridos")
def my_segments(session: SessionDep, user: CurrentUser) -> list[SegmentItem]:
    return svc.mine(session, user.id)


class WeekSegmentOut(BaseModel):
    segment: SegmentItem
    week_start: str
    week_end: str
    days_left: int
    my_best_s: float | None = Field(description="Mi mejor tiempo de siempre")
    my_week_s: float | None = Field(description="Mi mejor tiempo esta semana")
    week_rank: int | None
    week_total: int
    week_best_s: float | None
    top: list[BoardEntry]


@router.get("/week", summary="Mi tramo de la semana",
            description="El tramo más concurrido cerca de donde entrenas; `null` si no hay ninguno cerca.")  # fmt: skip
def week(session: SessionDep, user: CurrentUser) -> WeekSegmentOut | None:
    return segment_week.week_card(session, user.id)


@router.post("/preview", summary="Previsualizar un tramo (sin guardarlo)", responses={**_E404, **_E400})
@limiter.limit("120/minute")
def preview(request: Request, body: SourceIn, session: SessionDep, user: CurrentUser) -> PreviewOut:
    return _run(svc.preview, session, user.id, body.activity_id, body.route_id, body.start_m, body.end_m)


@router.post(
    "",
    summary="Crear un tramo",
    description="Busca al momento tus pasadas antiguas; las del resto, en segundo plano.",
    status_code=status.HTTP_201_CREATED,
    responses={**_E404, **_E400, **_E409P, 409: {"description": "`SEGMENT_EXISTS`"}, 429: {"description": "Límite"}},
)
@limiter.limit("20/minute")
def create(request: Request, body: CreateIn, session: SessionDep, user: CurrentUser) -> SegmentDetail:
    seg = _run(svc.create, session, user.id, body.name, body.activity_id, body.route_id, body.start_m, body.end_m)
    return svc.detail(session, user.id, seg.id)


@router.get("/{segment_id}", summary="Detalle de un tramo", responses=_E404)
def detail(segment_id: int, session: SessionDep, user: CurrentUser) -> SegmentDetail:
    return _run(svc.detail, session, user.id, segment_id)


@router.patch("/{segment_id}", summary="Renombrar u ocultar un tramo que creé",
              responses={**_E404, 403: {"description": "`NOT_OWNER`"}})  # fmt: skip
def update(segment_id: int, body: UpdateIn, session: SessionDep, user: CurrentUser) -> SegmentBrief:
    return _run(svc.update_segment, session, user.id, segment_id, body.name, body.hidden)


@router.get("/{segment_id}/leaderboard", summary="Clasificación del tramo",
            description="Amigos con nombre; el resto, con alias. Solo cuenta la mejor pasada de cada persona.",
            responses=_E404)  # fmt: skip
@limiter.limit("120/minute")
def leaderboard(
    request: Request,
    segment_id: int,
    session: SessionDep,
    user: CurrentUser,
    scope: Literal["all", "friends"] = "all",
    period: Literal["all", "year", "month", "week"] = "all",
) -> LeaderboardOut:
    return _run(svc.leaderboard, session, user.id, segment_id, scope, period)


@router.put("/{segment_id}/star", summary="Marcar con estrella", responses=_E404)
def star(segment_id: int, session: SessionDep, user: CurrentUser) -> StarOut:
    return StarOut(starred=_run(svc.set_star, session, user.id, segment_id, True))


@router.delete("/{segment_id}/star", summary="Quitar la estrella", responses=_E404)
def unstar(segment_id: int, session: SessionDep, user: CurrentUser) -> StarOut:
    return StarOut(starred=_run(svc.set_star, session, user.id, segment_id, False))


@router.post("/{segment_id}/report", summary="Denunciar un tramo", status_code=204, responses=_E404)
@limiter.limit("10/minute")
def report(request: Request, segment_id: int, body: ReportIn, session: SessionDep, user: CurrentUser) -> Response:
    _run(svc.report, session, user.id, segment_id, body.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@activity_router.get("/{activity_id}/segments", summary="Tramos recorridos en una actividad", responses=_E404)
def activity_segments(activity_id: int, session: SessionDep, user: CurrentUser) -> list[ActivityEffort]:
    return _run(svc.activity_efforts, session, user.id, activity_id)


@admin_router.get("", summary="Tramos para moderar (los más denunciados primero)")
def admin_list(
    session: SessionDep, admin: AdminUser, status_: Annotated[str | None, Query(alias="status")] = None
) -> list[AdminSegment]:
    return svc.admin_list(session, status_ if status_ in ("active", "hidden") else None)


@admin_router.patch("/{segment_id}", summary="Ocultar o reactivar un tramo", responses=_E404)
def admin_status(segment_id: int, body: AdminStatusIn, session: SessionDep, admin: AdminUser) -> AdminSegment:
    return _run(svc.admin_set_status, session, segment_id, body.status)
