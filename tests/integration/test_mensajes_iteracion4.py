"""Pruebas de integración de la Iteración 4: mensajería esencial (historial, envío,
paginación, respuesta, autorización por periodo de membresía).

Corren sobre Supabase real (patrón de `test_social_schema.py`): la conexión
administrativa prepara datos y la de aplicación (`chatly_app`) verifica RLS.
Las filas de prueba se eliminan al terminar; no se tocan los datos reales.

pytestmark = pytest.mark.db
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text

from Chatly.backend.core.errors import (
    DomainError,
    ErrorCode,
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
    """IDs de perfiles verificados (FK a auth.users: no se pueden inventar)."""
    async with get_session_factory()() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "select id from public.perfiles "
                        "where eliminado_en is null "
                        "and correo_verificado_en is not null "
                        "order by creado_en limit 3"
                    )
                )
            )
            .scalars()
            .all()
        )
    return [UUID(str(row)) for row in rows]


@pytest.fixture
async def entorno_mensajes(db_available):
    """Una conversación directa y un grupo con membresías; limpia al final."""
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

    # Añadir membresías a la conversación directa si fue creada por el fixture
    if conversacion_creada:
        await _admin(
            [
                "insert into public.miembros_conversacion "
                "(conversacion_id, usuario_id, rol) "
                f"values ('{conversacion_directa}', '{a}', 'member'), "
                f"('{conversacion_directa}', '{b}', 'member')",
            ]
        )

    # Grupo creado por a con b como miembro
    grupo = await _admin_scalar(
        "insert into public.conversaciones (tipo, nombre, creado_por, administrador_id) "
        "values ('group', 'Pruebas Iteración 4', :actor, :actor) returning id",
        {"actor": a},
    )
    await _admin(
        [
            "insert into public.miembros_conversacion (conversacion_id, usuario_id, rol) "
            f"values ('{grupo}', '{a}', 'admin'), ('{grupo}', '{b}', 'member')",
        ]
    )

    try:
        yield {
            "a": a,
            "b": b,
            "c": c,
            "directa": UUID(str(conversacion_directa)),
            "grupo": UUID(str(grupo)),
        }
    finally:
        await _admin(
            [
                f"delete from public.mensajes where conversacion_id = '{grupo}'",
                f"delete from public.miembros_conversacion where conversacion_id = '{grupo}'",
                f"delete from public.conversaciones where id = '{grupo}'",
            ]
            + (
                [
                    f"delete from public.mensajes where conversacion_id = '{conversacion_directa}'",
                    "delete from public.miembros_conversacion where conversacion_id = "
                    f"'{conversacion_directa}'",
                    f"delete from public.conversaciones where id = '{conversacion_directa}'",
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
# T2.2: Orden estable con timestamps iguales (Q94)
# ---------------------------------------------------------------------------


async def test_orden_estable_con_timestamps_iguales(entorno_mensajes: dict) -> None:
    """Insertar ≥3 mensajes con `creado_en` idéntico y verificar el orden estable."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]

    # Insertar 3 mensajes con el mismo timestamp explícito usando SQL admin
    # Usamos UUIDs deterministas para controlar el orden por id
    ts_fijo = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
    # UUIDs que se ordenan lexicográficamente: 0 < 1 < 2
    uuids_ordenados = [
        UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaa00"),
        UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaa01"),
        UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaa02"),
    ]
    ids_mensajes = []
    for i, uid in enumerate(uuids_ordenados):
        msg_id = await _admin_scalar(
            "insert into public.mensajes "
            "(id, conversacion_id, autor_id, tipo, contenido, id_mensaje_cliente, creado_en) "
            "values (:id, :conv, :actor, 'text', :contenido, gen_random_uuid(), :ts) returning id",
            {
                "id": uid,
                "conv": grupo,
                "actor": actor_a,
                "contenido": f"Mensaje orden {i}",
                "ts": ts_fijo,
            },
        )
        ids_mensajes.append(msg_id)

    try:
        # Consultar historial: debe venir ordenado por (creado_en, id) ASC
        # El repositorio invierte el ORDER BY DESC de la query, así que ASC final
        mensajes = await repo.list_messages(str(actor_a), str(grupo))
        # Filtrar solo los 3 mensajes de prueba
        mensajes_test = [m for m in mensajes.items if m.content.startswith("Mensaje orden ")]
        assert len(mensajes_test) == 3
        # Verificar orden ascendente por id (ya que creado_en es igual)
        assert mensajes_test[0].id == uuids_ordenados[0]
        assert mensajes_test[1].id == uuids_ordenados[1]
        assert mensajes_test[2].id == uuids_ordenados[2]
    finally:
        await _admin(
            [
                "delete from public.mensajes where id in "
                f"('{uuids_ordenados[0]}', '{uuids_ordenados[1]}', '{uuids_ordenados[2]}')"
            ]
        )


