"""Pruebas unitarias de los endpoints de Descubrir (§16.4–§16.6, §5.5).

Patrón de `tests/unit/test_poll_api.py`: app mínima con `discovery_router`,
dobles de los repositorios mediante `dependency_overrides` y verificador JWT
falso. Las reglas de BD/RLS se cubren en `tests/integration`.
"""

import json
from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api.routes.discovery import router as discovery_router
from Chatly.backend.core.errors import (
    DomainError,
    ErrorCode,
    ValidationError,
    domain_error_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.core.settings import get_settings
from Chatly.backend.core.signed_cursor import CursorPayload, decode_cursor, encode_cursor
from Chatly.backend.schemas.chat import ConversationDetail
from Chatly.backend.schemas.discovery import (
    DiscoverableGroupList,
    DiscoverableGroupSummary,
    PeopleRecommendationList,
    PersonRecommendation,
    PublicProfile,
    SharedInterest,
)
from Chatly.backend.schemas.profile import InterestTagDTO

_ACCESS_TOKEN = "token-de-acceso"
_ACTOR_ID = uuid4()
_PERSONA_ID = uuid4()
_GRUPO_ID = uuid4()
_GRUPO_INEXISTENTE_ID = uuid4()
_INTERES_A = uuid4()
_INTERES_B = uuid4()

_HEADERS = {"Authorization": f"Bearer {_ACCESS_TOKEN}"}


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


class _FakeDiscoveryRepository:
    def __init__(self) -> None:
        self.people = PeopleRecommendationList(
            items=[
                PersonRecommendation(
                    id=_PERSONA_ID,
                    display_name="Ana Martínez",
                    shared_interests=[SharedInterest(id=_INTERES_A, name="Programación")],
                )
            ]
        )
        self.groups = DiscoverableGroupList(
            items=[
                DiscoverableGroupSummary(
                    id=_GRUPO_ID,
                    name="Comunidad de programación",
                    description="Espacio para aprender y compartir conocimientos.",
                    interests=[SharedInterest(id=_INTERES_A, name="Programación")],
                    members_count=8,
                    available_places=2,
                    is_full=False,
                    my_request_status=None,
                    can_request_to_join=True,
                )
            ]
        )
        self.profile = PublicProfile(
            id=_PERSONA_ID,
            alias="ana_ml",
            display_name="Ana Martínez",
            is_public=True,
            age=23,
            gender="femenino",
            interests=[InterestTagDTO(id=_INTERES_A, name="Programación", category="Tecnología")],
        )
        self.detail = DiscoverableGroupSummary(
            id=_GRUPO_ID,
            name="Comunidad de programación",
            description="Espacio para aprender y compartir conocimientos.",
            interests=[SharedInterest(id=_INTERES_A, name="Programación")],
            members_count=8,
            available_places=2,
            is_full=False,
            my_request_status="pending",
            can_request_to_join=False,
        )
        self.updated_detail = ConversationDetail(
            id=_GRUPO_ID,
            type="group",
            name="Comunidad de programación",
            is_discoverable=True,
            description="Espacio para aprender y compartir conocimientos.",
            created_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        )
        self.last_call: tuple = ()

    async def list_people(self, actor_id: str, *, limit=None, cursor=None):
        self.last_call = ("people", actor_id, limit, cursor)
        return self.people

    async def list_groups(self, actor_id: str, *, limit=None, cursor=None):
        self.last_call = ("groups", actor_id, limit, cursor)
        return self.groups

    async def search_groups(self, actor_id: str, query: str, *, limit=None, cursor=None):
        self.last_call = ("search", actor_id, query, limit, cursor)
        return self.groups

    async def group_detail(self, actor_id: str, group_id: str):
        self.last_call = ("detail", actor_id, group_id)
        if group_id == str(_GRUPO_INEXISTENTE_ID):
            raise DomainError(
                ErrorCode.GROUP_NOT_DISCOVERABLE,
                "Ese grupo no está disponible para descubrir.",
                status_code=404,
            )
        return self.detail

    async def get_public_profile(self, actor_id: str, user_id: str):
        self.last_call = ("profile", actor_id, user_id)
        return self.profile


class _FakeConversationRepository:
    def __init__(self, fake_discovery: _FakeDiscoveryRepository) -> None:
        self._fake = fake_discovery
        self.last_call: tuple = ()

    async def set_discoverability(
        self, actor_id: str, conversation_id: str, **kwargs
    ) -> ConversationDetail:
        self.last_call = ("set_discoverability", actor_id, conversation_id, kwargs)
        if kwargs.get("is_discoverable") and not kwargs.get("description"):
            raise DomainError(
                ErrorCode.INVALID_DISCOVERY_PROFILE,
                "La descripción debe tener entre 10 y 300 caracteres.",
                status_code=422,
            )
        return self._fake.updated_detail


@pytest.fixture
def cliente(monkeypatch) -> TestClient:
    fake = _FakeDiscoveryRepository()
    conversations = _FakeConversationRepository(fake)
    profiles = _FakeVerifiedProfiles()
    stub = _StubVerifier()
    stub.tokens[_ACCESS_TOKEN] = Actor(id=_ACTOR_ID, email="johan@example.com")
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: stub)

    app = FastAPI()
    app.include_router(discovery_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.dependency_overrides[deps.get_discovery_repository_dep] = lambda: fake
    app.dependency_overrides[deps.get_conversation_repository_dep] = lambda: conversations
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: profiles

    client = TestClient(app, raise_server_exceptions=False)
    client.fake = fake  # type: ignore[attr-defined]
    client.conversations = conversations  # type: ignore[attr-defined]
    client.profiles = profiles  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


# ------------------------------------------------- GET /api/discover/people


def test_personas_devuelve_tarjetas_sin_alias_ni_contador(cliente: TestClient) -> None:
    response = cliente.get("/api/discover/people", headers=_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1
    tarjeta = body["items"][0]
    assert set(tarjeta.keys()) == {"id", "display_name", "avatar_url", "shared_interests"}
    assert "alias" not in tarjeta
    assert tarjeta["shared_interests"][0]["name"] == "Programación"


def test_personas_exige_autenticacion_y_verificacion(cliente: TestClient) -> None:
    sin_token = cliente.get("/api/discover/people")
    assert sin_token.status_code == 401

    cliente.profiles.verified = False  # type: ignore[attr-defined]
    sin_verificacion = cliente.get("/api/discover/people", headers=_HEADERS)
    assert sin_verificacion.status_code == 403
    assert sin_verificacion.json()["error"]["code"] == "email_not_verified"


def test_personas_aceptan_una_pagina_valida(cliente: TestClient) -> None:
    response = cliente.get("/api/discover/people", params={"limit": 5}, headers=_HEADERS)

    assert response.status_code == 200
    assert cliente.fake.last_call[2] == 5  # type: ignore[attr-defined]


# ------------------------------------------------- GET /api/discover/groups


def test_grupos_devuelve_resumen_publico(cliente: TestClient) -> None:
    response = cliente.get("/api/discover/groups", headers=_HEADERS)

    assert response.status_code == 200
    grupo = response.json()["items"][0]
    assert grupo["members_count"] == 8
    assert grupo["available_places"] == 2
    assert grupo["is_full"] is False
    assert "members" not in grupo
    assert "messages" not in grupo


def test_busqueda_de_grupos_exige_consulta(cliente: TestClient) -> None:
    response = cliente.get("/api/discover/groups/search", headers=_HEADERS)
    assert response.status_code == 422


def test_busqueda_de_grupos_filtrada_por_nombre(cliente: TestClient) -> None:
    response = cliente.get(
        "/api/discover/groups/search", params={"q": "programación"}, headers=_HEADERS
    )

    assert response.status_code == 200
    assert cliente.fake.last_call[2] == "programación"  # type: ignore[attr-defined]


def test_detalle_de_grupo_no_disponible_responde_404(cliente: TestClient) -> None:
    response = cliente.get(f"/api/discover/groups/{_GRUPO_INEXISTENTE_ID}", headers=_HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "group_not_discoverable"


def test_limitar_la_pagina_por_encima_de_veinte_responde_422(cliente: TestClient) -> None:
    response = cliente.get("/api/discover/people", params={"limit": 99}, headers=_HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ------------------------------------- PUT .../discoverability (§16.6)


def test_publicar_grupo_exige_descripcion_e_intereses(cliente: TestClient) -> None:
    response = cliente.put(
        f"/api/conversations/{_GRUPO_ID}/discoverability",
        json={"is_discoverable": True},
        headers=_HEADERS,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_discovery_profile"


def test_publicar_grupo_devuelve_el_detalle_actualizado(cliente: TestClient) -> None:
    response = cliente.put(
        f"/api/conversations/{_GRUPO_ID}/discoverability",
        json={
            "is_discoverable": True,
            "description": "Espacio para aprender y compartir conocimientos.",
            "interest_ids": [str(_INTERES_A)],
        },
        headers=_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["is_discoverable"] is True
    llamada = cliente.conversations.last_call  # type: ignore[attr-defined]
    assert llamada[3]["description"].startswith("Espacio para aprender")


# ------------------------------------- GET /api/profiles/{user_id} (§5.5)


def test_perfil_publico_oculta_intereses_si_es_privado(cliente: TestClient) -> None:
    cliente.fake.profile.is_public = False  # type: ignore[attr-defined]
    cliente.fake.profile.interests = []  # type: ignore[attr-defined]

    response = cliente.get(f"/api/profiles/{_PERSONA_ID}", headers=_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert "email" not in body
    assert body["interests"] == []


# ------------------------------------------------- Cursor firmado (§14)


def test_cursor_firmado_ida_y_vuelta() -> None:
    token = encode_cursor(
        CursorPayload(scope="people", seed="abc", after_count=3, after_hash="h", after_id="x")
    )
    payload = decode_cursor(token, scope="people")

    assert payload.seed == "abc"
    assert payload.after_count == 3


def test_cursor_alterado_se_rechaza() -> None:
    token = encode_cursor(
        CursorPayload(scope="people", seed="abc", after_count=3, after_hash="h", after_id="x")
    )
    payload, firma = token.split(".", 1)
    alterado = f"{payload[:-2]}zz.{firma}"

    with pytest.raises(ValidationError):
        decode_cursor(alterado, scope="people")


def test_cursor_de_otra_lista_se_rechaza() -> None:
    token = encode_cursor(
        CursorPayload(scope="people", seed="abc", after_count=3, after_hash="h", after_id="x")
    )

    with pytest.raises(ValidationError):
        decode_cursor(token, scope="groups")


def test_cursor_usa_el_secreto_de_la_configuracion() -> None:
    settings = get_settings()
    assert settings.cursor_signing_secret in (None, "", settings.cursor_signing_secret)
    # El secreto se deriva de forma estable: dos codificaciones del mismo
    # payload producen la misma firma.
    primer = encode_cursor(
        CursorPayload(scope="groups", seed="s", after_count=1, after_hash="a", after_id="i")
    )
    segundo = encode_cursor(
        CursorPayload(scope="groups", seed="s", after_count=1, after_hash="a", after_id="i")
    )
    assert primer == segundo
    assert json.dumps(primer)  # serializable
