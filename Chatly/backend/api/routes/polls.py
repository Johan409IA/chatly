"""Endpoints de encuestas y votaciones (`docs/api-contracts.md` §8.7–§8.12)."""

from uuid import UUID

from fastapi import APIRouter, Response

from Chatly.backend.api.deps import ChattingActor, PollRepositoryDep, VerifiedActor
from Chatly.backend.schemas.polls import (
    CreatePollRequest,
    CreatePollResponse,
    Poll,
    UpdatePollRequest,
    VoteRequest,
)

router = APIRouter(tags=["polls"])


@router.post(
    "/api/conversations/{conversation_id}/polls",
    response_model=CreatePollResponse,
    status_code=201,
)
async def create_poll(
    actor: ChattingActor,
    conversation_id: UUID,
    body: CreatePollRequest,
    repository: PollRepositoryDep,
) -> CreatePollResponse:
    """Crea una encuesta y su mensaje `type='poll'` en la misma transacción (§8.7)."""
    return await repository.create_poll(
        str(actor.id),
        str(conversation_id),
        body.question,
        body.options,
    )


@router.get("/api/polls/{poll_id}", response_model=Poll)
async def get_poll(
    actor: VerifiedActor,
    poll_id: UUID,
    repository: PollRepositoryDep,
) -> Poll:
    """Devuelve la encuesta con opciones, conteos y votantes (§8.8)."""
    return await repository.get_poll(str(actor.id), str(poll_id))


@router.patch("/api/polls/{poll_id}", response_model=Poll)
async def update_poll(
    actor: VerifiedActor,
    poll_id: UUID,
    body: UpdatePollRequest,
    repository: PollRepositoryDep,
) -> Poll:
    """Edita pregunta y opciones; solo creador y antes del primer voto (§8.9)."""
    return await repository.update_poll(
        str(actor.id),
        str(poll_id),
        body.question,
        body.options,
    )


@router.post("/api/polls/{poll_id}/close", response_model=Poll)
async def close_poll(
    actor: VerifiedActor,
    poll_id: UUID,
    repository: PollRepositoryDep,
) -> Poll:
    """Cierra la encuesta definitivamente (§8.10)."""
    return await repository.close_poll(str(actor.id), str(poll_id))


@router.delete("/api/polls/{poll_id}", status_code=204)
async def delete_poll(
    actor: VerifiedActor,
    poll_id: UUID,
    repository: PollRepositoryDep,
) -> Response:
    """Elimina lógicamente la encuesta solo si no tiene votos (§8.11)."""
    await repository.delete_poll(str(actor.id), str(poll_id))
    return Response(status_code=204)


@router.put("/api/polls/{poll_id}/vote", response_model=Poll)
async def vote_poll(
    actor: ChattingActor,
    poll_id: UUID,
    body: VoteRequest,
    repository: PollRepositoryDep,
) -> Poll:
    """Emite o cambia el voto único del actor (§8.12)."""
    return await repository.vote_poll(
        str(actor.id),
        str(poll_id),
        str(body.option_id),
    )
