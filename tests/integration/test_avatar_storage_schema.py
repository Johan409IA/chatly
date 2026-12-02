"""Comprobaciones de solo lectura del bucket y políticas Storage de la iteración 9.

Las políticas se aplican al rol `authenticated` usado por supabase-js; las
pruebas de API con `chatly_app` no ejercitan esas políticas sobre Storage.
"""

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.db


async def test_bucket_avatars_es_privado_y_tiene_limites(db_available) -> None:
    from Chatly.backend.database.session import get_session_factory

    async with get_session_factory()() as session:
        bucket = (
            await session.execute(
                text(
                    "select public, file_size_limit, allowed_mime_types "
                    "from storage.buckets where id = 'avatars'"
                )
            )
        ).first()

    assert bucket is not None
    assert bucket.public is False
    assert bucket.file_size_limit == 2 * 1024 * 1024
    assert set(bucket.allowed_mime_types) == {"image/jpeg", "image/png", "image/webp"}


async def test_politicas_storage_avatar_existen_para_authenticated(db_available) -> None:
    from Chatly.backend.database.session import get_session_factory

    expected = {
        "avatars_read_own": "SELECT",
        "avatars_insert_own": "INSERT",
        "avatars_update_own": "UPDATE",
        "avatars_delete_own": "DELETE",
    }
    async with get_session_factory()() as session:
        policies = (
            await session.execute(
                text(
                    "select policyname, roles, cmd from pg_policies "
                    "where schemaname = 'storage' and tablename = 'objects' "
                    "and policyname = any(:names)"
                ),
                {"names": list(expected)},
            )
        ).all()

    actual = {row.policyname: (set(row.roles), row.cmd.upper()) for row in policies}
    assert set(actual) == set(expected)
    for name, command in expected.items():
        roles, actual_command = actual[name]
        assert roles == {"authenticated"}
        assert actual_command == command
