"""Pruebas de contrato para subir y quitar la fotografía propia."""

from collections.abc import Iterator
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from Chatly.backend.api import deps
from Chatly.backend.api import rate_limits as rate_limit_deps
from Chatly.backend.api.routes.profile import router as profile_router
from Chatly.backend.core.errors import (
    DomainError,
    ErrorCode,
    NotFoundError,
    domain_error_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import Actor
from Chatly.backend.core.rate_limit import get_rate_limiter

_ACCESS_TOKEN = "avatar-test-token"
_ACTOR_ID = uuid4()
_HEADERS = {"Authorization": f"Bearer {_ACCESS_TOKEN}"}


class _StubVerifier:
    def __init__(self) -> None:
        self.tokens = {_ACCESS_TOKEN: Actor(id=_ACTOR_ID, email="demo@example.test")}

    def verify(self, token: str) -> Actor:
        actor = self.tokens.get(token)
        if actor is None:
            raise jwt.InvalidTokenError("token inválido")
        return actor


class _FakeProfileRepository:
    def __init__(self) -> None:
        self.avatar_path: str | None = None
        self.updated: list[tuple[str, str]] = []
        self.cleared: list[str] = []

    async def get_actor_status(self, user_id: str) -> tuple[str, bool]:
        return ("user", False)

    async def is_verified(self, user_id: str) -> bool:
        return True

    async def update_avatar(self, user_id: str, object_path: str) -> None:
        self.updated.append((user_id, object_path))
        self.avatar_path = object_path

    async def clear_avatar(self, user_id: str) -> None:
        self.cleared.append(user_id)
        self.avatar_path = None


class _Settings:
    rate_limit_discover_per_minute = 30
    rate_limit_join_request_create_per_minute = 10
    rate_limit_join_request_query_per_minute = 60
    rate_limit_avatar_upload_per_minute = 10


class _FakeStorageClient:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, int]] = {}
        self.missing: set[str] = set()
        self.checked: list[str] = []

    async def head_object(self, object_path: str) -> tuple[str, int]:
        self.checked.append(object_path)
        if object_path in self.missing:
            raise NotFoundError("No encontramos la fotografía indicada.")
        return self.objects.get(object_path, ("image/jpeg", 1024))

    async def resolve_avatar_url(self, object_path: str | None) -> str | None:
        if object_path is None:
            return None
        return f"https://storage.example.test/signed/{object_path}"

    async def create_signed_url(self, object_path: str, expires: int = 600) -> str:
        return f"https://storage.example.test/signed/{object_path}"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    fake_profiles = _FakeProfileRepository()
    fake_storage = _FakeStorageClient()
    verifier = _StubVerifier()
    monkeypatch.setattr(deps, "get_jwt_verifier", lambda: verifier)
    monkeypatch.setattr(rate_limit_deps, "get_settings", lambda: _Settings())
    get_rate_limiter().reset()

    app = FastAPI()
    app.include_router(profile_router)
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.dependency_overrides[deps.get_profile_repository_dep] = lambda: fake_profiles
    app.dependency_overrides[deps.get_storage_client_dep] = lambda: fake_storage
    test_client = TestClient(app, raise_server_exceptions=False)
    test_client.profiles = fake_profiles  # type: ignore[attr-defined]
    test_client.storage = fake_storage  # type: ignore[attr-defined]
    yield test_client
    app.dependency_overrides.clear()
    get_rate_limiter().reset()


def _path(actor_id: UUID = _ACTOR_ID, suffix: str = "jpg") -> str:
    return f"{actor_id}/{uuid4()}.{suffix}"


def test_subida_valida_devuelve_url_firmada_y_guarda_ruta(client: TestClient) -> None:
    object_path = _path()

    response = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": object_path})

    assert response.status_code == 200
    assert response.json()["avatar_url"] == f"https://storage.example.test/signed/{object_path}"
    assert client.profiles.updated == [(str(_ACTOR_ID), object_path)]  # type: ignore[attr-defined]


def test_formato_de_ruta_invalido_responde_invalid_avatar(client: TestClient) -> None:
    response = client.post(
        "/api/me/avatar", headers=_HEADERS, json={"object_path": f"{_ACTOR_ID}/no-es-uuid.jpg"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.INVALID_AVATAR.value
    assert not client.storage.checked  # type: ignore[attr-defined]


def test_mime_invalido_responde_invalid_avatar(client: TestClient) -> None:
    object_path = _path()
    client.storage.objects[object_path] = ("image/png", 1024)  # type: ignore[attr-defined]

    response = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": object_path})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.INVALID_AVATAR.value
    assert not client.profiles.updated  # type: ignore[attr-defined]


def test_tamano_excesivo_responde_invalid_avatar(client: TestClient) -> None:
    object_path = _path()
    client.storage.objects[object_path] = ("image/jpeg", 2 * 1024 * 1024 + 1)  # type: ignore[attr-defined]

    response = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": object_path})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.INVALID_AVATAR.value
    assert not client.profiles.updated  # type: ignore[attr-defined]


def test_ruta_de_otra_carpeta_responde_invalid_avatar(client: TestClient) -> None:
    response = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": _path(uuid4())})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.INVALID_AVATAR.value
    assert not client.storage.checked  # type: ignore[attr-defined]


def test_objeto_ausente_responde_not_found(client: TestClient) -> None:
    object_path = _path()
    client.storage.missing.add(object_path)  # type: ignore[attr-defined]

    response = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": object_path})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert not client.profiles.updated  # type: ignore[attr-defined]


def test_quitar_avatar_limpia_solo_la_referencia(client: TestClient) -> None:
    response = client.delete("/api/me/avatar", headers=_HEADERS)

    assert response.status_code == 204
    assert client.profiles.cleared == [str(_ACTOR_ID)]  # type: ignore[attr-defined]


def test_rate_limit_bloquea_cargas_adicionales(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _SingleUploadSettings(_Settings):
        rate_limit_avatar_upload_per_minute = 1

    monkeypatch.setattr(rate_limit_deps, "get_settings", lambda: _SingleUploadSettings())
    first = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": _path()})
    second = client.post("/api/me/avatar", headers=_HEADERS, json={"object_path": _path()})

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == ErrorCode.RATE_LIMITED.value
