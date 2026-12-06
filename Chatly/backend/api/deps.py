"""Dependencias de autenticación para los endpoints de la API.

Sigue `docs/architecture.md` §4.2: `Request → verify_jwt (Depends) → ...`.
El token llega por la cookie `chatly_at` (HttpOnly) o, solo en pruebas,
por `Authorization: Bearer <jwt>`. La identidad siempre sale del JWT.

La verificación de correo **no** se evalúa en RLS: las políticas solo ven
`app.current_user_id`, así que la regla vive aquí, en una consulta a
`perfiles.correo_verificado_en` (`docs/authorization-matrix.md` §2.1).
RLS gobierna membresía y periodo; la API gobierna la verificación.
"""

import asyncio
import logging
from typing import Annotated

from fastapi import Depends, Request

from Chatly.backend.core.errors import DomainError, ErrorCode, UnauthorizedError
from Chatly.backend.core.jwt import Actor, get_jwt_verifier
from Chatly.backend.integrations.supabase.storage import SupabaseStorageClient, get_storage_client
from Chatly.backend.repositories.conversation_repository import (
    ConversationRepository,
    get_conversation_repository,
)
from Chatly.backend.repositories.discovery_repository import (
    DiscoveryRepository,
    get_discovery_repository,
)
from Chatly.backend.repositories.join_request_repository import (
    JoinRequestRepository,
    get_join_request_repository,
)
from Chatly.backend.repositories.message_repository import (
    MessageRepository,
    get_message_repository,
)
from Chatly.backend.repositories.moderation_repository import (
    ModerationRepository,
    get_moderation_repository,
)
from Chatly.backend.repositories.poll_repository import (
    PollRepository,
    get_poll_repository,
)
from Chatly.backend.repositories.profile_repository import (
    ProfileRepository,
    get_profile_repository,
)

logger = logging.getLogger(__name__)

ACCESS_TOKEN_COOKIE = "chatly_at"


