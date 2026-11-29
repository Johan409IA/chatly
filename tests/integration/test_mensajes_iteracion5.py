"""Pruebas de integración de la Iteración 5: edición, borrado y reacciones.

Corren sobre Supabase real (patrón de `test_social_schema.py`): la conexión
administrativa prepara datos y la de aplicación (`chatly_app`) verifica RLS.
Las filas de prueba se eliminan al terminar; no se tocan los datos reales.

pytestmark = pytest.mark.db
"""

from uuid import UUID

import pytest
from sqlalchemy import text

from Chatly.backend.core.errors import (
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from Chatly.backend.database.session import get_session_factory
from Chatly.backend.repositories.message_repository import MessageRepository
from tests.conftest import (
    app_transaction,
    require_app_role,
    run_admin_sql,
)

pytestmark = pytest.mark.db


async def _perfiles_reales() -> list[UUID]:
    """IDs de los perfiles existentes (FK a auth.users: no se pueden inventar)."""
    from Chatly.backend.database.session import get_session_factory

    async with get_session_factory()() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "select id from public.perfiles "
                        "where eliminado_en is null order by creado_en limit 3"
                    )
                )
            )
            .scalars()
            .all()
        )
    return [UUID(str(row)) for row in rows]


@pytest.fixture
async def entorno_mensajes(db_available):
    """Una conversación directa y un grupo con mensajes de prueba; limpia al final."""
    perfiles = await _perfiles_reales()
    if len(perfiles) < 3:
        pytest.skip("Se necesitan 3 perfiles reales para las pruebas de mensajes.")

    a, b, c = perfiles

    # Conversación directa entre a y b (idempotente: si ya existe, la reutiliza)
    async with get_session_factory()() as session:
        result = await session.execute(
            text(
                "insert into public.conversaciones (tipo, creado_por, "
                "usuario_directo_menor, usuario_directo_mayor) "
                "values ('direct', :actor, least(:a, :b), greatest(:a, :b)) "
                "on conflict (usuario_directo_menor, usuario_directo_mayor) "
                "where tipo = 'direct' do nothing "
                "returning id"
            ),
            {"actor": a, "a": a, "b": b},
        )
        row = result.first()
        if row is not None:
            # La INSERT con returning devolvió fila: la creó este fixture.
            conversacion_directa = UUID(str(row.id))
            conversacion_creada = True
        else:
            # Ya existía: se reutiliza y la limpieza NO debe borrarla.
            result = await session.execute(
                text(
                    "select id from public.conversaciones "
                    "where tipo = 'direct' "
                    "and usuario_directo_menor = least(:a, :b) "
                    "and usuario_directo_mayor = greatest(:a, :b)"
                ),
                {"a": a, "b": b},
            )
            row = result.first()
            conversacion_directa = UUID(str(row.id))
            conversacion_creada = False
        await session.commit()

    # Grupo creado por a con b como miembro
    grupo = await _admin_scalar(
        "insert into public.conversaciones (tipo, nombre, creado_por, administrador_id) "
        "values ('group', 'Pruebas Iteración 5', :actor, :actor) returning id",
        {"actor": a},
    )
    await _admin(
        [
            "insert into public.miembros_conversacion (conversacion_id, usuario_id, rol) "
            f"values ('{grupo}', '{a}', 'admin'), ('{grupo}', '{b}', 'member')",
        ]
    )

    # Mensaje de texto de a en el grupo
    mensaje_a = await _admin_scalar(
        "insert into public.mensajes "
        "(conversacion_id, autor_id, tipo, contenido, id_mensaje_cliente) "
        "values (:conv, :actor, 'text', 'Mensaje original de A', "
        "gen_random_uuid()) returning id",
        {"conv": grupo, "actor": a},
    )

    # Mensaje de texto de b en el grupo
    mensaje_b = await _admin_scalar(
        "insert into public.mensajes "
        "(conversacion_id, autor_id, tipo, contenido, id_mensaje_cliente) "
        "values (:conv, :actor, 'text', 'Mensaje original de B', "
        "gen_random_uuid()) returning id",
        {"conv": grupo, "actor": b},
    )

    # Mensaje eliminado de a en el grupo
    mensaje_eliminado = await _admin_scalar(
        "insert into public.mensajes "
        "(conversacion_id, autor_id, tipo, contenido, id_mensaje_cliente, "
        "eliminado_en) "
        "values (:conv, :actor, 'text', 'Mensaje eliminado', "
        "gen_random_uuid(), now()) returning id",
        {"conv": grupo, "actor": a},
    )

    try:
        yield {
            "a": a,
            "b": b,
            "c": c,
            "directa": UUID(str(conversacion_directa)),
            "grupo": UUID(str(grupo)),
            "mensaje_a": UUID(str(mensaje_a)),
            "mensaje_b": UUID(str(mensaje_b)),
            "mensaje_eliminado": UUID(str(mensaje_eliminado)),
        }
    finally:
        await _admin(
            [
                "delete from public.reacciones_mensaje where mensaje_id in "
                f"('{mensaje_a}', '{mensaje_b}', '{mensaje_eliminado}')",
                "delete from public.versiones_mensaje where mensaje_id in "
                f"('{mensaje_a}', '{mensaje_b}', '{mensaje_eliminado}')",
                "delete from public.mensajes where id in "
                f"('{mensaje_a}', '{mensaje_b}', '{mensaje_eliminado}')",
                "delete from public.miembros_conversacion where conversacion_id = "
                f"'{grupo}'",
                "delete from public.conversaciones where id = " f"'{grupo}'",
            ]
            + (
                [
                    "delete from public.miembros_conversacion where conversacion_id = "
                    f"'{conversacion_directa}'",
                    "delete from public.conversaciones where id = "
                    f"'{conversacion_directa}'",
                ]
                if conversacion_creada
                else []
            )
        )


