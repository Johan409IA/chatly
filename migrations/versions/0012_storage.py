"""Bucket privado y políticas RLS para fotografías de perfil.

Revision ID: 0012_storage
Revises: 0016_social_cron
Create Date: 2026-12-02
"""

from alembic import op

revision = "0012_storage"
down_revision = "0016_social_cron"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Crea el bucket privado y sus cuatro políticas de propiedad."""
    op.execute(
        """
        insert into storage.buckets
            (id, name, public, file_size_limit, allowed_mime_types)
        values
            ('avatars', 'avatars', false, 2097152,
             '{image/jpeg,image/png,image/webp}')
        on conflict (id) do nothing
        """
    )

    op.execute(
        """
        do $$
        begin
            if not exists (
                select 1 from pg_policies
                where schemaname = 'storage' and tablename = 'objects'
                  and policyname = 'avatars_read_own'
            ) then
                create policy avatars_read_own on storage.objects
                    for select to authenticated
                    using (
                        bucket_id = 'avatars'
                        and (storage.foldername(name))[1] = (select auth.uid())::text
                    );
            end if;

            if not exists (
                select 1 from pg_policies
                where schemaname = 'storage' and tablename = 'objects'
                  and policyname = 'avatars_insert_own'
            ) then
                create policy avatars_insert_own on storage.objects
                    for insert to authenticated
                    with check (
                        bucket_id = 'avatars'
                        and owner_id = (select auth.uid())::text
                        and (storage.foldername(name))[1] = (select auth.uid())::text
                    );
            end if;

            if not exists (
                select 1 from pg_policies
                where schemaname = 'storage' and tablename = 'objects'
                  and policyname = 'avatars_update_own'
            ) then
                create policy avatars_update_own on storage.objects
                    for update to authenticated
                    using (
                        bucket_id = 'avatars'
                        and owner_id = (select auth.uid())::text
                        and (storage.foldername(name))[1] = (select auth.uid())::text
                    )
                    with check (
                        bucket_id = 'avatars'
                        and owner_id = (select auth.uid())::text
                        and (storage.foldername(name))[1] = (select auth.uid())::text
                    );
            end if;

            if not exists (
                select 1 from pg_policies
                where schemaname = 'storage' and tablename = 'objects'
                  and policyname = 'avatars_delete_own'
            ) then
                create policy avatars_delete_own on storage.objects
                    for delete to authenticated
                    using (
                        bucket_id = 'avatars'
                        and owner_id = (select auth.uid())::text
                        and (storage.foldername(name))[1] = (select auth.uid())::text
                    );
            end if;
        end
        $$;
        """
    )


def downgrade() -> None:
    """Retira las políticas y el bucket vacío.

    Supabase protege `storage.buckets` con el trigger `protect_delete`, que
    exige `storage.allow_delete_query = 'true'` para borrados directos. Se
    activa solo dentro de esta transacción y únicamente si el bucket está
    vacío; si conserva objetos, el downgrade falla para evitar huérfanos.
    """
    for policy in (
        "avatars_read_own",
        "avatars_insert_own",
        "avatars_update_own",
        "avatars_delete_own",
    ):
        op.execute(f"drop policy if exists {policy} on storage.objects")
    op.execute(
        """
        do $$
        begin
            if exists (
                select 1 from storage.objects where bucket_id = 'avatars'
            ) then
                raise exception
                    'El bucket avatars contiene objetos; retíralos antes del downgrade.';
            end if;
            perform set_config('storage.allow_delete_query', 'true', true);
            delete from storage.buckets where id = 'avatars';
        end
        $$;
        """
    )
