"""Repositorio de Descubrir (`docs/api-contracts.md` §16.4–§16.5).

Patrón repo-enforces de `poll_repository.py`: SQL en `text()` dentro de
`actor_transaction` (RLS activa), errores tipados y construccion de DTOs.

Reglas que aplica este repositorio:
- Personas: perfiles con `visibilidad_publica`, correo verificado y al menos un
  interés; coincidencia mínima de un interés; exclusión de conversaciones
  privadas existentes; sin excluir a quienes comparten grupo (Q126, Q167).
- Grupos: activos, descubribles, no archivados, coincidencia mínima y
  exclusión de grupos donde el actor participa (Q168).
- Orden por coincidencias descendente y empate `md5(seed || ':' || id)`
  ascendente; la semilla viaja en el cursor firmado (Q118, Q148).
- Sin intereses propios no hay recomendaciones automáticas (Q140); la búsqueda
  manual de grupos sigue disponible.

Los agregados de integrantes y la intersección de intereses se obtienen con
funciones de alcance mínimo de `0016_social_cron` para no abrir
`miembros_conversacion` ni `intereses_usuario` a usuarios externos.
"""

import secrets
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from Chatly.backend.core.errors import DomainError, ErrorCode, NotFoundError
from Chatly.backend.core.signed_cursor import CursorPayload, decode_cursor, encode_cursor
from Chatly.backend.database.session import actor_transaction
from Chatly.backend.integrations.supabase.storage import get_storage_client
from Chatly.backend.schemas.discovery import (
    DiscoverableGroupList,
    DiscoverableGroupSummary,
    PeopleRecommendationList,
    PersonRecommendation,
    PublicProfile,
    SharedInterest,
)
from Chatly.backend.schemas.profile import InterestTagDTO

_MAX_LIMIT = 20
_DEFAULT_LIMIT = 20
_MAX_GROUP_MEMBERS = 10
_PEOPLE_SCOPE = "people"
_GROUPS_SCOPE = "groups"
_SEARCH_SCOPE = "groups_search"

_ACTOR_INTERESTS_COUNT_SQL = text(
    "select count(*) from public.intereses_usuario where usuario_id = :actor_id"
)

_ACTOR_INTEREST_IDS_SQL = text(
    "select interes_id from public.intereses_usuario where usuario_id = :actor_id"
)

_PEOPLE_SQL = text(
    """
    with actor_interests as (
        select interes_id
        from public.intereses_usuario
        where usuario_id = :actor_id
    ),
    matches as (
        select p.id,
               p.nombre_visible,
               p.ruta_avatar,
               count(*) as coincidencias,
               md5(:seed || ':' || p.id::text) as ord_hash
        from public.perfiles p
        join public.intereses_usuario iu on iu.usuario_id = p.id
        where p.id <> :actor_id
          and p.eliminado_en is null
          and p.rol = 'user'
          and p.visibilidad_publica = true
          and p.correo_verificado_en is not null
          and iu.interes_id in (select interes_id from actor_interests)
          and not exists (
              select 1
              from public.conversaciones c
              where c.tipo = 'direct'
                and (
                    (c.usuario_directo_menor = :actor_id and c.usuario_directo_mayor = p.id)
                 or (c.usuario_directo_menor = p.id and c.usuario_directo_mayor = :actor_id)
                )
          )
        group by p.id, p.nombre_visible, p.ruta_avatar
    )
    select id, nombre_visible, ruta_avatar, coincidencias, ord_hash
    from matches
    where (
        cast(:after_count as int) is null
        or coincidencias < cast(:after_count as int)
        or (
            coincidencias = cast(:after_count as int)
            and (
                ord_hash > :after_hash
                or (ord_hash = :after_hash and id::text > :after_id)
            )
        )
    )
    order by coincidencias desc, ord_hash asc, id asc
    limit :limit_plus_one
    """
)

