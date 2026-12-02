"""Descubrimiento social: RLS de lectura pública, funciones de agregado y
expiración automática de solicitudes con `pg_cron`.

Revision ID: 0016_social_cron
Revises: 0009_encuestas
Create Date: 2026-12-01

El nombre documentado en `docs/database-schema.md` §15 es `0014_social_cron`,
pero esa numeración quedó ocupada por `0014_rls_chat_directo`; esta revisión
conserva el contenido acordado con el identificador `0016`.

Aplica `docs/authorization-matrix.md` §3.4, §3.6, §5.3, §6.2, §6.3 y §6.5:

- `conversaciones_select_backend_descubribles`: los usuarios verificados
  externos solo pueden leer grupos activos y descubribles (quedó pendiente en
  `0007_rls` y no se creó en `0013`).
- `intereses_conversacion_select_backend`: se restringe a membresía o grupo
  descubrible (en `0013` cualquier actor verificaba cualquier grupo).
- `intereses_usuario_select_backend`: lectura de intereses de terceros solo
  para perfiles visibles, verificados y con actor verificado (necesaria para
  las recomendaciones de personas y sus intereses compartidos).
- `app.discoverable_group_member_count(uuid)`: agregado de integrantes para el
  resumen público sin abrir `miembros_conversacion` a externos.
- `app.shared_interests_for_join_request(uuid)`: intersección limitada al
  contexto de una solicitud pendiente administrada por el actor.
- `app.expire_pending_join_requests()`: caducidad de solicitudes a los 14 días,
  con auditoría; el aviso `join_request.resolved` lo emite el trigger
  `trg_solicitudes_notificar_resolucion` de `0011_realtime`.
- Job de `pg_cron` cada 15 minutos ejecutado como `chatly_app`.

Las tablas `solicitudes_union` e `intereses_conversacion` siguen el modelo
«solo backend» decidido en `0013`: el servicio filtra por actor, visibilidad y
membresía en cada consulta. Las funciones de agregado evitan abrir esas tablas
a usuarios externos.
"""

from alembic import op

