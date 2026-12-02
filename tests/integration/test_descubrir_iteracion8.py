"""Pruebas de integración de la Iteración 8: Descubrir, solicitudes y cron.

Corren sobre Supabase real (patrón de `test_encuestas_iteracion7.py`): la
conexión administrativa prepara/limpia datos y la de aplicación (`chatly_app`)
verifica RLS, políticas sociales, expiración y auditoría.
"""

from uuid import UUID

import pytest
from sqlalchemy import text

from Chatly.backend.core.errors import ConflictError, DomainError
from Chatly.backend.database.session import get_session_factory
from Chatly.backend.repositories.discovery_repository import DiscoveryRepository
from Chatly.backend.repositories.join_request_repository import JoinRequestRepository
from tests.conftest import app_transaction, require_app_role, run_admin_sql

pytestmark = pytest.mark.db


async def _perfiles_reales() -> list[UUID]:
    async with get_session_factory()() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "select id from public.perfiles "
                        "where eliminado_en is null order by creado_en limit 4"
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


async def _admin_execute(sql: str, params: dict | None = None) -> None:
    async with get_session_factory()() as session:
        await session.execute(text(sql), params or {})
        await session.commit()


@pytest.fixture
async def entorno_descubrir(db_available):
    """Dos usuarios con intereses compartidos y un tercero sin ellos.

    A y B comparten un interés y A administra un grupo descubrible con ese
    interés; C queda como usuario sin intereses. Limpia todo al final.
    """
    perfiles = await _perfiles_reales()
    if len(perfiles) < 3:
        pytest.skip("Se necesitan 3 perfiles reales para las pruebas de Descubrir.")

    a, b, c = perfiles[:3]
    interes_a = await _admin_scalar(
        "select id from public.intereses where nombre = 'Programación' and activo limit 1"
    )
    interes_b = await _admin_scalar(
        "select id from public.intereses where nombre = 'Fútbol' and activo limit 1"
    )
    grupo = await _admin_scalar(
        "insert into public.conversaciones"
        " (tipo, nombre, creado_por, administrador_id, descripcion, es_descubrible)"
        " values ('group', 'Pruebas Descubrir It8', :actor, :actor,"
        " 'Grupo temporal para pruebas de integración', true) returning id",
        {"actor": a},
    )
    # Segundo grupo descubrible: permite probar la paginación por cursor.
    grupo_2 = await _admin_scalar(
        "insert into public.conversaciones"
        " (tipo, nombre, creado_por, administrador_id, descripcion, es_descubrible)"
        " values ('group', 'Pruebas It8 secundario', :actor, :actor,"
        " 'Segundo grupo para la paginación', true) returning id",
        {"actor": a},
    )
    await run_admin_sql(
        [
            # Intereses compartidos A↔B (B tiene uno extra para variar el orden).
            f"insert into public.intereses_usuario (usuario_id, interes_id) "
            f"values ('{a}', '{interes_a}'), ('{b}', '{interes_a}'), ('{b}', '{interes_b}')"
            " on conflict do nothing",
            f"insert into public.intereses_conversacion (conversacion_id, interes_id)"
            f" values ('{grupo}', '{interes_a}'), ('{grupo_2}', '{interes_a}')",
            f"insert into public.miembros_conversacion (conversacion_id, usuario_id, rol)"
            f" values ('{grupo}', '{a}', 'admin'), ('{grupo_2}', '{a}', 'admin')",
        ]
    )

    try:
        yield {
            "a": a,
            "b": b,
            "c": c,
            "grupo": grupo,
            "grupo_2": grupo_2,
            "interes_a": interes_a,
        }
    finally:
        await run_admin_sql(
            [
                f"delete from public.registros_auditoria where conversacion_id in "
                f"('{grupo}', '{grupo_2}')",
                f"delete from public.solicitudes_union where conversacion_id in "
                f"('{grupo}', '{grupo_2}')",
                f"delete from public.intereses_conversacion where conversacion_id in "
                f"('{grupo}', '{grupo_2}')",
                f"delete from public.mensajes where conversacion_id in ('{grupo}', '{grupo_2}')",
                f"delete from public.miembros_conversacion where conversacion_id in "
                f"('{grupo}', '{grupo_2}')",
                f"delete from public.conversaciones where id in ('{grupo}', '{grupo_2}')",
                f"delete from public.intereses_usuario where usuario_id in ('{a}', '{b}')"
                f" and interes_id in ('{interes_a}', '{interes_b}')",
            ]
        )


