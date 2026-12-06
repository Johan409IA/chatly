"""Moderación: rol de plataforma, reportes de mensajes y aviso al admin.

Iteración 10 (docs/plan/iteracion-10-moderacion-admin.md):

- Añade `perfiles.rol` ('user' | 'admin'): rol de PLATAFORMA, distinto del rol
  de grupo de `miembros_conversacion.rol`. El admin de plataforma es
  exclusivamente moderador: no chatea y queda fuera de perfiles públicos.
- Crea `reportes_mensaje`: un usuario reporta un mensaje ajeno (motivo
  tipificado + detalle opcional); el admin de plataforma lo resuelve
  (descartar o dar de baja la cuenta del autor, baja lógica reversible).
- `app.is_platform_admin()`, paralelo de `app.is_active_admin()` con la nueva
  columna; base de RLS y del guard del repositorio.
- RLS de `reportes_mensaje` (INSERT propio; SELECT propio o admin; UPDATE solo
  admin con USING + WITH CHECK) y política de moderación sobre `perfiles`
  para que el admin escriba solo `eliminado_en`/`rol` vía repositorio.
- Amplía la lista blanca de `app.publish_social_event` con
  `moderation.report_created` y añade el trigger que avisa a TODOS los admins
  activos en su topic privado `notifications:user:<uid>`.

El aviso es efímero: la fuente de verdad sigue siendo `reportes_mensaje`
(`realtime-events.md` §5.1). El payload es mínimo (ids); el detalle completo
lo consulta el centro de administración vía `GET /api/admin/reports`.
"""

from alembic import op

revision = "0020_rol_admin_reportes"
down_revision = "0019_realtime_write_probe"
branch_labels = None
depends_on = None

_EVENTOS_USUARIO = (
    "join_request.created",
    "join_request.resolved",
    "conversation.access_revoked",
    "moderation.report_created",
)


def _publicar(evento: str, destino: str, payload: str) -> str:
    """Envolver la publicación en un bloque tolerante a fallos (0011 §5.1)."""
    return f"""
    begin
        perform app.publish_social_event('{evento}', {destino}, {payload});
    exception when others then
        raise warning using
            message = 'No se pudo publicar {evento}: ' || sqlerrm;
    end;
    """


