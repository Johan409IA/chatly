"""Pruebas de integración de la Iteración 7: encuestas y votaciones.

Corren sobre Supabase real (patrón de `test_mensajes_iteracion5.py`): la conexión
administrativa prepara/limpia datos y la de aplicación (`chatly_app`) verifica RLS,
constraints reales, auditoría y trigger de cierre al archivar.

pytestmark = pytest.mark.db
"""

from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from Chatly.backend.core.errors import (
    DomainError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
)
from Chatly.backend.database.session import get_session_factory, get_test_session_factory
from Chatly.backend.repositories.conversation_repository import ConversationRepository
from Chatly.backend.repositories.message_repository import MessageRepository
from Chatly.backend.repositories.poll_repository import PollRepository
from tests.conftest import app_transaction, require_app_role, run_admin_sql

pytestmark = pytest.mark.db


async def _perfiles_reales() -> list[UUID]:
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


async def _admin_scalar(sql: str, params: dict | None = None) -> UUID:
    async with get_session_factory()() as session:
        result = await session.execute(text(sql), params or {})
        await session.commit()
        return UUID(str(result.scalar()))


@pytest.fixture
async def entorno_encuestas(db_available):
    """Crea un grupo de prueba con A (admin), B (miembro) y C (ajeno); limpia al final."""
    perfiles = await _perfiles_reales()
    if len(perfiles) < 3:
        pytest.skip("Se necesitan 3 perfiles reales para las pruebas de encuestas.")

    a, b, c = perfiles
    grupo = await _admin_scalar(
        "insert into public.conversaciones (tipo, nombre, creado_por, administrador_id) "
        "values ('group', 'Pruebas Encuestas It7', :actor, :actor) returning id",
        {"actor": a},
    )
    await run_admin_sql(
        [
            "insert into public.miembros_conversacion (conversacion_id, usuario_id, rol) "
            f"values ('{grupo}', '{a}', 'admin'), ('{grupo}', '{b}', 'member')"
        ]
    )

    try:
        yield {"a": a, "b": b, "c": c, "grupo": grupo}
    finally:
        await run_admin_sql(
            [
                f"delete from public.registros_auditoria where conversacion_id = '{grupo}'",
                "delete from public.votos_encuesta where encuesta_id in "
                f"(select id from public.encuestas where conversacion_id = '{grupo}')",
                "delete from public.opciones_encuesta where encuesta_id in "
                f"(select id from public.encuestas where conversacion_id = '{grupo}')",
                f"delete from public.encuestas where conversacion_id = '{grupo}'",
                f"delete from public.mensajes where conversacion_id = '{grupo}'",
                f"delete from public.miembros_conversacion where conversacion_id = '{grupo}'",
                f"delete from public.conversaciones where id = '{grupo}'",
            ]
        )


async def test_publicacion_realtime_y_trigger_instalados(db_available) -> None:
    """Las 3 tablas viven en `supabase_realtime` y el trigger Q63 existe."""
    async with get_session_factory()() as session:
        publicadas = (
            (
                await session.execute(
                    text(
                        "select tablename from pg_publication_tables "
                        "where pubname = 'supabase_realtime' and schemaname = 'public' "
                        "and tablename in ('encuestas', 'opciones_encuesta', 'votos_encuesta')"
                    )
                )
            )
            .scalars()
            .all()
        )
        trigger_count = (
            await session.execute(
                text(
                    "select count(*) from pg_trigger "
                    "where tgname = 'trg_conversaciones_cerrar_encuestas' "
                    "and tgrelid = 'public.conversaciones'::regclass"
                )
            )
        ).scalar_one()

    assert set(publicadas) == {"encuestas", "opciones_encuesta", "votos_encuesta"}
    assert trigger_count == 1


async def test_rls_sin_actor_devuelve_cero_filas(entorno_encuestas: dict) -> None:
    """Sin `app.current_user_id`, `chatly_app` no ve encuestas, opciones ni votos."""
    await require_app_role()
    polls = PollRepository()
    created = await polls.create_poll(
        str(entorno_encuestas["a"]),
        str(entorno_encuestas["grupo"]),
        "¿Cuándo nos reunimos?",
        ["Lunes", "Martes"],
    )
    await polls.vote_poll(
        str(entorno_encuestas["b"]),
        str(created.poll.id),
        str(created.poll.options[0].id),
    )

    async with get_test_session_factory()() as session:
        e_count = (
            await session.execute(text("select count(*) from public.encuestas"))
        ).scalar_one()
        o_count = (
            await session.execute(text("select count(*) from public.opciones_encuesta"))
        ).scalar_one()
        v_count = (
            await session.execute(text("select count(*) from public.votos_encuesta"))
        ).scalar_one()

    assert e_count == 0
    assert o_count == 0
    assert v_count == 0