revision = "0016_social_cron"
down_revision = "0009_encuestas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) Grupos descubribles legibles por usuarios verificados externos (§5.3).
    op.execute(
        "drop policy if exists conversaciones_select_backend_descubribles on public.conversaciones"
    )
    op.execute(
        """
        create policy conversaciones_select_backend_descubribles
            on public.conversaciones
            for select to chatly_app
            using (
                tipo = 'group'
                and es_descubrible = true
                and archivada = false
                and eliminado_en is null
                and (select app.is_verified_actor())
            )
        """
    )

    # 2) Intereses de grupo: membresía o grupo descubrible (§6.3).
    op.execute(
        "drop policy if exists intereses_conversacion_select_backend"
        " on public.intereses_conversacion"
    )
    op.execute(
        """
        create policy intereses_conversacion_select_backend
            on public.intereses_conversacion
            for select to chatly_app
            using (
                exists (
                    select 1
                    from public.conversaciones c
                    where c.id = conversacion_id
                      and c.tipo = 'group'
                      and (
                          (select app.has_membership(c.id))
                          or (
                              c.es_descubrible = true
                              and c.archivada = false
                              and c.eliminado_en is null
                              and (select app.is_verified_actor())
                          )
                      )
                )
            )
        """
    )

    # 3) Intereses de terceros: perfiles públicos y verificados (§6.2).
    op.execute("drop policy if exists intereses_usuario_select_backend on public.intereses_usuario")
    op.execute(
        """
        create policy intereses_usuario_select_backend
            on public.intereses_usuario
            for select to chatly_app
            using (
                usuario_id = (select app.current_actor_id())
                or exists (
                    select 1
                    from public.perfiles p
                    where p.id = usuario_id
                      and p.visibilidad_publica = true
                      and p.correo_verificado_en is not null
                      and p.eliminado_en is null
                      and (select app.is_verified_actor())
                )
            )
        """
    )

    # 4) Agregado de integrantes de un grupo descubrible (§3.4).
    op.execute(
        """
        create or replace function app.discoverable_group_member_count(
            p_conversacion_id uuid
        )
        returns integer
        language sql
        stable
        security definer
        set search_path = public, pg_temp
        as $$
            select case
                when (select app.is_verified_actor())
                 and exists (
                     select 1
                     from public.conversaciones c
                     where c.id = p_conversacion_id
                       and c.tipo = 'group'
                       and c.es_descubrible = true
                       and c.archivada = false
                       and c.eliminado_en is null
                 )
                then (
                    select count(*)::integer
                    from public.miembros_conversacion m
                    where m.conversacion_id = p_conversacion_id
                      and m.salido_en is null
                      and m.estado = 'active'
                )
                else null
            end;
        $$;
        """
    )
    op.execute("revoke all on function app.discoverable_group_member_count(uuid) from public")
    op.execute("grant execute on function app.discoverable_group_member_count(uuid) to chatly_app")

    # 5) Intereses compartidos de una solicitud pendiente (§3.6).
    op.execute(
        """
        create or replace function app.shared_interests_for_join_request(
            p_solicitud_id uuid
        )
        returns table (interes_id uuid, nombre text)
        language sql
        stable
        security definer
        set search_path = public, pg_temp
        as $$
            select i.id, i.nombre
            from public.solicitudes_union s
            join public.conversaciones c on c.id = s.conversacion_id
            join public.intereses_conversacion ig
              on ig.conversacion_id = s.conversacion_id
            join public.intereses_usuario iu
              on iu.usuario_id = s.solicitante_id
             and iu.interes_id = ig.interes_id
            join public.intereses i on i.id = ig.interes_id
            where s.id = p_solicitud_id
              and s.estado = 'pending'
              and c.tipo = 'group'
              and c.es_descubrible = true
              and c.archivada = false
              and c.eliminado_en is null
              and i.activo = true
              and (select app.is_verified_actor())
              and (select app.is_active_admin(s.conversacion_id))
            order by lower(i.nombre), i.id;
        $$;
        """
    )
    op.execute("revoke all on function app.shared_interests_for_join_request(uuid) from public")
    op.execute(
        "grant execute on function app.shared_interests_for_join_request(uuid) to chatly_app"
    )

    # 6) Expiración automática de solicitudes (§6.5).
    #    El aviso `join_request.resolved` lo publica el trigger de 0011; aquí
    #    solo se cambia el estado y se registra la auditoría.
    op.execute(
        """
        create or replace function app.expire_pending_join_requests()
        returns integer
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_row record;
            v_total integer := 0;
        begin
            for v_row in
                update public.solicitudes_union s
                   set estado = 'expired',
                       motivo_resolucion = 'expired',
                       resuelta_en = now(),
                       resuelta_por = null,
                       actualizado_en = now()
                 where s.estado = 'pending'
                   and s.vence_en <= now()
                returning s.id, s.conversacion_id
            loop
                insert into public.registros_auditoria (
                    actor_id, accion, tipo_entidad, entidad_id,
                    conversacion_id, valores_nuevos
                ) values (
                    null, 'join_request_expired', 'solicitudes_union',
                    v_row.id, v_row.conversacion_id,
                    jsonb_build_object('estado', 'expired', 'motivo_resolucion', 'expired')
                );
                v_total := v_total + 1;
            end loop;

            return v_total;
        end;
        $$;
        """
    )
    op.execute("revoke all on function app.expire_pending_join_requests() from public")
    op.execute("grant execute on function app.expire_pending_join_requests() to chatly_app")

    # 6b) Política de resolución de solicitudes (§6.4): reemplaza la de 0013,
    #     que se creó sin USING y hacía que ningún UPDATE matcheara filas bajo
    #     RLS (el rechazo cruzado por incorporación a otro grupo pasa por la
    #     función SECURITY DEFINER de abajo).
    op.execute("drop policy if exists solicitudes_union_update_backend on public.solicitudes_union")
    op.execute(
        """
        create policy solicitudes_update_resolucion
            on public.solicitudes_union
            for update to chatly_app
            using (
                estado = 'pending'
                and (select app.is_active_admin(conversacion_id))
            )
            with check (
                estado in ('accepted','rejected')
                and resuelta_en is not null
                and motivo_resolucion is not null
                and resuelta_por = (select app.current_actor_id())
                and (select app.is_active_admin(conversacion_id))
            )
        """
    )

    # 6c) Rechazo por incorporación a otro grupo (§6.5): el actor administra
    #     el grupo de destino, no el grupo solicitado; la transición cruza
    #     grupos y debe ejecutarse como SECURITY DEFINER.
    op.execute(
        """
        create or replace function app.resolve_pending_request_after_joining_other_group(
            p_solicitante_id uuid,
            p_conversacion_destino_id uuid
        )
        returns uuid
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_actor_id uuid := app.current_actor_id();
            v_solicitud_id uuid;
        begin
            if v_actor_id is null
               or not app.is_active_admin(p_conversacion_destino_id) then
                raise exception
                    'Solo el administrador activo del grupo de destino'
                    ' puede resolver esta transición'
                    using errcode = '42501';
            end if;

            if not exists (
                select 1
                from public.miembros_conversacion m
                where m.conversacion_id = p_conversacion_destino_id
                  and m.usuario_id = p_solicitante_id
                  and m.salido_en is null
                  and m.estado = 'active'
            ) then
                raise exception 'El usuario todavía no pertenece al grupo de destino'
                    using errcode = '42501';
            end if;

            update public.solicitudes_union s
               set estado = 'rejected',
                   motivo_resolucion = 'joined_other_group',
                   resuelta_en = now(),
                   resuelta_por = v_actor_id,
                   actualizado_en = now()
             where s.solicitante_id = p_solicitante_id
               and s.estado = 'pending'
               and s.conversacion_id <> p_conversacion_destino_id
            returning s.id into v_solicitud_id;

            if v_solicitud_id is not null then
                insert into public.registros_auditoria (
                    actor_id, accion, tipo_entidad, entidad_id, conversacion_id, valores_nuevos
                )
                select v_actor_id, 'join_request_rejected_joined_other_group',
                       'solicitudes_union', v_solicitud_id, s.conversacion_id,
                       jsonb_build_object(
                           'estado', 'rejected',
                           'motivo_resolucion', 'joined_other_group'
                       )
                from public.solicitudes_union s
                where s.id = v_solicitud_id;
            end if;

            return v_solicitud_id;
        end;
        $$;
        """
    )
    op.execute(
        "revoke all on function"
        " app.resolve_pending_request_after_joining_other_group(uuid, uuid) from public"
    )
    op.execute(
        "grant execute on function"
        " app.resolve_pending_request_after_joining_other_group(uuid, uuid) to chatly_app"
    )

    # 7) Job de pg_cron cada 15 minutos (§6.5). Se instala de forma tolerante:
    #    si la extensión no está disponible, la migración no falla (el estado
    #    persistido no depende del job).
    #
    #    Nota sobre el rol del job: el contrato propone `chatly_app`, pero en
    #    Supabase el rol de migraciones (`postgres`) no es superusuario y
    #    `cron.schedule_in_database(..., 'chatly_app')` responde «must be
    #    superuser to create a job for another role». El job se programa con el
    #    rol de migraciones; el trabajo real lo sigue ejecutando
    #    `app.expire_pending_join_requests()`, que es SECURITY DEFINER y corre
    #    con los privilegios de su dueño. `chatly_app` no recibe permisos
    #    adicionales sobre `solicitudes_union`.
    op.execute(
        """
        do $$
        begin
            if exists (
                select 1 from pg_available_extensions where name = 'pg_cron'
            ) then
                execute 'create extension if not exists pg_cron';
                if exists (
                    select 1 from cron.job where jobname = 'expire_join_requests'
                ) then
                    perform cron.unschedule('expire_join_requests');
                end if;
                perform cron.schedule(
                    'expire_join_requests',
                    '*/15 * * * *',
                    'select app.expire_pending_join_requests();'
                );
            else
                raise warning 'pg_cron no disponible; el job de expiración no se programó';
            end if;
        end;
        $$;
        """
    )

    # 8) Endurecimiento de alertas del linter de Supabase (§D): las funciones
    #    de trigger `public.proteger_*` y `tocar_actividad_conversacion` no
    #    deben ser ejecutables por `anon`/`authenticated` vía RPC, y las
    #    funciones sin `search_path` fijo exponen a secuestro de esquema.
    for firma in (
        "public.proteger_capacidad_grupo()",
        "public.proteger_encuestas_al_archivar()",
        "public.proteger_periodo_membresia()",
        "public.tocar_actividad_conversacion()",
    ):
        op.execute(f"revoke all on function {firma} from public, anon, authenticated")
    op.execute("alter function public.tocar_actualizado_en() set search_path = public, pg_temp")
    op.execute(
        "alter function public.validar_fecha_nacimiento_perfil() set search_path = public, pg_temp"
    )