def _extract_token(request: Request) -> str | None:
    """Obtiene el token de la cabecera Authorization o de la cookie."""
    authorization = request.headers.get("Authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return request.cookies.get(ACCESS_TOKEN_COOKIE)


async def require_actor(request: Request) -> Actor:
    """Verifica el JWT y devuelve el actor; 401 con envelope si es inválido."""
    token = _extract_token(request)
    if not token:
        raise UnauthorizedError()

    try:
        # La descarga del JWKS es I/O síncrona: se hace en un hilo para no
        # bloquear el event loop cuando la caché de claves expira.
        return await asyncio.to_thread(get_jwt_verifier().verify, token)
    except Exception:
        logger.warning("JWT inválido o expirado en %s", request.url.path)
        raise UnauthorizedError(
            "Tu sesión no es válida o ha expirado. Inicia sesión de nuevo."
        ) from None


def get_profile_repository_dep() -> ProfileRepository:
    """Dependencia FastAPI: repositorio de perfiles (sustituible en pruebas)."""
    return get_profile_repository()


ProfileRepositoryDep = Annotated[ProfileRepository, Depends(get_profile_repository_dep)]


def get_storage_client_dep() -> SupabaseStorageClient:
    """Dependencia FastAPI: cliente de Storage (sustituible en pruebas)."""
    return get_storage_client()


StorageClientDep = Annotated[SupabaseStorageClient, Depends(get_storage_client_dep)]


async def require_verified_actor(
    actor: Annotated[Actor, Depends(require_actor)],
    profiles: ProfileRepositoryDep,
) -> Actor:
    """Actor con el correo confirmado; `403 email_not_verified` si no lo está (Q15).

    Una cuenta dada de baja por moderación (`perfiles.eliminado_en`) se
    distingue: `403 account_deleted` en lugar del aviso de verificación, para
    que el frontend muestre el mensaje correcto.
    """
    status = await profiles.get_actor_status(str(actor.id))
    if status is None:
        raise DomainError(
            ErrorCode.EMAIL_NOT_VERIFIED,
            "Confirma tu correo para usar el chat.",
            status_code=403,
        )
    role, deleted = status
    if deleted:
        raise DomainError(
            ErrorCode.ACCOUNT_DELETED,
            "Tu cuenta ha sido desactivada por incumplir las normas de la comunidad.",
            status_code=403,
        )
    if not await profiles.is_verified(str(actor.id)):
        raise DomainError(
            ErrorCode.EMAIL_NOT_VERIFIED,
            "Confirma tu correo para usar el chat.",
            status_code=403,
        )
    return actor


VerifiedActor = Annotated[Actor, Depends(require_verified_actor)]


async def require_admin_actor(
    actor: Annotated[Actor, Depends(require_verified_actor)],
    profiles: ProfileRepositoryDep,
) -> Actor:
    """Actor admin de plataforma activo; `403 admin_required` si no lo es."""
    status = await profiles.get_actor_status(str(actor.id))
    if status is None or status[0] != "admin" or status[1]:
        raise DomainError(
            ErrorCode.ADMIN_REQUIRED,
            "Esta área es solo para administración.",
            status_code=403,
        )
    return actor


AdminActor = Annotated[Actor, Depends(require_admin_actor)]


async def require_chatting_actor(
    actor: Annotated[Actor, Depends(require_verified_actor)],
    profiles: ProfileRepositoryDep,
) -> Actor:
    """Actor que puede participar en conversaciones.

    Regla única de `admin_cannot_chat` (Iteración 10): el rol `admin` de
    plataforma es exclusivamente de moderación, así que no envía mensajes, no
    crea conversaciones ni grupos, no reacciona, no vota encuestas ni solicita
    unirse. Un solo helper lo aplica en todos los puntos que lo necesitan.
    """
    status = await profiles.get_actor_status(str(actor.id))
    if status is not None and status[0] == "admin" and not status[1]:
        raise DomainError(
            ErrorCode.ADMIN_CANNOT_CHAT,
            "La cuenta de administración no participa en los chats.",
            status_code=403,
        )
    return actor


ChattingActor = Annotated[Actor, Depends(require_chatting_actor)]


def get_conversation_repository_dep() -> ConversationRepository:
    """Dependencia FastAPI: repositorio de conversaciones (sustituible en pruebas)."""
    return get_conversation_repository()


ConversationRepositoryDep = Annotated[
    ConversationRepository, Depends(get_conversation_repository_dep)
]


def get_message_repository_dep() -> MessageRepository:
    """Dependencia FastAPI: repositorio de mensajes (sustituible en pruebas)."""
    return get_message_repository()


MessageRepositoryDep = Annotated[MessageRepository, Depends(get_message_repository_dep)]


def get_poll_repository_dep() -> PollRepository:
    """Dependencia FastAPI: repositorio de encuestas (sustituible en pruebas)."""
    return get_poll_repository()


PollRepositoryDep = Annotated[PollRepository, Depends(get_poll_repository_dep)]


def get_discovery_repository_dep() -> DiscoveryRepository:
    """Dependencia FastAPI: repositorio de Descubrir (sustituible en pruebas)."""
    return get_discovery_repository()


DiscoveryRepositoryDep = Annotated[DiscoveryRepository, Depends(get_discovery_repository_dep)]


def get_join_request_repository_dep() -> JoinRequestRepository:
    """Dependencia FastAPI: repositorio de solicitudes de unión."""
    return get_join_request_repository()


JoinRequestRepositoryDep = Annotated[
    JoinRequestRepository, Depends(get_join_request_repository_dep)
]


def get_moderation_repository_dep() -> ModerationRepository:
    """Dependencia FastAPI: repositorio de moderación (sustituible en pruebas)."""
    return get_moderation_repository()


ModerationRepositoryDep = Annotated[ModerationRepository, Depends(get_moderation_repository_dep)]
