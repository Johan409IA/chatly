"""Realtime: publicación de tablas, topics privados y eventos sociales.

Aplica `docs/authorization-matrix.md` §3.5, §7.2 y §9.1 y
`docs/realtime-events.md` §4:

- Añade a `supabase_realtime` las tablas persistidas que el navegador puede
  observar y que YA existen (conversaciones, miembros, mensajes y reacciones).
  Las tres de encuestas (`encuestas`, `opciones_encuesta`, `votos_encuesta`)
  se añaden a la publicación en su propia migración (Iteración 7), cuando las
  tablas existan; `perfiles` y `solicitudes_union` quedan fuera a propósito.
- Instala las funciones de topic (`app.topic_conversation_id()`,
  `app.topic_user_id()`) y `app.can_view_presence(uuid)`.
- Crea las seis políticas de `realtime.messages` que autorizan Broadcast de
  `typing`, Presence y los avisos privados de notificaciones/Descubrir.
- Añade `app.publish_social_event(...)` (lista blanca de cinco eventos) y los
  triggers que la invocan desde el cambio de negocio, en la misma transacción.

Las notificaciones son efímeras: la fuente de verdad sigue siendo la tabla de
negocio (solicitudes_union, conversaciones, perfiles, miembros_conversacion).

Nota: `realtime.messages` ya tiene RLS en Supabase; no se vuelve a habilitar.
"""

from alembic import op

revision = "0011_realtime"
down_revision = "0015_lecturas_membresia"
branch_labels = None
depends_on = None

# Solo tablas que existen a esta altura de la cadena: las de encuestas se
# añaden a la publicación en su migración (Iteración 7).
_TABLAS_PUBLICADAS = (
    "conversaciones",
    "miembros_conversacion",
    "mensajes",
    "reacciones_mensaje",
)

_POLITICAS = (
    "realtime_read_typing_conversation",
    "realtime_write_typing_conversation",
    "realtime_read_user_presence",
    "realtime_write_own_presence",
    "realtime_read_own_notifications",
    "realtime_read_discover_invalidations",
)

_TRIGGERS = (
    ("solicitudes_union", "trg_solicitudes_notificar_creacion"),
    ("solicitudes_union", "trg_solicitudes_notificar_resolucion"),
    ("conversaciones", "trg_conversaciones_ocultar_descubrimiento"),
    ("perfiles", "trg_perfiles_ocultar_descubrimiento"),
    ("miembros_conversacion", "trg_miembros_notificar_revocacion"),
)

_FUNCIONES_TRIGGER = (
    "app.notificar_solicitud_creada()",
    "app.notificar_solicitud_resuelta()",
    "app.notificar_grupo_no_descubrible()",
    "app.notificar_perfil_oculto()",
    "app.notificar_acceso_revocado()",
)


def _publicar(evento: str, destino: str, payload: str) -> str:
    """Envolver la publicación en un bloque tolerante a fallos.

    Un fallo al entregar un aviso efímero no debe revertir la transacción de
    negocio (`realtime-events.md` §5.1). El estado persistido manda.
    """
    return f"""
    begin
        perform app.publish_social_event('{evento}', {destino}, {payload});
    exception when others then
        raise warning using
            message = 'No se pudo publicar {evento}: ' || sqlerrm;
    end;
    """