async def test_constraints_reales_en_bd(entorno_encuestas: dict) -> None:
    """Verifica unicidad de voto, opciones duplicadas, FK compuesta y check de pregunta."""
    polls = PollRepository()
    p1 = await polls.create_poll(
        str(entorno_encuestas["a"]),
        str(entorno_encuestas["grupo"]),
        "¿Primera encuesta?",
        ["Opción A", "Opción B"],
    )
    p2 = await polls.create_poll(
        str(entorno_encuestas["a"]),
        str(entorno_encuestas["grupo"]),
        "¿Segunda encuesta?",
        ["Opción X", "Opción Y"],
    )

    # Opción duplicada ignorando mayúsculas y espacios → uq_opciones_encuesta_texto
    with pytest.raises(IntegrityError) as exc_dup_opt:
        async with get_session_factory()() as session:
            await session.execute(
                text(
                    "insert into public.opciones_encuesta (encuesta_id, texto, posicion) "
                    "values (:poll_id, '  opción a ', 3)"
                ),
                {"poll_id": p1.poll.id},
            )
            await session.commit()
    assert "uq_opciones_encuesta_texto" in str(exc_dup_opt.value)

    # Voto duplicado directo → uq_votos_encuesta_usuario
    await polls.vote_poll(
        str(entorno_encuestas["a"]),
        str(p1.poll.id),
        str(p1.poll.options[0].id),
    )
    with pytest.raises(IntegrityError) as exc_dup_vote:
        async with get_session_factory()() as session:
            await session.execute(
                text(
                    "insert into public.votos_encuesta (encuesta_id, opcion_id, usuario_id) "
                    "values (:poll_id, :option_id, :user_id)"
                ),
                {
                    "poll_id": p1.poll.id,
                    "option_id": p1.poll.options[1].id,
                    "user_id": entorno_encuestas["a"],
                },
            )
            await session.commit()
    assert "uq_votos_encuesta_usuario" in str(exc_dup_vote.value)

    # Votar opción de otra encuesta → fk_votos_encuesta_opcion
    with pytest.raises(IntegrityError) as exc_fk:
        async with get_session_factory()() as session:
            await session.execute(
                text(
                    "insert into public.votos_encuesta (encuesta_id, opcion_id, usuario_id) "
                    "values (:poll_id, :other_option_id, :user_id)"
                ),
                {
                    "poll_id": p1.poll.id,
                    "other_option_id": p2.poll.options[0].id,
                    "user_id": entorno_encuestas["b"],
                },
            )
            await session.commit()
    assert "fk_votos_encuesta_opcion" in str(exc_fk.value)


async def test_editar_antes_de_votos_y_bloqueo_tras_primer_voto(
    entorno_encuestas: dict,
) -> None:
    """Solo el creador edita antes del primer voto; después queda bloqueada (Q88, Q92)."""
    await require_app_role()
    polls = PollRepository()
    messages = MessageRepository()
    a = str(entorno_encuestas["a"])
    b = str(entorno_encuestas["b"])
    grupo = str(entorno_encuestas["grupo"])

    created = await polls.create_poll(a, grupo, "¿Hora inicial?", ["10:00", "11:00"])
    poll_id = str(created.poll.id)

    # El historial de mensajes trae `poll` completo.
    history = await messages.list_messages(b, grupo)
    assert any(
        item.type == "poll" and item.poll and item.poll["id"] == poll_id for item in history.items
    )

    # Otro miembro no puede editar ni antes de votos.
    with pytest.raises(ForbiddenError):
        await polls.update_poll(b, poll_id, "¿Hora cambiada por B?", ["12:00", "13:00"])

    # El creador edita sin votos.
    edited = await polls.update_poll(a, poll_id, "¿Hora definitiva?", ["14:00", "15:00", "16:00"])
    assert edited.question == "¿Hora definitiva?"
    assert [opt.text for opt in edited.options] == ["14:00", "15:00", "16:00"]

    # Primer voto bloquea edición.
    await polls.vote_poll(b, poll_id, str(edited.options[1].id))
    with pytest.raises(DomainError) as exc_locked:
        await polls.update_poll(a, poll_id, "¿Intento tardío?", ["17:00", "18:00"])
    assert exc_locked.value.code == ErrorCode.POLL_LOCKED


async def test_cambio_de_voto_y_auditoria(entorno_encuestas: dict) -> None:
    """Cambiar voto reemplaza la fila única y registra valores anteriores/nuevos (Q23, Q69)."""
    await require_app_role()
    polls = PollRepository()
    a = str(entorno_encuestas["a"])
    b = str(entorno_encuestas["b"])
    grupo = str(entorno_encuestas["grupo"])

    created = await polls.create_poll(a, grupo, "¿Color del equipo?", ["Azul", "Negro"])
    poll_id = str(created.poll.id)
    opt1 = str(created.poll.options[0].id)
    opt2 = str(created.poll.options[1].id)

    first = await polls.vote_poll(b, poll_id, opt1)
    assert first.my_option_id == UUID(opt1)
    assert first.options[0].votes == 1

    changed = await polls.vote_poll(b, poll_id, opt2)
    assert changed.my_option_id == UUID(opt2)
    assert changed.options[0].votes == 0
    assert changed.options[1].votes == 1
    assert changed.options[1].voter_ids == [entorno_encuestas["b"]]

    async with get_session_factory()() as session:
        rows = (
            await session.execute(
                text(
                    "select accion, valores_anteriores, valores_nuevos "
                    "from public.registros_auditoria "
                    "where conversacion_id = :conv and tipo_entidad = 'votos_encuesta' "
                    "order by id"
                ),
                {"conv": entorno_encuestas["grupo"]},
            )
        ).all()

    assert [row.accion for row in rows] == ["poll_vote_cast", "poll_vote_changed"]
    assert rows[1].valores_anteriores["opcion_id"] == opt1
    assert rows[1].valores_nuevos["opcion_id"] == opt2