# ------------------------------------------------- RLS de descubrimiento


async def test_externo_ve_grupo_descubrible_y_agregados(entorno_descubrir: dict) -> None:
    """C (verificado, ajeno) lee el grupo descubrible y su conteo (§5.3, §3.4)."""
    await require_app_role()
    repo = DiscoveryRepository()
    detalle = await repo.group_detail(str(entorno_descubrir["c"]), str(entorno_descubrir["grupo"]))

    assert str(detalle.id) == str(entorno_descubrir["grupo"])
    assert detalle.members_count == 1
    assert detalle.available_places == 9
    assert len(detalle.interests) == 1


async def test_externo_no_lee_grupo_privado(entorno_descubrir: dict) -> None:
    """Al despublicar, el detalle responde 404 para un ajeno (§16.5)."""
    await require_app_role()
    await _admin_execute(
        "update public.conversaciones set es_descubrible = false where id = :id",
        {"id": str(entorno_descubrir["grupo"])},
    )
    repo = DiscoveryRepository()
    with pytest.raises(DomainError):
        await repo.group_detail(str(entorno_descubrir["c"]), str(entorno_descubrir["grupo"]))


async def test_recomendaciones_excluyen_chat_privado_existente(entorno_descubrir: dict) -> None:
    """Si A y B ya tienen chat directo, B no aparece para A (Q126, Q167)."""
    await require_app_role()
    menor, mayor = sorted([entorno_descubrir["a"], entorno_descubrir["b"]])
    existente = await _admin_scalar(
        "select id from public.conversaciones"
        " where tipo = 'direct' and usuario_directo_menor = :menor"
        " and usuario_directo_mayor = :mayor and eliminado_en is null limit 1",
        {"menor": str(menor), "mayor": str(mayor)},
    )
    chat_creado = False
    if existente is None:
        chat = await _admin_scalar(
            "insert into public.conversaciones"
            " (tipo, creado_por, usuario_directo_menor, usuario_directo_mayor)"
            " values ('direct', :actor, :menor, :mayor) returning id",
            {"actor": entorno_descubrir["a"], "menor": menor, "mayor": mayor},
        )
        chat_creado = True
        await run_admin_sql(
            [
                f"insert into public.miembros_conversacion (conversacion_id, usuario_id, rol)"
                f" values ('{chat}', '{entorno_descubrir['a']}', 'member'),"
                f" ('{chat}', '{entorno_descubrir['b']}', 'member')"
            ]
        )
    else:
        chat = existente
    try:
        repo = DiscoveryRepository()
        page = await repo.list_people(str(entorno_descubrir["a"]))
        ids = [p.id for p in page.items]
        assert str(entorno_descubrir["b"]) not in ids
    finally:
        if chat_creado:
            await run_admin_sql(
                [
                    f"delete from public.mensajes where conversacion_id = '{chat}'",
                    f"delete from public.miembros_conversacion where conversacion_id = '{chat}'",
                    f"delete from public.conversaciones where id = '{chat}'",
                ]
            )


async def test_recomendaciones_no_incluyen_miembros_del_grupo(entorno_descubrir: dict) -> None:
    """A administra el grupo; no debe aparecer en sus recomendaciones (Q168)."""
    await require_app_role()
    repo = DiscoveryRepository()
    page = await repo.list_groups(str(entorno_descubrir["a"]))
    ids = [str(g.id) for g in page.items]
    assert str(entorno_descubrir["grupo"]) not in ids


async def test_grupos_recomendados_con_interes_coincidente(entorno_descubrir: dict) -> None:
    """B comparte el interés del grupo: lo ve con plazas correctas (§16.5)."""
    await require_app_role()
    repo = DiscoveryRepository()
    page = await repo.list_groups(str(entorno_descubrir["b"]))
    coincidente = next(
        (g for g in page.items if str(g.id) == str(entorno_descubrir["grupo"])), None
    )
    assert coincidente is not None
    assert coincidente.members_count == 1
    assert coincidente.available_places == 9