# ---------------------------------------------------------------------------
# T2.3: Paginación 50/30 real contra PostgreSQL
# ---------------------------------------------------------------------------


async def test_paginacion_50_30_real(entorno_mensajes: dict) -> None:
    """Insertar 60 mensajes; primera página 50 y segunda 10 sin cursor."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]

    # Insertar 60 mensajes con timestamps crecientes usando SQL admin
    ids_mensajes = []
    for i in range(60):
        ts = datetime(2026, 12, 25, 10, 0, i, tzinfo=UTC)
        msg_id = await _admin_scalar(
            "insert into public.mensajes "
            "(conversacion_id, autor_id, tipo, contenido, id_mensaje_cliente, creado_en) "
            "values (:conv, :actor, 'text', :contenido, gen_random_uuid(), :ts) returning id",
            {"conv": grupo, "actor": actor_a, "contenido": f"Msg {i:02d}", "ts": ts},
        )
        ids_mensajes.append(msg_id)

    try:
        # Primera página: 50 mensajes + cursor
        pagina1 = await repo.list_messages(str(actor_a), str(grupo))
        assert len(pagina1.items) == 50
        assert pagina1.next_cursor is not None
        cursor1 = pagina1.next_cursor

        # Segunda página: 10 restantes + next_cursor=None
        pagina2 = await repo.list_messages(
            str(actor_a),
            str(grupo),
            before_created_at=cursor1.created_at,
            before_id=cursor1.id,
        )
        assert len(pagina2.items) == 10
        assert pagina2.next_cursor is None

        # Verificar que no hay duplicados y se cubren los 60
        todos = pagina1.items + pagina2.items
        assert len(todos) == 60
        ids_vistos = [m.id for m in todos]
        assert len(set(ids_vistos)) == 60
    finally:
        await _admin(
            [
                "delete from public.mensajes where id in ("
                + ", ".join(f"'{mid}'" for mid in ids_mensajes)
                + ")"
            ]
        )


# ---------------------------------------------------------------------------
# T2.4: Periodo de membresía (lectura/envío)
# ---------------------------------------------------------------------------


async def test_periodo_membresia_lectura_y_envio(entorno_mensajes: dict) -> None:
    """Usuario activo envía/lee; expulsado recibe 403 al enviar y al leer nuevos;
    antiguo miembro solo ve mensajes de su periodo (RLS)."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]  # admin
    actor_b = entorno_mensajes["b"]  # miembro
    actor_c = entorno_mensajes["c"]  # ajeno

    # 1. A envía un mensaje (debe funcionar)
    res_a = await repo.send_message(
        str(actor_a),
        str(grupo),
        "Mensaje de A antes de expulsión",
        UUID("11111111-1111-1111-1111-111111111111"),
    )
    assert res_a.message.content == "Mensaje de A antes de expulsión"
    msg_a_id = res_a.message.id

    # 2. B lee el historial (debe ver el mensaje de A)
    mensajes_b = await repo.list_messages(str(actor_b), str(grupo))
    assert any(m.id == msg_a_id for m in mensajes_b.items)

    # 3. Expulsar a B del grupo (admin A)
    await _admin(
        [
            "update public.miembros_conversacion "
            f"set salido_en = now(), estado = 'left', retirado_por = '{actor_a}' "
            f"where conversacion_id = '{grupo}' and usuario_id = '{actor_b}'"
        ]
    )

    # 4. B intenta enviar → 403 (READ_ONLY_PERIOD / Forbidden)
    with pytest.raises(DomainError) as excinfo:
        await repo.send_message(
            str(actor_b),
            str(grupo),
            "Intento de B tras expulsión",
            UUID("22222222-2222-2222-2222-222222222222"),
        )
    assert excinfo.value.code == ErrorCode.READ_ONLY_PERIOD

    # 5. B intenta leer mensajes NUEVOS → RLS filtra (no ve mensajes posteriores a su salida)
    # A envía otro mensaje tras la expulsión de B
    res_a2 = await repo.send_message(
        str(actor_a),
        str(grupo),
        "Mensaje tras expulsión de B",
        UUID("33333333-3333-3333-3333-333333333333"),
    )
    msg_a2_id = res_a2.message.id

    mensajes_b_despues = await repo.list_messages(str(actor_b), str(grupo))
    # B no debe ver el mensaje enviado después de su salida
    assert not any(m.id == msg_a2_id for m in mensajes_b_despues.items)
    # Pero sí debe ver el mensaje anterior a su salida
    assert any(m.id == msg_a_id for m in mensajes_b_despues.items)

    # 6. Usuario C (ajeno) no puede enviar ni leer. La RLS oculta la
    # conversación, así que el repositorio responde 404 y no revela su existencia.
    with pytest.raises(NotFoundError):
        await repo.send_message(
            str(actor_c),
            str(grupo),
            "Intento de C",
            UUID("44444444-4444-4444-4444-444444444444"),
        )

    with pytest.raises(NotFoundError):
        await repo.list_messages(str(actor_c), str(grupo))

    # Limpieza
    await _admin([f"delete from public.mensajes where id in ('{msg_a_id}', '{msg_a2_id}')"])