async def _admin_scalar(sql: str, params: dict | None = None) -> UUID:
    """INSERT con `returning` y commit propio."""
    from Chatly.backend.database.session import get_session_factory

    async with get_session_factory()() as session:
        result = await session.execute(text(sql), params or {})
        await session.commit()
        return UUID(str(result.scalar()))


async def _admin(statements: list[str]) -> None:
    await run_admin_sql(statements)


# ---------------------------------------------------------------------------
# Edición de mensajes (§8.3)
# ---------------------------------------------------------------------------


async def test_editar_mensaje_propio_crea_version_y_actualiza_contadores(
    entorno_mensajes: dict,
) -> None:
    """Editar mensaje propio → versión en versiones_mensaje + editado_en + conteo_ediciones = 1."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    async with app_transaction(str(actor)) as session:
        # Verificar estado inicial
        fila_inicial = (
            await session.execute(
                text(
                    "select contenido, editado_en, conteo_ediciones "
                    "from public.mensajes where id = :id"
                ),
                {"id": msg_id},
            )
        ).first()
        assert fila_inicial.contenido == "Mensaje original de A"
        assert fila_inicial.editado_en is None
        assert fila_inicial.conteo_ediciones == 0

        # Verificar que no hay versiones previas
        versiones_antes = (
            await session.execute(
                text("select count(*) from public.versiones_mensaje where mensaje_id = :id"),
                {"id": msg_id},
            )
        ).scalar()
        assert versiones_antes == 0

    # Editar el mensaje
    resultado = await repo.edit_message(str(actor), str(msg_id), "Mensaje editado por A")

    assert resultado.content == "Mensaje editado por A"
    assert resultado.edited_at is not None

    # Verificar estado final en base de datos
    async with app_transaction(str(actor)) as session:
        fila_final = (
            await session.execute(
                text(
                    "select contenido, editado_en, conteo_ediciones "
                    "from public.mensajes where id = :id"
                ),
                {"id": msg_id},
            )
        ).first()
        assert fila_final.contenido == "Mensaje editado por A"
        assert fila_final.editado_en is not None
        assert fila_final.conteo_ediciones == 1

        # Verificar que se creó la versión en versiones_mensaje
        version = (
            await session.execute(
                text(
                    "select contenido, editado_por from public.versiones_mensaje "
                    "where mensaje_id = :id"
                ),
                {"id": msg_id},
            )
        ).first()
        assert version is not None
        assert version.contenido == "Mensaje original de A"
        assert version.editado_por == actor


async def test_editar_mensaje_ajeno_lanza_forbidden(entorno_mensajes: dict) -> None:
    """Editar mensaje ajeno → ForbiddenError."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]  # mensaje de A
    actor_b = entorno_mensajes["b"]  # B intenta editar

    with pytest.raises(ForbiddenError) as excinfo:
        await repo.edit_message(str(actor_b), str(msg_id), "Intento de edición")

    assert "Solo el autor puede editar" in str(excinfo.value)


