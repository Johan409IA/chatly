"""Repositorio de moderación: reportes de mensajes y gestión de cuentas.

Iteración 10 (`docs/plan/iteracion-10-moderacion-admin.md`). Patrón
repo-enforces como `message_repository.py`: toda regla de negocio vive aquí,
dentro de `actor_transaction` con RLS activa.

La RLS de `reportes_mensaje` (0020) filtra por actor (INSERT propio, SELECT
propio o admin, UPDATE solo admin); este repositorio añade las reglas que RLS
no puede expresar: mensaje ajeno y reportable, un reporte por usuario, no
actuar sobre admins, no darse la baja a uno mismo y no degradar al último
admin. Cada operación escribe en `registros_auditoria` en la misma
transacción (Q43).
"""

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from Chatly.backend.core.errors import ConflictError, ErrorCode, ForbiddenError, NotFoundError
from Chatly.backend.database.session import actor_transaction
from Chatly.backend.repositories.audit_log import insert_audit
from Chatly.backend.schemas.moderation import AdminUserItem, ReportItem

_MOTIVOS = frozenset({"insulto", "amenaza", "acoso", "otro"})
_PAGE_SIZE = 50
# Prefijo de la instantánea de los mensajes sin contenido de texto: las
# encuestas viven en `encuestas` y `mensajes.contenido` es NULL, mientras que
# `ck_reportes_mensaje_contenido` exige entre 1 y 4000 caracteres.
_POLL_SNAPSHOT_PREFIX = "Encuesta: "

# El reporte congela la instantánea del mensaje: el admin no es miembro de la
# conversación (RLS de `mensajes`) y el autor podría editar o borrar después.
# RLS de `mensajes` ya limita la lectura al periodo de membresía del actor,
# que es el propio reportante. La pregunta de la encuesta se une aquí porque
# el mensaje de tipo `poll` no tiene texto propio.
_REPORTABLE_MESSAGE_SQL = text(
    """
    select m.id, m.conversacion_id, m.autor_id, m.tipo, m.contenido,
           m.eliminado_en, e.pregunta as encuesta_pregunta
    from public.mensajes m
    left join public.encuestas e on e.mensaje_id = m.id
    where m.id = :message_id
    """
)

_INSERT_REPORT_SQL = text(
    """
    insert into public.reportes_mensaje (
        mensaje_id, conversacion_id, reportado_por, autor_mensaje_id,
        tipo_mensaje, contenido_mensaje, motivo, detalle
    ) values (
        :message_id, :conversation_id, :actor_id, :author_id,
        :message_type, :content, :reason, :detail
    )
    returning id, creado_en
    """
)

# El admin lee los reportes con su instantánea y los alias de las dos partes.
# La RLS (`reportes_select_autor_o_admin`) solo deja pasar filas propias o de
# admin; aquí se filtra además por estado y cursor de paginación.
_LIST_REPORTS_SQL = text(
    """
    select r.id, r.mensaje_id, r.conversacion_id, r.contenido_mensaje,
           r.tipo_mensaje, r.motivo, r.detalle, r.estado, r.accion_tomada,
           r.notas_admin, r.reportado_por, rp.alias as reportero_alias,
           rp.nombre_visible as reportero_nombre, r.autor_mensaje_id,
           ap.alias as autor_alias, ap.nombre_visible as autor_nombre,
           r.creado_en, r.resuelto_en
    from public.reportes_mensaje r
    join public.perfiles rp on rp.id = r.reportado_por
    join public.perfiles ap on ap.id = r.autor_mensaje_id
    where (cast(:status as text) is null or r.estado = :status)
      and ((cast(:before_created_at as timestamptz) is null
            and cast(:before_id as uuid) is null)
           or (r.creado_en, r.id) < (cast(:before_created_at as timestamptz),
                                     cast(:before_id as uuid)))
    order by r.creado_en desc, r.id desc
    limit :limit
    """
)