def upgrade() -> None:
    # 1) Publicación de Postgres Changes (authorization-matrix §7.3).
    op.execute(
        f"""
        do $$
        declare
            v_tabla text;
        begin
            if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
                create publication supabase_realtime;
            end if;

            foreach v_tabla in array array[
                {", ".join(f"'{tabla}'" for tabla in _TABLAS_PUBLICADAS)}
            ] loop
                if not exists (
                    select 1
                    from pg_publication_tables
                    where pubname = 'supabase_realtime'
                      and schemaname = 'public'
                      and tablename = v_tabla
                ) then
                    execute format(
                        'alter publication supabase_realtime add table public.%I',
                        v_tabla
                    );
                end if;
            end loop;
        end $$;
        """
    )

    # 2) Funciones de topics y presencia (authorization-matrix §3.5).
    op.execute(
        """
        create or replace function app.topic_conversation_id()
        returns uuid
        language sql
        stable
        set search_path = public, pg_temp
        as $$
            select case
                when realtime.topic() ~ (
                    '^conversation:[0-9a-f]{8}-[0-9a-f]{4}-'
                    '[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                )
                then split_part(realtime.topic(), ':', 2)::uuid
            end;
        $$;
        """
    )
    op.execute(
        """
        create or replace function app.topic_user_id()
        returns uuid
        language sql
        stable
        set search_path = public, pg_temp
        as $$
            select case
                when realtime.topic() ~ (
                    '^(presence|notifications):user:[0-9a-f]{8}-[0-9a-f]{4}-'
                    '[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                )
                then split_part(realtime.topic(), ':', 3)::uuid
            end;
        $$;
        """
    )
    op.execute(
        """
        create or replace function app.can_view_presence(p_usuario_id uuid)
        returns boolean
        language sql
        stable
        security definer
        set search_path = public, pg_temp
        as $$
            select exists (
                select 1
                from public.perfiles p
                where p.id = p_usuario_id
                  and p.eliminado_en is null
                  and p.correo_verificado_en is not null
                  and (select app.is_verified_actor())
                  and (
                      p.id = (select app.current_actor_id())
                      or p.visibilidad_publica = true
                  )
            );
        $$;
        """
    )

    # 3) Políticas de realtime.messages (authorization-matrix §7.2). RLS ya
    #    está activo en la tabla; no se vuelve a habilitar.
    op.execute(
        """
        create policy realtime_read_typing_conversation on realtime.messages
            for select to authenticated
            using (
                extension = 'broadcast'
                and event = 'typing'
                and realtime.topic() = 'conversation:' || app.topic_conversation_id()::text
                and app.topic_conversation_id() is not null
                and (select app.is_active_member(app.topic_conversation_id()))
            );
        """
    )
    op.execute(
        """
        create policy realtime_write_typing_conversation on realtime.messages
            for insert to authenticated
            with check (
                extension = 'broadcast'
                and event = 'typing'
                and app.topic_conversation_id() is not null
                and (select app.is_active_member(app.topic_conversation_id()))
                and payload ->> 'user_id' = (select auth.uid())::text
            );
        """
    )
    op.execute(
        """
        create policy realtime_read_user_presence on realtime.messages
            for select to authenticated
            using (
                extension = 'presence'
                and app.topic_user_id() is not null
                and realtime.topic() = 'presence:user:' || app.topic_user_id()::text
                and (select app.is_verified_actor())
                and (select app.can_view_presence(app.topic_user_id()))
            );
        """
    )
    op.execute(
        """
        create policy realtime_write_own_presence on realtime.messages
            for insert to authenticated
            with check (
                extension = 'presence'
                and app.topic_user_id() is not null
                and realtime.topic() = 'presence:user:' || (select auth.uid())::text
                and app.topic_user_id() = (select auth.uid())
                and (select app.is_verified_actor())
            );
        """
    )
    op.execute(
        """
        create policy realtime_read_own_notifications on realtime.messages
            for select to authenticated
            using (
                extension = 'broadcast'
                and realtime.topic() = 'notifications:user:' || (select auth.uid())::text
                and app.topic_user_id() = (select auth.uid())
                and (select app.is_verified_actor())
            );
        """
    )
    op.execute(
        """
        create policy realtime_read_discover_invalidations on realtime.messages
            for select to authenticated
            using (
                extension = 'broadcast'
                and realtime.topic() = 'discover:global'
                and (select app.is_verified_actor())
            );
        """
    )

    # 4) Publicación de avisos sociales (authorization-matrix §7.1).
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

    # 5) Triggers emisores. Se ejecutan después del cambio y publican en la
    #    misma transacción; Realtime entrega tras el commit.
    op.execute(
        f"""
        create or replace function app.notificar_solicitud_creada()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_admin uuid;
        begin
            if new.estado <> 'pending' then
                return new;
            end if;

            select c.administrador_id
              into v_admin
              from public.conversaciones c
             where c.id = new.conversacion_id;

            if v_admin is not null then
                {_publicar(
                    "join_request.created",
                    "v_admin",
                    "jsonb_build_object("
                    "'request_id', new.id, "
                    "'conversation_id', new.conversacion_id, "
                    "'sent_at', new.creada_en)",
                )}
            end if;

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_solicitudes_notificar_creacion
        after insert on public.solicitudes_union
        for each row execute function app.notificar_solicitud_creada();
        """
    )
    op.execute(
        f"""
        create or replace function app.notificar_solicitud_resuelta()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        declare
            v_estado text;
        begin
            if old.estado <> 'pending'
               or new.estado not in ('accepted', 'rejected', 'expired') then
                return new;
            end if;

            v_estado := new.estado;

            {_publicar(
                "join_request.resolved",
                "new.solicitante_id",
                "jsonb_build_object("
                "'request_id', new.id, "
                "'conversation_id', new.conversacion_id, "
                "'status', v_estado, "
                "'reason_code', new.motivo_resolucion, "
                "'sent_at', coalesce(new.resuelta_en, now()))",
            )}

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_solicitudes_notificar_resolucion
        after update on public.solicitudes_union
        for each row execute function app.notificar_solicitud_resuelta();
        """
    )
    op.execute(
        f"""
        create or replace function app.notificar_grupo_no_descubrible()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        begin
            if old.es_descubrible and not new.es_descubrible then
                {_publicar(
                    "discover.group_unpublished",
                    "null",
                    "jsonb_build_object("
                    "'conversation_id', new.id, "
                    "'sent_at', now())",
                )}
            end if;

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_conversaciones_ocultar_descubrimiento
        after update of es_descubrible on public.conversaciones
        for each row execute function app.notificar_grupo_no_descubrible();
        """
    )
    op.execute(
        f"""
        create or replace function app.notificar_perfil_oculto()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        begin
            if old.visibilidad_publica and not new.visibilidad_publica then
                {_publicar(
                    "discover.person_hidden",
                    "null",
                    "jsonb_build_object("
                    "'user_id', new.id, "
                    "'sent_at', now())",
                )}
            end if;

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_perfiles_ocultar_descubrimiento
        after update of visibilidad_publica on public.perfiles
        for each row execute function app.notificar_perfil_oculto();
        """
    )
    op.execute(
        f"""
        create or replace function app.notificar_acceso_revocado()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, app, pg_temp
        as $$
        begin
            if old.salido_en is null
               and new.salido_en is not null
               and new.estado = 'removed'
               and new.retirado_por is not null
               and new.retirado_por <> new.usuario_id then
                {_publicar(
                    "conversation.access_revoked",
                    "new.usuario_id",
                    "jsonb_build_object("
                    "'conversation_id', new.conversacion_id, "
                    "'reason', 'removed', "
                    "'sent_at', new.salido_en)",
                )}
            end if;

            return new;
        end;
        $$;
        """
    )
    op.execute(
        """
        create trigger trg_miembros_notificar_revocacion
        after update of salido_en, estado, retirado_por
        on public.miembros_conversacion
        for each row execute function app.notificar_acceso_revocado();
        """
    )

    # 6) Privilegios mínimos (authorization-matrix §3.7).
    op.execute(
        "revoke all on function app.publish_social_event(text, uuid, jsonb) from public"
    )
    op.execute(
        "grant execute on function app.publish_social_event(text, uuid, jsonb) to chatly_app"
    )
    for firma in (
        "app.topic_conversation_id()",
        "app.topic_user_id()",
        "app.can_view_presence(uuid)",
    ):
        op.execute(f"revoke all on function {firma} from public")
        op.execute(f"grant execute on function {firma} to authenticated")


def downgrade() -> None:
    for tabla, trigger in reversed(_TRIGGERS):
        op.execute(f"drop trigger if exists {trigger} on public.{tabla}")

    for funcion in reversed(_FUNCIONES_TRIGGER):
        op.execute(f"drop function if exists {funcion}")

    for politica in reversed(_POLITICAS):
        op.execute(f"drop policy if exists {politica} on realtime.messages")

    for firma in (
        "app.can_view_presence(uuid)",
        "app.topic_user_id()",
        "app.topic_conversation_id()",
        "app.publish_social_event(text, uuid, jsonb)",
    ):
        op.execute(f"drop function if exists {firma}")

    op.execute(
        f"""
        do $$
        declare
            v_tabla text;
        begin
            foreach v_tabla in array array[
                {", ".join(f"'{tabla}'" for tabla in _TABLAS_PUBLICADAS)}
            ] loop
                if exists (
                    select 1
                    from pg_publication_tables
                    where pubname = 'supabase_realtime'
                      and schemaname = 'public'
                      and tablename = v_tabla
                ) then
                    execute format(
                        'alter publication supabase_realtime drop table public.%I',
                        v_tabla
                    );
                end if;
            end loop;
        end $$;
        """
    )
