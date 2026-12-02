"""Pruebas aisladas del cliente privado de Storage."""

import asyncio
from collections import Counter

import httpx
import pytest

from Chatly.backend.core.errors import DomainError, NotFoundError
from Chatly.backend.integrations.supabase.storage import SupabaseStorageClient


def test_head_object_devuelve_mime_y_tamano() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "HEAD"
        assert request.url.path == "/storage/v1/object/avatars/user-id/photo.webp"
        assert request.headers["apikey"] == "service-role-test-key"
        return httpx.Response(
            200,
            headers={"content-type": "image/webp", "content-length": "1536"},
            request=request,
        )

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> tuple[str, int]:
        try:
            return await client.head_object("user-id/photo.webp")
        finally:
            await client.aclose()

    assert asyncio.run(request()) == ("image/webp", 1536)


def test_head_object_ausente_devuelve_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, request=request)

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> None:
        try:
            with pytest.raises(NotFoundError):
                await client.head_object("user-id/missing.jpg")
        finally:
            await client.aclose()

    asyncio.run(request())


def test_create_signed_url_normaliza_ruta_y_envia_expiracion() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.raw_path.startswith(
            b"/storage/v1/object/sign/avatars/user-id/photo%20one.jpg"
        )
        assert request.read() == b'{"expiresIn":600}'
        return httpx.Response(
            200, json={"signedURL": "/object/sign/avatars/user/photo?token=abc"}, request=request
        )

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> str:
        try:
            return await client.create_signed_url("user-id/photo one.jpg")
        finally:
            await client.aclose()

    signed = asyncio.run(request())
    assert (
        signed == "https://storage.example.test/storage/v1/object/sign/avatars/user/photo?token=abc"
    )


def test_resolve_urls_usa_cache_ttl_y_omite_rutas_vacias(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    calls: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        calls[request.url.path] += 1
        return httpx.Response(
            200,
            json={"signedURL": f"/object/sign/avatars/photo-{calls[request.url.path]}"},
            request=request,
        )

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(
        "Chatly.backend.integrations.supabase.storage.time.monotonic", lambda: now[0]
    )

    async def resolve() -> tuple[
        str | None, dict[str, str | None], dict[str, str | None], str | None
    ]:
        try:
            empty = await client.resolve_avatar_url(None)
            first = await client.resolve_avatar_urls(
                ["user-id/photo.jpg", None, "user-id/photo.jpg"]
            )
            second = await client.resolve_avatar_urls(["user-id/photo.jpg"])
            now[0] += 541
            refreshed = await client.resolve_avatar_url("user-id/photo.jpg")
            return empty, first, second, refreshed
        finally:
            await client.aclose()

    empty, first, second, refreshed = asyncio.run(resolve())
    assert empty is None
    assert len(first) == 1
    assert first["user-id/photo.jpg"] == second["user-id/photo.jpg"]
    assert refreshed != first["user-id/photo.jpg"]
    assert sum(calls.values()) == 2


def test_resolve_avatar_url_degrada_a_none_si_storage_falla() -> None:
    """Un fallo de Storage en lectura no propaga la excepción ni se cachea."""
    calls = Counter[str]()

    def handler(request: httpx.Request) -> httpx.Response:
        calls[request.url.path] += 1
        return httpx.Response(503, request=request)

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> tuple[str | None, str | None]:
        try:
            first = await client.resolve_avatar_url("user-id/photo.jpg")
            second = await client.resolve_avatar_url("user-id/photo.jpg")
            return first, second
        finally:
            await client.aclose()

    first, second = asyncio.run(request())
    assert first is None
    assert second is None
    # El fallo no se cachea: cada lectura reintenta la firma.
    assert sum(calls.values()) == 2


def test_resolve_avatar_urls_degrada_rutas_individuales() -> None:
    """Un 404 o un 5xx se traducen a `None` sin afectar al resto del lote."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "missing" in request.url.path:
            return httpx.Response(404, request=request)
        if "broken" in request.url.path:
            return httpx.Response(500, request=request)
        return httpx.Response(
            200, json={"signedURL": "/object/sign/avatars/ok?token=abc"}, request=request
        )

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> dict[str, str | None]:
        try:
            return await client.resolve_avatar_urls(
                ["user-id/ok.jpg", "user-id/missing.jpg", "user-id/broken.jpg"]
            )
        finally:
            await client.aclose()

    resolved = asyncio.run(request())
    assert resolved["user-id/ok.jpg"] is not None
    assert resolved["user-id/missing.jpg"] is None
    assert resolved["user-id/broken.jpg"] is None


def test_create_signed_url_sigue_fallando_en_escritura() -> None:
    """La ruta de subida usa `create_signed_url`, que debe fallar de forma dura."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=request)

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> None:
        try:
            with pytest.raises(DomainError):
                await client.create_signed_url("user-id/photo.jpg")
        finally:
            await client.aclose()

    asyncio.run(request())


def test_resolve_avatar_url_no_cachea_un_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, request=request)

    client = SupabaseStorageClient(
        base_url="https://storage.example.test",
        api_key="service-role-test-key",
        bucket="avatars",
        transport=httpx.MockTransport(handler),
    )

    async def request() -> str | None:
        try:
            return await client.resolve_avatar_url("user-id/missing.jpg")
        finally:
            await client.aclose()

    assert asyncio.run(request()) is None
