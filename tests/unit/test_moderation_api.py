"""Pruebas de los endpoints de moderación (`docs/api-contracts.md` §18).

Patrón de `tests/unit/test_message_api.py`: app mínima, doble de
`ModerationRepository` y de `ProfileRepository` con `dependency_overrides` y
verificador JWT falso. Sin red ni base de datos.

Las reglas puras del repositorio (motivo inválido, rol inválido, autoacción)
se prueban contra la clase real: se validan ANTES de abrir la transacción.
"""

import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api.routes.moderation import router as moderation_router
from Chatly.backend.core.errors import (
    ConflictError,
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    domain_error_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.core.rate_limit import get_rate_limiter
from Chatly.backend.repositories.moderation_repository import ModerationRepository, ReportCreated
from Chatly.backend.schemas.moderation import AdminUserItem, ReportItem

_ACCESS_TOKEN = "token-de-acceso"
_HEADERS = {"Authorization": f"Bearer {_ACCESS_TOKEN}"}
_BASE_TIME = datetime(2026, 12, 24, 18, 0, 0, tzinfo=UTC)

_ACTOR_ID = uuid4()
_MENSAJE_ID = uuid4()
_REPORTE_ID = uuid4()


class _StubVerifier:
    """Verificador JWT falso: token → actor."""

    def __init__(self) -> None:
        self.tokens: dict[str, Actor] = {}

    def verify(self, token: str) -> Actor:
        actor = self.tokens.get(token)
        if actor is None:
            raise jwt.InvalidTokenError("token de prueba inválido")
        return actor


class _FakeProfileRepository:
    """Perfiles falsos: estado configurable por actor."""

    def __init__(self, *, role: str = "user", deleted: bool = False, verified: bool = True):
        self.role = role
        self.deleted = deleted
        self.verified = verified

    async def get_actor_status(self, user_id: str) -> tuple[str, bool]:
        return (self.role, self.deleted)

    async def is_verified(self, user_id: str) -> bool:
        return self.verified


class _FakeModerationRepository:
    """Doble del repositorio de moderación."""

    def __init__(self) -> None:
        self.error: DomainError | None = None
        self.last_report: tuple[str, str, str, str | None] | None = None
        self.last_resolve: tuple[str, str, str | None] | None = None
        self.last_status: tuple[str, bool] | None = None
        self.last_role: tuple[str, str] | None = None

    async def create_report(
        self, actor_id: str, message_id: str, *, reason: str, detail: str | None
    ) -> ReportCreated:
        if self.error is not None:
            raise self.error
        self.last_report = (actor_id, message_id, reason, detail)
        return ReportCreated(report_id=_REPORTE_ID, created_at=_BASE_TIME)

    async def list_reports(
        self, actor_id: str, *, status=None, before_created_at=None, before_id=None
    ):
        if self.error is not None:
            raise self.error
        return [_report_item(status=status or "pending")]

    async def resolve_report(
        self, actor_id: str, report_id: str, *, action: str, notes: str | None
    ):
        if self.error is not None:
            raise self.error
        self.last_resolve = (actor_id, report_id, action)
        nuevo_estado = "none" if action == "dismiss" else "account_deleted"
        return _report_item("resolved", action_taken=nuevo_estado)

    async def list_users(self, actor_id: str, *, q=None, before_created_at=None, before_id=None):
        if self.error is not None:
            raise self.error
        return [
            AdminUserItem(
                id=_ACTOR_ID,
                alias="demo_luna",
                display_name="Luna Demo",
                role="user",
                deleted=False,
                created_at=_BASE_TIME,
            )
        ]

    async def set_account_status(self, actor_id: str, user_id: str, *, active: bool):
        if self.error is not None:
            raise self.error
        self.last_status = (user_id, active)
        return AdminUserItem(
            id=UUID(user_id),
            alias="demo_luna",
            display_name="Luna Demo",
            role="user",
            deleted=not active,
            created_at=_BASE_TIME,
        )

    async def set_user_role(self, actor_id: str, user_id: str, *, role: str):
        if self.error is not None:
            raise self.error
        self.last_role = (user_id, role)
        return AdminUserItem(
            id=UUID(user_id),
            alias="demo_luna",
            display_name="Luna Demo",
            role=role,
            deleted=False,
            created_at=_BASE_TIME,
        )


def _report_item(status: str = "pending", action_taken: str | None = None) -> ReportItem:
    return ReportItem(
        id=_REPORTE_ID,
        message_id=_MENSAJE_ID,
        conversation_id=uuid4(),
        message_content="Te voy a pegar",
        message_type="text",
        reason="amenaza",
        detail=None,
        status=status,
        action_taken=action_taken,
        admin_notes=None,
        reporter_id=uuid4(),
        reporter_alias="demo_mateo",
        reporter_name="Mateo Demo",
        offender_id=_ACTOR_ID,
        offender_alias="demo_sol",
        offender_name="Sol Demo",
        created_at=_BASE_TIME,
        resolved_at=_BASE_TIME if status == "resolved" else None,
    )


@pytest.fixture
def stub(monkeypatch) -> _StubVerifier:
    stub = _StubVerifier()
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: stub)
    return stub