def downgrade() -> None:
    op.execute(
        """
        do $$
        begin
            if exists (
                select 1 from pg_available_extensions where name = 'pg_cron'
            ) and exists (
                select 1 from cron.job where jobname = 'expire_join_requests'
            ) then
                perform cron.unschedule('expire_join_requests');
            end if;
        end;
        $$;
        """
    )

    # Restaurar el acceso RPC que el endurecimiento retiró (estado 0013).
    for firma in (
        "public.proteger_capacidad_grupo()",
        "public.proteger_encuestas_al_archivar()",
        "public.proteger_periodo_membresia()",
        "public.tocar_actividad_conversacion()",
    ):
        op.execute(f"grant execute on function {firma} to public, anon, authenticated")
    op.execute("alter function public.tocar_actualizado_en() reset search_path")
    op.execute("alter function public.validar_fecha_nacimiento_perfil() reset search_path")

    op.execute("drop function if exists app.expire_pending_join_requests()")
    op.execute("drop function if exists app.shared_interests_for_join_request(uuid)")
    op.execute(
        "drop function if exists app.resolve_pending_request_after_joining_other_group(uuid, uuid)"
    )
    op.execute("drop function if exists app.discoverable_group_member_count(uuid)")

    # Restaurar la política permisiva «solo backend» de 0013 en solicitudes.
    op.execute("drop policy if exists solicitudes_update_resolucion on public.solicitudes_union")
    op.execute(
        """
        create policy solicitudes_union_update_backend
            on public.solicitudes_union
            for update to chatly_app
            with check ((select app.current_actor_id()) is not null)
        """
    )

    # Restaurar la política permisiva «solo backend» de 0013 en intereses.
    op.execute(
        "drop policy if exists intereses_conversacion_select_backend"
        " on public.intereses_conversacion"
    )
    op.execute(
        """
        create policy intereses_conversacion_select_backend
            on public.intereses_conversacion
            for select to chatly_app
            using ((select app.current_actor_id()) is not null)
        """
    )

    op.execute("drop policy if exists intereses_usuario_select_backend on public.intereses_usuario")
    op.execute(
        "drop policy if exists conversaciones_select_backend_descubribles on public.conversaciones"
    )
