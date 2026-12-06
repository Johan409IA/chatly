"""Sucesión de administrador al salir de un grupo.

Iteración 11 (tanda E2E de producción): `ConversationRepository.leave` intenta
promover al integrante activo más antiguo cuando el admin sale, pero hoy no es
posible:

- Promover al sucesor con el admin saliente todavía activo choca con el índice
  único `uq_miembros_un_admin` (un solo admin activo por conversación): 23505.
- Promover después de cerrar la membresía lo bloquea el trigger
  `proteger_periodo_membresia`, porque `app.is_active_admin()` ya es falso.

Esta migración añade:

1. `app.transfer_group_admin(conversacion, nuevo_admin)`, `SECURITY DEFINER`
   como el resto de funciones de `app`, que valida al admin activo y al destino
   y hace la cesión en tres pasos ordenados:
   `conversaciones.administrador_id` → cierre de la membresía del saliente
   (libera `uq_miembros_un_admin`) → promoción del sucesor.
2. Una rama en `proteger_periodo_membresia` que autoriza exactamente ese salto
   `member → admin`, y solo cuando lo pide un admin que YA salió del grupo y la
   conversación se quedó sin admin activo. Nadie más puede promoverse: un
   periodo de membresía cerrado no se reabre (comprobación previa del trigger),
   así que un ex-admin tampoco puede recuperar el rol por su cuenta.
"""

from alembic import op

revision = "0021_sucesion_admin_grupo"
down_revision = "0020_rol_admin_reportes"
branch_labels = None
depends_on = None

# Trigger vigente desde 0015 (`_TRIGGER_LECTURAS`), para el downgrade.
_TRIGGER_SIN_SUCESION = """
create or replace function public.proteger_periodo_membresia()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_actor uuid := (select app.current_actor_id());
begin
    if new.conversacion_id <> old.conversacion_id
       or new.usuario_id <> old.usuario_id
       or new.unido_en <> old.unido_en then
            raise exception 'No se puede cambiar la conversación, el usuario'
                ' ni el inicio del periodo.'
                using errcode = '42501';
    end if;

    if old.salido_en is not null then
        raise exception 'Un periodo de membresía cerrado no se reabre.'
            using errcode = '42501';
    end if;

    -- Sin contexto de actor no hay política RLS que permita el UPDATE;
    -- se deja pasar para migraciones y semillas.
    if v_actor is null then
        return new;
    end if;

    if (select app.is_active_admin(old.conversacion_id)) then
        return new;
    end if;

    -- §7.10: el propio integrante marca sus lecturas. La política
    -- `miembros_update_backend` ya lo autoriza; aquí se acota a que las
    -- únicas columnas que cambien sean las de lectura.
    if old.usuario_id = v_actor
       and new.rol = old.rol
       and new.estado = old.estado
       and new.salido_en is not distinct from old.salido_en
       and new.retirado_por is not distinct from old.retirado_por
       and new.agregado_por is not distinct from old.agregado_por then
        return new;
    end if;

    if old.usuario_id = v_actor
       and new.estado = 'left'
       and new.salido_en is not null
       and new.retirado_por is null
       and new.rol = old.rol then
        return new;
    end if;

    raise exception 'No tienes permiso para modificar esta membresía.'
        using errcode = '42501';
end $$;
"""