_SHARED_INTERESTS_FOR_PEOPLE_SQL = text(
    """
    select iu.usuario_id, i.id, i.nombre
    from public.intereses_usuario iu
    join public.intereses i on i.id = iu.interes_id
    where iu.usuario_id in :user_ids
      and i.activo = true
      and iu.interes_id in (
          select interes_id from public.intereses_usuario where usuario_id = :actor_id
      )
    order by iu.usuario_id, lower(i.nombre)
    """
).bindparams(bindparam("user_ids", expanding=True))

_GROUPS_SQL = text(
    """
    with actor_interests as (
        select interes_id
        from public.intereses_usuario
        where usuario_id = :actor_id
    ),
    matches as (
        select c.id,
               c.nombre,
               c.descripcion,
               count(*) as coincidencias,
               md5(:seed || ':' || c.id::text) as ord_hash
        from public.conversaciones c
        join public.intereses_conversacion ic on ic.conversacion_id = c.id
        where c.tipo = 'group'
          and c.es_descubrible = true
          and c.archivada = false
          and c.eliminado_en is null
          and ic.interes_id in (select interes_id from actor_interests)
          and not exists (
              select 1
              from public.miembros_conversacion m
              where m.conversacion_id = c.id
                and m.usuario_id = :actor_id
                and m.salido_en is null
          )
        group by c.id, c.nombre, c.descripcion
    )
    select id, nombre, descripcion, coincidencias, ord_hash
    from matches
    where (
        cast(:after_count as int) is null
        or coincidencias < cast(:after_count as int)
        or (
            coincidencias = cast(:after_count as int)
            and (
                ord_hash > :after_hash
                or (ord_hash = :after_hash and id::text > :after_id)
            )
        )
    )
    order by coincidencias desc, ord_hash asc, id asc
    limit :limit_plus_one
    """
)

_SEARCH_GROUPS_SQL = text(
    """
    select c.id, c.nombre, c.descripcion, lower(c.nombre) as ord_name
    from public.conversaciones c
    where c.tipo = 'group'
      and c.es_descubrible = true
      and c.archivada = false
      and c.eliminado_en is null
      and c.nombre ilike :pattern
      and (
          cast(:after_id as text) is null
          or lower(c.nombre) > :after_name
          or (lower(c.nombre) = :after_name and c.id::text > :after_id)
      )
    order by lower(c.nombre), c.id
    limit :limit_plus_one
    """
)

_GROUP_STATE_SQL = text(
    """
    select c.id, c.nombre, c.descripcion
    from public.conversaciones c
    where c.id = :group_id
      and c.tipo = 'group'
      and c.es_descubrible = true
      and c.archivada = false
      and c.eliminado_en is null
    """
)

_GROUP_INTERESTS_SQL = text(
    """
    select i.id, i.nombre
    from public.intereses_conversacion ic
    join public.intereses i on i.id = ic.interes_id
    where ic.conversacion_id = :group_id and i.activo = true
    order by lower(i.nombre)
    """
)

_MEMBER_COUNT_SQL = text("select app.discoverable_group_member_count(:group_id)")

_ACTOR_PENDING_REQUEST_SQL = text(
    """
    select conversacion_id
    from public.solicitudes_union
    where solicitante_id = :actor_id and estado = 'pending'
    limit 1
    """
)

_ACTOR_ACTIVE_MEMBERSHIPS_SQL = text(
    """
    select conversacion_id
    from public.miembros_conversacion
    where usuario_id = :actor_id and salido_en is null
    """
)

_ACTOR_COOLDOWN_GROUPS_SQL = text(
    """
    select conversacion_id
    from public.solicitudes_union
    where solicitante_id = :actor_id
      and estado = 'rejected'
      and motivo_resolucion = 'rejected_by_admin'
      and resuelta_en > now() - interval '7 days'
    """
)