# ---------------------------------------------------------------------------
# T2.5: Autoría y mensajes de sistema
# ---------------------------------------------------------------------------


async def test_autoria_y_mensajes_sistema(entorno_mensajes: dict) -> None:
    """Verificar que mensajes `system` aparecen en historial y cuentan para no leídos;
    autor `null` solo en system."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]
    actor_b = entorno_mensajes["b"]

    # Insertar un mensaje de sistema directamente (simula evento de creación/expulsión/etc.)
    # datos_evento es jsonb, usar psycopg.types.json.Jsonb para adaptar
    from psycopg.types.json import Jsonb

    datos_evento = Jsonb({"user_id": str(actor_b)})
    msg_system_id = await _admin_scalar(
        "insert into public.mensajes "
        "(conversacion_id, autor_id, tipo, evento_sistema, datos_evento, id_mensaje_cliente) "
        "values (:conv, null, 'system', 'member_removed', "
        ":datos_evento, gen_random_uuid()) returning id",
        {"conv": grupo, "datos_evento": datos_evento},
    )

    try:
        # A lee el historial: debe incluir el mensaje de sistema
        mensajes_a = await repo.list_messages(str(actor_a), str(grupo))
        msg_system = next((m for m in mensajes_a.items if m.id == msg_system_id), None)
        assert msg_system is not None
        assert msg_system.type == "system"
        assert msg_system.author is None  # autor null solo en system
        assert msg_system.system_event == "member_removed"
        assert msg_system.system_data == {"user_id": str(actor_b)}
        assert msg_system.content is None  # contenido null en system

        # B también debe ver el mensaje de sistema (estaba en el grupo cuando ocurrió)
        mensajes_b = await repo.list_messages(str(actor_b), str(grupo))
        msg_system_b = next((m for m in mensajes_b.items if m.id == msg_system_id), None)
        assert msg_system_b is not None
        assert msg_system_b.type == "system"
        assert msg_system_b.author is None

        # Verificar que el ReadStatus no aplica a mensajes de sistema
        # (esperados/leidos no cuentan mensajes de sistema)
        assert msg_system.read is None
        assert msg_system_b.read is None

    finally:
        await _admin([f"delete from public.mensajes where id = '{msg_system_id}'"])


# ---------------------------------------------------------------------------
# T2.6: Límite 4.000 caracteres (integración)
# ---------------------------------------------------------------------------


async def test_longitud_4000_integracion(entorno_mensajes: dict) -> None:
    """Enviar 4.001 → `message_too_long` (422) y no persiste."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]

    # 4.001 caracteres
    contenido_largo = "a" * 4001
    with pytest.raises(DomainError) as excinfo:
        await repo.send_message(
            str(actor_a), str(grupo), contenido_largo, UUID("55555555-5555-5555-5555-555555555555")
        )
    assert excinfo.value.code == ErrorCode.MESSAGE_TOO_LONG
    assert excinfo.value.status_code == 422

    # Verificar que no se persistió nada (buscar por contenido no debería encontrar nada)
    mensajes = await repo.list_messages(str(actor_a), str(grupo))
    assert not any(m.content == contenido_largo for m in mensajes.items)


# ---------------------------------------------------------------------------
# Pruebas adicionales de la Iteración 4
# ---------------------------------------------------------------------------