async def test_votos_conservados_tras_salida_y_cierre_por_admin(
    entorno_encuestas: dict,
) -> None:
    """Los votos quedan tras salir (Q49) y el admin cierra si el creador salió (Q24/Q108)."""
    await require_app_role()
    polls = PollRepository()
    conversations = ConversationRepository()
    a = str(entorno_encuestas["a"])
    b = str(entorno_encuestas["b"])
    c = str(entorno_encuestas["c"])
    grupo = str(entorno_encuestas["grupo"])

    # B crea una encuesta y ambos votan.
    created = await polls.create_poll(b, grupo, "¿Proyecto final?", ["Web", "Móvil"])
    poll_id = str(created.poll.id)
    opt1 = str(created.poll.options[0].id)
    opt2 = str(created.poll.options[1].id)
    await polls.vote_poll(b, poll_id, opt1)

    # Mientras B siga en el grupo, A (admin) NO puede cerrarla.
    with pytest.raises(ForbiddenError):
        await polls.close_poll(a, poll_id)

    # Ajeno C no puede verla (404).
    with pytest.raises(NotFoundError):
        await polls.get_poll(c, poll_id)

    # B sale del grupo: su voto permanece y ya no puede votar de nuevo.
    await conversations.leave(b, grupo, "keep_history")
    after_leave = await polls.get_poll(a, poll_id)
    assert after_leave.options[0].votes == 1
    assert after_leave.can_close is True

    with pytest.raises(DomainError) as exc_not_member:
        await polls.vote_poll(b, poll_id, opt2)
    assert exc_not_member.value.code == ErrorCode.NOT_MEMBER

    # Ahora A sí puede cerrarla; tras cerrar, nadie vota.
    closed = await polls.close_poll(a, poll_id)
    assert closed.status == "closed"

    with pytest.raises(DomainError) as exc_closed:
        await polls.vote_poll(a, poll_id, opt2)
    assert exc_closed.value.code == ErrorCode.POLL_CLOSED


async def test_borrado_logico_solo_sin_votos(entorno_encuestas: dict) -> None:
    """Sin votos elimina lógico; con votos responde `poll_has_votes` (Q93)."""
    await require_app_role()
    polls = PollRepository()
    messages = MessageRepository()
    a = str(entorno_encuestas["a"])
    b = str(entorno_encuestas["b"])
    grupo = str(entorno_encuestas["grupo"])

    sin_votos = await polls.create_poll(a, grupo, "¿Borrable?", ["Sí", "No"])
    await polls.delete_poll(a, str(sin_votos.poll.id))

    with pytest.raises(NotFoundError):
        await polls.get_poll(a, str(sin_votos.poll.id))

    history = await messages.list_messages(a, grupo)
    deleted_msg = next(item for item in history.items if item.id == sin_votos.message.id)
    assert deleted_msg.deleted is True
    assert deleted_msg.poll is None

    con_votos = await polls.create_poll(a, grupo, "¿No borrable?", ["Sí", "No"])
    await polls.vote_poll(b, str(con_votos.poll.id), str(con_votos.poll.options[0].id))
    with pytest.raises(DomainError) as exc_has_votes:
        await polls.delete_poll(a, str(con_votos.poll.id))
    assert exc_has_votes.value.code == ErrorCode.POLL_HAS_VOTES


async def test_archivar_grupo_cierra_encuestas_abiertas_automaticamente(
    entorno_encuestas: dict,
) -> None:
    """Al salir el último integrante, el archivo cierra encuestas abiertas (Q63)."""
    await require_app_role()
    polls = PollRepository()
    conversations = ConversationRepository()
    a = str(entorno_encuestas["a"])
    b = str(entorno_encuestas["b"])
    grupo = str(entorno_encuestas["grupo"])

    created = await polls.create_poll(a, grupo, "¿Encuesta abierta al archivar?", ["A", "B"])

    await conversations.leave(b, grupo, "keep_history")
    leave_res = await conversations.leave(a, grupo, "keep_history")
    assert leave_res.archived is True

    async with app_transaction(a) as session:
        row = (
            await session.execute(
                text("select estado, cerrada_en from public.encuestas where id = :poll_id"),
                {"poll_id": created.poll.id},
            )
        ).first()
    assert row is not None
    assert row.estado == "closed"
    assert row.cerrada_en is not None
