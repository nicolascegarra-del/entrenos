"""
Retos con recorrido entre amigos («bate mi tiempo» o «el más rápido antes de la fecha»).

El recorrido se congela al crear el reto (`geometry`): si el origen cambia o se borra, el reto sigue.
Las pasadas se detectan como las de un tramo (`services/segments.find_efforts`). Para el fantasma se
guarda de cada persona la actividad y los índices de su mejor pasada.
"""

from datetime import date, datetime

from sqlalchemy import Column, DateTime, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import created_at_field


class RouteChallenge(SQLModel, table=True):
    __tablename__ = "route_challenge"
    __table_args__ = (
        Index("ix_route_challenge_challenger_status", "challenger_id", "status"),
        Index("ix_route_challenge_opponent_status", "opponent_id", "status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    challenger_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    opponent_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    source: str = Field(max_length=10)  # activity | route | segment
    source_id: int | None = None  # solo informativo: el recorrido va copiado en `geometry`
    name: str = Field(max_length=120)
    sport: str = Field(max_length=10)  # running | cycling
    geometry: list = Field(  # [[lat, lon, alt|None], …] (≤ 200 puntos)
        default_factory=list, sa_column=Column(JSONB, nullable=False, server_default=text("'[]'"))
    )
    distance_m: float
    mode: str = Field(max_length=10)  # beat_time (batir `target_s`) | fastest (el más rápido de los dos)
    target_s: float | None = None
    deadline: date
    status: str = Field(default="pending", max_length=10)  # pending|active|finished|declined|cancelled|expired
    winner_id: int | None = Field(default=None, foreign_key="user.id", ondelete="SET NULL")
    challenger_best_s: float | None = None
    challenger_ref: list | None = Field(default=None, sa_column=Column(JSONB))  # [activity_id, start_idx, end_idx]
    opponent_best_s: float | None = None
    opponent_ref: list | None = Field(default=None, sa_column=Column(JSONB))
    created_at: datetime = created_at_field()
    accepted_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
