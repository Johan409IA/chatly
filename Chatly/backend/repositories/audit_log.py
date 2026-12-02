"""Registro de auditoría compartido por los repositorios (`docs/database-schema.md` §12).

Centraliza el `INSERT` en `registros_auditoria` para que todos los módulos
escriban con la misma forma y `actor_id` salga del contexto RLS
(`app.current_actor_id()`), no de un parámetro arbitrario. La tabla no tiene
claves foráneas a propósito: la auditoría sobrevive a cualquier cambio de
estado y nunca bloquea un borrado.

Debe llamarse dentro de la misma `actor_transaction` que la operación de
negocio: si la escritura de auditoría falla, la transacción se revierte entera
y no queda un cambio sin registro (Q43).
"""

import json
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT_AUDIT_SQL = text(
    """
    insert into public.registros_auditoria (
        actor_id, accion, tipo_entidad, entidad_id,
        conversacion_id, valores_anteriores, valores_nuevos
    ) values (
        app.current_actor_id(), :accion, :tipo_entidad, :entidad_id,
        :conversacion_id, cast(:antes as jsonb), cast(:despues as jsonb)
    )
    """
)


def _jsonable(value: object) -> object:
    """Serializa a JSON lo que `json.dumps` no admite de forma nativa."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


async def insert_audit(
    session: AsyncSession,
    *,
    accion: str,
    tipo_entidad: str,
    entidad_id: UUID | str | None = None,
    conversacion_id: UUID | str | None = None,
    antes: dict[str, object] | None = None,
    despues: dict[str, object] | None = None,
) -> None:
    """Escribe un registro de auditoría en la transacción abierta."""
    await session.execute(
        _INSERT_AUDIT_SQL,
        {
            "accion": accion,
            "tipo_entidad": tipo_entidad,
            "entidad_id": str(entidad_id) if entidad_id is not None else None,
            "conversacion_id": str(conversacion_id) if conversacion_id is not None else None,
            "antes": json.dumps(antes, default=_jsonable) if antes else None,
            "despues": json.dumps(despues, default=_jsonable) if despues else None,
        },
    )
