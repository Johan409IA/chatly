"""Contratos de la API de Realtime (`docs/realtime-events.md` §9).

El navegador nunca envía identidad ni contenido: solo identificadores y
metadatos mínimos. El actor siempre se deriva del JWT de la cookie.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

IngestKind = Literal[
    "message",
    "reaction",
    "poll",
    "poll_option",
    "poll_vote",
    "conversation",
    "membership",
]

IngestEvent = Literal["INSERT", "UPDATE", "DELETE"]

SocialEvent = Literal[
    "join_request.created",
    "join_request.resolved",
    "conversation.access_revoked",
    "moderation.report_created",
    "discover.person_hidden",
    "discover.group_unpublished",
]


class RegisterBody(BaseModel):
    """Token de la pestaña Reflex que recibirá los cambios de su usuario."""

    client_token: str = Field(min_length=1, max_length=200)


class IngestBody(BaseModel):
    """Evento de Postgres Changes ya filtrado por RLS en el navegador (§9.1).

    `message_id` es una pista opcional del cliente para localizar el mensaje
    afectado (útil en borrados de reacciones/votos, donde la fila ya no
    existe). Nunca se usa para autorizar: la fila se relee bajo RLS.

    `conversation_id` es la pista del navegador; en las reacciones la fila no
    la trae y llega vacía: el backend la resuelve al releer la entidad. Si
    llega un valor, debe coincidir con la conversación real (§9.2).

    `viewport` es una pista de UX ("bottom" = el usuario estaba al final del
    chat abierto) para decidir si el mensaje nuevo muestra la píldora de
    «N mensajes nuevos»; nunca altera la autorización.
    """

    conversation_id: UUID | None = None
    kind: IngestKind
    event: IngestEvent
    entity_id: UUID
    sent_at: datetime
    message_id: UUID | None = None
    viewport: Literal["bottom", "away"] | None = None


class IngestResponse(BaseModel):
    """Respuesta `202` del ingest."""

    accepted: bool = True


class NotificationBody(BaseModel):
    """Aviso social recibido por Broadcast privado (§5).

    El payload es un aviso, no una fuente de verdad: se valida el evento y
    el estado se vuelve a consultar por la API cuando hace falta.
    """

    event: SocialEvent
    payload: dict[str, Any] = Field(default_factory=dict)


class TypingReportBody(BaseModel):
    """Reflejo del Broadcast `typing` recibido por el navegador (§7).

    El bridge mantiene la expiración de 5 s (Q77) y reporta quién sigue
    escribiendo; el backend resuelve los nombres visibles de los integrantes
    activos y los empuja al estado. Solo es un indicador: no se persiste.
    """

    conversation_id: UUID
    user_ids: list[UUID] = Field(default_factory=list, max_length=10)


class PresenceReportBody(BaseModel):
    """Reflejo del estado Presence de un tercero observado (§3.2, Q173).

    El bridge se suscribe a `presence:user:<uid>` solo de perfiles públicos y
    reporta si hay sesiones activas. El backend vuelve a validar la
    visibilidad del perfil objetivo antes de empujar nada al estado; el
    indicador es efímero y no se persiste.
    """

    user_id: UUID
    online: bool
