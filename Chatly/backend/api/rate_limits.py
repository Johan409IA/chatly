"""Dependencias de límite de frecuencia sobre endpoints autenticados (§14).

Se aplican después de `VerifiedActor` en cada router; la clave es el `user_id`
del actor, no la IP. Los contadores viven en memoria (`core/rate_limit`): una
sola instancia, sin Redis. Al exceder se lanza `RateLimitedError` (429 con
`Retry-After`).
"""

from typing import Annotated

from fastapi import Depends

from Chatly.backend.api.deps import VerifiedActor, require_actor
from Chatly.backend.core.jwt import Actor
from Chatly.backend.core.rate_limit import get_rate_limiter
from Chatly.backend.core.settings import get_settings

_DISCOVER_SCOPE = "discover"
_JOIN_CREATE_SCOPE = "join_request_create"
_JOIN_QUERY_SCOPE = "join_request_query"
_AVATAR_UPLOAD_SCOPE = "avatar_upload"
_REPORT_CREATE_SCOPE = "report_create"
AvatarActor = Annotated[Actor, Depends(require_actor)]


def _check(scope: str, actor: Actor) -> None:
    settings = get_settings()
    # Lookup perezoso: los dobles de Settings en pruebas solo definen los
    # límites que su endpoint usa.
    if scope == _DISCOVER_SCOPE:
        limit = settings.rate_limit_discover_per_minute
    elif scope == _JOIN_CREATE_SCOPE:
        limit = settings.rate_limit_join_request_create_per_minute
    elif scope == _JOIN_QUERY_SCOPE:
        limit = settings.rate_limit_join_request_query_per_minute
    elif scope == _AVATAR_UPLOAD_SCOPE:
        limit = settings.rate_limit_avatar_upload_per_minute
    else:
        limit = settings.rate_limit_report_create_per_minute
    get_rate_limiter().check(f"{scope}:{actor.id}", limit=limit)


async def discover_rate_limit(actor: VerifiedActor) -> None:
    """Límite de Descubrir: personas, grupos, búsqueda y detalle (30/min)."""
    _check(_DISCOVER_SCOPE, actor)


async def join_request_create_rate_limit(actor: VerifiedActor) -> None:
    """Límite de creación de solicitudes (10/min)."""
    _check(_JOIN_CREATE_SCOPE, actor)


async def join_request_query_rate_limit(actor: VerifiedActor) -> None:
    """Límite de consulta de la solicitud propia (60/min)."""
    _check(_JOIN_QUERY_SCOPE, actor)


async def avatar_upload_rate_limit(actor: AvatarActor) -> None:
    """Límite de cargas de fotografía: 10/min por actor autenticado."""
    _check(_AVATAR_UPLOAD_SCOPE, actor)


async def report_create_rate_limit(actor: VerifiedActor) -> None:
    """Límite de reportes de mensajes (10/min): evita inundar la bandeja."""
    _check(_REPORT_CREATE_SCOPE, actor)
