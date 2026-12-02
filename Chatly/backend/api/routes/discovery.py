"""Endpoints de Descubrir (`docs/api-contracts.md` §16.4–§16.6).

Todos exigen `VerifiedActor` (§13.9). El catálogo de intereses sigue siendo el
único endpoint social público; el estado online no viaja por REST (Presence).
El rate limit de Descubrir (30/min) solo se aplica a las consultas de
personas, grupos, búsqueda y detalle (§14); el perfil público y la
configuración de descubribilidad no entran en ese límite.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from Chatly.backend.api.deps import (
    ConversationRepositoryDep,
    DiscoveryRepositoryDep,
    VerifiedActor,
)
from Chatly.backend.api.rate_limits import discover_rate_limit
from Chatly.backend.schemas.chat import ConversationDetail
from Chatly.backend.schemas.discovery import (
    DiscoverabilityUpdateRequest,
    DiscoverableGroupList,
    DiscoverableGroupSummary,
    PeopleRecommendationList,
    PublicProfile,
)

router = APIRouter(tags=["discovery"])

# El contrato fija la página en 20 por defecto y máximo (Q148); se valida en la
# ruta para responder `validation_error` antes de llegar al repositorio.
_LIMIT = Query(default=None, ge=1, le=20)


@router.get(
    "/api/discover/people",
    response_model=PeopleRecommendationList,
    dependencies=[Depends(discover_rate_limit)],
)
async def list_people(
    actor: VerifiedActor,
    repository: DiscoveryRepositoryDep,
    limit: int | None = _LIMIT,
    cursor: str | None = None,
) -> PeopleRecommendationList:
    """Personas recomendadas por intereses compartidos (§16.4)."""
    return await repository.list_people(str(actor.id), limit=limit, cursor=cursor)


@router.get(
    "/api/discover/groups",
    response_model=DiscoverableGroupList,
    dependencies=[Depends(discover_rate_limit)],
)
async def list_groups(
    actor: VerifiedActor,
    repository: DiscoveryRepositoryDep,
    limit: int | None = _LIMIT,
    cursor: str | None = None,
) -> DiscoverableGroupList:
    """Grupos descubribles recomendados por intereses compartidos (§16.5)."""
    return await repository.list_groups(str(actor.id), limit=limit, cursor=cursor)


@router.get(
    "/api/discover/groups/search",
    response_model=DiscoverableGroupList,
    dependencies=[Depends(discover_rate_limit)],
)
async def search_groups(
    actor: VerifiedActor,
    repository: DiscoveryRepositoryDep,
    q: str,
    limit: int | None = _LIMIT,
    cursor: str | None = None,
) -> DiscoverableGroupList:
    """Búsqueda parcial de grupos descubribles por nombre (§16.5)."""
    return await repository.search_groups(str(actor.id), q, limit=limit, cursor=cursor)


@router.get(
    "/api/discover/groups/{group_id}",
    response_model=DiscoverableGroupSummary,
    dependencies=[Depends(discover_rate_limit)],
)
async def group_detail(
    actor: VerifiedActor,
    group_id: UUID,
    repository: DiscoveryRepositoryDep,
) -> DiscoverableGroupSummary:
    """Detalle público de un grupo descubrible (§16.5)."""
    return await repository.group_detail(str(actor.id), str(group_id))


@router.put(
    "/api/conversations/{conversation_id}/discoverability",
    response_model=ConversationDetail,
)
async def set_discoverability(
    actor: VerifiedActor,
    conversation_id: UUID,
    body: DiscoverabilityUpdateRequest,
    repository: ConversationRepositoryDep,
) -> ConversationDetail:
    """Publica o retira un grupo de Descubrir; solo el administrador (§16.6)."""
    return await repository.set_discoverability(
        str(actor.id),
        str(conversation_id),
        is_discoverable=body.is_discoverable,
        description=body.description,
        interest_ids=[str(i) for i in body.interest_ids] if body.interest_ids else None,
    )


@router.get("/api/profiles/{user_id}", response_model=PublicProfile)
async def public_profile(
    actor: VerifiedActor,
    user_id: UUID,
    repository: DiscoveryRepositoryDep,
) -> PublicProfile:
    """Perfil público de otro usuario (§5.5); sin correo ni fecha de nacimiento."""
    return await repository.get_public_profile(str(actor.id), str(user_id))
