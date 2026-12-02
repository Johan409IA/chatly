"""Encuestas y votaciones: tablas, RLS, grants, Realtime y cierre al archivar.

Revision ID: 0009_encuestas
Revises: 0011_realtime
Create Date: 2026-12-01

Aplica `docs/database-schema.md` §11, `docs/authorization-matrix.md` §5.9–5.11
y §9.1–9.2, y `docs/realtime-events.md` §4:

- Tablas `encuestas`, `opciones_encuesta` y `votos_encuesta` con constraints
  de pregunta (5–200), opciones (texto 1–80, posición 1–5, únicas sin distinguir
  mayúsculas ni espacios) y voto único vigente por `(encuesta_id, usuario_id)`.
- RLS y grants para `chatly_app` (incluyendo `DELETE` en `opciones_encuesta`
  antes del primer voto y borrado lógico en `mensajes` para `tipo = 'poll'`)
  y `SELECT` para `authenticated` (Postgres Changes).
- Publicación `supabase_realtime` ampliada con las tres tablas nuevas.
- Trigger `trg_conversaciones_cerrar_encuestas` (`SECURITY DEFINER`) que cierra
  las encuestas abiertas cuando el grupo se archiva y registra auditoría (Q63).
"""

from alembic import op

revision = "0009_encuestas"
down_revision = "0011_realtime"
branch_labels = None
depends_on = None

_TABLAS_PUBLICADAS = (
    "encuestas",
    "opciones_encuesta",
    "votos_encuesta",
)