def _app(
    *,
    role: str = "user",
    deleted: bool = False,
    repository: _FakeModerationRepository | None = None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(moderation_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: _FakeProfileRepository(
        role=role, deleted=deleted
    )
    app.dependency_overrides[deps.get_moderation_repository_dep] = lambda: (
        repository or _FakeModerationRepository()
    )
    return app


def _cliente(app: FastAPI, stub: _StubVerifier, token: str = _ACCESS_TOKEN) -> TestClient:
    get_rate_limiter().reset()
    stub.tokens[token] = Actor(id=_ACTOR_ID if token == _ACCESS_TOKEN else uuid4())
    return TestClient(app, raise_server_exceptions=False)


# ------------------------------------------------------------------ reporte


def test_reporte_valido_responde_201(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(repository=repository), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "amenaza", "detail": "Me amenazó"},
    )

    assert response.status_code == 201
    assert response.json()["report_id"] == str(_REPORTE_ID)
    assert repository.last_report == (str(_ACTOR_ID), str(_MENSAJE_ID), "amenaza", "Me amenazó")


def test_reporte_sin_detalle_llega_como_none(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(repository=repository), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "insulto"},
    )

    assert response.status_code == 201
    assert repository.last_report is not None
    assert repository.last_report[3] is None


def test_admin_no_puede_reportar_admin_cannot_chat(stub) -> None:
    response = _cliente(_app(role="admin"), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "insulto"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "admin_cannot_chat"


def test_reporte_duplicado_responde_409(stub) -> None:
    repository = _FakeModerationRepository()
    repository.error = ConflictError(ErrorCode.DUPLICATE_REPORT, "Ya reportaste este mensaje.")
    response = _cliente(_app(repository=repository), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "insulto"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_report"


def test_reporte_de_mensaje_inexistente_responde_404(stub) -> None:
    repository = _FakeModerationRepository()
    repository.error = NotFoundError("El mensaje no está disponible.")
    response = _cliente(_app(repository=repository), stub).post(
        f"/api/messages/{uuid4()}/report",
        headers=_HEADERS,
        json={"reason": "insulto"},
    )

    assert response.status_code == 404


def test_motivo_invalido_responde_422(stub) -> None:
    response = _cliente(_app(), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "spam"},
    )

    assert response.status_code == 422


# ------------------------------------------------------------- solo admins


def test_bandeja_para_no_admin_responde_403(stub) -> None:
    response = _cliente(_app(role="user"), stub).get("/api/admin/reports", headers=_HEADERS)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "admin_required"


def test_cuenta_de_baja_responde_account_deleted(stub) -> None:
    response = _cliente(_app(deleted=True), stub).post(
        f"/api/messages/{_MENSAJE_ID}/report",
        headers=_HEADERS,
        json={"reason": "insulto"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_deleted"


def test_bandeja_del_admin_devuelve_reportes(stub) -> None:
    response = _cliente(_app(role="admin"), stub).get(
        "/api/admin/reports?status=pending", headers=_HEADERS
    )

    assert response.status_code == 200
    reports = response.json()["reports"]
    assert len(reports) == 1
    assert reports[0]["message_content"] == "Te voy a pegar"
    assert reports[0]["reason"] == "amenaza"


def test_estado_invalido_en_bandeja_responde_422(stub) -> None:
    response = _cliente(_app(role="admin"), stub).get(
        "/api/admin/reports?status=raro", headers=_HEADERS
    )

    assert response.status_code == 422


# ------------------------------------------------------------ resolución


def test_resolver_descarta_el_reporte(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/reports/{_REPORTE_ID}/resolve",
        headers=_HEADERS,
        json={"action": "dismiss"},
    )

    assert response.status_code == 200
    assert repository.last_resolve == (str(_ACTOR_ID), str(_REPORTE_ID), "dismiss")
    body = response.json()
    assert body["report"]["status"] == "resolved"
    assert body["report"]["action_taken"] == "none"


def test_resolver_da_de_baja_la_cuenta(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/reports/{_REPORTE_ID}/resolve",
        headers=_HEADERS,
        json={"action": "delete_account"},
    )

    assert response.status_code == 200
    assert response.json()["report"]["action_taken"] == "account_deleted"


def test_resolver_reporte_ya_resuelto_responde_409(stub) -> None:
    repository = _FakeModerationRepository()
    repository.error = ConflictError("El reporte ya está resuelto.")
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/reports/{_REPORTE_ID}/resolve",
        headers=_HEADERS,
        json={"action": "dismiss"},
    )

    assert response.status_code == 409


def test_resolver_sin_admin_responde_403(stub) -> None:
    response = _cliente(_app(role="user"), stub).post(
        f"/api/admin/reports/{_REPORTE_ID}/resolve",
        headers=_HEADERS,
        json={"action": "dismiss"},
    )

    assert response.status_code == 403


# ------------------------------------------------------ gestión de usuarios


def test_listado_de_usuarios_del_admin(stub) -> None:
    response = _cliente(_app(role="admin"), stub).get("/api/admin/users", headers=_HEADERS)

    assert response.status_code == 200
    users = response.json()["users"]
    assert users[0]["alias"] == "demo_luna"


def test_dar_de_baja_una_cuenta(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/users/{_ACTOR_ID}/status",
        headers=_HEADERS,
        json={"active": False},
    )

    assert response.status_code == 200
    assert repository.last_status == (str(_ACTOR_ID), False)
    assert response.json()["user"]["deleted"] is True


def test_reactivar_una_cuenta(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/users/{_ACTOR_ID}/status",
        headers=_HEADERS,
        json={"active": True},
    )

    assert response.status_code == 200
    assert repository.last_status == (str(_ACTOR_ID), True)


def test_promover_a_admin(stub) -> None:
    repository = _FakeModerationRepository()
    response = _cliente(_app(role="admin", repository=repository), stub).post(
        f"/api/admin/users/{_ACTOR_ID}/role",
        headers=_HEADERS,
        json={"role": "admin"},
    )

    assert response.status_code == 200
    assert repository.last_role == (str(_ACTOR_ID), "admin")


def test_rol_invalido_responde_422(stub) -> None:
    response = _cliente(_app(role="admin"), stub).post(
        f"/api/admin/users/{_ACTOR_ID}/role",
        headers=_HEADERS,
        json={"role": "superadmin"},
    )

    assert response.status_code == 422


# ------------------------------------- reglas puras del repositorio real
# Son corrutinas: la validación previa a la transacción se ejecuta al
# awaitarlas; con `asyncio.run` no se toca la base de datos.


def test_create_report_rechaza_motivo_invalido_sin_tocar_la_base() -> None:
    async def escenario() -> None:
        await ModerationRepository().create_report(
            str(_ACTOR_ID), str(_MENSAJE_ID), reason="spam", detail=None
        )

    with pytest.raises(ForbiddenError):
        asyncio.run(escenario())


def test_set_account_status_rechaza_la_propia_cuenta() -> None:
    async def escenario() -> None:
        await ModerationRepository().set_account_status(
            str(_ACTOR_ID), str(_ACTOR_ID), active=False
        )

    with pytest.raises(ForbiddenError):
        asyncio.run(escenario())


def test_set_user_role_rechaza_rol_invalido() -> None:
    async def escenario() -> None:
        await ModerationRepository().set_user_role(str(_ACTOR_ID), str(uuid4()), role="root")

    with pytest.raises(ForbiddenError):
        asyncio.run(escenario())


def test_set_user_role_rechaza_la_propia_cuenta() -> None:
    async def escenario() -> None:
        await ModerationRepository().set_user_role(str(_ACTOR_ID), str(_ACTOR_ID), role="admin")

    with pytest.raises(ForbiddenError):
        asyncio.run(escenario())


# ------------------------------------------- invariantes de SQL del repositorio
# Regresión: `resolve_report` consumía con `.first()` un UPDATE sin `RETURNING`,
# lo que lanzaba `ResourceClosedError` (500) al descartar un reporte en
# producción. Toda sentencia cuyo resultado se lee fila a fila debe devolver
# filas explícitamente.


@pytest.mark.parametrize(
    "statement_name",
    [
        "_RESOLVE_REPORT_SQL",
        "_DEACTIVATE_ACCOUNT_SQL",
        "_REACTIVATE_ACCOUNT_SQL",
        "_SET_ROLE_SQL",
    ],
)
def test_las_sentencias_de_escritura_devuelven_filas(statement_name: str) -> None:
    from Chatly.backend.repositories import moderation_repository as module

    statement = getattr(module, statement_name)
    sql = str(statement).lower()
    assert sql.lstrip().startswith("update public."), statement_name
    assert "returning" in sql, f"{statement_name} se lee con .first() y necesita RETURNING"


def test_la_instantanea_de_una_encuesta_no_queda_vacia() -> None:
    """Regresión: las encuestas tienen `contenido` NULL y el CHECK exige texto.

    `create_report` construye la instantánea con `_POLL_SNAPSHOT_PREFIX` y la
    pregunta de la encuesta; sin ese respaldo el INSERT violaba
    `ck_reportes_mensaje_contenido` y el reporte respondía 500.
    """
    from Chatly.backend.repositories import moderation_repository as module

    assert len(module._POLL_SNAPSHOT_PREFIX) >= 1
    assert str(module._REPORTABLE_MESSAGE_SQL).lower().find("encuestas") > 0
