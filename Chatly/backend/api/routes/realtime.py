"""Endpoints de Realtime: registro de sesiones, ingest y avisos sociales.

Sigue `docs/realtime-events.md` §9 y `docs/architecture.md` §4.4–4.5:

- `POST /api/realtime/register`: asocia el token de una pestaña Reflex al
  actor del JWT para que el ingest pueda empujar deltas a su estado.
- `POST /api/realtime/ingest`: recibe solo identificadores, relee la fila
  bajo RLS y actualiza el estado; nunca confía en el payload del navegador.
- `POST /api/realtime/notifications`: reflecta avisos sociales efímeros
  (banner interno, desuscripción del grupo) como aviso, no como verdad.
"""

import logging

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from Chatly.backend.api.deps import (
    ConversationRepositoryDep,
    DiscoveryRepositoryDep,
    MessageRepositoryDep,
    VerifiedActor,
)
from Chatly.backend.schemas.realtime import (
    IngestBody,
    IngestResponse,
    NotificationBody,
    PresenceReportBody,
    RegisterBody,
    TypingReportBody,
)
from Chatly.backend.services.realtime_push import (
    push_admin_reports,
    push_conversation_update,
    push_discover_invalidations,
    push_notification,
    push_presence_update,
)
from Chatly.backend.services.realtime_registry import get_realtime_registry

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

_MESSAGE_KINDS = frozenset({"message", "reaction", "poll", "poll_option", "poll_vote"})


@router.post("/api/realtime/register", status_code=204)
async def register(actor: VerifiedActor, body: RegisterBody) -> Response:
    """Registra la pestaña del actor para recibir sus cambios por push."""
    await get_realtime_registry().register(str(actor.id), body.client_token)
    return Response(status_code=204)


@router.post("/api/realtime/ingest")
async def ingest(
    actor: VerifiedActor,
    body: IngestBody,
    messages: MessageRepositoryDep,
    conversations: ConversationRepositoryDep,
) -> Response:
    """Relee el cambio bajo RLS y lo aplica al estado (§9.2).

    `202` si se aplicó; `204` si la fila no es visible, la conversación no
    coincide con la pista o el actor ocultó la conversación. La identidad
    sale siempre del JWT.
    """
    actor_id = str(actor.id)
    hint_conversation = str(body.conversation_id) if body.conversation_id else ""

    if body.kind in _MESSAGE_KINDS:
        resolved = await messages.resolve_entity_conversation(
            actor_id, body.kind, str(body.entity_id)
        )
        if resolved is None and body.message_id is not None:
            # Borrados de reacciones/votos: la fila ya no existe, pero el
            # cliente conoce el mensaje afectado. Solo sirve para localizarlo.
            resolved = await messages.resolve_entity_conversation(
                actor_id, "message", str(body.message_id)
            )
        if resolved is None:
            return Response(status_code=204)
        conversation_id, message_id = resolved
        if hint_conversation and str(conversation_id) != hint_conversation:
            return Response(status_code=204)
        message = await messages.get_recent_message(actor_id, str(conversation_id), str(message_id))
        if message is None:
            return Response(status_code=204)
        summary = await conversations.get_summary(actor_id, str(conversation_id))
        if summary is None:
            return Response(status_code=204)
        update: dict[str, object] = {
            "kind": body.kind,
            "event": body.event,
            "conversation_id": str(conversation_id),
            "entity_id": str(body.entity_id),
            "message": message.model_dump(mode="json"),
            "summary": summary.model_dump(mode="json"),
            "viewport": body.viewport,
        }
    else:
        # `membership`, `conversation` y la resincronización tras reconectar
        # no pasan por una entidad: la pista del navegador localiza la fila y
        # `get_summary` valida bajo RLS que el actor pueda verla.
        if not hint_conversation:
            return Response(status_code=204)
        conversation_id = hint_conversation
        summary = await conversations.get_summary(actor_id, conversation_id)
        if summary is None:
            return Response(status_code=204)
        update = {
            "kind": body.kind,
            "event": body.event,
            "conversation_id": conversation_id,
            "entity_id": str(body.entity_id),
            "summary": summary.model_dump(mode="json"),
        }
        if body.kind == "membership":
            recent = await messages.recent_messages(actor_id, conversation_id)
            update["messages"] = [message.model_dump(mode="json") for message in recent]

    await push_conversation_update(actor_id, update)
    return JSONResponse(IngestResponse().model_dump(), status_code=202)


@router.post("/api/realtime/notifications", status_code=204)
async def notifications(actor: VerifiedActor, body: NotificationBody) -> Response:
    """Reflecta un Broadcast social en el estado del actor.

    El payload se trata como aviso: si menciona una conversación revocada, la
    pestaña la quita de la bandeja. La autorización real sigue en RLS y en la
    API cuando se vuelva a consultar el recurso.
    """
    actor_id = str(actor.id)
    await push_notification(actor_id, body.event, body.payload)
    if body.event == "conversation.access_revoked":
        revoked = body.payload.get("conversation_id")
        if isinstance(revoked, str) and revoked:
            await push_conversation_update(
                actor_id,
                {
                    "kind": "access_revoked",
                    "conversation_id": revoked,
                    "remove": True,
                },
            )
    elif body.event == "discover.person_hidden":
        hidden = body.payload.get("user_id")
        if isinstance(hidden, str) and hidden:
            await push_discover_invalidations(actor_id, [hidden], [])
    elif body.event == "discover.group_unpublished":
        unpublished = body.payload.get("conversation_id")
        if isinstance(unpublished, str) and unpublished:
            await push_discover_invalidations(actor_id, [], [unpublished])
    elif body.event == "moderation.report_created":
        # El admin ve el reporte nuevo sin refrescar: se relee la bandeja bajo
        # RLS aquí y se empuja a su estado (Iteración 10).
        await push_admin_reports(actor_id)
    return Response(status_code=204)


@router.post("/api/realtime/presence", status_code=204)
async def presence_report(
    actor: VerifiedActor,
    body: PresenceReportBody,
    discovery: DiscoveryRepositoryDep,
) -> Response:
    """Refleja el estado online de un tercero observado por Presence (Q173).

    El bridge ya solo recibe canales autorizados por RLS; aquí se vuelve a
    validar que el perfil objetivo sea público y verificado antes de empujar
    el indicador al estado de Descubrir. Efímero: no se persiste.
    """
    subject_id = str(body.user_id)
    if subject_id == str(actor.id):
        return Response(status_code=204)
    if not await discovery.is_presence_visible(str(actor.id), subject_id):
        return Response(status_code=204)
    await push_presence_update(str(actor.id), subject_id, body.online)
    return Response(status_code=204)


@router.post("/api/realtime/typing", status_code=204)
async def typing_report(
    actor: VerifiedActor,
    body: TypingReportBody,
    conversations: ConversationRepositoryDep,
) -> Response:
    """Refleja el Broadcast `typing` recibido por el bridge (§7).

    El navegador ya recibió el evento autorizado por RLS; aquí solo se
    resuelven los nombres visibles de los integrantes activos que reportó y
    se empujan al estado del actor. La conversación debe seguir siendo
    visible: `get_summary` lo valida bajo RLS.
    """
    actor_id = str(actor.id)
    conversation_id = str(body.conversation_id)
    summary = await conversations.get_summary(actor_id, conversation_id)
    if summary is None:
        return Response(status_code=204)
    names = await conversations.member_display_names(actor_id, conversation_id, body.user_ids)
    await push_conversation_update(
        actor_id,
        {
            "kind": "typing",
            "conversation_id": conversation_id,
            "names": names,
        },
    )
    return Response(status_code=204)
