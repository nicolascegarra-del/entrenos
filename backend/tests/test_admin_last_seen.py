"""Último acceso real: se anota al entrar y al renovar la sesión, y el panel de admin lo muestra y ordena."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session

from app.core.rate_limit import limiter
from app.core.security import create_token, hash_password
from app.models import AccountTier, User
from app.services import accounts

PASSWORD = "contraseña-de-test-123"


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, 'access', user.token_version)}"}


def _make(session: Session, email: str, **fields) -> User:
    u = User(email=email, password_hash=hash_password(PASSWORD), **fields)
    session.add(u)
    session.commit()
    session.refresh(u)
    return u


@pytest.fixture
def admin(session: Session) -> User:
    return _make(session, "admin@example.com", is_admin=True)


def _login(client, email: str):
    limiter.reset()
    return client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})


def _rows(client, admin: User, **params) -> list[dict]:
    res = client.get("/api/v1/admin/users", params=params, headers=auth(admin))
    assert res.status_code == 200
    return res.json()["items"]


# ─── Registro de la actividad ────────────────────────────────────────────────


def test_login_cuando_entra_entonces_anota_ultimo_acceso(client, session):
    ana = _make(session, "ana@example.com")
    assert _login(client, ana.email).status_code == 200
    session.refresh(ana)
    assert ana.last_seen_at is not None and ana.last_seen_at == ana.last_login_at


def test_refresh_cuando_ultimo_acceso_antiguo_entonces_lo_actualiza_y_cancela_aviso(client, session):
    ana = _make(session, "ana@example.com", tier=AccountTier.BASIC)
    _login(client, ana.email)
    old = datetime.now(UTC) - timedelta(days=3)
    ana.last_seen_at, ana.inactivity_warned_at = old, old
    session.add(ana)
    session.commit()
    assert client.post("/api/v1/auth/refresh").status_code == 200
    session.refresh(ana)
    assert ana.last_seen_at > old + timedelta(days=2)
    assert ana.inactivity_warned_at is None
    assert ana.last_login_at < ana.last_seen_at  # renovar no es un login


def test_refresh_cuando_acceso_reciente_entonces_no_reescribe(client, session):
    ana = _make(session, "ana@example.com")
    _login(client, ana.email)
    recent = datetime.now(UTC) - accounts.SEEN_THROTTLE / 2
    ana.last_seen_at = recent
    session.add(ana)
    session.commit()
    assert client.post("/api/v1/auth/refresh").status_code == 200
    session.refresh(ana)
    assert ana.last_seen_at == recent


def test_housekeeping_cuando_usa_la_app_sin_volver_a_entrar_entonces_no_avisa(session):
    now = datetime.now(UTC)
    _make(session, "activa@example.com", tier=AccountTier.BASIC,
          last_login_at=now - timedelta(days=200), last_seen_at=now - timedelta(days=1))  # fmt: skip
    _make(session, "idle@example.com", tier=AccountTier.BASIC,
          last_login_at=now - timedelta(days=200), last_seen_at=now - timedelta(days=200))  # fmt: skip
    warned: list[str] = []
    result = accounts.housekeeping(session, email_on=True, warn=lambda e, d: warned.append(e), at=now)
    assert result["warned"] == 1 and warned == ["idle@example.com"]


# ─── API de administración ───────────────────────────────────────────────────


def test_admin_users_cuando_lista_entonces_expone_ultimo_acceso_con_respaldo_del_login(client, session, admin):
    now = datetime.now(UTC)
    _make(session, "visto@example.com", last_seen_at=now - timedelta(hours=2))
    _make(session, "solo-login@example.com", last_login_at=now - timedelta(days=5))  # datos previos a la columna
    _make(session, "nunca@example.com")
    rows = {r["email"]: r for r in _rows(client, admin)}
    assert rows["visto@example.com"]["last_seen_at"] is not None
    assert rows["solo-login@example.com"]["last_seen_at"] == rows["solo-login@example.com"]["last_login_at"]
    assert rows["nunca@example.com"]["last_seen_at"] is None


def test_admin_users_cuando_ordena_por_ultimo_acceso_entonces_recientes_primero_y_nunca_al_final(
    client, session, admin
):
    now = datetime.now(UTC)
    _make(session, "nunca@example.com")
    _make(session, "antiguo@example.com", last_seen_at=now - timedelta(days=30))
    _make(session, "reciente@example.com", last_seen_at=now - timedelta(minutes=10))
    _make(session, "medio@example.com", last_seen_at=now - timedelta(days=3))
    emails = [r["email"] for r in _rows(client, admin, sort="last_seen") if r["email"] != admin.email]
    assert emails == ["reciente@example.com", "medio@example.com", "antiguo@example.com", "nunca@example.com"]
    asc = [r["email"] for r in _rows(client, admin, sort="last_seen", order="asc") if r["email"] != admin.email]
    assert asc == ["antiguo@example.com", "medio@example.com", "reciente@example.com", "nunca@example.com"]


def test_admin_users_cuando_ordena_por_alta_ascendente_entonces_mas_antiguos_primero(client, session, admin):
    _make(session, "b@example.com")
    _make(session, "c@example.com")
    emails = [r["email"] for r in _rows(client, admin, order="asc")]
    assert emails == ["admin@example.com", "b@example.com", "c@example.com"]


def test_admin_users_cuando_orden_no_valido_entonces_422(client, admin):
    res = client.get("/api/v1/admin/users", params={"sort": "email"}, headers=auth(admin))
    assert res.status_code == 422