async def test_editar_mensaje_eliminado_lanza_not_found(entorno_mensajes: dict) -> None:
    """Editar mensaje eliminado → NotFoundError."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_eliminado"]
    actor = entorno_mensajes["a"]

    with pytest.raises(NotFoundError) as excinfo:
        await repo.edit_message(str(actor), str(msg_id), "Intento de edición")

    assert "no está disponible" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Eliminación de mensajes (§8.4)
# ---------------------------------------------------------------------------


async def test_eliminar_mensaje_ajeno_lanza_forbidden(entorno_mensajes: dict) -> None:
    """Eliminar mensaje ajeno → ForbiddenError."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]  # mensaje de A
    actor_b = entorno_mensajes["b"]  # B intenta eliminar

    with pytest.raises(ForbiddenError) as excinfo:
        await repo.delete_message(str(actor_b), str(msg_id))

    assert "Solo el autor puede eliminar" in str(excinfo.value)


async def test_eliminar_mensaje_propio_soft_delete(entorno_mensajes: dict) -> None:
    """Eliminar mensaje propio → content is None y deleted=True en el historial."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_b"]  # mensaje de B
    actor_b = entorno_mensajes["b"]

    await repo.delete_message(str(actor_b), str(msg_id))

    # Verificar en base de datos: la fila tiene eliminado_en y eliminado_por
    async with app_transaction(str(actor_b)) as session:
        fila = (
            await session.execute(
                text(
                    "select eliminado_en, eliminado_por, contenido "
                    "from public.mensajes where id = :id"
                ),
                {"id": msg_id},
            )
        ).first()
        assert fila.eliminado_en is not None
        assert fila.eliminado_por == actor_b
        # El contenido permanece en la fila; la RLS filtra el contenido en consultas normales

    # Verificar que el repositorio devuelve deleted=True y content=None
    mensaje = await repo.list_messages(str(actor_b), str(entorno_mensajes["grupo"]))
    msg_eliminado = next((m for m in mensaje.items if m.id == msg_id), None)
    assert msg_eliminado is not None
    assert msg_eliminado.deleted is True
    assert msg_eliminado.content is None


# ---------------------------------------------------------------------------
# Reacciones (§8.5–§8.6)
# ---------------------------------------------------------------------------


async def test_upsert_reaccion_cambiar_emoji_deja_una_fila_vigente(
    entorno_mensajes: dict,
) -> None:
    """Upsert de reacción: cambiar emoji deja 1 fila vigente (constraint uq_reacciones_activas)."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    # Primera reacción
    resumen1 = await repo.set_reaction(str(actor), str(msg_id), "👍")
    assert len(resumen1) == 1
    assert resumen1[0].emoji == "👍"
    assert resumen1[0].count == 1
    assert resumen1[0].reacted_by_me is True

    # Cambiar emoji (upsert)
    resumen2 = await repo.set_reaction(str(actor), str(msg_id), "❤️")
    assert len(resumen2) == 1
    assert resumen2[0].emoji == "❤️"
    assert resumen2[0].count == 1
    assert resumen2[0].reacted_by_me is True

    # Verificar en base de datos: solo 1 fila vigente (eliminado_en is null)
    async with app_transaction(str(actor)) as session:
        filas_vigentes = (
            await session.execute(
                text(
                    "select count(*) from public.reacciones_mensaje "
                    "where mensaje_id = :msg_id and eliminado_en is null"
                ),
                {"msg_id": msg_id},
            )
        ).scalar()
        assert filas_vigentes == 1

        # El upsert actualiza la fila existente en lugar de crear una nueva
        filas_totales = (
            await session.execute(
                text(
                    "select count(*) from public.reacciones_mensaje where mensaje_id = :msg_id"
                ),
                {"msg_id": msg_id},
            )
        ).scalar()
        assert filas_totales == 1  # Una sola fila, actualizada con el nuevo emoji

        # Verificar que la fila tiene el emoji actualizado
        fila = (
            await session.execute(
                text(
                    "select emoji, eliminado_en from public.reacciones_mensaje "
                    "where mensaje_id = :msg_id"
                ),
                {"msg_id": msg_id},
            )
        ).first()
        assert fila.emoji == "❤️"
        assert fila.eliminado_en is None