_REPORT_BY_ID_SQL = text(
    """
    select id, estado, accion_tomada, autor_mensaje_id
    from public.reportes_mensaje
    where id = :report_id
    """
)

_RESOLVE_REPORT_SQL = text(
    """
    update public.reportes_mensaje
       set estado = 'resolved',
           resuelto_por = app.current_actor_id(),
           resuelto_en = now(),
           accion_tomada = :action,
           notas_admin = :notes,
           actualizado_en = now()
     where id = :report_id and estado = 'pending'
    returning id
    """
)

_DEACTIVATE_ACCOUNT_SQL = text(
    """
    update public.perfiles
       set eliminado_en = now(), actualizado_en = now()
     where id = :user_id
       and rol = 'user'
       and eliminado_en is null
    returning id
    """
)

_REACTIVATE_ACCOUNT_SQL = text(
    """
    update public.perfiles
       set eliminado_en = null, actualizado_en = now()
     where id = :user_id
       and rol = 'user'
       and eliminado_en is not null
    returning id
    """
)

_SET_ROLE_SQL = text(
    """
    update public.perfiles
       set rol = :role, actualizado_en = now()
     where id = :user_id
       and rol <> :role
       and eliminado_en is null
    returning id
    """
)

_COUNT_ACTIVE_ADMINS_SQL = text(
    """
    select count(*) from public.perfiles
    where rol = 'admin' and eliminado_en is null
    """
)

_LIST_USERS_SQL = text(
    """
    select id, alias, nombre_visible, rol,
           (eliminado_en is not null) as eliminado, creado_en
    from public.perfiles
    where (cast(:query as text) is null
           or alias ilike :patron
           or nombre_visible ilike :patron)
      and ((cast(:before_created_at as timestamptz) is null
            and cast(:before_id as uuid) is null)
           or (creado_en, id) < (cast(:before_created_at as timestamptz),
                                 cast(:before_id as uuid)))
    order by creado_en desc, id desc
    limit :limit
    """
)


@dataclass(frozen=True)
class ReportCreated:
    """Resultado de `POST /api/messages/{id}/report`."""

    report_id: UUID
    created_at: datetime


