"""Repositorio de solicitudes de unión (`docs/api-contracts.md` §16.7–§16.8).

Patrón repo-enforces: todas las reglas viven dentro de `actor_transaction` con
RLS activa. Se apoya en las restricciones de `0013_descubrimiento_social`
(`uq_solicitudes_union_pendiente_usuario`, checks de motivo/estado) y en las
funciones de `0016_social_cron` (`app.shared_interests_for_join_request`,
`app.group_has_capacity`, `app.discoverable_group_member_count`).

Reglas clave:
- Una sola solicitud pendiente global por usuario (Q151, Q159).
- Sin coincidencia de intereses requerida para solicitar (Q141).
- `409 group_full` al crear; aceptar en grupo completo responde `200` con la
  solicitud `rejected` por `group_full` y `membership: null` (Q130, Q176).
- Rechazo manual ⇒ espera de 7 días para ese grupo; los automáticos no (Q129).
- El solicitante nunca se toma del cuerpo: siempre del actor autenticado.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from Chatly.backend.core.errors import (
    ConflictError,
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
)
from Chatly.backend.database.session import actor_transaction
from Chatly.backend.integrations.supabase.storage import get_storage_client
from Chatly.backend.repositories.audit_log import insert_audit
from Chatly.backend.schemas.discovery import SharedInterest
from Chatly.backend.schemas.join_requests import (
    AcceptedMembership,
    AdminJoinRequestItem,
    JoinRequest,
    JoinRequestAcceptResult,
    RequesterSummary,
)

_GROUP_CONTEXT_SQL = text(
    """
    select c.id, c.nombre, c.es_descubrible, c.archivada, c.eliminado_en,
           app.group_has_capacity(c.id) as has_capacity
    from public.conversaciones c
    where c.id = :group_id and c.tipo = 'group'
    """
)

_ACTIVE_MEMBER_SQL = text(
    """
    select 1 from public.miembros_conversacion
    where conversacion_id = :group_id and usuario_id = :user_id and salido_en is null
    """
)

_PENDING_REQUEST_SQL = text(
    """
    select id from public.solicitudes_union
    where solicitante_id = :user_id and estado = 'pending'
    """
)

_COOLDOWN_SQL = text(
    """
    select 1 from public.solicitudes_union
    where solicitante_id = :user_id
      and conversacion_id = :group_id
      and estado = 'rejected'
      and motivo_resolucion = 'rejected_by_admin'
      and resuelta_en > now() - interval '7 days'
    """
)

_INSERT_REQUEST_SQL = text(
    """
    insert into public.solicitudes_union (conversacion_id, solicitante_id)
    values (:group_id, :actor_id)
    returning id, conversacion_id, estado, creada_en, vence_en, resuelta_en
    """
)

_MY_REQUEST_SQL = text(
    """
    select s.id, s.conversacion_id, c.nombre, s.estado,
           s.creada_en, s.vence_en, s.resuelta_en
    from public.solicitudes_union s
    join public.conversaciones c on c.id = s.conversacion_id
    where s.solicitante_id = :actor_id and s.estado = 'pending'
    limit 1
    """
)

_ADMIN_PENDING_SQL = text(
    """
    select s.id, s.conversacion_id, s.solicitante_id,
           p.nombre_visible, p.alias, p.ruta_avatar,
           s.creada_en, s.vence_en
    from public.solicitudes_union s
    join public.perfiles p on p.id = s.solicitante_id
    where s.conversacion_id = :group_id and s.estado = 'pending'
    order by s.creada_en asc, s.id asc
    """
)

_SHARED_INTERESTS_SQL = text(
    "select interes_id, nombre from app.shared_interests_for_join_request(:request_id)"
)

_REQUEST_FOR_ADMIN_SQL = text(
    """
    select s.id, s.conversacion_id, c.nombre, s.estado,
           s.solicitante_id, s.creada_en, s.vence_en, s.resuelta_en
    from public.solicitudes_union s
    join public.conversaciones c on c.id = s.conversacion_id
    where s.id = :request_id and s.conversacion_id = :group_id
    """
)

# Bloqueo de la conversación al aceptar: serializa aceptaciones concurrentes
# para que nunca se superen los diez integrantes (Q130, Q176). El admin pasa
# la política `conversaciones_update_admin` que exige `FOR UPDATE`.
_LOCK_GROUP_SQL = text(
    """
    select c.id, app.group_has_capacity(c.id) as has_capacity
    from public.conversaciones c
    where c.id = :group_id and c.tipo = 'group'
    for update of c
    """
)

_ACCEPT_REQUEST_SQL = text(
    """
    update public.solicitudes_union
       set estado = 'accepted',
           motivo_resolucion = 'accepted_by_admin',
           resuelta_en = now(),
           resuelta_por = :actor_id,
           actualizado_en = now()
     where id = :request_id and estado = 'pending'
    """
)

_REJECT_REQUEST_SQL = text(
    """
    update public.solicitudes_union
       set estado = 'rejected',
           motivo_resolucion = :reason,
           resuelta_en = now(),
           resuelta_por = :actor_id,
           actualizado_en = now()
     where id = :request_id and estado = 'pending'
    """
)

_INSERT_MEMBERSHIP_SQL = text(
    """
    insert into public.miembros_conversacion (conversacion_id, usuario_id, rol, agregado_por)
    values (:group_id, :user_id, 'member', :actor_id)
    returning unido_en
    """
)

_INSERT_SYSTEM_MESSAGE_SQL = text(
    """
    insert into public.mensajes
        (conversacion_id, autor_id, tipo, evento_sistema, datos_evento)
    values (:conversation_id, null, 'system', :event, cast(:data as jsonb))
    returning id
    """
)


def _to_join_request(row: Any) -> JoinRequest:
    return JoinRequest(
        id=row.id,
        group_id=row.conversacion_id,
        group_name=row.nombre,
        status=row.estado,
        created_at=row.creada_en,
        expires_at=row.vence_en,
        resolved_at=row.resuelta_en,
    )


class JoinRequestRepository:
    """Solicitudes de unión a grupos descubribles."""

    async def create(self, actor_id: str, group_id: str) -> JoinRequest:
        """Crea una solicitud para el grupo indicado (§16.7)."""
        actor = UUID(actor_id)
        group = UUID(group_id)
        async with actor_transaction(actor) as session:
            group_row = (await session.execute(_GROUP_CONTEXT_SQL, {"group_id": group})).first()
            if (
                group_row is None
                or group_row.eliminado_en is not None
                or group_row.archivada
                or not group_row.es_descubrible
            ):
                raise DomainError(
                    ErrorCode.GROUP_NOT_DISCOVERABLE,
                    "Ese grupo no está disponible para descubrir.",
                    status_code=404,
                )

            if (
                await session.execute(_ACTIVE_MEMBER_SQL, {"group_id": group, "user_id": actor})
            ).first():
                raise ConflictError(ErrorCode.ALREADY_MEMBER, "Ya eres integrante de este grupo.")

            if not group_row.has_capacity:
                raise ConflictError(
                    ErrorCode.GROUP_FULL,
                    "El grupo ya tiene 10 integrantes.",
                )

            if (await session.execute(_PENDING_REQUEST_SQL, {"user_id": actor})).first():
                raise ConflictError(
                    ErrorCode.PENDING_JOIN_REQUEST_EXISTS,
                    "Ya tienes una solicitud pendiente. Espera a que se resuelva.",
                )

            if (
                await session.execute(_COOLDOWN_SQL, {"user_id": actor, "group_id": group})
            ).first():
                raise ConflictError(
                    ErrorCode.JOIN_REQUEST_COOLDOWN,
                    "No puedes volver a solicitar este grupo hasta pasados 7 días "
                    "desde el rechazo.",
                )

            try:
                row = (
                    await session.execute(
                        _INSERT_REQUEST_SQL, {"group_id": group, "actor_id": actor}
                    )
                ).first()
            except IntegrityError as exc:
                raise self._translate_integrity(exc) from None

            await insert_audit(
                session,
                accion="join_request_created",
                tipo_entidad="solicitudes_union",
                entidad_id=row.id,
                conversacion_id=group,
                despues={"estado": "pending"},
            )
            group_name = group_row.nombre
        return JoinRequest(
            id=row.id,
            group_id=row.conversacion_id,
            group_name=group_name,
            status=row.estado,
            created_at=row.creada_en,
            expires_at=row.vence_en,
            resolved_at=row.resuelta_en,
        )

    async def my_pending_request(self, actor_id: str) -> JoinRequest | None:
        """Solicitud pendiente actual del actor, o `None` (§16.7)."""
        actor = UUID(actor_id)
        async with actor_transaction(actor) as session:
            row = (await session.execute(_MY_REQUEST_SQL, {"actor_id": actor})).first()
        return _to_join_request(row) if row is not None else None

    async def list_for_admin(self, actor_id: str, group_id: str) -> list[AdminJoinRequestItem]:
        """Solicitudes pendientes del grupo ordenadas de más antigua a más reciente."""
        actor = UUID(actor_id)
        group = UUID(group_id)
        async with actor_transaction(actor) as session:
            await self._require_admin(session, actor, group)
            rows = (await session.execute(_ADMIN_PENDING_SQL, {"group_id": group})).all()
            items: list[AdminJoinRequestItem] = []
            for row in rows:
                shared = [
                    SharedInterest(id=interest.interes_id, name=interest.nombre)
                    for interest in (
                        await session.execute(_SHARED_INTERESTS_SQL, {"request_id": row.id})
                    ).all()
                ]
                items.append(
                    AdminJoinRequestItem(
                        id=row.id,
                        group_id=row.conversacion_id,
                        requester=RequesterSummary(
                            id=row.solicitante_id,
                            display_name=row.nombre_visible,
                            alias=row.alias,
                            avatar_url=row.ruta_avatar,
                        ),
                        shared_interests=shared,
                        created_at=row.creada_en,
                        expires_at=row.vence_en,
                    )
                )
        avatar_urls = await get_storage_client().resolve_avatar_urls(
            [item.requester.avatar_url for item in items]
        )
        return [
            item.model_copy(
                update={
                    "requester": item.requester.model_copy(
                        update={"avatar_url": avatar_urls.get(item.requester.avatar_url or "")}
                    )
                }
            )
            for item in items
        ]

    async def accept(
        self, actor_id: str, group_id: str, request_id: str
    ) -> JoinRequestAcceptResult:
        """Acepta una solicitud; en grupo completo responde `200` sin membresía."""
        actor = UUID(actor_id)
        group = UUID(group_id)
        request = UUID(request_id)
        async with actor_transaction(actor) as session:
            await self._require_admin(session, actor, group)
            locked = (await session.execute(_LOCK_GROUP_SQL, {"group_id": group})).first()
            if locked is None:
                raise NotFoundError("Ese grupo no existe.")
            row = (
                await session.execute(
                    _REQUEST_FOR_ADMIN_SQL, {"request_id": request, "group_id": group}
                )
            ).first()
            if row is None:
                raise NotFoundError("Esa solicitud no existe.")
            if row.estado != "pending":
                raise ConflictError(
                    ErrorCode.JOIN_REQUEST_NOT_PENDING,
                    "Esa solicitud ya se resolvió.",
                )

            if not locked.has_capacity:
                await session.execute(
                    _REJECT_REQUEST_SQL,
                    {"request_id": request, "actor_id": actor, "reason": "group_full"},
                )
                await insert_audit(
                    session,
                    accion="join_request_rejected_group_full",
                    tipo_entidad="solicitudes_union",
                    entidad_id=request,
                    conversacion_id=group,
                    despues={"estado": "rejected", "motivo_resolucion": "group_full"},
                )
                updated = (
                    await session.execute(
                        _REQUEST_FOR_ADMIN_SQL,
                        {"request_id": request, "group_id": group},
                    )
                ).first()
                return JoinRequestAcceptResult(request=_to_join_request(updated), membership=None)

            applicant = row.solicitante_id
            await session.execute(_ACCEPT_REQUEST_SQL, {"request_id": request, "actor_id": actor})
            joined_at = (
                await session.execute(
                    _INSERT_MEMBERSHIP_SQL,
                    {"group_id": group, "user_id": applicant, "actor_id": actor},
                )
            ).scalar_one()
            await session.execute(
                _INSERT_SYSTEM_MESSAGE_SQL,
                {
                    "conversation_id": group,
                    "event": "member_added",
                    "data": json.dumps({"usuario_id": str(applicant)}),
                },
            )
            await insert_audit(
                session,
                accion="join_request_accepted",
                tipo_entidad="solicitudes_union",
                entidad_id=request,
                conversacion_id=group,
                despues={"estado": "accepted"},
            )
            updated = (
                await session.execute(
                    _REQUEST_FOR_ADMIN_SQL, {"request_id": request, "group_id": group}
                )
            ).first()
        return JoinRequestAcceptResult(
            request=_to_join_request(updated),
            membership=AcceptedMembership(user_id=applicant, joined_at=joined_at),
        )

    async def reject(self, actor_id: str, group_id: str, request_id: str) -> JoinRequest:
        """Rechaza manualmente una solicitud y activa la espera de 7 días (§16.7)."""
        actor = UUID(actor_id)
        group = UUID(group_id)
        request = UUID(request_id)
        async with actor_transaction(actor) as session:
            await self._require_admin(session, actor, group)
            row = (
                await session.execute(
                    _REQUEST_FOR_ADMIN_SQL, {"request_id": request, "group_id": group}
                )
            ).first()
            if row is None:
                raise NotFoundError("Esa solicitud no existe.")
            if row.estado != "pending":
                raise ConflictError(
                    ErrorCode.JOIN_REQUEST_NOT_PENDING,
                    "Esa solicitud ya se resolvió.",
                )
            await session.execute(
                _REJECT_REQUEST_SQL,
                {"request_id": request, "actor_id": actor, "reason": "rejected_by_admin"},
            )
            await insert_audit(
                session,
                accion="join_request_rejected_by_admin",
                tipo_entidad="solicitudes_union",
                entidad_id=request,
                conversacion_id=group,
                despues={"estado": "rejected", "motivo_resolucion": "rejected_by_admin"},
            )
            updated = (
                await session.execute(
                    _REQUEST_FOR_ADMIN_SQL, {"request_id": request, "group_id": group}
                )
            ).first()
        return _to_join_request(updated)

    async def _require_admin(self, session: AsyncSession, actor: UUID, group: UUID) -> None:
        is_admin = (
            await session.execute(
                text("select app.is_active_admin(:group_id)"), {"group_id": group}
            )
        ).scalar()
        if not is_admin:
            raise ForbiddenError("Solo el administrador del grupo puede gestionar solicitudes.")

    @staticmethod
    def _translate_integrity(exc: IntegrityError) -> DomainError:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or ""
        if "uq_solicitudes_union_pendiente_usuario" in constraint:
            return ConflictError(
                ErrorCode.PENDING_JOIN_REQUEST_EXISTS,
                "Ya tienes una solicitud pendiente. Espera a que se resuelva.",
            )
        return DomainError(
            ErrorCode.INTERNAL_ERROR,
            "No se pudo crear la solicitud. Inténtalo de nuevo.",
            status_code=500,
        )


@lru_cache
def get_join_request_repository() -> JoinRequestRepository:
    """Instancia única del repositorio por proceso."""
    return JoinRequestRepository()