async def test_busqueda_parcial_encuentra_el_grupo(entorno_descubrir: dict) -> None:
    """Búsqueda por nombre sin cursor; solo grupos descubribles (§16.5)."""
    await require_app_role()
    repo = DiscoveryRepository()
    page = await repo.search_groups(str(entorno_descubrir["c"]), "Descubrir It8")
    ids = [str(g.id) for g in page.items]
    assert str(entorno_descubrir["grupo"]) in ids


async def test_busqueda_pagina_con_cursor_firmado(entorno_descubrir: dict) -> None:
    """Búsqueda con cursor firmado (limit=1): páginas disjuntas, sin error SQL."""
    await require_app_role()
    repo = DiscoveryRepository()
    primera = await repo.search_groups(str(entorno_descubrir["c"]), "Pruebas", limit=1)
    assert primera.next_cursor is not None
    segunda = await repo.search_groups(
        str(entorno_descubrir["c"]), "Pruebas", limit=1, cursor=primera.next_cursor
    )
    ids_primera = {str(g.id) for g in primera.items}
    ids_segunda = {str(g.id) for g in segunda.items}
    assert ids_primera.isdisjoint(ids_segunda)


# ------------------------------------------------- Solicitudes de unión


async def test_crear_solicitud_y_regla_global(entorno_descubrir: dict) -> None:
    """B solicita entrar al grupo de A; una segunda solicitud falla (Q151)."""
    await require_app_role()
    repo = JoinRequestRepository()
    solicitud = await repo.create(str(entorno_descubrir["b"]), str(entorno_descubrir["grupo"]))
    assert solicitud.status == "pending"

    otro_grupo = await _admin_scalar(
        "insert into public.conversaciones"
        " (tipo, nombre, creado_por, administrador_id, descripcion, es_descubrible)"
        " values ('group', 'Otro grupo It8', :actor, :actor,"
        " 'Segundo grupo para la regla global', true) returning id",
        {"actor": entorno_descubrir["a"]},
    )
    await run_admin_sql(
        [
            f"insert into public.intereses_conversacion (conversacion_id, interes_id)"
            f" values ('{otro_grupo}', '{entorno_descubrir['interes_a']}')",
            f"insert into public.miembros_conversacion (conversacion_id, usuario_id, rol)"
            f" values ('{otro_grupo}', '{entorno_descubrir['a']}', 'admin')",
        ]
    )
    try:
        with pytest.raises(ConflictError):
            await repo.create(str(entorno_descubrir["b"]), str(otro_grupo))
        propia = await repo.my_pending_request(str(entorno_descubrir["b"]))
        assert propia is not None and propia.status == "pending"
        # El administrador ve la bandeja con alias e intereses compartidos.
        bandeja = await repo.list_for_admin(
            str(entorno_descubrir["a"]), str(entorno_descubrir["grupo"])
        )
        assert len(bandeja) == 1
        assert bandeja[0].requester.alias
        # Un ajeno no puede listar las solicitudes de un grupo que no administra.
        from Chatly.backend.core.errors import ForbiddenError

        with pytest.raises(ForbiddenError):
            await repo.list_for_admin(str(entorno_descubrir["c"]), str(entorno_descubrir["grupo"]))
    finally:
        await run_admin_sql(
            [
                f"delete from public.registros_auditoria where conversacion_id = '{otro_grupo}'",
                f"delete from public.solicitudes_union where conversacion_id = '{otro_grupo}'",
                f"delete from public.intereses_conversacion where conversacion_id = '{otro_grupo}'",
                f"delete from public.miembros_conversacion where conversacion_id = '{otro_grupo}'",
                f"delete from public.conversaciones where id = '{otro_grupo}'",
            ]
        )


async def test_aceptar_crea_membresia_y_periodo(entorno_descubrir: dict) -> None:
    """Aceptar incorpora al solicitante con periodo activo (§16.7, Q153)."""
    await require_app_role()
    repo = JoinRequestRepository()
    await repo.create(str(entorno_descubrir["b"]), str(entorno_descubrir["grupo"]))
    bandeja = await repo.list_for_admin(
        str(entorno_descubrir["a"]), str(entorno_descubrir["grupo"])
    )
    resultado = await repo.accept(
        str(entorno_descubrir["a"]), str(entorno_descubrir["grupo"]), str(bandeja[0].id)
    )
    assert resultado.membership is not None
    assert resultado.request.status == "accepted"

    async with app_transaction(str(entorno_descubrir["b"])) as session:
        activa = (
            await session.execute(
                text(
                    "select count(*) from public.miembros_conversacion"
                    " where conversacion_id = :grupo and usuario_id = :usuario"
                    " and salido_en is null"
                ),
                {"grupo": str(entorno_descubrir["grupo"]), "usuario": str(entorno_descubrir["b"])},
            )
        ).scalar_one()
    assert int(activa) == 1


