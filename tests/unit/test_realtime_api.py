"""Pruebas de los endpoints de Realtime (§9 de realtime-events.md).

Patrón de `tests/unit/test_message_api.py`: app mínima con el router,
dobles de repositorios vía `dependency_overrides`, verificador JWT falso y
registro Realtime sustituible. Sin red ni base de datos.
"""

from asyncio import run as asyncio_run
from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api.routes.realtime import router as realtime_router
from Chatly.backend.core.errors import (
    DomainError,
    domain_error_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.schemas.chat import (
    ConversationSummary,
    Message,
    MessageAuthor,
)
from Chatly.backend.services.realtime_registry import (
    RealtimeRegistry,
    get_realtime_registry,
    set_realtime_registry,
)

_ACCESS_TOKEN = "token-de-acceso"
_ACTOR_ID = uuid4()
_CONVERSACION_ID = uuid4()
_MENSAJE_ID = uuid4()
_REACCION_ID = uuid4()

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


def _mensaje() -> Message:
    return Message(
        id=_MENSAJE_ID,
        conversation_id=_CONVERSACION_ID,
        type="text",
        author=MessageAuthor(id=_ACTOR_ID, alias="johan_dev", display_name="Johan Castillón"),
        content="Hola en vivo",
        created_at=_BASE_TIME,
    )


def _resumen() -> ConversationSummary:
    return ConversationSummary(
        id=_CONVERSACION_ID,
        type="direct",
        name="Johan Castillón",
        initials="JC",
        last_message_at=_BASE_TIME,
        last_message_preview="Hola en vivo",
        unread_count=1,
        my_role="member",
        members_count=2,
    )


class _FakeMessages:
    """Doble del repositorio de mensajes para el ingest."""

    def __init__(self) -> None:
        self.visible: tuple[UUID, UUID] | None = (_CONVERSACION_ID, _MENSAJE_ID)
        self.message_in_window = True

    async def resolve_entity_conversation(
        self, actor_id: str, kind: str, entity_id: str
    ) -> tuple[UUID, UUID] | None:
        return self.visible

    async def get_recent_message(
        self, actor_id: str, conversation_id: str, message_id: str
    ) -> Message | None:
        return _mensaje() if self.message_in_window else None

    async def recent_messages(self, actor_id: str, conversation_id: str) -> list[Message]:
        return [_mensaje()]


class _FakeConversations:
    """Doble del repositorio de conversaciones para el ingest."""

    def __init__(self) -> None:
        self.summary: ConversationSummary | None = _resumen()
        self.names: list[str] = ["Keller Ríos"]

    async def get_summary(self, actor_id: str, conversation_id: str) -> ConversationSummary | None:
        return self.summary

    async def member_display_names(
        self, actor_id: str, conversation_id: str, user_ids: list[UUID]
    ) -> list[str]:
        return self.names


class _FakeVerifiedProfiles:
    """Doble mínimo del repositorio de perfiles para `VerifiedActor`."""

    async def is_verified(self, user_id: str) -> bool:
        return True

    async def get_actor_status(self, user_id: str) -> tuple[str, bool]:
        return ("user", False)


class _Recorder:
    """Captura los empujes de estado sin depender de la app de Reflex."""

    def __init__(self) -> None:
        self.updates: list[dict] = []
        self.notifications: list[tuple[str, dict]] = []
        self.admin_reloads: list[str] = []


@pytest.fixture
def entorno(monkeypatch) -> TestClient:
    """App mínima con el router realtime y el JWT falso."""
    messages = _FakeMessages()
    conversations = _FakeConversations()
    recorder = _Recorder()
    stub = _StubVerifier()
    stub.tokens[_ACCESS_TOKEN] = Actor(id=_ACTOR_ID, email="johan@example.com")
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: stub)
    monkeypatch.setattr(
        "Chatly.backend.api.routes.realtime.push_conversation_update",
        _push_conversation(recorder),
    )
    monkeypatch.setattr(
        "Chatly.backend.api.routes.realtime.push_notification",
        _push_notification(recorder),
    )
    monkeypatch.setattr(
        "Chatly.backend.api.routes.realtime.push_admin_reports",
        _push_admin_reports(recorder),
    )

    registry = RealtimeRegistry()
    set_realtime_registry(registry)

    app = FastAPI()
    app.include_router(realtime_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.dependency_overrides[deps.get_message_repository_dep] = lambda: messages
    app.dependency_overrides[deps.get_conversation_repository_dep] = lambda: conversations
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: _FakeVerifiedProfiles()

    client = TestClient(app, raise_server_exceptions=False)
    client.fake_messages = messages  # type: ignore[attr-defined]
    client.fake_conversations = conversations  # type: ignore[attr-defined]
    client.recorder = recorder  # type: ignore[attr-defined]
    client.registry = registry  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()
    set_realtime_registry(get_realtime_registry())


def _push_conversation(recorder: _Recorder):
    async def _push(user_id: str, update: dict) -> int:
        recorder.updates.append(update)
        return 1

    return _push


def _push_notification(recorder: _Recorder):
    async def _push(user_id: str, event: str, payload: dict) -> int:
        recorder.notifications.append((event, payload))
        return 1

    return _push


def _push_admin_reports(recorder: _Recorder):
    async def _push(user_id: str) -> int:
        recorder.admin_reloads.append(user_id)
        return 1

    return _push


# ------------------------------------------------------------ /register


def test_register_asocia_el_token_de_la_pestana(entorno: TestClient) -> None:
    response = entorno.post(
        "/api/realtime/register",
        json={"client_token": "pestana-1"},
        headers=_HEADERS,
    )

    assert response.status_code == 204
    tokens = asyncio_run(entorno.registry.tokens_for(str(_ACTOR_ID)))
    assert tokens == ["pestana-1"]


# --------------------------------------------------------------- /ingest


def test_ingest_aplica_el_mensaje_visible(entorno: TestClient) -> None:
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "conversation_id": str(_CONVERSACION_ID),
            "kind": "message",
            "event": "INSERT",
            "entity_id": str(_MENSAJE_ID),
            "sent_at": _BASE_TIME.isoformat(),
            "viewport": "bottom",
        },
        headers=_HEADERS,
    )

    assert response.status_code == 202
    assert response.json() == {"accepted": True}
    update = entorno.recorder.updates[0]  # type: ignore[attr-defined]
    assert update["conversation_id"] == str(_CONVERSACION_ID)
    assert update["message"]["content"] == "Hola en vivo"
    assert update["viewport"] == "bottom"


