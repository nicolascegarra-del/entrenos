from datetime import datetime
from enum import StrEnum

from sqlalchemy import Column, DateTime, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import created_at_field


class UserStatus(StrEnum):
    ACTIVE = "active"
    UNVERIFIED = "unverified"  # autoregistro: falta confirmar el email
    PENDING = "pending"  # registro con aprobación: espera a que un administrador la acepte
    DISABLED = "disabled"  # desactivado por un administrador: no puede entrar ni sincronizar


class AccountTier(StrEnum):
    FULL = "full"  # invitados y quien asciende un administrador: sin límites
    BASIC = "basic"  # autoregistro: histórico y cuotas limitadas (ver services/limits.py)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(max_length=255, unique=True, index=True)
    password_hash: str = Field(max_length=255)
    is_admin: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    status: UserStatus = Field(
        default=UserStatus.ACTIVE, sa_column=Column(String(16), nullable=False, server_default="active")
    )
    tier: AccountTier = Field(
        default=AccountTier.FULL, sa_column=Column(String(8), nullable=False, server_default="full")
    )
    # Se incrementa para invalidar todas las sesiones (cambio de contraseña, «cerrar en todos», admin).
    token_version: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    failed_logins: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    locked_until: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    last_login_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    # Última actividad real: login o renovación del token (la app renueva al abrirse y cada 15 min de uso).
    last_seen_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), index=True))
    # Configuración guiada (/bienvenida) terminada u omitida; None = se muestra al entrar.
    onboarded_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    # Aviso por inactividad enviado (cuentas Básicas); entrar lo borra. Ver accounts.housekeeping.
    inactivity_warned_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    # Módulos que el administrador fija para esta cuenta ({"ia": false}); lo que no está, sigue el valor general.
    module_overrides: dict = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False, server_default=text("'{}'"))
    )
    created_at: datetime = created_at_field()