async def test_rechazo_manual_genera_cooldown(entorno_descubrir: dict) -> None:
    """Tras rechazo manual, B no puede volver a solicitar por 7 días (Q129)."""
    await require_app_role()
    repo = JoinRequestRepository()
    await repo.create(str(entorno_descubrir["b"]), str(entorno_descubrir["grupo"]))
    bandeja = await repo.list_for_admin(
        str(entorno_descubrir["a"]), str(entorno_descubrir["grupo"])
    )
    await repo.reject(
        str(entorno_descubrir["a"]), str(entorno_descubrir["grupo"]), str(bandeja[0].id)
    )
    with pytest.raises(ConflictError) as exc:
        await repo.create(str(entorno_descubrir["b"]), str(entorno_descubrir["grupo"]))
    assert str(exc.value.code) == "join_request_cooldown"


# ------------------------------------------------- Expiración y auditoría


async def test_expiracion_marca_vencidas_y_audita(entorno_descubrir: dict) -> None:
    """La función SECURITY DEFINER expira, audita y notifica vía trigger (Q160)."""
    await require_app_role()
    await _admin_execute(
        "insert into public.solicitudes_union (conversacion_id, solicitante_id,"
        " creada_en, vence_en)"
        " values (:grupo, :solicitante, now() - interval '15 days',"
        " now() - interval '1 day')",
        {"grupo": str(entorno_descubrir["grupo"]), "solicitante": str(entorno_descubrir["b"])},
    )
    async with get_session_factory()() as session:
        expiradas = (
            await session.execute(text("select app.expire_pending_join_requests()"))
        ).scalar_one()
        await session.commit()
    assert int(expiradas) >= 1

    async with get_session_factory()() as session:
        estado = (
            await session.execute(
                text(
                    "select estado, motivo_resolucion from public.solicitudes_union"
                    " where conversacion_id = :grupo and solicitante_id = :solicitante"
                ),
                {
                    "grupo": str(entorno_descubrir["grupo"]),
                    "solicitante": str(entorno_descubrir["b"]),
                },
            )
        ).first()
        auditoria = (
            await session.execute(
                text(
                    "select count(*) from public.registros_auditoria"
                    " where tipo_entidad = 'solicitudes_union'"
                    " and accion = 'join_request_expired'"
                    " and conversacion_id = :grupo"
                ),
                {"grupo": str(entorno_descubrir["grupo"])},
            )
        ).scalar_one()
    assert estado is not None and estado[0] == "expired" and estado[1] == "expired"
    assert int(auditoria) >= 1


async def test_job_de_cron_programado(db_available) -> None:
    """El job `expire_join_requests` existe cada 15 minutos (§6.5)."""
    async with get_session_factory()() as session:
        job = (
            await session.execute(
                text(
                    "select schedule, command from cron.job where jobname = 'expire_join_requests'"
                )
            )
        ).first()
    assert job is not None
    assert job.schedule == "*/15 * * * *"
    assert "expire_pending_join_requests" in str(job.command)


async def test_chatly_app_sin_herencia_de_authenticated(db_available) -> None:
    """`chatly_app` no hereda `authenticated` y no tiene BYPASSRLS (§D)."""
    async with get_session_factory()() as session:
        fila = (
            await session.execute(
                text(
                    "select r.rolbypassrls, r.rolinherit,"
                    " not exists ("
                    "  select 1 from pg_auth_members m"
                    "  join pg_roles g on g.oid = m.roleid"
                    "  where m.member = r.oid and g.rolname = 'authenticated'"
                    " ) as sin_authenticated"
                    " from pg_roles r where r.rolname = 'chatly_app'"
                )
            )
        ).first()
    assert fila is not None
    bypass, inherit, sin_authenticated = fila
    assert not bypass
    assert not inherit
    assert sin_authenticated
