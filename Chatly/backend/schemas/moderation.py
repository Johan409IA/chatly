"""Modelos Pydantic de los endpoints de moderación (`docs/api-contracts.md` §18).

Iteración 10: reporte de mensajes y centro de administración. Los nombres de
campo siguen el contrato de API (inglés); los mensajes de error, en español.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from Chatly.backend.core.errors import DomainError, ErrorCode

ReportReason = Literal["insulto", "amenaza", "acoso", "otro"]

ResolveAction = Literal["dismiss", "delete_account"]

PlatformRole = Literal["user", "admin"]


class ReportMessageBody(BaseModel):
    """Cuerpo de `POST /api/messages/{id}/report`."""

    reason: ReportReason
    detail: str | None = None

    @field_validator("detail")
    @classmethod
    def _normalize_detail(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            return None
        if len(normalized) > 500:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "El detalle no puede superar los 500 caracteres.",
                status_code=422,
            )
        return normalized


class ReportItem(BaseModel):
    """Un reporte tal como lo ve el centro de administración.

    `message_content` es la instantánea del mensaje al reportarse (no la
    versión vigente): el autor podría editar o borrar después.
    """

    id: UUID
    message_id: UUID
    conversation_id: UUID
    message_content: str
    message_type: str
    reason: ReportReason
    detail: str | None = None
    status: Literal["pending", "resolved"]
    action_taken: Literal["none", "account_deleted"] | None = None
    admin_notes: str | None = None
    reporter_id: UUID
    reporter_alias: str
    reporter_name: str
    offender_id: UUID
    offender_alias: str
    offender_name: str
    created_at: datetime
    resolved_at: datetime | None = None


class ReportList(BaseModel):
    """Bandeja de reportes del admin, máxima 50 por página."""

    reports: list[ReportItem] = Field(default_factory=list)


class ReportCreatedResponse(BaseModel):
    """Respuesta de `POST /api/messages/{id}/report`."""

    report_id: UUID
    created_at: datetime


class ResolveReportResponse(BaseModel):
    """Respuesta de `POST /api/admin/reports/{id}/resolve`."""

    report: ReportItem


class ResolveReportBody(BaseModel):
    """Cuerpo de `POST /api/admin/reports/{id}/resolve`."""

    action: ResolveAction
    notes: str | None = None

    @field_validator("notes")
    @classmethod
    def _normalize_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            return None
        if len(normalized) > 500:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "Las notas no pueden superar los 500 caracteres.",
                status_code=422,
            )
        return normalized


class AdminUserItem(BaseModel):
    """Una cuenta en el listado de usuarios del admin."""

    id: UUID
    alias: str
    display_name: str
    role: PlatformRole
    deleted: bool
    created_at: datetime


class AdminUserList(BaseModel):
    """Listado de usuarios del admin, máximo 50 por página."""

    users: list[AdminUserItem] = Field(default_factory=list)


class SetAccountStatusBody(BaseModel):
    """Cuerpo de `POST /api/admin/users/{id}/status`."""

    active: bool


class SetUserRoleBody(BaseModel):
    """Cuerpo de `POST /api/admin/users/{id}/role`."""

    role: PlatformRole


class UserStatusResponse(BaseModel):
    """Respuesta de `POST /api/admin/users/{id}/status`."""

    user: AdminUserItem


class UserRoleResponse(BaseModel):
    """Respuesta de `POST /api/admin/users/{id}/role`."""

    user: AdminUserItem
