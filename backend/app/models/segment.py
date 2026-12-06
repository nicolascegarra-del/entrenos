"""
Tramos: trozos de recorrido con clasificación entre todas las personas que los recorren.

Un tramo guarda su polilínea (≤ 200 puntos) y su caja (bbox) para filtrar candidatos rápido. Cada
paso detectado por un tramo es un `SegmentEffort`. Quién aparece en la clasificación abierta y cómo
(con nombre o con alias) lo decide `services/segments.py`; los modelos solo guardan datos.
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import created_at_field


class Segment(SQLModel, table=True):
    __tablename__ = "segment"
    __table_args__ = (Index("ix_segment_bbox", "sport", "status", "min_lat", "max_lat", "min_lon", "max_lon"),)

    id: int | None = Field(default=None, primary_key=True)
    creator_id: int | None = Field(default=None, foreign_key="user.id", index=True, ondelete="SET NULL")
    name: str = Field(max_length=80)
    sport: str = Field(max_length=10)  # running | cycling
    polyline: list = Field(  # [[lat, lon, alt|None], …]
        default_factory=list, sa_column=Column(JSONB, nullable=False, server_default=text("'[]'"))
    )
    distance_m: float
    elev_gain_m: float = 0
    avg_grade: float = 0  # % (subida neta / distancia)
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float
    source: str = Field(default="user", max_length=8)  # user | auto
    status: str = Field(default="active", max_length=8)  # active | hidden
    created_at: datetime = created_at_field()


class SegmentEffort(SQLModel, table=True):
    """Un paso por un tramo dentro de una actividad (puede haber varios en la misma)."""

    __tablename__ = "segment_effort"
    __table_args__ = (
        UniqueConstraint("activity_id", "segment_id", "start_idx"),
        Index("ix_segment_effort_board", "segment_id", "elapsed_s"),
        Index("ix_segment_effort_user", "user_id", "segment_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    segment_id: int = Field(foreign_key="segment.id", ondelete="CASCADE")
    activity_id: int = Field(foreign_key="activity.id", index=True, ondelete="CASCADE")
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    elapsed_s: float
    start_idx: int
    end_idx: int
    avg_hr: float | None = None  # solo la ve su dueño
    start_time: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    created_at: datetime = created_at_field()


class SegmentStar(SQLModel, table=True):
    __tablename__ = "segment_star"
    __table_args__ = (UniqueConstraint("segment_id", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    segment_id: int = Field(foreign_key="segment.id", index=True, ondelete="CASCADE")
    user_id: int = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    created_at: datetime = created_at_field()


class SegmentReport(SQLModel, table=True):
    """Denuncia de un tramo (nombre ofensivo o tramo peligroso). Una por persona y tramo."""

    __tablename__ = "segment_report"
    __table_args__ = (UniqueConstraint("segment_id", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    segment_id: int = Field(foreign_key="segment.id", index=True, ondelete="CASCADE")
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    reason: str = Field(max_length=200)
    created_at: datetime = created_at_field()
