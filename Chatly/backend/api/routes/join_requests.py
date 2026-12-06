"""Endpoints de solicitudes de unión (`docs/api-contracts.md` §16.7).

Todos exigen `VerifiedActor`. La identidad del solicitante sale del JWT, nunca
del cuerpo; no existe endpoint de cancelación ni «Mis solicitudes» (Q122, Q177).
El rate limit se aplica por operación (§14): 10/min para crear, 60/min para
consultar la propia; la bandeja y las resoluciones las usa el administrador.
"""

from uuid import UUID

from fastapi import APIRouter, Depends

from Chatly.backend.api.deps import ChattingActor, JoinRequestRepositoryDep, VerifiedActor
from Chatly.backend.api.rate_limits import (
    join_request_create_rate_limit,
    join_request_query_rate_limit,
)
from Chatly.backend.schemas.join_requests import (
    CreateJoinRequestResponse,
    JoinRequest,
    JoinRequestAcceptResult,
    JoinRequestList,
)

router = APIRouter(tags=["join-requests"])


@router.post(
    "/api/discover/groups/{group_id}/join-requests",
    response_model=CreateJoinRequestResponse,
    status_code=201,
    dependencies=[Depends(join_request_create_rate_limit)],
)
async def create_join_request(
    actor: ChattingActor,
    group_id: UUID,
    repository: JoinRequestRepositoryDep,
) -> CreateJoinRequestResponse:
    """Crea una solicitud para un grupo descubrible (§16.7)."""
    request = await repository.create(str(actor.id), str(group_id))
    return CreateJoinRequestResponse(request=request)


@router.get(
    "/api/me/join-request",
    response_model=JoinRequest | None,
    dependencies=[Depends(join_request_query_rate_limit)],
)
async def my_join_request(
    actor: VerifiedActor,
    repository: JoinRequestRepositoryDep,
) -> JoinRequest | None:
    """Solicitud pendiente actual del actor, o `null` (§16.7)."""
    return await repository.my_pending_request(str(actor.id))


@router.get(
    "/api/conversations/{conversation_id}/join-requests",
    response_model=JoinRequestList,
)
async def list_join_requests(
    actor: VerifiedActor,
    conversation_id: UUID,
    repository: JoinRequestRepositoryDep,
) -> JoinRequestList:
    """Bandeja del administrador: pendientes de más antigua a más reciente."""
    items = await repository.list_for_admin(str(actor.id), str(conversation_id))
    return JoinRequestList(items=items)


@router.post(
    "/api/conversations/{conversation_id}/join-requests/{request_id}/accept",
    response_model=JoinRequestAcceptResult,
)
async def accept_join_request(
    actor: VerifiedActor,
    conversation_id: UUID,
    request_id: UUID,
    repository: JoinRequestRepositoryDep,
) -> JoinRequestAcceptResult:
    """Acepta una solicitud; en grupo completo responde `200` sin membresía."""
    return await repository.accept(str(actor.id), str(conversation_id), str(request_id))


@router.post(
    "/api/conversations/{conversation_id}/join-requests/{request_id}/reject",
    response_model=JoinRequest,
)
async def reject_join_request(
    actor: VerifiedActor,
    conversation_id: UUID,
    request_id: UUID,
    repository: JoinRequestRepositoryDep,
) -> JoinRequest:
    """Rechaza manualmente una solicitud; activa la espera de 7 días (§16.7)."""
    return await repository.reject(str(actor.id), str(conversation_id), str(request_id))