async def test_respuesta_conserva_referencia(entorno_mensajes: dict) -> None:
    """Respuesta a mensaje conserva referencia en backend."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]
    actor_b = entorno_mensajes["b"]

    # A envía mensaje original
    res_a = await repo.send_message(
        str(actor_a), str(grupo), "Mensaje original", UUID("66666666-6666-6666-6666-666666666666")
    )
    msg_original_id = res_a.message.id

    # B responde al mensaje de A
    res_b = await repo.send_message(
        str(actor_b),
        str(grupo),
        "Respuesta de B",
        UUID("77777777-7777-7777-7777-777777777777"),
        reply_to_message_id=msg_original_id,
    )

    assert res_b.message.reply_to is not None
    assert res_b.message.reply_to.id == msg_original_id
    assert res_b.message.reply_to.author_alias is not None

    # Verificar en base de datos
    async with app_transaction(str(actor_a)) as session:
        row = (
            await session.execute(
                text("select mensaje_respuesta_id from public.mensajes where id = :id"),
                {"id": res_b.message.id},
            )
        ).first()
        assert row.mensaje_respuesta_id == msg_original_id

    # Limpieza
    await _admin(
        [f"delete from public.mensajes where id in ('{msg_original_id}', '{res_b.message.id}')"]
    )


async def test_envio_directo_crea_conversacion(entorno_mensajes: dict) -> None:
    """Primer mensaje directo crea conversación, membresías y mensaje (Q20, Q146)."""
    await require_app_role()
    repo = MessageRepository()
    actor_a = entorno_mensajes["a"]
    actor_c = entorno_mensajes["c"]  # usuario sin conversación previa con A

    res = await repo.send_direct_message(
        str(actor_a),
        str(actor_c),
        "Hola C, primer mensaje",
        UUID("88888888-8888-8888-8888-888888888888"),
    )

    assert res.conversation_created is True
    assert res.idempotent_replay is False
    assert res.message.content == "Hola C, primer mensaje"
    assert res.message.conversation_id == res.conversation_id

    # Verificar que existe la conversación y las dos membresías
    async with app_transaction(str(actor_a)) as session:
        conv = (
            await session.execute(
                text("select id, tipo from public.conversaciones where id = :id"),
                {"id": res.conversation_id},
            )
        ).first()
        assert conv is not None
        assert conv.tipo == "direct"

        miembros = (
            (
                await session.execute(
                    text(
                        "select usuario_id from public.miembros_conversacion "
                        "where conversacion_id = :id"
                    ),
                    {"id": res.conversation_id},
                )
            )
            .scalars()
            .all()
        )
        assert len(miembros) == 2
        assert actor_a in miembros
        assert actor_c in miembros

    # Limpieza: solo borrar la conversación si la creó esta prueba.
    if res.conversation_created:
        await _admin(
            [
                f"delete from public.mensajes where conversacion_id = '{res.conversation_id}'",
                "delete from public.miembros_conversacion where conversacion_id = "
                f"'{res.conversation_id}'",
                f"delete from public.conversaciones where id = '{res.conversation_id}'",
            ]
        )
    else:
        await _admin(
            [
                f"delete from public.mensajes where id = '{res.message.id}'",
            ]
        )


async def test_idempotencia_client_message_id(entorno_mensajes: dict) -> None:
    """Mismo `client_message_id` devuelve mensaje existente (Q40)."""
    await require_app_role()
    repo = MessageRepository()
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]
    client_id = UUID("99999999-9999-9999-9999-999999999999")

    # Primer envío
    res1 = await repo.send_message(str(actor_a), str(grupo), "Mensaje idempotente", client_id)
    assert res1.idempotent_replay is False

    # Reintento con mismo client_message_id
    res2 = await repo.send_message(
        str(actor_a), str(grupo), "Contenido diferente (debe ignorarse)", client_id
    )
    assert res2.idempotent_replay is True
    assert res2.message.id == res1.message.id
    assert res2.message.content == "Mensaje idempotente"  # contenido original preservado

    # Limpieza
    await _admin([f"delete from public.mensajes where id = '{res1.message.id}'"])


async def test_respuesta_a_otra_conversacion_falla(entorno_mensajes: dict) -> None:
    """Responder a mensaje de otra conversación → ValidationError."""
    await require_app_role()
    repo = MessageRepository()
    directa = entorno_mensajes["directa"]
    grupo = entorno_mensajes["grupo"]
    actor_a = entorno_mensajes["a"]
    actor_b = entorno_mensajes["b"]

    # Crear mensaje en la conversación directa (a y b son miembros)
    res_directa = await repo.send_message(
        str(actor_a), str(directa), "En directa", UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    )
    msg_directa_id = res_directa.message.id

    # Intentar responder desde el grupo al mensaje de la directa
    with pytest.raises(ValidationError) as excinfo:
        await repo.send_message(
            str(actor_b),
            str(grupo),
            "Respuesta cruzada",
            UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
            reply_to_message_id=msg_directa_id,
        )
    assert "no pertenece a esta conversación" in str(excinfo.value)

    # Limpieza
    await _admin([f"delete from public.mensajes where id = '{msg_directa_id}'"])