def test_ingest_resuelve_la_conversacion_de_la_reaccion(entorno: TestClient) -> None:
    """La fila de reacción no trae conversación: el backend la resuelve."""
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "kind": "reaction",
            "event": "INSERT",
            "entity_id": str(_REACCION_ID),
            "sent_at": _BASE_TIME.isoformat(),
        },
        headers=_HEADERS,
    )

    assert response.status_code == 202
    update = entorno.recorder.updates[0]  # type: ignore[attr-defined]
    assert update["conversation_id"] == str(_CONVERSACION_ID)


def test_ingest_devuelve_204_cuando_la_fila_no_es_visible(entorno: TestClient) -> None:
    entorno.fake_messages.visible = None  # type: ignore[attr-defined]
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "kind": "message",
            "event": "INSERT",
            "entity_id": str(_MENSAJE_ID),
            "sent_at": _BASE_TIME.isoformat(),
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    assert entorno.recorder.updates == []  # type: ignore[attr-defined]


def test_ingest_devuelve_204_si_la_pista_no_coincide(entorno: TestClient) -> None:
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "conversation_id": str(uuid4()),
            "kind": "message",
            "event": "INSERT",
            "entity_id": str(_MENSAJE_ID),
            "sent_at": _BASE_TIME.isoformat(),
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204


