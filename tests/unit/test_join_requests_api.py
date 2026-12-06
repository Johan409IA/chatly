"""Pruebas unitarias de las solicitudes de unión (§16.7–§16.8).

Patrón de `tests/unit/test_poll_api.py`: dobles del repositorio y verificador
JWT falso. Las reglas de BD (una pendiente global, cooldown, RLS) se cubren en
`tests/integration` contra Supabase.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api.routes.join_requests import router as join_requests_router
from Chatly.backend.core.errors import (
    ConflictError,
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    domain_error_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.schemas.join_requests import (
    AcceptedMembership,
    AdminJoinRequestItem,
    JoinRequest,
    JoinRequestAcceptResult,
    RequesterSummary,
)

_ACCESS_TOKEN = "token-de-acceso"
_ACTOR_ID = uuid4()
_ADMIN_ID = uuid4()
_GRUPO_ID = uuid4()
_OTRO_GRUPO_ID = uuid4()
_SOLICITUD_ID = uuid4()

_HEADERS = {"Authorization": f"Bearer {_ACCESS_TOKEN}"}
_BASE_TIME = datetime(2026, 12, 2, 18, 0, tzinfo=UTC)
_EXPIRA = datetime(2026, 12, 16, 18, 0, tzinfo=UTC)


class _StubVerifier:
    def __init__(self) -> None:
        self.tokens: dict[str, Actor] = {}

    def verify(self, token: str) -> Actor:
        actor = self.tokens.get(token)
        if actor is None:
            raise jwt.InvalidTokenError("token de prueba inválido")
        return actor


class _FakeVerifiedProfiles:
    def __init__(self) -> None:
        self.verified = True

    async def is_verified(self, user_id: str) -> bool:
        return self.verified

    async def get_actor_status(self, user_id: str) -> tuple[str, bool]:
        return ("user", False)


def _request_dto(
    *,
    status: str = "pending",
    group_id: UUID = _GRUPO_ID,
) -> JoinRequest:
    return JoinRequest(
        id=_SOLICITUD_ID,
        group_id=group_id,
        group_name="Comunidad de programación",
        status=status,  # type: ignore[arg-type]
        created_at=_BASE_TIME,
        expires_at=_EXPIRA,
        resolved_at=_BASE_TIME if status != "pending" else None,
    )


class _FakeJoinRequestRepository:
    def __init__(self) -> None:
        self.error: DomainError | None = None
        self.my_request: JoinRequest | None = _request_dto()
        self.accept_result: JoinRequestAcceptResult = JoinRequestAcceptResult(
            request=_request_dto(status="accepted"),
            membership=AcceptedMembership(user_id=_ACTOR_ID, joined_at=_BASE_TIME),
        )
        self.last_call: tuple = ()

    async def create(self, actor_id: str, group_id: str) -> JoinRequest:
        if self.error is not None:
            raise self.error
        self.last_call = ("create", actor_id, group_id)
        return _request_dto()

    async def my_pending_request(self, actor_id: str) -> JoinRequest | None:
        if self.error is not None:
            raise self.error
        self.last_call = ("my", actor_id)
        return self.my_request

    async def list_for_admin(self, actor_id: str, group_id: str) -> list[AdminJoinRequestItem]:
        if self.error is not None:
            raise self.error
        self.last_call = ("list", actor_id, group_id)
        return [
            AdminJoinRequestItem(
                id=_SOLICITUD_ID,
                group_id=group_id and UUID(group_id),
                requester=RequesterSummary(
                    id=_ACTOR_ID,
                    display_name="Ana Martínez",
                    alias="ana_ml",
                ),
                shared_interests=[],
                created_at=_BASE_TIME,
                expires_at=_EXPIRA,
            )
        ]

    async def accept(self, actor_id: str, group_id: str, request_id: str):
        if self.error is not None:
            raise self.error
        self.last_call = ("accept", actor_id, group_id, request_id)
        return self.accept_result

    async def reject(self, actor_id: str, group_id: str, request_id: str) -> JoinRequest:
        if self.error is not None:
            raise self.error
        self.last_call = ("reject", actor_id, group_id, request_id)
        return _request_dto(status="rejected")


@pytest.fixture
def cliente(monkeypatch) -> TestClient:
    fake = _FakeJoinRequestRepository()
    profiles = _FakeVerifiedProfiles()
    stub = _StubVerifier()
    stub.tokens[_ACCESS_TOKEN] = Actor(id=_ACTOR_ID, email="johan@example.com")
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: stub)

    app = FastAPI()
    app.include_router(join_requests_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.dependency_overrides[deps.get_join_request_repository_dep] = lambda: fake
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: profiles

    client = TestClient(app, raise_server_exceptions=False)
    client.fake = fake  # type: ignore[attr-defined]
    client.profiles = profiles  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


# --------------------------------- POST /api/discover/groups/{id}/join-requests


def test_crear_solicitud_responde_201_y_deriva_del_token(cliente: TestClient) -> None:
    response = cliente.post(f"/api/discover/groups/{_GRUPO_ID}/join-requests", headers=_HEADERS)

    assert response.status_code == 201
    body = response.json()
    assert body["request"]["status"] == "pending"
    assert body["request"]["group_id"] == str(_GRUPO_ID)
    # El solicitante es el actor del JWT, nunca un id del cuerpo.
    assert cliente.fake.last_call[1] == str(_ACTOR_ID)  # type: ignore[attr-defined]


def test_crear_solicitud_exige_verificacion(cliente: TestClient) -> None:
    cliente.profiles.verified = False  # type: ignore[attr-defined]

    response = cliente.post(f"/api/discover/groups/{_GRUPO_ID}/join-requests", headers=_HEADERS)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_not_verified"


@pytest.mark.parametrize(
    "error",
    [
        ConflictError(ErrorCode.PENDING_JOIN_REQUEST_EXISTS, "Ya tienes una solicitud."),
        ConflictError(ErrorCode.JOIN_REQUEST_COOLDOWN, "Espera 7 días."),
        ConflictError(ErrorCode.GROUP_FULL, "El grupo está completo."),
        DomainError(ErrorCode.GROUP_NOT_DISCOVERABLE, "No disponible.", status_code=404),
    ],
)
def test_crear_solicitud_traduce_errores_del_contrato(cliente: TestClient, error) -> None:
    cliente.fake.error = error  # type: ignore[attr-defined]

    response = cliente.post(f"/api/discover/groups/{_GRUPO_ID}/join-requests", headers=_HEADERS)

    assert response.status_code == error.status_code
    assert response.json()["error"]["code"] == str(error.code)


# ---------------------------------------------- GET /api/me/join-request


def test_mi_solicitud_devuelve_la_pendiente(cliente: TestClient) -> None:
    response = cliente.get("/api/me/join-request", headers=_HEADERS)

    assert response.status_code == 200
    assert response.json()["status"] == "pending"


def test_mi_solicitud_devuelve_null_si_no_hay(cliente: TestClient) -> None:
    cliente.fake.my_request = None  # type: ignore[attr-defined]

    response = cliente.get("/api/me/join-request", headers=_HEADERS)

    assert response.status_code == 200
    assert response.json() is None


# ------------------------------- Bandeja del administrador y resoluciones


def test_bandeja_del_admin_devuelve_items_con_alias(cliente: TestClient) -> None:
    response = cliente.get(f"/api/conversations/{_GRUPO_ID}/join-requests", headers=_HEADERS)

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["requester"]["alias"] == "ana_ml"
    assert "email" not in items[0]["requester"]


def test_bandeja_rechaza_a_quien_no_es_administrador(cliente: TestClient) -> None:
    cliente.fake.error = ForbiddenError()  # type: ignore[attr-defined]

    response = cliente.get(f"/api/conversations/{_GRUPO_ID}/join-requests", headers=_HEADERS)

    assert response.status_code == 403


def test_aceptar_responde_200_con_membresia(cliente: TestClient) -> None:
    response = cliente.post(
        f"/api/conversations/{_GRUPO_ID}/join-requests/{_SOLICITUD_ID}/accept",
        headers=_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request"]["status"] == "accepted"
    assert body["membership"]["role"] == "member"


def test_aceptar_en_grupo_completo_responde_200_con_rejected(cliente: TestClient) -> None:
    cliente.fake.accept_result = JoinRequestAcceptResult(  # type: ignore[attr-defined]
        request=_request_dto(status="rejected"),
        membership=None,
    )

    response = cliente.post(
        f"/api/conversations/{_GRUPO_ID}/join-requests/{_SOLICITUD_ID}/accept",
        headers=_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["request"]["status"] == "rejected"
    assert body["membership"] is None


def test_aceptar_solicitud_no_pendiente_responde_409(cliente: TestClient) -> None:
    cliente.fake.error = ConflictError(ErrorCode.JOIN_REQUEST_NOT_PENDING, "Ya se resolvió.")  # type: ignore[attr-defined]

    response = cliente.post(
        f"/api/conversations/{_GRUPO_ID}/join-requests/{_SOLICITUD_ID}/accept",
        headers=_HEADERS,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "join_request_not_pending"


def test_rechazar_responde_200_con_rejected(cliente: TestClient) -> None:
    response = cliente.post(
        f"/api/conversations/{_GRUPO_ID}/join-requests/{_SOLICITUD_ID}/reject",
        headers=_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


def test_rechazar_solicitud_ajena_responde_404(cliente: TestClient) -> None:
    cliente.fake.error = NotFoundError("Esa solicitud no existe.")  # type: ignore[attr-defined]

    response = cliente.post(
        f"/api/conversations/{_OTRO_GRUPO_ID}/join-requests/{_SOLICITUD_ID}/reject",
        headers=_HEADERS,
    )

    assert response.status_code == 404
