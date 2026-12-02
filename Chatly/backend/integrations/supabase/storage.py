"""Cliente REST para validar objetos y firmar URLs del bucket privado de avatares.

La service-role key se utiliza exclusivamente en el backend. Las URLs se
cachean por ruta durante nueve minutos, antes de que caduquen a los diez.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from functools import lru_cache
from urllib.parse import quote

import httpx

from Chatly.backend.core.errors import DomainError, ErrorCode, NotFoundError
from Chatly.backend.core.settings import get_settings

logger = logging.getLogger(__name__)

_SIGNED_URL_TTL_SECONDS = 600
_CACHE_TTL_SECONDS = 540
_INTERNAL_MESSAGE = "No se pudo validar la fotografía. Inténtalo de nuevo."


class SupabaseStorageClient:
    """Cliente mínimo de Storage REST autenticado con una service-role key."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        bucket: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if base_url is None or api_key is None or bucket is None:
            settings = get_settings()
            if base_url is None:
                base_url = settings.supabase_url
            if api_key is None:
                api_key = settings.supabase_service_role_key.get_secret_value()
            if bucket is None:
                bucket = settings.supabase_avatars_bucket
        assert base_url is not None and api_key is not None and bucket is not None
        self._base_url = base_url.rstrip("/")
        key = api_key
        self._bucket = bucket
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(15.0),
            headers={
                "apikey": key,
                "Authorization": f"Bearer {key}",
                "User-Agent": "chatly-backend/1.0",
            },
            transport=transport,
            follow_redirects=False,
        )
        self._signed_url_cache: dict[str, tuple[float, str]] = {}

    async def head_object(self, object_path: str) -> tuple[str, int]:
        """Devuelve MIME y tamaño del objeto o 404 si no existe."""
        response = await self._send_request(
            "HEAD", f"/storage/v1/object/{self._bucket_path(object_path)}"
        )
        content_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0].lower()
        try:
            size = int(response.headers.get("content-length", ""))
        except ValueError:
            size = 0
        return content_type, size

    async def create_signed_url(self, object_path: str, expires: int = 600) -> str:
        """Firma una URL de lectura del objeto por el número de segundos indicado."""
        if expires <= 0:
            raise ValueError("expires debe ser mayor que cero")
        body = await self._request(
            "POST",
            f"/storage/v1/object/sign/{self._bucket_path(object_path)}",
            json={"expiresIn": expires},
        )
        signed_url = body.get("signedURL") or body.get("signedUrl")
        if not isinstance(signed_url, str) or not signed_url:
            raise DomainError(
                ErrorCode.INTERNAL_ERROR,
                "No se pudo generar el enlace temporal de la fotografía.",
                status_code=502,
            )
        if signed_url.startswith(("https://", "http://")):
            return signed_url
        path = signed_url if signed_url.startswith("/") else f"/{signed_url}"
        if path.startswith("/object/"):
            path = f"/storage/v1{path}"
        return f"{self._base_url}{path}"

    async def resolve_avatar_url(self, object_path: str | None) -> str | None:
        """Resuelve una ruta a URL firmada; rutas vacías se traducen a `None`."""
        if not object_path:
            return None
        now = time.monotonic()
        cached = self._signed_url_cache.get(object_path)
        if cached is not None and cached[0] > now:
            return cached[1]
        try:
            signed_url = await self.create_signed_url(object_path, expires=_SIGNED_URL_TTL_SECONDS)
        except NotFoundError:
            return None
        except DomainError:
            # Lectura tolerante a fallos: un Storage caído o mal configurado no
            # debe tumbar listados de chat, perfil o Descubrir. Se muestra el
            # avatar predeterminado y no se cachea el fallo para reintentar.
            logger.warning(
                "No se pudo firmar la URL del avatar %s; se usará el predeterminado",
                object_path,
            )
            return None
        self._signed_url_cache[object_path] = (time.monotonic() + _CACHE_TTL_SECONDS, signed_url)
        return signed_url

    async def resolve_avatar_urls(
        self, object_paths: Iterable[str | None]
    ) -> dict[str, str | None]:
        """Firma rutas distintas en paralelo y conserva rutas sin objeto como `None`."""
        paths = list(dict.fromkeys(path for path in object_paths if path))
        if not paths:
            return {}
        urls = await asyncio.gather(*(self.resolve_avatar_url(path) for path in paths))
        return dict(zip(paths, urls, strict=True))

    async def aclose(self) -> None:
        """Cierra el cliente HTTP subyacente."""
        await self._client.aclose()

    def _bucket_path(self, object_path: str) -> str:
        return f"{quote(self._bucket, safe='')}/{quote(object_path, safe='/')}"

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, int] | None = None,
    ) -> dict[str, object]:
        response = await self._send_request(method, path, json=json)
        try:
            body = response.json()
        except ValueError:
            raise DomainError(
                ErrorCode.INTERNAL_ERROR,
                "El almacenamiento devolvió una respuesta no válida.",
                status_code=502,
            ) from None
        if not isinstance(body, dict):
            raise DomainError(
                ErrorCode.INTERNAL_ERROR,
                "El almacenamiento devolvió una respuesta no válida.",
                status_code=502,
            )
        return body

    async def _send_request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, int] | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(method, path, json=json)
        except httpx.HTTPError:
            logger.warning("Supabase Storage no disponible en %s %s", method, path)
            raise DomainError(
                ErrorCode.INTERNAL_ERROR,
                "No hay conexión con el almacenamiento de fotografías. Inténtalo de nuevo.",
                status_code=503,
            ) from None

        if response.status_code == 404:
            raise NotFoundError("No encontramos la fotografía indicada.")
        if response.is_error:
            if response.status_code in (400, 413, 415, 422):
                raise DomainError(
                    ErrorCode.INVALID_AVATAR,
                    "La fotografía no tiene un formato o una ruta permitidos.",
                    status_code=422,
                )
            logger.warning(
                "Supabase Storage respondió %s en %s",
                response.status_code,
                response.request.url.path,
            )
            raise DomainError(
                ErrorCode.INTERNAL_ERROR,
                _INTERNAL_MESSAGE,
                status_code=502 if response.status_code < 500 else 503,
            )
        return response


@lru_cache
def get_storage_client() -> SupabaseStorageClient:
    """Instancia única del cliente de Storage por proceso."""
    return SupabaseStorageClient()
