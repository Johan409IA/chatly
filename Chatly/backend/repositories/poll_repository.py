"""Repositorio de encuestas y votaciones (`docs/api-contracts.md` §8.7–§8.12).

Patrón repo-enforces de `message_repository.py`: todas las reglas de negocio,
permisos, bloqueos transaccionales (`SELECT ... FOR UPDATE`), auditoría y
traducción de errores viven aquí dentro de `actor_transaction` con RLS activa.
"""

import json
import logging
from functools import lru_cache
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError

from Chatly.backend.core.errors import (
    ConflictError,
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from Chatly.backend.database.session import actor_transaction
from Chatly.backend.schemas.polls import (
    CreatePollResponse,
    Poll,
    PollOption,
    normalize_poll_options,
    normalize_poll_question,
)

logger = logging.getLogger(__name__)

_CONVERSATION_STATE_SQL = text(
    """
    select id, archivada
    from public.conversaciones
    where id = :conversation_id and eliminado_en is null
    """
)

_MEMBERSHIP_SQL = text(
    """
    select rol, salido_en
    from public.miembros_conversacion
    where conversacion_id = :conversation_id and usuario_id = :actor_id
    order by unido_en desc
    limit 1
    """
)

_INSERT_POLL_MESSAGE_SQL = text(
    """
    insert into public.mensajes
        (id, conversacion_id, autor_id, tipo)
    values (:id, :conversation_id, :actor_id, 'poll')
    """
)

_INSERT_POLL_SQL = text(
    """
    insert into public.encuestas
        (id, mensaje_id, conversacion_id, creada_por, pregunta)
    values (:id, :message_id, :conversation_id, :actor_id, :question)
    """
)

_INSERT_OPTION_SQL = text(
    """
    insert into public.opciones_encuesta
        (encuesta_id, texto, posicion)
    values (:poll_id, :text, :position)
    """
)

_POLL_STATE_SQL = text(
    """
    select e.id, e.mensaje_id, e.conversacion_id, e.creada_por,
           e.pregunta, e.estado, e.eliminado_en, c.archivada
    from public.encuestas e
    join public.conversaciones c on c.id = e.conversacion_id
    where e.id = :poll_id
    """
)

_LOCK_POLL_SQL = text(
    """
    select e.id, e.estado, e.eliminado_en
    from public.encuestas e
    where e.id = :poll_id
    for update of e
    """
)

_POLL_HEADERS_BY_MESSAGE_SQL = text(
    """
    select e.id, e.mensaje_id, e.conversacion_id, e.creada_por,
           e.pregunta, e.estado, e.creado_en, e.cerrada_en,
           (act_actor.id is not null and not c.archivada) as actor_activo,
           (act_actor.rol = 'admin' and not c.archivada) as actor_admin,
           (act_creador.id is not null) as creador_activo
    from public.encuestas e
    join public.conversaciones c on c.id = e.conversacion_id
    left join public.miembros_conversacion act_actor
      on act_actor.conversacion_id = e.conversacion_id
     and act_actor.usuario_id = :actor_id
     and act_actor.salido_en is null
    left join public.miembros_conversacion act_creador
      on act_creador.conversacion_id = e.conversacion_id
     and act_creador.usuario_id = e.creada_por
     and act_creador.salido_en is null
    where e.eliminado_en is null
      and e.mensaje_id in :message_ids
    """
).bindparams(bindparam("message_ids", expanding=True))

_POLL_HEADER_BY_ID_SQL = text(
    """
    select e.id, e.mensaje_id, e.conversacion_id, e.creada_por,
           e.pregunta, e.estado, e.creado_en, e.cerrada_en,
           (act_actor.id is not null and not c.archivada) as actor_activo,
           (act_actor.rol = 'admin' and not c.archivada) as actor_admin,
           (act_creador.id is not null) as creador_activo
    from public.encuestas e
    join public.conversaciones c on c.id = e.conversacion_id
    left join public.miembros_conversacion act_actor
      on act_actor.conversacion_id = e.conversacion_id
     and act_actor.usuario_id = :actor_id
     and act_actor.salido_en is null
    left join public.miembros_conversacion act_creador
      on act_creador.conversacion_id = e.conversacion_id
     and act_creador.usuario_id = e.creada_por
     and act_creador.salido_en is null
    where e.eliminado_en is null
      and e.id = :poll_id
    """
)

_POLL_OPTIONS_SQL = text(
    """
    select id, encuesta_id, texto, posicion
    from public.opciones_encuesta
    where encuesta_id in :poll_ids
    order by encuesta_id, posicion
    """
).bindparams(bindparam("poll_ids", expanding=True))

_POLL_VOTES_SQL = text(
    """
    select encuesta_id, opcion_id, usuario_id
    from public.votos_encuesta
    where encuesta_id in :poll_ids
    order by creado_en, id
    """
).bindparams(bindparam("poll_ids", expanding=True))

_COUNT_VOTES_SQL = text("select count(*) from public.votos_encuesta where encuesta_id = :poll_id")

_UPDATE_POLL_QUESTION_SQL = text(
    """
    update public.encuestas
       set pregunta = :question,
           actualizado_en = now()
     where id = :poll_id
    """
)

_DELETE_POLL_OPTIONS_SQL = text("delete from public.opciones_encuesta where encuesta_id = :poll_id")

_CLOSE_POLL_SQL = text(
    """
    update public.encuestas
       set estado = 'closed',
           cerrada_en = now(),
           cerrada_por = :actor_id,
           actualizado_en = now()
     where id = :poll_id
       and estado = 'open'
    """
)

_SOFT_DELETE_POLL_SQL = text(
    """
    update public.encuestas
       set eliminado_en = now(),
           actualizado_en = now()
     where id = :poll_id
       and eliminado_en is null
    """
)

_SOFT_DELETE_POLL_MESSAGE_SQL = text(
    """
    update public.mensajes
       set eliminado_en = now(),
           eliminado_por = :actor_id,
           actualizado_en = now()
     where id = :message_id
       and eliminado_en is null
    """
)

_OPTION_IN_POLL_SQL = text(
    """
    select id
    from public.opciones_encuesta
    where id = :option_id and encuesta_id = :poll_id
    """
)

_EXISTING_VOTE_SQL = text(
    """
    select id, opcion_id
    from public.votos_encuesta
    where encuesta_id = :poll_id and usuario_id = :actor_id
    """
)

_UPSERT_VOTE_SQL = text(
    """
    insert into public.votos_encuesta (encuesta_id, opcion_id, usuario_id)
    values (:poll_id, :option_id, :actor_id)
    on conflict (encuesta_id, usuario_id)
    do update set opcion_id = excluded.opcion_id, actualizado_en = now()
    returning id
    """
)

_INSERT_AUDIT_SQL = text(
    """
    insert into public.registros_auditoria (
        actor_id, accion, tipo_entidad, entidad_id,
        conversacion_id, valores_anteriores, valores_nuevos
    ) values (
        :actor_id, :action, :entity_type, :entity_id,
        :conversation_id, cast(:old_values as jsonb), cast(:new_values as jsonb)
    )
    """
)


def _assemble_polls(
    headers: list[Any],
    option_rows: list[Any],
    vote_rows: list[Any],
    actor_id: UUID,
) -> list[Poll]:
    """Construye DTOs `Poll` (§3.5) a partir de las filas consultadas bajo RLS."""
    votes_by_option: dict[UUID, list[UUID]] = {}
    my_vote_by_poll: dict[UUID, UUID] = {}
    vote_count_by_poll: dict[UUID, int] = {}

    for vote in vote_rows:
        votes_by_option.setdefault(vote.opcion_id, []).append(vote.usuario_id)
        vote_count_by_poll[vote.encuesta_id] = vote_count_by_poll.get(vote.encuesta_id, 0) + 1
        if vote.usuario_id == actor_id:
            my_vote_by_poll[vote.encuesta_id] = vote.opcion_id

    options_by_poll: dict[UUID, list[PollOption]] = {}
    for option in option_rows:
        voters = votes_by_option.get(option.id, [])
        options_by_poll.setdefault(option.encuesta_id, []).append(
            PollOption(
                id=option.id,
                text=option.texto,
                votes=len(voters),
                voter_ids=voters,
            )
        )

    polls: list[Poll] = []
    for header in headers:
        total_votes = vote_count_by_poll.get(header.id, 0)
        is_open = header.estado == "open"
        is_creator = header.creada_por == actor_id
        actor_activo = bool(header.actor_activo)
        actor_admin = bool(header.actor_admin)
        creador_activo = bool(header.creador_activo)

        can_edit = is_open and actor_activo and is_creator and total_votes == 0
        can_delete = actor_activo and is_creator and total_votes == 0
        can_close = (
            is_open and actor_activo and (is_creator or (actor_admin and not creador_activo))
        )

        polls.append(
            Poll(
                id=header.id,
                message_id=header.mensaje_id,
                question=header.pregunta,
                status=header.estado,
                created_by=header.creada_por,
                created_at=header.creado_en,
                closed_at=header.cerrada_en,
                options=options_by_poll.get(header.id, []),
                my_option_id=my_vote_by_poll.get(header.id),
                can_edit=can_edit,
                can_close=can_close,
                can_delete=can_delete,
            )
        )
    return polls


async def load_polls_for_messages(
    session: Any, actor_id: UUID, message_ids: list[UUID]
) -> dict[UUID, dict[str, Any]]:
    """Carga encuestas en lote para `MessageRepository` (una consulta por tabla)."""
    if not message_ids:
        return {}
    headers = (
        await session.execute(
            _POLL_HEADERS_BY_MESSAGE_SQL,
            {"actor_id": actor_id, "message_ids": list(message_ids)},
        )
    ).all()
    if not headers:
        return {}
    poll_ids = [header.id for header in headers]
    option_rows = (await session.execute(_POLL_OPTIONS_SQL, {"poll_ids": poll_ids})).all()
    vote_rows = (await session.execute(_POLL_VOTES_SQL, {"poll_ids": poll_ids})).all()
    polls = _assemble_polls(headers, option_rows, vote_rows, actor_id)
    return {poll.message_id: poll.model_dump(mode="json") for poll in polls}


class PollRepository:
    """Acceso transaccional a `encuestas`, `opciones_encuesta` y `votos_encuesta`."""

    async def create_poll(
        self,
        actor_id: str,
        conversation_id: str,
        question: str,
        options: list[str],
    ) -> CreatePollResponse:
        """Crea el mensaje `type='poll'`, la encuesta y sus opciones en una transacción."""
        actor = UUID(actor_id)
        conversation = UUID(conversation_id)
        clean_question, clean_options = self._validate_payload(question, options)

        async with actor_transaction(actor) as session:
            conv = (
                await session.execute(_CONVERSATION_STATE_SQL, {"conversation_id": conversation})
            ).first()
            if conv is None:
                raise NotFoundError("La conversación no existe.")

            membership = (
                await session.execute(
                    _MEMBERSHIP_SQL,
                    {"conversation_id": conversation, "actor_id": actor},
                )
            ).first()
            if membership is None:
                raise ForbiddenError("No perteneces a esta conversación.")
            if membership.salido_en is not None:
                raise DomainError(
                    ErrorCode.READ_ONLY_PERIOD,
                    "Ya no perteneces a esta conversación: solo puedes leer tu historial.",
                    status_code=403,
                )
            if conv.archivada:
                raise ForbiddenError("La conversación está archivada.")

            message_id = uuid4()
            poll_id = uuid4()
            try:
                await session.execute(
                    _INSERT_POLL_MESSAGE_SQL,
                    {
                        "id": message_id,
                        "conversation_id": conversation,
                        "actor_id": actor,
                    },
                )
                await session.execute(
                    _INSERT_POLL_SQL,
                    {
                        "id": poll_id,
                        "message_id": message_id,
                        "conversation_id": conversation,
                        "actor_id": actor,
                        "question": clean_question,
                    },
                )
                for position, option_text in enumerate(clean_options, start=1):
                    await session.execute(
                        _INSERT_OPTION_SQL,
                        {
                            "poll_id": poll_id,
                            "text": option_text,
                            "position": position,
                        },
                    )
                await self._audit(
                    session,
                    actor=actor,
                    action="poll_created",
                    entity_type="encuestas",
                    entity_id=poll_id,
                    conversation_id=conversation,
                    old_values=None,
                    new_values={
                        "pregunta": clean_question,
                        "opciones": clean_options,
                    },
                )
            except IntegrityError as exc:
                raise self._translate_integrity(exc) from None

            poll = await self._load_poll(session, poll_id, actor)
            from Chatly.backend.repositories.message_repository import (
                get_message_repository,
            )

            message = await get_message_repository()._load_message(session, message_id, actor)
        return CreatePollResponse(message=message, poll=poll)

    async def get_poll(self, actor_id: str, poll_id: str) -> Poll:
        """Devuelve la encuesta visible para el actor con conteos y votantes (§8.8)."""
        actor = UUID(actor_id)
        poll = UUID(poll_id)
        async with actor_transaction(actor) as session:
            return await self._load_poll(session, poll, actor)

    async def update_poll(
        self,
        actor_id: str,
        poll_id: str,
        question: str,
        options: list[str],
    ) -> Poll:
        """Edita pregunta y opciones; solo creador y solo antes del primer voto (§8.9)."""
        actor = UUID(actor_id)
        poll = UUID(poll_id)
        clean_question, clean_options = self._validate_payload(question, options)

        async with actor_transaction(actor) as session:
            state = await self._load_visible_poll_state(session, poll)
            membership = (
                await session.execute(
                    _MEMBERSHIP_SQL,
                    {"conversation_id": state.conversacion_id, "actor_id": actor},
                )
            ).first()
            is_active = membership is not None and membership.salido_en is None
            if state.creada_por != actor or not is_active or state.archivada:
                raise ForbiddenError(
                    "Solo el creador puede editar la encuesta mientras pertenezca al chat."
                )
            locked = (await session.execute(_LOCK_POLL_SQL, {"poll_id": poll})).first()
            if locked is None or locked.eliminado_en is not None:
                raise NotFoundError("La encuesta no está disponible.")
            if locked.estado == "closed":
                raise DomainError(
                    ErrorCode.POLL_CLOSED,
                    "La encuesta ya está cerrada y no puede editarse.",
                    status_code=422,
                )
            vote_count = (await session.execute(_COUNT_VOTES_SQL, {"poll_id": poll})).scalar_one()
            if int(vote_count) > 0:
                raise DomainError(
                    ErrorCode.POLL_LOCKED,
                    "La encuesta ya tiene votos y no puede modificarse.",
                    status_code=422,
                )

            old_option_rows = (await session.execute(_POLL_OPTIONS_SQL, {"poll_ids": [poll]})).all()
            old_options = [row.texto for row in old_option_rows]

            try:
                await session.execute(
                    _UPDATE_POLL_QUESTION_SQL,
                    {"poll_id": poll, "question": clean_question},
                )
                await session.execute(_DELETE_POLL_OPTIONS_SQL, {"poll_id": poll})
                for position, option_text in enumerate(clean_options, start=1):
                    await session.execute(
                        _INSERT_OPTION_SQL,
                        {
                            "poll_id": poll,
                            "text": option_text,
                            "position": position,
                        },
                    )
                await self._audit(
                    session,
                    actor=actor,
                    action="poll_updated",
                    entity_type="encuestas",
                    entity_id=poll,
                    conversation_id=state.conversacion_id,
                    old_values={"pregunta": state.pregunta, "opciones": old_options},
                    new_values={"pregunta": clean_question, "opciones": clean_options},
                )
            except IntegrityError as exc:
                raise self._translate_integrity(exc) from None

            return await self._load_poll(session, poll, actor)

    async def close_poll(self, actor_id: str, poll_id: str) -> Poll:
        """Cierra la encuesta definitivamente (§8.10, Q10/Q24/Q108)."""
        actor = UUID(actor_id)
        poll = UUID(poll_id)

        async with actor_transaction(actor) as session:
            state = await self._load_visible_poll_state(session, poll)
            membership = (
                await session.execute(
                    _MEMBERSHIP_SQL,
                    {"conversation_id": state.conversacion_id, "actor_id": actor},
                )
            ).first()
            if membership is None or membership.salido_en is not None or state.archivada:
                raise ForbiddenError("Solo los integrantes activos pueden cerrar esta encuesta.")

            if state.creada_por != actor:
                if membership.rol != "admin":
                    raise ForbiddenError("Solo el creador puede cerrar esta encuesta.")
                creator_membership = (
                    await session.execute(
                        _MEMBERSHIP_SQL,
                        {
                            "conversation_id": state.conversacion_id,
                            "actor_id": state.creada_por,
                        },
                    )
                ).first()
                if creator_membership is not None and creator_membership.salido_en is None:
                    raise ForbiddenError(
                        "Solo el creador puede cerrar la encuesta mientras siga en el grupo."
                    )

            locked = (await session.execute(_LOCK_POLL_SQL, {"poll_id": poll})).first()
            if locked is None or locked.eliminado_en is not None:
                raise NotFoundError("La encuesta no está disponible.")
            if locked.estado == "closed":
                raise DomainError(
                    ErrorCode.POLL_CLOSED,
                    "La encuesta ya está cerrada.",
                    status_code=422,
                )

            await session.execute(_CLOSE_POLL_SQL, {"poll_id": poll, "actor_id": actor})
            await self._audit(
                session,
                actor=actor,
                action="poll_closed",
                entity_type="encuestas",
                entity_id=poll,
                conversation_id=state.conversacion_id,
                old_values={"estado": "open"},
                new_values={"estado": "closed", "cerrada_por": str(actor)},
            )
            return await self._load_poll(session, poll, actor)

    async def delete_poll(self, actor_id: str, poll_id: str) -> None:
        """Elimina lógicamente la encuesta solo si no tiene votos (§8.11, Q93)."""
        actor = UUID(actor_id)
        poll = UUID(poll_id)

        async with actor_transaction(actor) as session:
            state = await self._load_visible_poll_state(session, poll)
            membership = (
                await session.execute(
                    _MEMBERSHIP_SQL,
                    {"conversation_id": state.conversacion_id, "actor_id": actor},
                )
            ).first()
            is_active = membership is not None and membership.salido_en is None
            if state.creada_por != actor or not is_active or state.archivada:
                raise ForbiddenError("Solo el creador puede eliminar esta encuesta.")

            locked = (await session.execute(_LOCK_POLL_SQL, {"poll_id": poll})).first()
            if locked is None or locked.eliminado_en is not None:
                raise NotFoundError("La encuesta no está disponible.")

            vote_count = (await session.execute(_COUNT_VOTES_SQL, {"poll_id": poll})).scalar_one()
            if int(vote_count) > 0:
                raise DomainError(
                    ErrorCode.POLL_HAS_VOTES,
                    "No puedes eliminar una encuesta que ya tiene votos.",
                    status_code=422,
                )

            await session.execute(_SOFT_DELETE_POLL_SQL, {"poll_id": poll})
            await session.execute(
                _SOFT_DELETE_POLL_MESSAGE_SQL,
                {"message_id": state.mensaje_id, "actor_id": actor},
            )
            await self._audit(
                session,
                actor=actor,
                action="poll_deleted",
                entity_type="encuestas",
                entity_id=poll,
                conversation_id=state.conversacion_id,
                old_values={"pregunta": state.pregunta, "estado": state.estado},
                new_values={"eliminado": True},
            )

    async def vote_poll(self, actor_id: str, poll_id: str, option_id: str) -> Poll:
        """Emite o cambia el voto único del actor mientras esté abierta (§8.12)."""
        actor = UUID(actor_id)
        poll = UUID(poll_id)
        option = UUID(option_id)

        async with actor_transaction(actor) as session:
            state = await self._load_visible_poll_state(session, poll)
            membership = (
                await session.execute(
                    _MEMBERSHIP_SQL,
                    {"conversation_id": state.conversacion_id, "actor_id": actor},
                )
            ).first()
            if membership is None or membership.salido_en is not None or state.archivada:
                raise DomainError(
                    ErrorCode.NOT_MEMBER,
                    "Solo los integrantes activos pueden votar en esta encuesta.",
                    status_code=403,
                )
            if state.estado == "closed":
                raise DomainError(
                    ErrorCode.POLL_CLOSED,
                    "La encuesta está cerrada y no admite votos.",
                    status_code=422,
                )
            option_row = (
                await session.execute(
                    _OPTION_IN_POLL_SQL,
                    {"option_id": option, "poll_id": poll},
                )
            ).first()
            if option_row is None:
                raise ValidationError(
                    "La opción elegida no pertenece a esta encuesta.",
                    details={"field": "option_id"},
                )

            previous = (
                await session.execute(_EXISTING_VOTE_SQL, {"poll_id": poll, "actor_id": actor})
            ).first()
            if previous is not None and previous.opcion_id == option:
                return await self._load_poll(session, poll, actor)

            try:
                vote_id = (
                    await session.execute(
                        _UPSERT_VOTE_SQL,
                        {"poll_id": poll, "option_id": option, "actor_id": actor},
                    )
                ).scalar_one()
            except IntegrityError as exc:
                raise self._translate_integrity(exc) from None

            await self._audit(
                session,
                actor=actor,
                action="poll_vote_changed" if previous is not None else "poll_vote_cast",
                entity_type="votos_encuesta",
                entity_id=vote_id,
                conversation_id=state.conversacion_id,
                old_values=(
                    {"encuesta_id": str(poll), "opcion_id": str(previous.opcion_id)}
                    if previous is not None
                    else None
                ),
                new_values={"encuesta_id": str(poll), "opcion_id": str(option)},
            )
            return await self._load_poll(session, poll, actor)

    @staticmethod
    def _validate_payload(question: str, options: list[str]) -> tuple[str, list[str]]:
        """Reutiliza los validadores de `schemas/polls.py` también si se llama directo."""
        try:
            clean_question = normalize_poll_question(question)
            clean_options = normalize_poll_options(options)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
        return clean_question, clean_options

    @staticmethod
    async def _load_visible_poll_state(session: Any, poll_id: UUID) -> Any:
        """Lee el estado de `encuestas` bajo RLS SELECT o lanza 404 si no es visible."""
        row = (await session.execute(_POLL_STATE_SQL, {"poll_id": poll_id})).first()
        if row is None or row.eliminado_en is not None:
            raise NotFoundError("La encuesta no está disponible.")
        return row

    @staticmethod
    async def _load_poll(session: Any, poll_id: UUID, actor: UUID) -> Poll:
        """Carga el DTO `Poll` completo bajo RLS o lanza 404 si no es visible."""
        header = (
            await session.execute(_POLL_HEADER_BY_ID_SQL, {"poll_id": poll_id, "actor_id": actor})
        ).first()
        if header is None:
            raise NotFoundError("La encuesta no está disponible.")
        option_rows = (await session.execute(_POLL_OPTIONS_SQL, {"poll_ids": [poll_id]})).all()
        vote_rows = (await session.execute(_POLL_VOTES_SQL, {"poll_ids": [poll_id]})).all()
        return _assemble_polls([header], option_rows, vote_rows, actor)[0]

    @staticmethod
    async def _audit(
        session: Any,
        *,
        actor: UUID,
        action: str,
        entity_type: str,
        entity_id: UUID,
        conversation_id: UUID,
        old_values: dict[str, Any] | None,
        new_values: dict[str, Any],
    ) -> None:
        await session.execute(
            _INSERT_AUDIT_SQL,
            {
                "actor_id": actor,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "conversation_id": conversation_id,
                "old_values": json.dumps(old_values) if old_values is not None else None,
                "new_values": json.dumps(new_values),
            },
        )

    @staticmethod
    def _translate_integrity(exc: IntegrityError) -> DomainError:
        """Traduce violaciones esperadas a errores del contrato."""
        diag = getattr(exc.orig, "diag", None)
        constraint = str(getattr(diag, "constraint_name", "") or "")
        if not constraint:
            constraint = str(exc)
        if "uq_votos_encuesta_usuario" in constraint:
            return ConflictError(
                ErrorCode.VALIDATION_ERROR,
                "Ya registraste un voto en esta encuesta.",
            )
        if "uq_opciones_encuesta_texto" in constraint:
            return ValidationError(
                "No puedes repetir opciones en la misma encuesta.",
                details={"field": "options"},
            )
        if "ck_encuestas_pregunta" in constraint:
            return ValidationError(
                "La pregunta debe tener entre 5 y 200 caracteres.",
                details={"field": "question"},
            )
        if "ck_opciones_encuesta_texto" in constraint:
            return ValidationError(
                "Cada opción debe tener entre 1 y 80 caracteres.",
                details={"field": "options"},
            )
        if "fk_votos_encuesta_opcion" in constraint:
            return ValidationError(
                "La opción elegida no pertenece a esta encuesta.",
                details={"field": "option_id"},
            )
        logger.warning("Violación de integridad en encuestas: %s", constraint)
        raise exc


@lru_cache
def get_poll_repository() -> PollRepository:
    """Instancia única del repositorio por proceso."""
    return PollRepository()
