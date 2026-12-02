"""Modelos Pydantic de las solicitudes de unión (`docs/api-contracts.md` §16.7).

Estados: `pending`, `accepted`, `rejected`, `expired`; no existe `cancelled`
(Q122, Q160). `AdminJoinRequestItem` nunca incluye el correo del solicitante
(Q157); los intereses compartidos llegan precalculados por la función
`app.shared_interests_for_join_request(uuid)`.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from Chatly.backend.schemas.discovery import SharedInterest

JoinRequestStatus = Literal["pending", "accepted", "rejected", "expired"]


class RequesterSummary(BaseModel):
    """Datos mínimos del solicitante que ve el administrador (Q157)."""

    id: UUID
    display_name: str
    alias: str
    avatar_url: str | None = None


class JoinRequest(BaseModel):
    """Solicitud de unión del propio actor (§16.1 `JoinRequest`)."""

    id: UUID
    group_id: UUID
    group_name: str
    status: JoinRequestStatus
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None = None


class JoinRequestList(BaseModel):
    """Colección de solicitudes pendientes del administrador (§16.7)."""

    items: list["AdminJoinRequestItem"] = Field(default_factory=list)


class AdminJoinRequestItem(BaseModel):
    """Elemento de la bandeja del administrador (§16.1, Q157, Q170).

    Solo fotografía, nombre visible, alias, intereses compartidos y fecha;
    nunca el correo. Los intereses compartidos llegan del contexto de la
    solicitud, sin volver público el perfil del solicitante.
    """

    id: UUID
    group_id: UUID
    requester: RequesterSummary
    shared_interests: list[SharedInterest] = Field(default_factory=list)
    created_at: datetime
    expires_at: datetime


class AcceptedMembership(BaseModel):
    """Membresía creada al aceptar una solicitud (§16.7)."""

    user_id: UUID
    joined_at: datetime
    role: Literal["admin", "member"] = "member"


class JoinRequestAcceptResult(BaseModel):
    """Respuesta de aceptar una solicitud: siempre `200` (§16.7, Q130).

    En un grupo completo, `membership` es `null` y la solicitud queda
    `rejected` con motivo `group_full`; nunca se responde `409` en este flujo.
    """

    request: JoinRequest
    membership: AcceptedMembership | None = None


class CreateJoinRequestResponse(BaseModel):
    """Respuesta `201` al crear una solicitud (§16.7)."""

    request: JoinRequest


JoinRequestList.model_rebuild()
