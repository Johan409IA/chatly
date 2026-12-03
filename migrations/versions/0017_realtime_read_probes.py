"""Políticas de lectura de Realtime compatibles con el sondeo de permisos.

Revision ID: 0017_realtime_read_probes
Revises: 0012_storage
Create Date: 2026-12-03

Al entrar a un canal privado, Realtime comprueba los permisos de lectura
insertando una fila de prueba en `realtime.messages` con solo `topic` y
`extension` (el resto de columnas, como `event`, quedan en NULL) y evaluando
RLS sobre ella. Las políticas de 0011 exigían `event = 'typing'` en el topic de
conversación y solo cubrían `extension = 'presence'` para presencia, así que
los canales `conversation:<id>` y `presence:user:<id>` se rechazaban con
«Unauthorized: You do not have permissions to read from this Channel topic»
(Postgres Changes, Presence y typing quedaban sin canal).

La política de escritura se mantiene estricta: solo `typing` con el propio
`user_id` en el payload. La lectura admite el evento NULL del sondeo.
"""

from alembic import op

revision = "0017_realtime_read_probes"
down_revision = "0012_storage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Relaja las políticas de lectura para admitir el sondeo de permisos."""
    op.execute(
        """
        drop policy if exists realtime_read_typing_conversation
            on realtime.messages
        """
    )
    op.execute(
        """
        drop policy if exists realtime_read_conversation_broadcast
            on realtime.messages
        """
    )
    op.execute(
        """
        create policy realtime_read_conversation_broadcast on realtime.messages
            for select to authenticated
            using (
                extension = 'broadcast'
                and app.topic_conversation_id() is not null
                and realtime.topic() =
                    'conversation:' || app.topic_conversation_id()::text
                and (event is null or event = 'typing')
                and (select app.is_active_member(app.topic_conversation_id()))
            )
        """
    )
    op.execute(
        """
        drop policy if exists realtime_read_user_presence on realtime.messages
        """
    )
    op.execute(
        """
        create policy realtime_read_user_presence on realtime.messages
            for select to authenticated
            using (
                extension in ('presence', 'broadcast')
                and app.topic_user_id() is not null
                and realtime.topic() = 'presence:user:' || app.topic_user_id()::text
                and (select app.is_verified_actor())
                and (select app.can_view_presence(app.topic_user_id()))
            )
        """
    )


def downgrade() -> None:
    """Restaura las políticas originales de 0011_realtime."""
    op.execute(
        """
        drop policy if exists realtime_read_conversation_broadcast
            on realtime.messages
        """
    )
    op.execute(
        """
        drop policy if exists realtime_read_typing_conversation
            on realtime.messages
        """
    )
    op.execute(
        """
        create policy realtime_read_typing_conversation on realtime.messages
            for select to authenticated
            using (
                extension = 'broadcast'
                and event = 'typing'
                and realtime.topic() =
                    'conversation:' || app.topic_conversation_id()::text
                and app.topic_conversation_id() is not null
                and (select app.is_active_member(app.topic_conversation_id()))
            )
        """
    )
    op.execute(
        """
        drop policy if exists realtime_read_user_presence on realtime.messages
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
            )
        """
    )