async def test_dos_usuarios_reaccionan_resumen_correcto(entorno_mensajes: dict) -> None:
    """Dos usuarios reaccionan → resumen con count y reacted_by_me correctos por actor."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor_a = entorno_mensajes["a"]
    actor_b = entorno_mensajes["b"]

    # A reacciona con 👍
    await repo.set_reaction(str(actor_a), str(msg_id), "👍")

    # B reacciona con 👍
    resumen_b = await repo.set_reaction(str(actor_b), str(msg_id), "👍")

    # Verificar resumen desde la perspectiva de B
    assert len(resumen_b) == 1
    assert resumen_b[0].emoji == "👍"
    assert resumen_b[0].count == 2
    assert resumen_b[0].reacted_by_me is True

    # Verificar resumen desde la perspectiva de A
    resumen_a = await repo.set_reaction(str(actor_a), str(msg_id), "👍")
    assert len(resumen_a) == 1
    assert resumen_a[0].emoji == "👍"
    assert resumen_a[0].count == 2
    assert resumen_a[0].reacted_by_me is True


async def test_remove_reaction_borrado_logico(entorno_mensajes: dict) -> None:
    """remove_reaction → borrado lógico (eliminado_en no nulo)."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    # Añadir reacción
    await repo.set_reaction(str(actor), str(msg_id), "👍")

    # Quitar reacción
    await repo.remove_reaction(str(actor), str(msg_id))

    # Verificar en base de datos: la fila tiene eliminado_en no nulo
    async with app_transaction(str(actor)) as session:
        fila = (
            await session.execute(
                text(
                    "select eliminado_en from public.reacciones_mensaje "
                    "where mensaje_id = :msg_id and usuario_id = :actor_id"
                ),
                {"msg_id": msg_id, "actor_id": actor},
            )
        ).first()
        assert fila is not None
        assert fila.eliminado_en is not None

        # No debe haber filas vigentes
        filas_vigentes = (
            await session.execute(
                text(
                    "select count(*) from public.reacciones_mensaje "
                    "where mensaje_id = :msg_id and eliminado_en is null"
                ),
                {"msg_id": msg_id},
            )
        ).scalar()
        assert filas_vigentes == 0


async def test_emoji_no_permitido_lanza_validation_error(entorno_mensajes: dict) -> None:
    """Emoji no permitido → ValidationError (422)."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    with pytest.raises(ValidationError) as excinfo:
        await repo.set_reaction(str(actor), str(msg_id), "🍕")

    assert "Ese emoji no está permitido" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Pruebas de validación adicionales
# ---------------------------------------------------------------------------


async def test_editar_con_contenido_vacio_lanza_validation_error(entorno_mensajes: dict) -> None:
    """Editar con contenido vacío → ValidationError."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    with pytest.raises(ValidationError) as excinfo:
        await repo.edit_message(str(actor), str(msg_id), "   ")

    assert "Escribe un mensaje antes de guardarlo" in str(excinfo.value)


async def test_editar_con_mas_de_4000_caracteres_lanza_message_too_long(
    entorno_mensajes: dict,
) -> None:
    """Editar con más de 4.000 caracteres → DomainError con código MESSAGE_TOO_LONG."""
    await require_app_role()
    repo = MessageRepository()

    msg_id = entorno_mensajes["mensaje_a"]
    actor = entorno_mensajes["a"]

    from Chatly.backend.core.errors import DomainError, ErrorCode

    with pytest.raises(DomainError) as excinfo:
        await repo.edit_message(str(actor), str(msg_id), "a" * 4001)

    assert excinfo.value.code == ErrorCode.MESSAGE_TOO_LONG
    assert excinfo.value.status_code == 422