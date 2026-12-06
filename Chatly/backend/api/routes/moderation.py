"""Endpoints de moderación (`docs/api-contracts.md` §18).

Iteración 10: reporte de mensajes (cualquier usuario verificado) y centro de
administración (solo `AdminActor`). Las reglas viven en
`ModerationRepository` dentro de `actor_transaction`; aquí solo se traduce el
HTTP. El aviso al admin es efímero (Realtime); la fuente de verdad es la
tabla `reportes_mensaje`.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from Chatly.backend.api.deps import (
    AdminActor,
    ChattingActor,
    ModerationRepositoryDep,
)
from Chatly.backend.api.rate_limits import report_create_rate_limit
from Chatly.backend.schemas.moderation import (
    AdminUserList,
    ReportCreatedResponse,
    ReportList,
    ReportMessageBody,
    ResolveReportBody,
    ResolveReportResponse,
    SetAccountStatusBody,
    SetUserRoleBody,
    UserRoleResponse,
    UserStatusResponse,
)

router = APIRouter(tags=["moderation"])


@router.post(
    "/api/messages/{message_id}/report",
    response_model=ReportCreatedResponse,
    status_code=201,
    dependencies=[Depends(report_create_rate_limit)],
)
async def report_message(
    actor: ChattingActor,
    message_id: UUID,
    body: ReportMessageBody,
    repository: ModerationRepositoryDep,
) -> ReportCreatedResponse:
    """Reporta un mensaje ajeno; el admin recibe un aviso en vivo (§18.1)."""
    result = await repository.create_report(
        str(actor.id),
        str(message_id),
        reason=body.reason,
        detail=body.detail,
    )
    return ReportCreatedResponse(report_id=result.report_id, created_at=result.created_at)


@router.get("/api/admin/reports", response_model=ReportList)
async def list_reports(
    actor: AdminActor,
    repository: ModerationRepositoryDep,
    status: str | None = Query(default=None, pattern="^(pending|resolved)$"),
    before_created_at: datetime | None = None,
    before_id: UUID | None = None,
) -> ReportList:
    """Bandeja de reportes: pendientes o historial, más recientes primero (§18.2)."""
    reports = await repository.list_reports(
        str(actor.id),
        status=status,
        before_created_at=before_created_at,
        before_id=before_id,
    )
    return ReportList(reports=reports)


@router.post(
    "/api/admin/reports/{report_id}/resolve",
    response_model=ResolveReportResponse,
)
async def resolve_report(
    actor: AdminActor,
    report_id: UUID,
    body: ResolveReportBody,
    repository: ModerationRepositoryDep,
) -> ResolveReportResponse:
    """Descarta el reporte o da de baja la cuenta del autor del mensaje (§18.3)."""
    report = await repository.resolve_report(
        str(actor.id),
        str(report_id),
        action=body.action,
        notes=body.notes,
    )
    return ResolveReportResponse(report=report)


@router.get("/api/admin/users", response_model=AdminUserList)
async def list_users(
    actor: AdminActor,
    repository: ModerationRepositoryDep,
    q: str | None = None,
    before_created_at: datetime | None = None,
    before_id: UUID | None = None,
) -> AdminUserList:
    """Listado de cuentas con búsqueda por alias o nombre (§18.4)."""
    users = await repository.list_users(
        str(actor.id),
        q=q,
        before_created_at=before_created_at,
        before_id=before_id,
    )
    return AdminUserList(users=users)


@router.post(
    "/api/admin/users/{user_id}/status",
    response_model=UserStatusResponse,
)
async def set_account_status(
    actor: AdminActor,
    user_id: UUID,
    body: SetAccountStatusBody,
    repository: ModerationRepositoryDep,
) -> UserStatusResponse:
    """Da de baja (lógica, reversible) o reactiva una cuenta `user` (§18.5)."""
    user = await repository.set_account_status(str(actor.id), str(user_id), active=body.active)
    return UserStatusResponse(user=user)


@router.post(
    "/api/admin/users/{user_id}/role",
    response_model=UserRoleResponse,
)
async def set_user_role(
    actor: AdminActor,
    user_id: UUID,
    body: SetUserRoleBody,
    repository: ModerationRepositoryDep,
) -> UserRoleResponse:
    """Promueve a admin o degrada a `user`; nunca sin administrador activo (§18.6)."""
    user = await repository.set_user_role(str(actor.id), str(user_id), role=body.role)
    return UserRoleResponse(user=user)