def upgrade() -> None:
    # 1) Rol de plataforma en perfiles + índice para el aviso a admins.
    op.execute(
        """
        alter table public.perfiles
            add column rol text not null default 'user'
            constraint ck_perfiles_rol check (rol in ('user','admin'))
        """
    )
    op.execute(
        "create index if not exists ix_perfiles_admin_activos"
        " on public.perfiles (id)"
        " where rol = 'admin' and eliminado_en is null"
    )

    # El admin de plataforma no es un perfil público: sale de la vista que
    # alimentan Descubrir y los perfiles de terceros.
    op.execute(
        """
        create or replace view app.perfiles_publicos
        with (security_invoker = true) as
        select
            p.id,
            p.alias,
            p.nombre_visible,
            p.ruta_avatar,
            date_part('year', age(current_date, p.fecha_nacimiento))::int as edad,
            p.genero,
            p.creado_en,
            p.visibilidad_publica
        from public.perfiles p
        where p.eliminado_en is null
          and p.rol = 'user'
        """
    )

    # 2) Reportes de mensajes. El reporte congela una instantánea del mensaje
    # (tipo, autor y contenido): el admin de plataforma no es miembro de la
    # conversación (RLS de `mensajes` no le aplica) y el autor podría editar o
    # borrar el mensaje después de ser reportado; el admin juzga lo que se
    # reportó en su momento.
    op.execute(
        """
        create table if not exists public.reportes_mensaje (
            id               uuid primary key default gen_random_uuid(),
            mensaje_id       uuid        not null
                             references public.mensajes (id) on delete cascade,
            conversacion_id  uuid        not null
                             references public.conversaciones (id),
            reportado_por    uuid        not null
                             references public.perfiles (id),
            autor_mensaje_id uuid        not null
                             references public.perfiles (id),
            tipo_mensaje     text        not null,
            contenido_mensaje text       not null,
            motivo           text        not null,
            detalle          text,
            estado           text        not null default 'pending',
            resuelto_por     uuid        references public.perfiles (id),
            resuelto_en      timestamptz,
            accion_tomada    text,
            notas_admin      text,
            creado_en        timestamptz not null default now(),
            actualizado_en   timestamptz not null default now(),

            constraint ck_reportes_mensaje_tipo check (tipo_mensaje in ('text','poll')),
            constraint ck_reportes_mensaje_contenido
                check (char_length(contenido_mensaje) between 1 and 4000),
            constraint ck_reportes_mensaje_motivo
                check (motivo in ('insulto','amenaza','acoso','otro')),
            constraint ck_reportes_mensaje_detalle
                check (detalle is null or char_length(detalle) <= 500),
            constraint ck_reportes_mensaje_notas
                check (notas_admin is null or char_length(notas_admin) <= 500),
            constraint ck_reportes_mensaje_estado
                check (estado in ('pending','resolved')),
            constraint ck_reportes_mensaje_accion
                check (accion_tomada in ('none','account_deleted')),
            constraint ck_reportes_mensaje_resolucion
                check (
                    (estado = 'pending'
                     and resuelto_en is null and resuelto_por is null
                     and accion_tomada is null)
                    or (estado = 'resolved'
                        and resuelto_en is not null and resuelto_por is not null
                        and accion_tomada is not null)
                )
        )
        """
    )
    # Un reporte por usuario por mensaje: las quejas repetidas no multiplican
    # la fila; distintas personas sí generan reportes independientes.
    op.execute(
        "create unique index if not exists uq_reportes_mensaje_actor"
        " on public.reportes_mensaje (mensaje_id, reportado_por)"
    )
    op.execute(
        "create index if not exists ix_reportes_mensaje_pendientes"
        " on public.reportes_mensaje (creado_en desc, id)"
        " where estado = 'pending'"
    )
    op.execute(
        "create index if not exists ix_reportes_mensaje_estado"
        " on public.reportes_mensaje (estado, resuelto_en desc, id)"
        " where estado = 'resolved'"
    )
    op.execute("drop trigger if exists trg_reportes_actualizado on public.reportes_mensaje")
    op.execute(
        """
        create trigger trg_reportes_actualizado
            before update on public.reportes_mensaje
            for each row execute function public.tocar_actualizado_en()
        """
    )

    # 3) Guard de plataforma (authorization-matrix §3.8).
    op.execute(
        """
        create or replace function app.is_platform_admin()
        returns boolean
        language sql
        stable
        security definer
        set search_path = public, pg_temp
        as $$
            select exists (
                select 1
                from public.perfiles p
                where p.id = (select app.current_actor_id())
                  and p.rol = 'admin'
                  and p.eliminado_en is null
                  and (select app.is_verified_actor())
            );
        $$;
        """
    )

    # 3.1) Búsqueda por correo (0002): el admin de plataforma tampoco aparece
    # aquí; es la única fuente de esa búsqueda y la regla vive junto al resto.
    op.execute(
        """
        create or replace function app.buscar_usuario_por_correo(p_correo text)
        returns table (
            usuario_id uuid,
            alias text,
            nombre_visible text,
            ruta_avatar text
        )
        language sql
        security definer
        set search_path = app, public, pg_temp
        as $$
            select p.id, p.alias, p.nombre_visible, p.ruta_avatar
            from public.contactos_usuario c
            join public.perfiles p on p.id = c.usuario_id
            where app.current_actor_id() is not null
              and p.id <> app.current_actor_id()
              and c.correo_normalizado = lower(btrim(p_correo))
              and p.eliminado_en is null
              and p.rol = 'user';
        $$;
        """
    )

    # 4) RLS de reportes_mensaje. UPDATE con USING + WITH CHECK: sin USING la
    # política SELECT es la que decide sobre las filas existentes y puede
    # descartarlas en silencio (lección de 0016).
    op.execute("alter table public.reportes_mensaje enable row level security")
    op.execute(
        """
        create policy reportes_insert_propio on public.reportes_mensaje
            for insert to chatly_app
            with check (
                reportado_por = (select app.current_actor_id())
                and (select app.is_verified_actor())
            )
        """
    )
    op.execute(
        """
        create policy reportes_select_autor_o_admin on public.reportes_mensaje
            for select to chatly_app
            using (
                reportado_por = (select app.current_actor_id())
                or (select app.is_platform_admin())
            )
        """
    )
    op.execute(
        """
        create policy reportes_update_admin on public.reportes_mensaje
            for update to chatly_app
            using ((select app.is_platform_admin()))
            with check ((select app.is_platform_admin()))
        """
    )
    # Moderación de perfiles: el admin escribe solo eliminado_en/rol vía
    # repositorio (el SET acotado vive en el SQL del repo, auditado).
    op.execute(
        """
        create policy perfiles_moderacion_admin on public.perfiles
            for update to chatly_app
            using ((select app.is_platform_admin()))
            with check ((select app.is_platform_admin()))
        """
    )

    # 5) Aviso al admin: la lista blanca gana el evento de moderación.
    op.execute(
        f"""
        create or replace function app.publish_social_event(
            p_event text,
            p_target_user_id uuid,
            p_payload jsonb
        )
        returns void
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_topic text;
        begin
            if p_event in (
                {", ".join(repr(e) for e in _EVENTOS_USUARIO)}
            ) then
                if p_target_user_id is null then
                    raise exception 'El evento requiere destinatario'
                        using errcode = '22023';
                end if;
                if not exists (
                    select 1
                    from public.perfiles p
                    where p.id = p_target_user_id
                      and p.eliminado_en is null
                ) then
                    raise exception 'Destinatario inexistente'
                        using errcode = '23503';
                end if;
                v_topic := 'notifications:user:' || p_target_user_id::text;
            elsif p_event in ('discover.person_hidden', 'discover.group_unpublished') then
                if p_target_user_id is not null then
                    raise exception 'El evento de Descubrir no lleva destinatario'
                        using errcode = '22023';
                end if;
                v_topic := 'discover:global';
            else
                raise exception 'Evento social no permitido' using errcode = '42501';
            end if;

            perform realtime.send(p_payload, p_event, v_topic, true);
        end;
        $$;
        """
    )
    op.execute(
        f"""
        create or replace function app.notificar_reporte_creada()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_admin record;
        begin
            if new.estado <> 'pending' then
                return new;
            end if;

            for v_admin in
                select p.id
                from public.perfiles p
                where p.rol = 'admin'
                  and p.eliminado_en is null
            loop
                {
            _publicar(
                "moderation.report_created",
                "v_admin.id",
                "jsonb_build_object("
                "'report_id', new.id, "
                "'message_id', new.mensaje_id, "
                "'sent_at', new.creado_en)",
            )
        }
            end loop;

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_reportes_notificar_creacion
        after insert on public.reportes_mensaje
        for each row execute function app.notificar_reporte_creada();
        """
    )

    # 6) Privilegios mínimos (authorization-matrix §3.7).
    op.execute(
        """
        do $$
        begin
          if exists (select 1 from pg_roles where rolname = 'chatly_app') then
            execute 'grant execute on function app.is_platform_admin() to chatly_app';
            execute 'grant select, insert, update on public.reportes_mensaje'
                    ' to chatly_app';
          end if;
          if exists (select 1 from pg_roles where rolname = 'authenticated') then
            execute 'grant execute on function app.is_platform_admin() to authenticated';
          end if;
          if exists (select 1 from pg_roles where rolname = 'anon') then
            execute 'revoke all on public.reportes_mensaje from anon';
          end if;
        end
        $$;
        """
    )
    op.execute("revoke all on function app.is_platform_admin() from public")