def test_ingest_devuelve_204_si_el_mensaje_quedo_fuera_del_tramo(
    entorno: TestClient,
) -> None:
    entorno.fake_messages.message_in_window = False  # type: ignore[attr-defined]
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "conversation_id": str(_CONVERSACION_ID),
            "kind": "message",
            "event": "UPDATE",
            "entity_id": str(_MENSAJE_ID),
            "sent_at": _BASE_TIME.isoformat(),
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204


def test_ingest_de_membresia_incluye_los_mensajes_recientes(
    entorno: TestClient,
) -> None:
    response = entorno.post(
        "/api/realtime/ingest",
        json={
            "conversation_id": str(_CONVERSACION_ID),
            "kind": "membership",
            "event": "UPDATE",
            "entity_id": str(_CONVERSACION_ID),
            "sent_at": _BASE_TIME.isoformat(),
        },
        headers=_HEADERS,
    )

    assert response.status_code == 202
    update = entorno.recorder.updates[0]  # type: ignore[attr-defined]
    assert update["messages"][0]["id"] == str(_MENSAJE_ID)
    assert update["summary"]["unread_count"] == 1


def test_notifications_refleja_el_aviso_social(entorno: TestClient) -> None:
    response = entorno.post(
        "/api/realtime/notifications",
        json={
            "event": "join_request.created",
            "payload": {
                "request_id": str(uuid4()),
                "conversation_id": str(_CONVERSACION_ID),
                "sent_at": _BASE_TIME.isoformat(),
            },
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    event, payload = entorno.recorder.notifications[0]  # type: ignore[attr-defined]
    assert event == "join_request.created"


def test_notifications_de_revocacion_quita_la_conversacion(
    entorno: TestClient,
) -> None:
    response = entorno.post(
        "/api/realtime/notifications",
        json={
            "event": "conversation.access_revoked",
            "payload": {"conversation_id": str(_CONVERSACION_ID), "reason": "removed"},
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    updates = entorno.recorder.updates  # type: ignore[attr-defined]
    assert updates[0]["remove"] is True
    assert updates[0]["conversation_id"] == str(_CONVERSACION_ID)


def test_notifications_de_moderacion_recarga_la_bandeja(
    entorno: TestClient,
) -> None:
    """El aviso de moderación relee la bandeja sin refrescar la página."""
    response = entorno.post(
        "/api/realtime/notifications",
        json={
            "event": "moderation.report_created",
            "payload": {"report_id": str(uuid4())},
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    assert entorno.recorder.admin_reloads == [str(_ACTOR_ID)]  # type: ignore[attr-defined]


def test_typing_empuja_los_nombres_resueltos(entorno: TestClient) -> None:
    response = entorno.post(
        "/api/realtime/typing",
        json={
            "conversation_id": str(_CONVERSACION_ID),
            "user_ids": [str(uuid4())],
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    update = entorno.recorder.updates[0]  # type: ignore[attr-defined]
    assert update["kind"] == "typing"
    assert update["names"] == ["Keller Ríos"]


def test_typing_devuelve_204_sin_conversacion_visible(entorno: TestClient) -> None:
    entorno.fake_conversations.summary = None  # type: ignore[attr-defined]
    response = entorno.post(
        "/api/realtime/typing",
        json={
            "conversation_id": str(_CONVERSACION_ID),
            "user_ids": [str(uuid4())],
        },
        headers=_HEADERS,
    )

    assert response.status_code == 204
    assert entorno.recorder.updates == []  # type: ignore[attr-defined]


def test_los_endpoints_exigen_sesion(entorno: TestClient) -> None:
    assert entorno.post("/api/realtime/register", json={"client_token": "t"}).status_code == 401
    assert entorno.post("/api/realtime/ingest", json={}).status_code == 401
    aviso = {"event": "discover.person_hidden"}
    assert entorno.post("/api/realtime/notifications", json=aviso).status_code == 401
    typing = {"conversation_id": str(_CONVERSACION_ID)}
    assert entorno.post("/api/realtime/typing", json=typing).status_code == 401
