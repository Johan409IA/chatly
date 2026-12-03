"""Grants SELECT a `authenticated` para Postgres Changes.

Revision ID: 0018_realtime_select_grants
Revises: 0017_realtime_read_probes
Create Date: 2026-12-03

`0007_rls` revocó los privilegios de `authenticated` sobre las tablas de chat y
dejó anotado que los grants llegarían en la migración de Realtime, pero
`0011_realtime` nunca los concedió. Sin `SELECT`, Postgres Changes no puede
validar los filtros («invalid column for filter id» en `conversaciones`) ni
entregar filas con `apply_rls`, así que los mensajes no llegaban a los otros
clientes. Las políticas RLS `*_realtime_*`/`*_por_periodo` ya limitan las filas
que puede ver `authenticated`; aquí solo se conceden los privilegios de tabla
que Realtime necesita para evaluarlas.
"""

from alembic import op

revision = "0018_realtime_select_grants"
down_revision = "0017_realtime_read_probes"
branch_labels = None
depends_on = None

_TABLAS = (
    "conversaciones",
    "mensajes",
    "miembros_conversacion",
    "reacciones_mensaje",
)


def upgrade() -> None:
    """Concede SELECT a `authenticated` en las tablas publicadas de chat."""
    op.execute(
        """
        do $$
        begin
          if exists (select 1 from pg_roles where rolname = 'authenticated') then
"""
        + "".join(
            f"            execute 'grant select on public.{tabla} to authenticated';\n"
            for tabla in _TABLAS
        )
        + """          end if;
        end
        $$;
        """
    )


def downgrade() -> None:
    """Revoca el SELECT concedido por esta revisión."""
    op.execute(
        """
        do $$
        begin
          if exists (select 1 from pg_roles where rolname = 'authenticated') then
"""
        + "".join(
            f"            execute 'revoke select on public.{tabla} from authenticated';\n"
            for tabla in _TABLAS
        )
        + """          end if;
        end
        $$;
        """
    )
