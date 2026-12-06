"""
Quedadas y retos de grupo cooperativos.

- `Meetup`: entreno en grupo con fecha, punto de encuentro aproximado (redondeado a ~100 m) y, si se quiere,
  recorrido copiado de una ruta o un tramo. Al sincronizar, la actividad de cada asistente que empieza cerca
  del punto y a la hora se enlaza sola («entrenasteis juntos»).
- `GroupChallenge`: meta común entre amigos («entre todos, 500 km en diciembre»), con la aportación de cada uno.
"""

from datetime import date, datetime

from sqlalchemy import Column, DateTime, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import created_at_field


class Meetup(SQLModel, table=True):
    __tablename__ = "meetup"
    __table_args__ = (Index("ix_meetup_organizer_starts", "organizer_id", "starts_at"),)

    id: int | None = Field(default=None, primary_key=True)
    organizer_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    title: str = Field(max_length=120)
    sport: str = Field(max_length=10)  # running | cycling
    starts_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, index=True))
    meet_lat: float  # redondeado a 3 decimales (~100 m)
    meet_lon: float
    place: str = Field(default="", max_length=120)
    geometry: list | None = Field(default=None, sa_column=Column(JSONB))  # [[lat, lon, alt|None], …]
    distance_m: float | None = None
    pace: str = Field(default="", max_length=40)  # «5:30 /km», «25 km/h»…
    capacity: int | None = None
    visibility: str = Field(default="followers", max_length=10)  # followers | invited
    notes: str = Field(default="", max_length=500)
    status: str = Field(default="scheduled", max_length=10)  # scheduled | cancelled
    created_at: datetime = created_at_field()


class MeetupAttendee(SQLModel, table=True):
    __tablename__ = "meetup_attendee"
    __table_args__ = (
        UniqueConstraint("meetup_id", "user_id"),
        Index("ix_meetup_attendee_user", "user_id", "status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    meetup_id: int = Field(foreign_key="meetup.id", ondelete="CASCADE")
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    status: str = Field(default="invited", max_length=10)  # invited | going | maybe | no
    activity_id: int | None = Field(default=None, foreign_key="activity.id", ondelete="SET NULL")
    updated_at: datetime = created_at_field()


class GroupChallenge(SQLModel, table=True):
    __tablename__ = "group_challenge"

    id: int | None = Field(default=None, primary_key=True)
    creator_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    name: str = Field(max_length=80)
    metric: str = Field(max_length=10)  # km | elevation | hours | count
    sport: str = Field(default="all", max_length=10)  # all | running | cycling
    target: float
    start_date: date
    end_date: date
    status: str = Field(default="active", max_length=10)  # active | achieved | failed | cancelled
    achieved_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    created_at: datetime = created_at_field()


class GroupChallengeMember(SQLModel, table=True):
    __tablename__ = "group_challenge_member"
    __table_args__ = (
        UniqueConstraint("challenge_id", "user_id"),
        Index("ix_group_challenge_member_user", "user_id", "status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(foreign_key="group_challenge.id", ondelete="CASCADE")
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    status: str = Field(default="invited", max_length=10)  # invited | joined | declined
    updated_at: datetime = created_at_field()
