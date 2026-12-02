"""Cursor opaco y firmado para la paginación de Descubrir (§14, Q125, Q148).

El cursor es un token binario codificado en base64url: cabecera + payload JSON
+ firma HMAC-SHA256 con un secreto de la aplicación. El cliente no lo
interpreta ni lo modifica; un cursor alterado se rechaza con
`validation_error`.

El payload conserva la semilla de ordenación para que varias páginas de la
misma lista mantengan el orden `md5(seed || ':' || id)`, y la última clave
(`after_count`, `after_hash`, `after_id`) para paginar sin desfases.
"""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

from Chatly.backend.core.errors import ValidationError
from Chatly.backend.core.settings import get_settings

_VERSION = 1
_INVALID_MESSAGE = "El cursor de paginación no es válido. Vuelve a abrir Descubrir."


def _secret() -> bytes:
    """Secreto HMAC: reutiliza la configuración de la app.

    Prioriza `cursor_signing_secret`; si no está configurado, deriva de la URL
    de Supabase (estable entre procesos). No hace falta una variable nueva.
    """
    settings = get_settings()
    seed = settings.cursor_signing_secret or settings.supabase_jwks_url or settings.database_url
    return hashlib.sha256(str(seed).encode("utf-8")).digest()


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


@dataclass(frozen=True)
class CursorPayload:
    """Contenido firmado de un cursor de Descubrir.

    `scope` distingue personas de grupos (y la búsqueda) para que un cursor de
    una lista no sirva en otra. `seed` se conserva entre páginas.
    """

    scope: str
    seed: str
    after_count: int
    after_hash: str
    after_id: str


def encode_cursor(payload: CursorPayload) -> str:
    """Serializa y firma el cursor."""
    body: dict[str, Any] = {
        "v": _VERSION,
        "scope": payload.scope,
        "seed": payload.seed,
        "after_count": payload.after_count,
        "after_hash": payload.after_hash,
        "after_id": payload.after_id,
    }
    payload_bytes = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = hmac.new(_secret(), payload_bytes, hashlib.sha256).digest()
    return f"{_b64_encode(payload_bytes)}.{_b64_encode(signature)}"


def decode_cursor(cursor: str, *, scope: str) -> CursorPayload:
    """Verifica la firma y el ámbito; lanza `validation_error` si no cuadra."""
    try:
        payload_part, signature_part = cursor.split(".", 1)
        payload_bytes = _b64_decode(payload_part)
        signature = _b64_decode(signature_part)
    except (ValueError, TypeError):
        raise ValidationError(_INVALID_MESSAGE) from None

    expected = hmac.new(_secret(), payload_bytes, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise ValidationError(_INVALID_MESSAGE)

    try:
        body = json.loads(payload_bytes)
        if body.get("v") != _VERSION or body.get("scope") != scope:
            raise ValueError
        return CursorPayload(
            scope=str(body["scope"]),
            seed=str(body["seed"]),
            after_count=int(body["after_count"]),
            after_hash=str(body["after_hash"]),
            after_id=str(body["after_id"]),
        )
    except (ValueError, KeyError, TypeError):
        raise ValidationError(_INVALID_MESSAGE) from None