# 0015 + rama de sucesión (0021).
_TRIGGER_CON_SUCESION = """
create or replace function public.proteger_periodo_membresia()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_actor uuid := (select app.current_actor_id());
begin
    if new.conversacion_id <> old.conversacion_id
       or new.usuario_id <> old.usuario_id
       or new.unido_en <> old.unido_en then
            raise exception 'No se puede cambiar la conversación, el usuario'
                ' ni el inicio del periodo.'
                using errcode = '42501';
    end if;

    if old.salido_en is not null then
        raise exception 'Un periodo de membresía cerrado no se reabre.'
            using errcode = '42501';
    end if;

    -- Sin contexto de actor no hay política RLS que permita el UPDATE;
    -- se deja pasar para migraciones y semillas.
    if v_actor is null then
        return new;
    end if;

    if (select app.is_active_admin(old.conversacion_id)) then
        return new;
    end if;

    -- Sucesión de administrador (0021, §7.8): el admin que acaba de dejar el
    -- grupo cede el rol al integrante que la aplicación eligió. Se exige que
    -- la conversación se haya quedado sin admin activo, que el actor sea un
    -- admin ya salido de ESTE grupo y que el destino sea un integrante
    -- activo. Cualquier otro salto `member → admin` sigue bloqueado.
    if new.rol = 'admin'
       and old.rol <> 'admin'
       and old.estado = 'active'
       and new.estado = 'active'
       and old.usuario_id <> v_actor
       and exists (
           select 1
           from public.miembros_conversacion saliente
           where saliente.conversacion_id = old.conversacion_id
             and saliente.usuario_id = v_actor
             and saliente.rol = 'admin'
             and saliente.salido_en is not null
       )
       and not exists (
           select 1
           from public.miembros_conversacion activo
           where activo.conversacion_id = old.conversacion_id
             and activo.rol = 'admin'
             and activo.salido_en is null
       ) then
        return new;
    end if;

    -- §7.10: el propio integrante marca sus lecturas. La política
    -- `miembros_update_backend` ya lo autoriza; aquí se acota a que las
    -- únicas columnas que cambien sean las de lectura.
    if old.usuario_id = v_actor
       and new.rol = old.rol
       and new.estado = old.estado
       and new.salido_en is not distinct from old.salido_en
       and new.retirado_por is not distinct from old.retirado_por
       and new.agregado_por is not distinct from old.agregado_por then
        return new;
    end if;

    if old.usuario_id = v_actor
       and new.estado = 'left'
       and new.salido_en is not null
       and new.retirado_por is null
       and new.rol = old.rol then
        return new;
    end if;

    raise exception 'No tienes permiso para modificar esta membresía.'
        using errcode = '42501';
end $$;
"""


def _crear_funcion() -> None:
    op.execute(
        """
        create or replace function app.transfer_group_admin(
            p_conversacion_id uuid,
            p_nuevo_admin_id uuid
        )
        returns boolean
        language plpgsql
        security definer
        set search_path = public, pg_temp
        as $$
        declare
            v_actor uuid := app.current_actor_id();
        begin
            -- Solo quien administró ESTE grupo y ya cerró su membresía puede
            -- ceder el rol: así la función no sirve para tocar otros grupos.
            if v_actor is null or p_nuevo_admin_id is null
               or p_nuevo_admin_id = v_actor then
                return false;
            end if;
            if not exists (
                select 1
                from public.miembros_conversacion m
                where m.conversacion_id = p_conversacion_id
                  and m.usuario_id = v_actor
                  and m.rol = 'admin'
                  and m.salido_en is not null
            ) then
                return false;
            end if;
            if exists (
                select 1
                from public.miembros_conversacion m
                where m.conversacion_id = p_conversacion_id
                  and m.rol = 'admin'
                  and m.salido_en is null
            ) then
                return false;
            end if;
            if not exists (
                select 1
                from public.miembros_conversacion m
                where m.conversacion_id = p_conversacion_id
                  and m.usuario_id = p_nuevo_admin_id
                  and m.salido_en is null
                  and m.estado = 'active'
            ) then
                return false;
            end if;

            update public.conversaciones
               set administrador_id = p_nuevo_admin_id
             where id = p_conversacion_id;

            update public.miembros_conversacion
               set rol = 'admin'
             where conversacion_id = p_conversacion_id
               and usuario_id = p_nuevo_admin_id
               and salido_en is null;

            return true;
        end;
        $$;
        """
    )
    op.execute(
        "grant execute on function app.transfer_group_admin(uuid, uuid) to chatly_app"
    )


def upgrade() -> None:
    _crear_funcion()
    op.execute(_TRIGGER_CON_SUCESION)


def downgrade() -> None:
    op.execute("drop function if exists app.transfer_group_admin(uuid, uuid)")
    op.execute(_TRIGGER_SIN_SUCESION)