_PUBLIC_PROFILE_SQL = text(
    """
    select p.id, p.alias, p.nombre_visible, p.ruta_avatar,
           date_part('year', age(now(), p.fecha_nacimiento))::int as edad,
           p.genero, p.visibilidad_publica
    from public.perfiles p
    where p.id = :user_id
      and p.eliminado_en is null
      and p.rol = 'user'
      and p.correo_verificado_en is not null
    """
)

_PRESENCE_VISIBLE_SQL = text(
    """
    select exists (
        select 1
        from public.perfiles p
        where p.id = :user_id
          and p.eliminado_en is null
          and p.rol = 'user'
          and p.correo_verificado_en is not null
          and p.visibilidad_publica = true
    )
    """
)

_PUBLIC_PROFILE_INTERESTS_SQL = text(
    """
    select i.id, i.nombre, ci.nombre as categoria
    from public.intereses_usuario iu
    join public.intereses i on i.id = iu.interes_id and i.activo
    join public.categorias_interes ci on ci.id = i.categoria_id
    where iu.usuario_id = :user_id
    order by ci.orden, lower(i.nombre)
    """
)


def _normalize_limit(limit: int | None) -> int:
    if limit is None:
        return _DEFAULT_LIMIT
    return max(1, min(limit, _MAX_LIMIT))


async def _actor_has_interests(session: AsyncSession, actor: UUID) -> bool:
    count = (await session.execute(_ACTOR_INTERESTS_COUNT_SQL, {"actor_id": actor})).scalar_one()
    return bool(int(count or 0))


async def _request_state(
    session: AsyncSession, actor: UUID
) -> tuple[str | None, set[str], set[str]]:
    """Estado de solicitudes del actor: pendiente global, membresías y cooldown."""
    pending = (await session.execute(_ACTOR_PENDING_REQUEST_SQL, {"actor_id": actor})).scalar()
    memberships = {
        str(row[0])
        for row in (await session.execute(_ACTOR_ACTIVE_MEMBERSHIPS_SQL, {"actor_id": actor})).all()
    }
    cooldowns = {
        str(row[0])
        for row in (await session.execute(_ACTOR_COOLDOWN_GROUPS_SQL, {"actor_id": actor})).all()
    }
    return (str(pending) if pending else None, memberships, cooldowns)


