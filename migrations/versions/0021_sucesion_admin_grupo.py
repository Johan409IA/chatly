"""Sucesión de administrador al salir de un grupo.

Iteración 11 (tanda E2E de producción): `ConversationRepository.leave` intenta
promover al integrante activo más antiguo cuando el admin sale, pero bajo RLS
no es posible hacerlo desde la aplicación:

- Promover antes de marcar la salida choca con el índice único
  `uq_miembros_un_admin` (un solo admin activo por conversación): 23505.
- Promover después ya no pasa `miembros_update_backend`, porque el actor dejó de
  ser admin activo y el UPDATE matchea 0 filas en silencio.

Esta migración añade `app.transfer_group_admin(conversacion, nuevo_admin)`,
`SECURITY DEFINER` como el resto de funciones de `app`, que:

1. valida que el actor sea el admin activo de esa conversación;
2. valida que el destino sea un integrante activo distinto;
3. degrada al actor, promueve al destino y actualiza
   `conversaciones.administrador_id` en la misma sentencia transaccional.

Devuelve `true` si aplicó el cambio y `false` si no había nada que transferir.
"""

from alembic import op

revision = "0021_sucesion_admin_grupo"
down_revision = "0020_rol_admin_reportes"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
            if v_actor is null or not app.is_active_admin(p_conversacion_id) then
                return false;
            end if;
            if p_nuevo_admin_id is null or p_nuevo_admin_id = v_actor then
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

            -- Degradar primero libera `uq_miembros_un_admin` para el destino.
            update public.miembros_conversacion
               set rol = 'member'
             where conversacion_id = p_conversacion_id
               and usuario_id = v_actor
               and rol = 'admin'
               and salido_en is null;

            update public.miembros_conversacion
               set rol = 'admin'
             where conversacion_id = p_conversacion_id
               and usuario_id = p_nuevo_admin_id
               and salido_en is null;

            update public.conversaciones
               set administrador_id = p_nuevo_admin_id
             where id = p_conversacion_id;

            return true;
        end;
        $$;
        """
    )
    op.execute(
        "grant execute on function app.transfer_group_admin(uuid, uuid) to chatly_app"
    )


def downgrade() -> None:
    op.execute("drop function if exists app.transfer_group_admin(uuid, uuid)")