class ModerationRepository:
    """Reportes de mensajes y gestión de cuentas de plataforma."""

    async def create_report(
        self,
        actor_id: str,
        message_id: str,
        *,
        reason: str,
        detail: str | None,
    ) -> ReportCreated:
        """Registra el reporte de un mensaje ajeno con su instantánea.

        El reportante debe seguir viendo el mensaje (RLS por periodo de
        membresía); no puede reportar el propio ni duplicar su queja (índice
        `uq_reportes_mensaje_actor`). El aviso al admin lo emite el trigger
        `trg_reportes_notificar_creacion` en la misma transacción.
        """
        actor = UUID(actor_id)
        message = UUID(message_id)
        if reason not in _MOTIVOS:
            raise ForbiddenError("El motivo del reporte no es válido.")
        async with actor_transaction(actor) as session:
            row = (await session.execute(_REPORTABLE_MESSAGE_SQL, {"message_id": message})).first()
            if row is None or row.eliminado_en is not None:
                raise NotFoundError("El mensaje no está disponible.")
            if row.tipo not in ("text", "poll"):
                raise ForbiddenError("Este mensaje no se puede reportar.")
            if row.autor_id == actor:
                raise ForbiddenError("No puedes reportar tu propio mensaje.")
            content = row.contenido
            if not content:
                # Encuestas (y cualquier mensaje sin texto): la instantánea usa
                # la pregunta, porque la columna exige contenido no vacío.
                pregunta = (row.encuesta_pregunta or "").strip()
                content = _POLL_SNAPSHOT_PREFIX + (pregunta or "sin pregunta")
            try:
                inserted = (
                    await session.execute(
                        _INSERT_REPORT_SQL,
                        {
                            "message_id": message,
                            "conversation_id": row.conversacion_id,
                            "actor_id": actor,
                            "author_id": row.autor_id,
                            "message_type": row.tipo,
                            "content": content,
                            "reason": reason,
                            "detail": detail,
                        },
                    )
                ).one()
            except IntegrityError as exc:
                constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or ""
                if constraint == "uq_reportes_mensaje_actor":
                    raise ConflictError(
                        ErrorCode.DUPLICATE_REPORT,
                        "Ya reportaste este mensaje. La administración lo revisará.",
                    ) from exc
                raise
            await insert_audit(
                session,
                accion="message_reported",
                tipo_entidad="reportes_mensaje",
                entidad_id=inserted.id,
                conversacion_id=row.conversacion_id,
                despues={"motivo": reason, "mensaje_id": str(message)},
            )
        return ReportCreated(report_id=inserted.id, created_at=inserted.creado_en)

    async def list_reports(
        self,
        actor_id: str,
        *,
        status: str | None = None,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
    ) -> list[ReportItem]:
        """Bandeja de reportes del admin, más recientes primero."""
        async with actor_transaction(UUID(actor_id)) as session:
            rows = (
                await session.execute(
                    _LIST_REPORTS_SQL,
                    {
                        "status": status,
                        "before_created_at": before_created_at,
                        "before_id": before_id,
                        "limit": _PAGE_SIZE,
                    },
                )
            ).all()
        return [
            ReportItem(
                id=row.id,
                message_id=row.mensaje_id,
                conversation_id=row.conversacion_id,
                message_content=row.contenido_mensaje,
                message_type=row.tipo_mensaje,
                reason=row.motivo,
                detail=row.detalle,
                status=row.estado,
                action_taken=row.accion_tomada,
                admin_notes=row.notas_admin,
                reporter_id=row.reportado_por,
                reporter_alias=row.reportero_alias,
                reporter_name=row.reportero_nombre,
                offender_id=row.autor_mensaje_id,
                offender_alias=row.autor_alias,
                offender_name=row.autor_nombre,
                created_at=row.creado_en,
                resolved_at=row.resuelto_en,
            )
            for row in rows
        ]

    async def resolve_report(
        self,
        actor_id: str,
        report_id: str,
        *,
        action: str,
        notes: str | None,
    ) -> ReportItem | None:
        """Resuelve un reporte pendiente (descartar o dar de baja al autor).

        Reglas: el reporte debe seguir pendiente; no se puede actuar sobre
        otros admins ni sobre la propia cuenta. La baja es lógica
        (`perfiles.eliminado_en`) y se acompaña de la resolución del reporte
        en la misma transacción, auditada.
        """
        actor = UUID(actor_id)
        report = UUID(report_id)
        if action not in ("dismiss", "delete_account"):
            raise ForbiddenError("La acción de resolución no es válida.")
        async with actor_transaction(actor) as session:
            row = (await session.execute(_REPORT_BY_ID_SQL, {"report_id": report})).first()
            if row is None:
                raise NotFoundError("El reporte no existe.")
            if row.estado != "pending":
                raise ConflictError(ErrorCode.VALIDATION_ERROR, "El reporte ya está resuelto.")
            if action == "delete_account":
                offender = (
                    await session.execute(
                        _DEACTIVATE_ACCOUNT_SQL, {"user_id": row.autor_mensaje_id}
                    )
                ).first()
                if offender is None:
                    raise ForbiddenError(
                        "No puedes dar de baja esta cuenta: es de administración,"
                        " ya está desactivada o eres su titular."
                    )
                await insert_audit(
                    session,
                    accion="cuenta_desactivada",
                    tipo_entidad="perfiles",
                    entidad_id=row.autor_mensaje_id,
                    despues={"reporte_id": str(report)},
                )
            updated = (
                await session.execute(
                    _RESOLVE_REPORT_SQL,
                    {
                        "report_id": report,
                        "action": "none" if action == "dismiss" else "account_deleted",
                        "notes": notes,
                    },
                )
            ).first()
            if updated is None:
                raise ConflictError(ErrorCode.VALIDATION_ERROR, "El reporte ya está resuelto.")
            await insert_audit(
                session,
                accion="reporte_resuelto",
                tipo_entidad="reportes_mensaje",
                entidad_id=report,
                despues={"accion": action, "notas": notes},
            )
        reports = await self.list_reports(str(actor), status="resolved")
        for item in reports:
            if item.id == report:
                return item
        return None

    async def list_users(
        self,
        actor_id: str,
        *,
        q: str | None = None,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
    ) -> list[AdminUserItem]:
        """Listado de cuentas del admin, más recientes primero."""
        escaped = (q or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        async with actor_transaction(UUID(actor_id)) as session:
            rows = (
                await session.execute(
                    _LIST_USERS_SQL,
                    {
                        "query": (q or "").strip() or None,
                        "patron": f"%{escaped}%",
                        "before_created_at": before_created_at,
                        "before_id": before_id,
                        "limit": _PAGE_SIZE,
                    },
                )
            ).all()
        return [
            AdminUserItem(
                id=row.id,
                alias=row.alias,
                display_name=row.nombre_visible,
                role=row.rol,
                deleted=row.eliminado,
                created_at=row.creado_en,
            )
            for row in rows
        ]

    async def set_account_status(
        self, actor_id: str, user_id: str, *, active: bool
    ) -> AdminUserItem | None:
        """Da de baja (lógica) o reactiva una cuenta `user`.

        El admin nunca actúa sobre otra cuenta de administración ni sobre la
        propia. La baja puede venir de un reporte o de la gestión directa.
        """
        actor = UUID(actor_id)
        target = UUID(user_id)
        if actor == target:
            raise ForbiddenError("No puedes cambiar el estado de tu propia cuenta.")
        async with actor_transaction(actor) as session:
            statement = _REACTIVATE_ACCOUNT_SQL if active else _DEACTIVATE_ACCOUNT_SQL
            row = (await session.execute(statement, {"user_id": target})).first()
            if row is None:
                raise ForbiddenError(
                    "No puedes cambiar el estado de esta cuenta: es de"
                    " administración, no existe o ya está en ese estado."
                )
            await insert_audit(
                session,
                accion="cuenta_desactivada" if not active else "cuenta_reactivada",
                tipo_entidad="perfiles",
                entidad_id=target,
            )
            users = await self.list_users(str(actor))
        for item in users:
            if item.id == target:
                return item
        return None

    async def set_user_role(
        self, actor_id: str, user_id: str, *, role: str
    ) -> AdminUserItem | None:
        """Promueve a admin o degrada a `user` una cuenta activa.

        Reglas: no sobre la propia cuenta, no sobre cuentas dadas de baja y
        nunca dejando la plataforma sin admins (no se degrada al último).
        """
        actor = UUID(actor_id)
        target = UUID(user_id)
        if role not in ("user", "admin"):
            raise ForbiddenError("El rol solicitado no es válido.")
        if actor == target:
            raise ForbiddenError("No puedes cambiar tu propio rol.")
        async with actor_transaction(actor) as session:
            if role == "user":
                admins = (await session.execute(_COUNT_ACTIVE_ADMINS_SQL)).scalar()
                if admins <= 1:
                    raise ForbiddenError(
                        "No puedes degradar al único administrador de la plataforma."
                    )
            row = (await session.execute(_SET_ROLE_SQL, {"user_id": target, "role": role})).first()
            if row is None:
                raise ForbiddenError(
                    "No puedes cambiar el rol de esta cuenta: es la tuya, está"
                    " desactivada o ya tiene ese rol."
                )
            await insert_audit(
                session,
                accion="rol_plataforma_cambiado",
                tipo_entidad="perfiles",
                entidad_id=target,
                despues={"rol": role},
            )
            users = await self.list_users(str(actor))
        for item in users:
            if item.id == target:
                return item
        return None


@lru_cache
def get_moderation_repository() -> ModerationRepository:
    """Instancia única del repositorio por proceso."""
    return ModerationRepository()