def downgrade() -> None:
    op.execute("drop trigger if exists trg_reportes_notificar_creacion on public.reportes_mensaje")
    op.execute("drop function if exists app.notificar_reporte_creada()")

    # Restaurar la lista blanca de 0011 antes de soltar nada.
    op.execute(
        """
        create or replace function app.publish_social_event(
            p_event text,
            p_target_user_id uuid,
            p_payload jsonb
        )
        returns void
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_topic text;
        begin
            if p_event in (
                'join_request.created',
                'join_request.resolved',
                'conversation.access_revoked'
            ) then
                if p_target_user_id is null then
                    raise exception 'El evento requiere destinatario'
                        using errcode = '22023';
                end if;
                if not exists (
                    select 1
                    from public.perfiles p
                    where p.id = p_target_user_id
                      and p.eliminado_en is null
                ) then
                    raise exception 'Destinatario inexistente'
                        using errcode = '23503';
                end if;
                v_topic := 'notifications:user:' || p_target_user_id::text;
            elsif p_event in ('discover.person_hidden', 'discover.group_unpublished') then
                if p_target_user_id is not null then
                    raise exception 'El evento de Descubrir no lleva destinatario'
                        using errcode = '22023';
                end if;
                v_topic := 'discover:global';
            else
                raise exception 'Evento social no permitido' using errcode = '42501';
            end if;

            perform realtime.send(p_payload, p_event, v_topic, true);
        end;
        $$;
        """
    )

    op.execute("drop policy if exists perfiles_moderacion_admin on public.perfiles")
    for politica in (
        "reportes_update_admin",
        "reportes_select_autor_o_admin",
        "reportes_insert_propio",
    ):
        op.execute(f"drop policy if exists {politica} on public.reportes_mensaje")

    op.execute("drop table if exists public.reportes_mensaje cascade")
    op.execute("drop function if exists app.is_platform_admin()")

    # Restaurar la búsqueda por correo de 0002 (incluye admins de nuevo).
    op.execute(
        """
        create or replace function app.buscar_usuario_por_correo(p_correo text)
        returns table (
            usuario_id uuid,
            alias text,
            nombre_visible text,
            ruta_avatar text
        )
        language sql
        security definer
        set search_path = app, public, pg_temp
        as $$
            select p.id, p.alias, p.nombre_visible, p.ruta_avatar
            from public.contactos_usuario c
            join public.perfiles p on p.id = c.usuario_id
            where app.current_actor_id() is not null
              and p.id <> app.current_actor_id()
              and c.correo_normalizado = lower(btrim(p_correo))
              and p.eliminado_en is null;
        $$;
        """
    )

    op.execute(
        """
        create or replace view app.perfiles_publicos
        with (security_invoker = true) as
        select
            p.id,
            p.alias,
            p.nombre_visible,
            p.ruta_avatar,
            date_part('year', age(current_date, p.fecha_nacimiento))::int as edad,
            p.genero,
            p.creado_en,
            p.visibilidad_publica
        from public.perfiles p
        where p.eliminado_en is null
        """
    )

    op.execute("drop index if exists ix_perfiles_admin_activos")
    op.execute("alter table public.perfiles drop column if exists rol")