def upgrade() -> None:
    # 1) Tablas de encuestas (§11.1–11.3).
    op.execute(
        """
        create table if not exists public.encuestas (
            id              uuid primary key default gen_random_uuid(),
            mensaje_id      uuid        not null unique,
            conversacion_id uuid        not null
                references public.conversaciones (id) on delete cascade,
            creada_por      uuid        not null references public.perfiles (id),
            pregunta        text        not null,
            estado          text        not null default 'open',
            cerrada_en      timestamptz,
            cerrada_por     uuid        references public.perfiles (id),
            eliminado_en    timestamptz,
            creado_en       timestamptz not null default now(),
            actualizado_en  timestamptz not null default now(),

            constraint ck_encuestas_pregunta
                check (char_length(btrim(pregunta)) between 5 and 200),
            constraint ck_encuestas_estado
                check (estado in ('open', 'closed')),
            constraint ck_encuestas_cerrada
                check (
                    (estado = 'open' and cerrada_en is null)
                    or (estado = 'closed' and cerrada_en is not null)
                ),
            constraint fk_encuestas_mensaje
                foreign key (conversacion_id, mensaje_id)
                references public.mensajes (conversacion_id, id)
                on delete cascade
        )
        """
    )
    op.execute(
        "create index if not exists ix_encuestas_conversacion"
        " on public.encuestas (conversacion_id, estado)"
    )
    op.execute(
        "create index if not exists ix_encuestas_creada_por on public.encuestas (creada_por)"
    )

    op.execute(
        """
        create table if not exists public.opciones_encuesta (
            id          uuid primary key default gen_random_uuid(),
            encuesta_id uuid        not null references public.encuestas (id) on delete cascade,
            texto       text        not null,
            posicion    smallint    not null,
            creado_en   timestamptz not null default now(),

            constraint ck_opciones_encuesta_texto
                check (char_length(btrim(texto)) between 1 and 80),
            constraint ck_opciones_encuesta_posicion
                check (posicion between 1 and 5),
            constraint uq_opciones_encuesta_posicion
                unique (encuesta_id, posicion),
            constraint uq_opciones_encuesta_id_encuesta
                unique (id, encuesta_id)
        )
        """
    )
    op.execute(
        "create unique index if not exists uq_opciones_encuesta_texto"
        " on public.opciones_encuesta (encuesta_id, lower(btrim(texto)))"
    )

    op.execute(
        """
        create table if not exists public.votos_encuesta (
            id             uuid primary key default gen_random_uuid(),
            encuesta_id    uuid        not null references public.encuestas (id) on delete cascade,
            opcion_id      uuid        not null,
            usuario_id     uuid        not null references public.perfiles (id),
            creado_en      timestamptz not null default now(),
            actualizado_en timestamptz not null default now(),

            constraint uq_votos_encuesta_usuario
                unique (encuesta_id, usuario_id),
            constraint fk_votos_encuesta_opcion
                foreign key (opcion_id, encuesta_id)
                references public.opciones_encuesta (id, encuesta_id)
        )
        """
    )
    op.execute(
        "create index if not exists ix_votos_encuesta_opcion on public.votos_encuesta (opcion_id)"
    )
    op.execute(
        "create index if not exists ix_votos_encuesta_encuesta"
        " on public.votos_encuesta (encuesta_id, creado_en)"
    )

    # 2) RLS en las tres tablas (authorization-matrix §5.9–5.11).
    for table in ("encuestas", "opciones_encuesta", "votos_encuesta"):
        op.execute(f"alter table public.{table} enable row level security")

    for table, policy in (
        ("encuestas", "encuestas_select_por_periodo"),
        ("encuestas", "encuestas_insert_backend"),
        ("encuestas", "encuestas_update_backend"),
        ("opciones_encuesta", "opciones_select_por_periodo"),
        ("opciones_encuesta", "opciones_insert_backend"),
        ("opciones_encuesta", "opciones_update_antes_de_votos"),
        ("opciones_encuesta", "opciones_delete_antes_de_votos"),
        ("votos_encuesta", "votos_select_por_periodo"),
        ("votos_encuesta", "votos_insert_propio"),
        ("votos_encuesta", "votos_update_propio"),
        ("mensajes", "mensajes_soft_delete_poll"),
    ):
        op.execute(f"drop policy if exists {policy} on public.{table}")

    # 2.1) encuestas (§5.9)
    op.execute(
        """
        create policy encuestas_select_por_periodo on public.encuestas
            for select to authenticated, chatly_app
            using (
                exists (
                    select 1
                    from public.mensajes m
                    where m.id = mensaje_id
                      and (select app.has_period(m.conversacion_id, m.creado_en))
                )
            )
        """
    )
    op.execute(
        """
        create policy encuestas_insert_backend on public.encuestas
            for insert to chatly_app
            with check (
                creada_por = (select app.current_actor_id())
                and (select app.is_active_member(conversacion_id))
                and exists (
                    select 1
                    from public.mensajes m
                    where m.id = mensaje_id
                      and m.tipo = 'poll'
                      and m.autor_id = (select app.current_actor_id())
                )
            )
        """
    )
    op.execute(
        """
        create policy encuestas_update_backend on public.encuestas
            for update to chatly_app
            using (
                (select app.is_active_member(conversacion_id))
                and (
                    creada_por = (select app.current_actor_id())
                    or (select app.is_active_admin(conversacion_id))
                )
            )
            with check (
                (select app.is_active_member(conversacion_id))
                and (
                    creada_por = (select app.current_actor_id())
                    or (select app.is_active_admin(conversacion_id))
                )
            )
        """
    )

    # 2.2) opciones_encuesta (§5.10 + delete antes de votos para reemplazar opciones en PATCH)
    op.execute(
        """
        create policy opciones_select_por_periodo on public.opciones_encuesta
            for select to authenticated, chatly_app
            using (
                exists (
                    select 1
                    from public.encuestas e
                    join public.mensajes m on m.id = e.mensaje_id
                    where e.id = encuesta_id
                      and (select app.has_period(m.conversacion_id, m.creado_en))
                )
            )
        """
    )
    op.execute(
        """
        create policy opciones_insert_backend on public.opciones_encuesta
            for insert to chatly_app
            with check (
                exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.creada_por = (select app.current_actor_id())
                      and (select app.is_active_member(e.conversacion_id))
                )
            )
        """
    )
    op.execute(
        """
        create policy opciones_update_antes_de_votos on public.opciones_encuesta
            for update to chatly_app
            using (
                exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.creada_por = (select app.current_actor_id())
                      and (select app.is_active_member(e.conversacion_id))
                      and not exists (
                          select 1 from public.votos_encuesta v where v.encuesta_id = e.id
                      )
                )
            )
            with check (
                exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.creada_por = (select app.current_actor_id())
                      and (select app.is_active_member(e.conversacion_id))
                      and not exists (
                          select 1 from public.votos_encuesta v where v.encuesta_id = e.id
                      )
                )
            )
        """
    )
    op.execute(
        """
        create policy opciones_delete_antes_de_votos on public.opciones_encuesta
            for delete to chatly_app
            using (
                exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.creada_por = (select app.current_actor_id())
                      and (select app.is_active_member(e.conversacion_id))
                      and not exists (
                          select 1 from public.votos_encuesta v where v.encuesta_id = e.id
                      )
                )
            )
        """
    )

    # 2.3) votos_encuesta (§5.11)
    op.execute(
        """
        create policy votos_select_por_periodo on public.votos_encuesta
            for select to authenticated, chatly_app
            using (
                exists (
                    select 1
                    from public.encuestas e
                    join public.mensajes m on m.id = e.mensaje_id
                    where e.id = encuesta_id
                      and (select app.has_period(m.conversacion_id, m.creado_en))
                )
            )
        """
    )
    op.execute(
        """
        create policy votos_insert_propio on public.votos_encuesta
            for insert to chatly_app
            with check (
                usuario_id = (select app.current_actor_id())
                and exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.estado = 'open'
                      and e.eliminado_en is null
                      and (select app.is_active_member(e.conversacion_id))
                )
            )
        """
    )
    op.execute(
        """
        create policy votos_update_propio on public.votos_encuesta
            for update to chatly_app
            using (
                usuario_id = (select app.current_actor_id())
                and exists (
                    select 1
                    from public.encuestas e
                    where e.id = encuesta_id
                      and e.estado = 'open'
                      and e.eliminado_en is null
                      and (select app.is_active_member(e.conversacion_id))
                )
            )
            with check (usuario_id = (select app.current_actor_id()))
        """
    )

    # 2.4) Permitir al autor marcar borrado lógico en mensajes tipo 'poll' (Q93).
    op.execute(
        """
        create policy mensajes_soft_delete_poll on public.mensajes
            for update to chatly_app
            using (
                tipo = 'poll'
                and autor_id = (select app.current_actor_id())
                and (select app.is_active_member(conversacion_id))
                and eliminado_en is null
            )
            with check (
                tipo = 'poll'
                and autor_id = (select app.current_actor_id())
                and (select app.is_active_member(conversacion_id))
                and eliminado_en is not null
            )
        """
    )

    # 3) Grants mínimos (authorization-matrix §9.1–9.2).
    op.execute(
        """
        do $$
        begin
          if exists (select 1 from pg_roles where rolname = 'chatly_app') then
            execute 'grant select, insert on public.encuestas to chatly_app';
            execute 'grant update (pregunta, estado, cerrada_en, cerrada_por, '
                    'eliminado_en, actualizado_en) on public.encuestas to chatly_app';

            execute 'grant select, insert, delete on public.opciones_encuesta to chatly_app';
            execute 'grant update (texto, posicion) on public.opciones_encuesta to chatly_app';

            execute 'grant select, insert on public.votos_encuesta to chatly_app';
            execute 'grant update (opcion_id, actualizado_en) '
                    'on public.votos_encuesta to chatly_app';
          end if;

          if exists (select 1 from pg_roles where rolname = 'anon') then
            execute 'revoke all on public.encuestas from anon';
            execute 'revoke all on public.opciones_encuesta from anon';
            execute 'revoke all on public.votos_encuesta from anon';
          end if;

          if exists (select 1 from pg_roles where rolname = 'authenticated') then
            execute 'revoke all on public.encuestas from authenticated';
            execute 'revoke all on public.opciones_encuesta from authenticated';
            execute 'revoke all on public.votos_encuesta from authenticated';
            execute 'grant select on public.encuestas, public.opciones_encuesta, '
                    'public.votos_encuesta to authenticated';
          end if;
        end
        $$;
        """
    )

    # 4) Añadir las tres tablas a la publicación `supabase_realtime` (§4).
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

    # 5) Cierre automático de encuestas abiertas al archivar un grupo (Q63).
    # `SECURITY DEFINER` porque `encuestas` y `registros_auditoria` tienen RLS y
    # el actor saliente deja de ser miembro activo en la misma transacción.
    op.execute(
        """
        create or replace function public.proteger_encuestas_al_archivar()
        returns trigger
        language plpgsql
        security definer
        set search_path = public, pg_temp
        as $$
        declare
            v_row record;
        begin
            if not old.archivada and new.archivada then
                for v_row in
                    update public.encuestas
                       set estado = 'closed',
                           cerrada_en = now(),
                           cerrada_por = null,
                           actualizado_en = now()
                     where conversacion_id = new.id
                       and estado = 'open'
                       and eliminado_en is null
                    returning id
                loop
                    insert into public.registros_auditoria (
                        actor_id, accion, tipo_entidad, entidad_id,
                        conversacion_id, valores_anteriores, valores_nuevos
                    ) values (
                        null,
                        'poll_auto_closed_on_archive',
                        'encuestas',
                        v_row.id,
                        new.id,
                        jsonb_build_object('estado', 'open'),
                        jsonb_build_object('estado', 'closed')
                    );
                end loop;
            end if;
            return new;
        end $$;
        """
    )
    op.execute(
        "drop trigger if exists trg_conversaciones_cerrar_encuestas on public.conversaciones"
    )
    op.execute(
        """
        create trigger trg_conversaciones_cerrar_encuestas
            after update of archivada on public.conversaciones
            for each row execute function public.proteger_encuestas_al_archivar()
        """
    )


def downgrade() -> None:
    op.execute(
        "drop trigger if exists trg_conversaciones_cerrar_encuestas on public.conversaciones"
    )
    op.execute("drop function if exists public.proteger_encuestas_al_archivar()")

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

    op.execute("drop policy if exists mensajes_soft_delete_poll on public.mensajes")
    op.execute("drop table if exists public.votos_encuesta cascade")
    op.execute("drop table if exists public.opciones_encuesta cascade")
    op.execute("drop table if exists public.encuestas cascade")
