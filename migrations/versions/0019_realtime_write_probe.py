"""Política de escritura de `typing` compatible con el sondeo de Realtime.

Revision ID: 0019_realtime_write_probe
Revises: 0018_realtime_select_grants
Create Date: 2026-12-03

Realtime evalúa el permiso de escritura de los canales privados insertando una
fila de prueba en `realtime.messages` con solo `topic` y `extension` (sin
`event` ni `payload`) y revirtiendo la transacción. La política de 0011 exigía
`event = 'typing'` y `payload ->> 'user_id' = auth.uid()`, así que el sondeo
fallaba y el servidor descartaba los Broadcast de «escribiendo…» (las
pulsaciones se enviaban pero nadie las recibía). Presence no se veía afectada
porque su política no mira `event`/`payload`.

Se mantienen las restricciones útiles: solo miembros activos escriben en el
topic de su conversación, solo con evento `typing` (o NULL para el sondeo) y,
cuando el payload declara `user_id`, debe ser el del actor.
"""

from alembic import op

revision = "0019_realtime_write_probe"
down_revision = "0018_realtime_select_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Relaja el CHECK de escritura para que pase el sondeo de Realtime."""
    op.execute(
        """
        drop policy if exists realtime_write_typing_conversation
            on realtime.messages
        """
    )
    op.execute(
        """
        drop policy if exists realtime_write_conversation_broadcast
            on realtime.messages
        """
    )
    op.execute(
        """
        create policy realtime_write_conversation_broadcast on realtime.messages
            for insert to authenticated
            with check (
                extension = 'broadcast'
                and app.topic_conversation_id() is not null
                and realtime.topic() =
                    'conversation:' || app.topic_conversation_id()::text
                and (event is null or event = 'typing')
                and (select app.is_active_member(app.topic_conversation_id()))
                and (
                    coalesce(
                        payload ->> 'user_id',
                        (select auth.uid())::text
                    ) = (select auth.uid())::text
                )
            )
        """
    )


def downgrade() -> None:
    """Restaura la política estricta de 0011_realtime."""
    op.execute(
        """
        drop policy if exists realtime_write_conversation_broadcast
            on realtime.messages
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
            )
        """
    )