class DiscoveryRepository:
    """Consultas de personas, grupos descubribles y perfil público."""

    async def list_people(
        self,
        actor_id: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> PeopleRecommendationList:
        """Recomendaciones de personas por intereses compartidos (§16.4)."""
        actor = UUID(actor_id)
        page_size = _normalize_limit(limit)
        async with actor_transaction(actor) as session:
            if not await _actor_has_interests(session, actor):
                return PeopleRecommendationList(items=[], next_cursor=None)

            if cursor:
                payload = decode_cursor(cursor, scope=_PEOPLE_SCOPE)
                seed = payload.seed
                after_count: int | None = payload.after_count
                after_hash: str | None = payload.after_hash
                after_id: str | None = payload.after_id
            else:
                seed = secrets.token_hex(8)
                after_count = after_hash = after_id = None

            rows = (
                await session.execute(
                    _PEOPLE_SQL,
                    {
                        "actor_id": actor,
                        "seed": seed,
                        "after_count": after_count,
                        "after_hash": after_hash,
                        "after_id": after_id,
                        "limit_plus_one": page_size + 1,
                    },
                )
            ).all()

            has_more = len(rows) > page_size
            page = rows[:page_size]
            ids = [row.id for row in page]
            shared: dict[str, list[SharedInterest]] = {}
            if ids:
                for row in (
                    await session.execute(
                        _SHARED_INTERESTS_FOR_PEOPLE_SQL,
                        {"user_ids": ids, "actor_id": actor},
                    )
                ).all():
                    shared.setdefault(str(row.usuario_id), []).append(
                        SharedInterest(id=row.id, name=row.nombre)
                    )

        items = [
            PersonRecommendation(
                id=row.id,
                display_name=row.nombre_visible,
                avatar_url=row.ruta_avatar,
                shared_interests=shared.get(str(row.id), []),
            )
            for row in page
        ]
        avatar_urls = await get_storage_client().resolve_avatar_urls(
            [item.avatar_url for item in items]
        )
        items = [
            item.model_copy(update={"avatar_url": avatar_urls.get(item.avatar_url or "")})
            for item in items
        ]
        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = encode_cursor(
                CursorPayload(
                    scope=_PEOPLE_SCOPE,
                    seed=seed,
                    after_count=int(last.coincidencias),
                    after_hash=str(last.ord_hash),
                    after_id=str(last.id),
                )
            )
        return PeopleRecommendationList(items=items, next_cursor=next_cursor)

    async def list_groups(
        self,
        actor_id: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> DiscoverableGroupList:
        """Recomendaciones de grupos descubribles por intereses (§16.5)."""
        actor = UUID(actor_id)
        page_size = _normalize_limit(limit)
        async with actor_transaction(actor) as session:
            if not await _actor_has_interests(session, actor):
                return DiscoverableGroupList(items=[], next_cursor=None)

            if cursor:
                payload = decode_cursor(cursor, scope=_GROUPS_SCOPE)
                seed = payload.seed
                after_count: int | None = payload.after_count
                after_hash: str | None = payload.after_hash
                after_id: str | None = payload.after_id
            else:
                seed = secrets.token_hex(8)
                after_count = after_hash = after_id = None

            rows = (
                await session.execute(
                    _GROUPS_SQL,
                    {
                        "actor_id": actor,
                        "seed": seed,
                        "after_count": after_count,
                        "after_hash": after_hash,
                        "after_id": after_id,
                        "limit_plus_one": page_size + 1,
                    },
                )
            ).all()

            has_more = len(rows) > page_size
            page = rows[:page_size]
            items = await self._assemble_groups(session, actor, page)

        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = encode_cursor(
                CursorPayload(
                    scope=_GROUPS_SCOPE,
                    seed=seed,
                    after_count=int(last.coincidencias),
                    after_hash=str(last.ord_hash),
                    after_id=str(last.id),
                )
            )
        return DiscoverableGroupList(items=items, next_cursor=next_cursor)

    async def search_groups(
        self,
        actor_id: str,
        query: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> DiscoverableGroupList:
        """Búsqueda parcial por nombre; solo grupos descubribles (§16.5)."""
        actor = UUID(actor_id)
        page_size = _normalize_limit(limit)
        escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        if not escaped:
            return DiscoverableGroupList(items=[], next_cursor=None)

        after_name: str | None = None
        after_id: str | None = None
        if cursor:
            payload = decode_cursor(cursor, scope=_SEARCH_SCOPE)
            after_name = payload.after_hash
            after_id = payload.after_id

        async with actor_transaction(actor) as session:
            rows = (
                await session.execute(
                    _SEARCH_GROUPS_SQL,
                    {
                        "pattern": f"%{escaped}%",
                        "after_name": after_name,
                        "after_id": after_id,
                        "limit_plus_one": page_size + 1,
                    },
                )
            ).all()

            has_more = len(rows) > page_size
            page = rows[:page_size]
            items = await self._assemble_groups(session, actor, page)

        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = encode_cursor(
                CursorPayload(
                    scope=_SEARCH_SCOPE,
                    seed="search",
                    after_count=0,
                    after_hash=str(last.ord_name),
                    after_id=str(last.id),
                )
            )
        return DiscoverableGroupList(items=items, next_cursor=next_cursor)

    async def group_detail(self, actor_id: str, group_id: str) -> DiscoverableGroupSummary:
        """Detalle público de un grupo descubrible (§16.5)."""
        actor = UUID(actor_id)
        group = UUID(group_id)
        async with actor_transaction(actor) as session:
            row = (await session.execute(_GROUP_STATE_SQL, {"group_id": group})).first()
            if row is None:
                raise DomainError(
                    ErrorCode.GROUP_NOT_DISCOVERABLE,
                    "Ese grupo no está disponible para descubrir.",
                    status_code=404,
                )
            assembled = await self._assemble_groups(session, actor, [row])
        return assembled[0]

    async def _assemble_groups(
        self, session: AsyncSession, actor: UUID, rows: list[Any]
    ) -> list[DiscoverableGroupSummary]:
        """Construye los resúmenes de grupo con conteos y estado de solicitud."""
        if not rows:
            return []

        pending_group, memberships, cooldowns = await _request_state(session, actor)
        items: list[DiscoverableGroupSummary] = []
        for row in rows:
            group_id = row.id
            interests = [
                SharedInterest(id=interest.id, name=interest.nombre)
                for interest in (
                    await session.execute(_GROUP_INTERESTS_SQL, {"group_id": group_id})
                ).all()
            ]
            count = (await session.execute(_MEMBER_COUNT_SQL, {"group_id": group_id})).scalar()
            members_count = int(count or 0)
            available = max(_MAX_GROUP_MEMBERS - members_count, 0)
            is_full = members_count >= _MAX_GROUP_MEMBERS
            is_member = str(group_id) in memberships
            my_status = "pending" if pending_group == str(group_id) else None
            can_request = (
                not is_member
                and not is_full
                and pending_group is None
                and str(group_id) not in cooldowns
            )
            items.append(
                DiscoverableGroupSummary(
                    id=group_id,
                    name=row.nombre,
                    description=row.descripcion,
                    interests=interests,
                    members_count=members_count,
                    available_places=available,
                    is_full=is_full,
                    my_request_status=my_status,
                    can_request_to_join=can_request,
                )
            )
        return items

    async def is_presence_visible(self, actor_id: str, user_id: str) -> bool:
        """Indica si el actor puede ver la presencia de ese perfil (Q173).

        Solo perfiles públicos y verificados exponen su estado online; el
        propio actor lo ve por su canal `presence:user:<uid>`. La consulta
        corre bajo el contexto RLS del actor.
        """
        async with actor_transaction(UUID(actor_id)) as session:
            result = await session.execute(_PRESENCE_VISIBLE_SQL, {"user_id": UUID(user_id)})
            return bool(result.scalar())

    async def get_public_profile(self, actor_id: str, user_id: str) -> PublicProfile:
        """Perfil público de otro usuario (§5.5): sin correo ni fecha de nacimiento.

        Si `visibilidad_publica` está desactivada, se devuelven nombre, alias y
        fotografía, pero `interests` queda vacío (Q120, Q139).
        """
        actor = UUID(actor_id)
        target = UUID(user_id)
        async with actor_transaction(actor) as session:
            row = (await session.execute(_PUBLIC_PROFILE_SQL, {"user_id": target})).first()
            if row is None:
                raise NotFoundError("Ese perfil no existe.")
            interests: list[InterestTagDTO] = []
            if bool(row.visibilidad_publica):
                interests = [
                    InterestTagDTO(id=i.id, name=i.nombre, category=i.categoria)
                    for i in (
                        await session.execute(_PUBLIC_PROFILE_INTERESTS_SQL, {"user_id": target})
                    ).all()
                ]
        profile = PublicProfile(
            id=row.id,
            alias=row.alias,
            display_name=row.nombre_visible,
            avatar_url=row.ruta_avatar,
            age=int(row.edad) if row.edad is not None else None,
            gender=row.genero,
            is_public=bool(row.visibilidad_publica),
            interests=interests,
        )
        avatar_urls = await get_storage_client().resolve_avatar_urls([profile.avatar_url])
        return profile.model_copy(update={"avatar_url": avatar_urls.get(profile.avatar_url or "")})


@lru_cache
def get_discovery_repository() -> DiscoveryRepository:
    """Instancia única del repositorio por proceso."""
    return DiscoveryRepository()
