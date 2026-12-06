"""Pruebas unitarias de los endpoints de encuestas y votaciones (§8.7–§8.12).

Patrón de `tests/unit/test_message_api.py`: app mínima con `polls_router`,
doble de `PollRepository` mediante `dependency_overrides` y verificador JWT falso.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api.routes.polls import router as polls_router
from Chatly.backend.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    domain_error_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.repositories.poll_repository import PollRepository
from Chatly.backend.schemas.chat import Message, MessageAuthor
from Chatly.backend.schemas.polls import CreatePollResponse, Poll, PollOption

_ACCESS_TOKEN = "token-de-acceso"
_ACTOR_ID = uuid4()
_OTRO_ID = uuid4()
_CONVERSACION_ID = uuid4()
_MENSAJE_ID = uuid4()
_ENCUESTA_ID = uuid4()
_OPCION_1_ID = uuid4()
_OPCION_2_ID = uuid4()

_HEADERS = {"Authorization": f"Bearer {_ACCESS_TOKEN}"}
_BASE_TIME = datetime(2026, 12, 24, 18, 0, 0, tzinfo=UTC)


class _StubVerifier:
    """Verificador JWT falso: solo acepta el access token de prueba."""

    def __init__(self) -> None:
        self.tokens: dict[str, Actor] = {}

    def verify(self, token: str) -> Actor:
        actor = self.tokens.get(token)
        if actor is None:
            raise jwt.InvalidTokenError("token de prueba inválido")
        return actor


def _poll_dto(
    *,
    question: str = "¿Qué día hacemos la reunión?",
    status: str = "open",
    votes_1: int = 0,
    my_option_id: UUID | None = None,
    can_edit: bool = True,
    can_close: bool = True,
    can_delete: bool = True,
) -> Poll:
    voters_1 = [_ACTOR_ID] if votes_1 else []
    return Poll(
        id=_ENCUESTA_ID,
        message_id=_MENSAJE_ID,
        question=question,
        status=status,  # type: ignore[arg-type]
        created_by=_ACTOR_ID,
        created_at=_BASE_TIME,
        closed_at=_BASE_TIME if status == "closed" else None,
        options=[
            PollOption(id=_OPCION_1_ID, text="Lunes", votes=votes_1, voter_ids=voters_1),
            PollOption(id=_OPCION_2_ID, text="Martes", votes=0, voter_ids=[]),
        ],
        my_option_id=my_option_id,
        can_edit=can_edit,
        can_close=can_close,
        can_delete=can_delete,
    )


def _message_dto(poll: Poll) -> Message:
    return Message(
        id=_MENSAJE_ID,
        conversation_id=_CONVERSACION_ID,
        type="poll",
        author=MessageAuthor(id=_ACTOR_ID, alias="johan_dev", display_name="Johan Castillón"),
        content=None,
        poll=poll.model_dump(mode="json"),
        created_at=_BASE_TIME,
    )


class _FakePollRepository:
    """Doble en memoria de `PollRepository`."""

    def __init__(self) -> None:
        self.error: DomainError | None = None
        self.poll = _poll_dto()
        self.last_call: tuple | None = None

    async def create_poll(
        self, actor_id: str, conversation_id: str, question: str, options: list[str]
    ) -> CreatePollResponse:
        if self.error is not None:
            raise self.error
        self.last_call = ("create", actor_id, conversation_id, question, options)
        poll = _poll_dto(question=question)
        return CreatePollResponse(message=_message_dto(poll), poll=poll)

    async def get_poll(self, actor_id: str, poll_id: str) -> Poll:
        if self.error is not None:
            raise self.error
        self.last_call = ("get", actor_id, poll_id)
        return self.poll

    async def update_poll(
        self, actor_id: str, poll_id: str, question: str, options: list[str]
    ) -> Poll:
        if self.error is not None:
            raise self.error
        self.last_call = ("update", actor_id, poll_id, question, options)
        return _poll_dto(question=question)

    async def close_poll(self, actor_id: str, poll_id: str) -> Poll:
        if self.error is not None:
            raise self.error
        self.last_call = ("close", actor_id, poll_id)
        return _poll_dto(status="closed", can_edit=False, can_close=False)

    async def delete_poll(self, actor_id: str, poll_id: str) -> None:
        if self.error is not None:
            raise self.error
        self.last_call = ("delete", actor_id, poll_id)

    async def vote_poll(self, actor_id: str, poll_id: str, option_id: str) -> Poll:
        if self.error is not None:
            raise self.error
        self.last_call = ("vote", actor_id, poll_id, option_id)
        return _poll_dto(
            votes_1=1,
            my_option_id=UUID(option_id),
            can_edit=False,
            can_delete=False,
        )


class _FakeVerifiedProfiles:
    def __init__(self) -> None:
        self.verified = True

    async def is_verified(self, user_id: str) -> bool:
        return self.verified

    async def get_actor_status(self, user_id: str) -> tuple[str, bool]:
        return ("user", False)


@pytest.fixture
def cliente(monkeypatch) -> TestClient:
    fake = _FakePollRepository()
    profiles = _FakeVerifiedProfiles()
    stub = _StubVerifier()
    stub.tokens[_ACCESS_TOKEN] = Actor(id=_ACTOR_ID, email="johan@example.com")
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: stub)

    app = FastAPI()
    app.include_router(polls_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.dependency_overrides[deps.get_poll_repository_dep] = lambda: fake
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: profiles

    client = TestClient(app, raise_server_exceptions=False)
    client.fake = fake  # type: ignore[attr-defined]
    client.profiles = profiles  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


# ------------------------------------------------------- POST .../polls


def test_crear_encuesta_responde_201_con_message_y_poll(cliente: TestClient) -> None:
    response = cliente.post(
        f"/api/conversations/{_CONVERSACION_ID}/polls",
        json={"question": "  ¿Qué día nos vemos?  ", "options": ["Lunes", "Martes"]},
        headers=_HEADERS,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["message"]["type"] == "poll"
    assert body["message"]["poll"]["question"] == "¿Qué día nos vemos?"
    assert body["poll"]["status"] == "open"
    assert len(body["poll"]["options"]) == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "Hola", "options": ["A", "B"]},
        {"question": "a" * 201, "options": ["A", "B"]},
        {"question": "¿Pregunta válida?", "options": ["Única"]},
        {"question": "¿Pregunta válida?", "options": ["1", "2", "3", "4", "5", "6"]},
        {"question": "¿Pregunta válida?", "options": ["A", "   "]},
        {"question": "¿Pregunta válida?", "options": ["A", "b" * 81]},
        {"question": "¿Pregunta válida?", "options": ["Lunes", " lunes "]},
    ],
)
def test_crear_encuesta_rechaza_datos_invalidos_con_422(cliente: TestClient, payload: dict) -> None:
    response = cliente.post(
        f"/api/conversations/{_CONVERSACION_ID}/polls",
        json=payload,
        headers=_HEADERS,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_crear_encuesta_exige_autenticacion_y_verificacion(cliente: TestClient) -> None:
    sin_token = cliente.post(
        f"/api/conversations/{_CONVERSACION_ID}/polls",
        json={"question": "¿Pregunta válida?", "options": ["A", "B"]},
    )
    assert sin_token.status_code == 401

    cliente.profiles.verified = False  # type: ignore[attr-defined]
    sin_verificacion = cliente.post(
        f"/api/conversations/{_CONVERSACION_ID}/polls",
        json={"question": "¿Pregunta válida?", "options": ["A", "B"]},
        headers=_HEADERS,
    )
    assert sin_verificacion.status_code == 403
    assert sin_verificacion.json()["error"]["code"] == "email_not_verified"


# ------------------------------------------------------- GET /api/polls/{id}


def test_obtener_encuesta_devuelve_conteos_y_votantes(cliente: TestClient) -> None:
    cliente.fake.poll = _poll_dto(votes_1=1, my_option_id=_OPCION_1_ID)  # type: ignore[attr-defined]

    response = cliente.get(f"/api/polls/{_ENCUESTA_ID}", headers=_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["my_option_id"] == str(_OPCION_1_ID)
    assert body["options"][0]["votes"] == 1
    assert body["options"][0]["voter_ids"] == [str(_ACTOR_ID)]


def test_obtener_encuesta_no_visible_responde_404(cliente: TestClient) -> None:
    cliente.fake.error = NotFoundError("La encuesta no está disponible.")  # type: ignore[attr-defined]

    response = cliente.get(f"/api/polls/{_ENCUESTA_ID}", headers=_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# ------------------------------------------------------- PATCH /api/polls/{id}


def test_editar_encuesta_antes_de_votos_responde_200(cliente: TestClient) -> None:
    response = cliente.patch(
        f"/api/polls/{_ENCUESTA_ID}",
        json={"question": "Pregunta editada", "options": ["Opción 1", "Opción 2"]},
        headers=_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["question"] == "Pregunta editada"


def test_editar_encuesta_con_votos_responde_422_poll_locked(cliente: TestClient) -> None:
    cliente.fake.error = DomainError(  # type: ignore[attr-defined]
        ErrorCode.POLL_LOCKED,
        "La encuesta ya tiene votos y no puede modificarse.",
        status_code=422,
    )

    response = cliente.patch(
        f"/api/polls/{_ENCUESTA_ID}",
        json={"question": "Pregunta editada", "options": ["Opción 1", "Opción 2"]},
        headers=_HEADERS,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "poll_locked"


def test_editar_encuesta_ajena_responde_403(cliente: TestClient) -> None:
    cliente.fake.error = ForbiddenError("Solo el creador puede editar.")  # type: ignore[attr-defined]

    response = cliente.patch(
        f"/api/polls/{_ENCUESTA_ID}",
        json={"question": "Pregunta editada", "options": ["Opción 1", "Opción 2"]},
        headers=_HEADERS,
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


# ------------------------------------------------------- POST /api/polls/{id}/close


def test_cerrar_encuesta_devuelve_estado_closed(cliente: TestClient) -> None:
    response = cliente.post(f"/api/polls/{_ENCUESTA_ID}/close", headers=_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "closed"
    assert body["closed_at"] is not None


def test_cerrar_encuesta_ya_cerrada_responde_422_poll_closed(cliente: TestClient) -> None:
    cliente.fake.error = DomainError(  # type: ignore[attr-defined]
        ErrorCode.POLL_CLOSED,
        "La encuesta ya está cerrada.",
        status_code=422,
    )

    response = cliente.post(f"/api/polls/{_ENCUESTA_ID}/close", headers=_HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "poll_closed"


# ------------------------------------------------------- DELETE /api/polls/{id}


def test_eliminar_encuesta_sin_votos_responde_204(cliente: TestClient) -> None:
    response = cliente.delete(f"/api/polls/{_ENCUESTA_ID}", headers=_HEADERS)

    assert response.status_code == 204


def test_eliminar_encuesta_con_votos_responde_422_poll_has_votes(cliente: TestClient) -> None:
    cliente.fake.error = DomainError(  # type: ignore[attr-defined]
        ErrorCode.POLL_HAS_VOTES,
        "No puedes eliminar una encuesta que ya tiene votos.",
        status_code=422,
    )

    response = cliente.delete(f"/api/polls/{_ENCUESTA_ID}", headers=_HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "poll_has_votes"


# ------------------------------------------------------- PUT /api/polls/{id}/vote


def test_votar_encuesta_responde_200_con_mi_opcion(cliente: TestClient) -> None:
    response = cliente.put(
        f"/api/polls/{_ENCUESTA_ID}/vote",
        json={"option_id": str(_OPCION_1_ID)},
        headers=_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["my_option_id"] == str(_OPCION_1_ID)
    assert body["can_edit"] is False
    assert body["can_delete"] is False


def test_votar_encuesta_cerrada_responde_422_poll_closed(cliente: TestClient) -> None:
    cliente.fake.error = DomainError(  # type: ignore[attr-defined]
        ErrorCode.POLL_CLOSED,
        "La encuesta está cerrada.",
        status_code=422,
    )

    response = cliente.put(
        f"/api/polls/{_ENCUESTA_ID}/vote",
        json={"option_id": str(_OPCION_1_ID)},
        headers=_HEADERS,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "poll_closed"


def test_votar_sin_membresia_activa_responde_403_not_member(cliente: TestClient) -> None:
    cliente.fake.error = DomainError(  # type: ignore[attr-defined]
        ErrorCode.NOT_MEMBER,
        "Solo los integrantes activos pueden votar.",
        status_code=403,
    )

    response = cliente.put(
        f"/api/polls/{_ENCUESTA_ID}/vote",
        json={"option_id": str(_OPCION_1_ID)},
        headers=_HEADERS,
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_member"


# ------------------------------------------------------- Reglas puras del repo


def test_repositorio_valida_duplicados_y_longitud_antes_de_abrir_transaccion() -> None:
    with pytest.raises(ValidationError):
        PollRepository._validate_payload("abc", ["A", "B"])

    with pytest.raises(ValidationError):
        PollRepository._validate_payload("¿Pregunta válida?", ["Sí", " sí "])
