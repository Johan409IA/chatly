"""Crea y reconcilia los datos demo de Chatly sin resetear contraseñas.

Ejecutar desde la raíz con `uv run python scripts/seed_demo.py`. Para cuentas
nuevas se usa `DEMO_ACCOUNTS_PASSWORD` o se genera una contraseña persistida en
`scripts/.demo_credentials.txt`; las existentes nunca reciben una actualización.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import string
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from Chatly.backend.core.settings import Settings, get_settings
from Chatly.backend.database.session import (
    actor_transaction,
    dispose_engine,
    get_app_session_factory,
    get_session_factory,
)
from Chatly.backend.repositories.conversation_repository import (
    ConversationRepository,
    get_conversation_repository,
)
from Chatly.backend.repositories.interest_repository import get_interest_repository
from Chatly.backend.repositories.join_request_repository import (
    JoinRequestRepository,
    get_join_request_repository,
)
from Chatly.backend.repositories.message_repository import (
    MessageRepository,
    get_message_repository,
)
from Chatly.backend.repositories.poll_repository import PollRepository, get_poll_repository
from Chatly.backend.repositories.profile_repository import (
    ProfileRepository,
    get_profile_repository,
)
from Chatly.backend.schemas.auth import password_is_strong
from Chatly.backend.schemas.profile import ProfileUpdateRequest


class SeedError(RuntimeError):
    """Error accionable del seed, sin incluir credenciales en el mensaje."""


class AdminApiError(SeedError):
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"Supabase Auth Admin respondió HTTP {status_code}.")


@dataclass(frozen=True)
class DemoAccount:
    key: str
    email: str
    alias: str
    display_name: str
    birth_date: date
    gender: str
    interests: tuple[str, ...]
    is_public: bool = True


_ACCOUNTS = (
    DemoAccount(
        "luna",
        "chatly.demo.luna@example.com",
        "demo_luna",
        "Luna Demo",
        date(1992, 4, 12),
        "femenino",
        ("Programación", "IA", "Música"),
    ),
    DemoAccount(
        "mateo",
        "chatly.demo.mateo@example.com",
        "demo_mateo",
        "Mateo Demo",
        date(1990, 8, 3),
        "masculino",
        ("Programación", "IA", "Cine"),
    ),
    DemoAccount(
        "sol",
        "chatly.demo.sol@example.com",
        "demo_sol",
        "Sol Demo",
        date(1995, 1, 21),
        "femenino",
        ("Programación", "UI/UX", "Cine"),
    ),
    DemoAccount(
        "nico",
        "chatly.demo.nico@example.com",
        "demo_nico",
        "Nico Demo",
        date(1989, 11, 9),
        "masculino",
        ("Marketing", "Música", "Emprendimiento"),
    ),
    DemoAccount(
        "ines",
        "chatly.demo.ines@example.com",
        "demo_ines",
        "Inés Demo",
        date(1998, 6, 17),
        "femenino",
        (),
    ),
    DemoAccount(
        "leo",
        "chatly.demo.leo@example.com",
        "demo_leo",
        "Leo Demo",
        date(1993, 2, 28),
        "masculino",
        ("Marketing", "Ventas", "Fútbol"),
        is_public=False,
    ),
    DemoAccount(
        "ava",
        "chatly.demo.ava@example.com",
        "demo_ava",
        "Ava Demo",
        date(1997, 9, 4),
        "femenino",
        ("IA", "Desarrollo web", "Videojuegos"),
    ),
    DemoAccount(
        "rai",
        "chatly.demo.rai@example.com",
        "demo_rai",
        "Rai Demo",
        date(1991, 12, 5),
        "masculino",
        ("Música", "Diseño gráfico", "Fitness"),
    ),
    DemoAccount(
        "ben",
        "chatly.demo.ben@example.com",
        "demo_ben",
        "Ben Demo",
        date(1996, 3, 14),
        "masculino",
        ("Emprendimiento", "Marketing", "UI/UX"),
    ),
    DemoAccount(
        "zoe",
        "chatly.demo.zoe@example.com",
        "demo_zoe",
        "Zoe Demo",
        date(1994, 7, 30),
        "femenino",
        ("Cine", "Videojuegos", "Fútbol"),
    ),
)
_ACCOUNT_BY_KEY = {account.key: account for account in _ACCOUNTS}

# Cuenta dedicada de administración (Iteración 10): rol de plataforma, no
# chatea. La contraseña llega por entorno para no committear credenciales.
_ADMIN_EMAIL = "g27420716@gmail.com"
_ADMIN_ALIAS = "chatly_admin"
_ADMIN_DISPLAY_NAME = "Administración"
_ADMIN_BIRTH_DATE = date(1990, 1, 1)
_ADMIN_PASSWORD_ENV = "ADMIN_ACCOUNT_PASSWORD"

_GROUP_FULL_NAME = "Chatly Demo Completo"
_GROUP_DISCOVERABLE_NAME = "Chatly Demo Comunidad"
_GROUP_PRIVATE_NAME = "Chatly Demo Privado"
_GROUP_DESCRIPTION = "Un grupo de muestra para descubrir intereses y conversar."
_GROUP_INTEREST_NAMES = ("Programación", "IA", "Cine")
_CREDENTIALS_PATH = Path(__file__).resolve().parent / ".demo_credentials.txt"

_OPEN_POLL_QUESTION = "¿Qué actividad hacemos el viernes?"
_OPEN_POLL_OPTIONS = ("Café y charla", "Noche de juegos", "Paseo al aire libre")
_CLOSED_POLL_QUESTION = "¿Qué tema abrimos en la próxima reunión?"
_CLOSED_POLL_OPTIONS = ("Diseño", "Tecnología", "Emprendimiento")


def _account(key: str) -> DemoAccount:
    return _ACCOUNT_BY_KEY[key]


def _stable_message_id(actor_id: str, logical_key: str) -> UUID:
    """UUID estable por autor y mensaje lógico, no por intento de ejecución."""
    return uuid5(NAMESPACE_URL, f"chatly-demo:v1:{actor_id}:{logical_key}")


def _user_id(user: Mapping[str, Any]) -> str:
    value = user.get("id")
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise SeedError("Supabase Auth devolvió un usuario sin ID UUID válido.") from exc


def _confirmed(user: Mapping[str, Any]) -> bool:
    return bool(user.get("email_confirmed_at"))


class SupabaseAdminClient:
    """Cliente HTTP limitado a Auth Admin; la service-role key nunca se imprime."""

    def __init__(self, base_url: str, service_role_key: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=f"{base_url.rstrip('/')}/auth/v1/",
            headers={
                "apikey": service_role_key,
                "Authorization": f"Bearer {service_role_key}",
                "User-Agent": "chatly-demo-seed/1.0",
            },
            timeout=httpx.Timeout(20.0),
            follow_redirects=False,
        )

    async def __aenter__(self) -> SupabaseAdminClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, int] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, params=params, json=payload)
        except httpx.HTTPError as exc:
            raise SeedError("No se pudo conectar con Supabase Auth Admin.") from exc
        if not response.is_success:
            raise AdminApiError(response.status_code)
        if not response.content:
            return {}
        try:
            body = response.json()
        except ValueError as exc:
            raise SeedError("Supabase Auth Admin devolvió una respuesta no JSON.") from exc
        if not isinstance(body, dict):
            raise SeedError("Supabase Auth Admin devolvió una respuesta inesperada.")
        return body

    async def list_users(self) -> list[dict[str, Any]]:
        users: list[dict[str, Any]] = []
        page = 1
        per_page = 100
        while True:
            body = await self._request(
                "GET",
                "admin/users",
                params={"page": page, "per_page": per_page},
            )
            page_users = body.get("users")
            if not isinstance(page_users, list) or any(
                not isinstance(user, dict) for user in page_users
            ):
                raise SeedError(
                    "La lista de usuarios de Supabase Auth no tiene el formato esperado."
                )
            users.extend(page_users)
            if len(page_users) < per_page:
                return users
            page += 1

    async def create_confirmed_user(self, email: str, password: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "admin/users",
            payload={"email": email, "password": password, "email_confirm": True},
        )

    async def confirm_user_email(self, user_id: str) -> None:
        await self._request(
            "PUT",
            f"admin/users/{user_id}",
            payload={"email_confirm": True},
        )


def _index_users(users: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for user in users:
        email = str(user.get("email") or "").strip().lower()
        if email:
            indexed[email] = user
    return indexed


def _generate_demo_password() -> str:
    symbols = "!@#$%^&*()-_=+"
    alphabet = string.ascii_letters + string.digits + symbols
    characters = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(symbols),
        *(secrets.choice(alphabet) for _ in range(29)),
    ]
    secrets.SystemRandom().shuffle(characters)
    return "".join(characters)


def _read_stored_demo_password() -> str:
    if _CREDENTIALS_PATH.is_symlink():
        raise SeedError("El archivo de credenciales demo no puede ser un enlace simbólico.")
    try:
        password = _CREDENTIALS_PATH.read_text(encoding="utf-8").rstrip("\r\n")
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise SeedError("No se pudo leer el archivo de credenciales demo.") from exc
    if not password or "\n" in password or "\r" in password:
        raise SeedError("El archivo de credenciales demo está vacío o tiene formato inválido.")
    if not password_is_strong(password):
        raise SeedError("La contraseña almacenada para las cuentas demo no cumple los requisitos.")
    if os.name != "nt" and _CREDENTIALS_PATH.stat().st_mode & 0o077:
        raise SeedError("Restringe los permisos del archivo de credenciales demo a su propietario.")
    return password


def _store_generated_demo_password(password: str) -> str:
    try:
        descriptor = os.open(
            _CREDENTIALS_PATH,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        return _read_stored_demo_password()
    except OSError as exc:
        raise SeedError("No se pudo crear el archivo de credenciales demo.") from exc

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as credentials:
            credentials.write(f"{password}\n")
            credentials.flush()
            os.fsync(credentials.fileno())
    except OSError as exc:
        try:
            _CREDENTIALS_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        raise SeedError("No se pudo guardar la contraseña aleatoria de las cuentas demo.") from exc
    return password


def _demo_password_for_new_accounts() -> str:
    configured = os.getenv("DEMO_ACCOUNTS_PASSWORD")
    if configured:
        if not password_is_strong(configured):
            raise SeedError(
                "DEMO_ACCOUNTS_PASSWORD debe tener 8+ caracteres, mayúscula, minúscula y símbolo."
            )
        return configured

    try:
        return _read_stored_demo_password()
    except FileNotFoundError:
        return _store_generated_demo_password(_generate_demo_password())


async def _ensure_auth_users(
    admin: SupabaseAdminClient,
) -> dict[str, dict[str, Any]]:
    indexed = _index_users(await admin.list_users())
    missing = [account for account in _ACCOUNTS if account.email not in indexed]
    password = _demo_password_for_new_accounts() if missing else None

    for account in missing:
        assert password is not None
        try:
            body = await admin.create_confirmed_user(account.email, password)
        except AdminApiError as exc:
            if exc.status_code not in (400, 409, 422):
                raise
            indexed = _index_users(await admin.list_users())
            if account.email not in indexed:
                raise
            continue

        created_payload = body.get("user", body)
        if not isinstance(created_payload, dict):
            raise SeedError(
                "Supabase Auth Admin devolvió un usuario creado con formato inesperado."
            )
        created: dict[str, Any] = created_payload
        user_id = _user_id(created)
        indexed[account.email] = {
            **created,
            "id": user_id,
            "email": account.email,
            "email_confirmed_at": created.get("email_confirmed_at") or "created-confirmed",
        }

    return indexed


async def _actor_rows(
    actor_id: str,
    statement: str,
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    async with actor_transaction(UUID(actor_id)) as session:
        result = await session.execute(text(statement), dict(params))
        return [dict(row) for row in result.mappings().all()]


async def _ensure_profiles(
    admin: SupabaseAdminClient,
    auth_users: dict[str, dict[str, Any]],
    repository: ProfileRepository,
) -> dict[str, str]:
    catalog = await get_interest_repository().list_catalog()
    interest_ids = {
        interest.name.strip().casefold(): interest.id
        for category in catalog
        for interest in category.interests
    }
    missing_interests = sorted(
        {
            name
            for account in _ACCOUNTS
            for name in account.interests
            if name.casefold() not in interest_ids
        }
    )
    missing_group_interests = [
        name for name in _GROUP_INTEREST_NAMES if name.casefold() not in interest_ids
    ]
    if missing_interests or missing_group_interests:
        missing = sorted(set(missing_interests + missing_group_interests))
        raise SeedError(
            f"El catálogo activo no contiene estos intereses demo: {', '.join(missing)}."
        )

    ids: dict[str, str] = {}
    for account in _ACCOUNTS:
        auth_user = auth_users[account.email]
        user_id = _user_id(auth_user)
        ids[account.key] = user_id
        selected = [interest_ids[name.casefold()] for name in account.interests]
        existing = await repository.get_profile(user_id)

        if existing is None:
            if await repository.alias_exists(account.alias):
                raise SeedError(
                    f"El alias demo {account.alias!r} ya pertenece a otro perfil; no se modificó."
                )
            await repository.create_profile(
                user_id=user_id,
                alias=account.alias,
                display_name=account.display_name,
                birth_date=account.birth_date,
                gender=account.gender,
                email=account.email,
                interest_ids=selected,
            )
        elif existing.alias != account.alias or existing.display_name != account.display_name:
            raise SeedError(
                f"El perfil de {account.email} no coincide con la identidad demo esperada; "
                "no se sobrescribió."
            )

        profile = await repository.get_me(user_id, email=account.email)
        if profile is None:
            raise SeedError(
                f"No se pudo leer el perfil demo de {account.email} después de crearlo."
            )
        if profile.birth_date != account.birth_date or profile.gender != account.gender:
            raise SeedError(
                f"Los datos demográficos del perfil de {account.email} difieren del seed; "
                "no se sobrescribieron."
            )

        # Auth puede estar confirmado desde antes de crear el perfil. Reconfirmar
        # aquí dispara trg_auth_users_correo_verificado cuando la fila ya existe.
        if not _confirmed(auth_user) or not profile.email_verified:
            await admin.confirm_user_email(user_id)
            auth_user["email_confirmed_at"] = "confirmed-after-profile"
            profile = await repository.get_me(user_id, email=account.email)
            if profile is None or not profile.email_verified:
                raise SeedError(
                    f"El trigger de confirmación no verificó el perfil de {account.email}."
                )

        await repository.replace_interests(user_id, selected)
        if profile.is_public != account.is_public:
            await repository.update_me(
                user_id,
                ProfileUpdateRequest(is_public=account.is_public),
            )

    return ids


async def _ensure_admin_account(
    admin: SupabaseAdminClient,
    repository: ProfileRepository,
) -> str:
    """Crea o reconcilia la cuenta dedicada de administración (Iteración 10).

    La cuenta nace ya confirmada (`email_confirm: true`): no necesita recibir
    el correo de verificación. Su perfil lleva `rol='admin'`; el rol vive en
    `perfiles` y solo este seed lo escribe. La contraseña se toma de
    `ADMIN_ACCOUNT_PASSWORD` únicamente cuando la cuenta no existe todavía.
    """
    indexed = _index_users(await admin.list_users())
    auth_user = indexed.get(_ADMIN_EMAIL)
    password = os.getenv(_ADMIN_PASSWORD_ENV, "").strip()

    if auth_user is None:
        if not password:
            raise SeedError(
                "La cuenta admin no existe: define ADMIN_ACCOUNT_PASSWORD en el"
                " entorno para crearla (no se commitea en el repositorio)."
            )
        if not password_is_strong(password):
            raise SeedError("La contraseña de ADMIN_ACCOUNT_PASSWORD no cumple la política.")
        body = await admin.create_confirmed_user(_ADMIN_EMAIL, password)
        created_payload = body.get("user", body)
        if not isinstance(created_payload, dict):
            raise SeedError("Supabase Auth Admin devolvió un formato inesperado para el admin.")
        created: dict[str, Any] = created_payload
        user_id = _user_id(created)
        auth_user = {
            **created,
            "id": user_id,
            "email": _ADMIN_EMAIL,
            "email_confirmed_at": created.get("email_confirmed_at") or "created-confirmed",
        }

    assert auth_user is not None
    user_id = _user_id(auth_user)
    profile = await repository.get_profile(user_id)
    if profile is None:
        if await repository.alias_exists(_ADMIN_ALIAS):
            raise SeedError(
                f"El alias {_ADMIN_ALIAS!r} ya pertenece a otro perfil; no se modificó."
            )
        await repository.create_profile(
            user_id=user_id,
            alias=_ADMIN_ALIAS,
            display_name=_ADMIN_DISPLAY_NAME,
            birth_date=_ADMIN_BIRTH_DATE,
            gender="masculino",
            email=_ADMIN_EMAIL,
            interest_ids=[],
        )
    elif profile.alias != _ADMIN_ALIAS:
        raise SeedError(
            f"El perfil de {_ADMIN_EMAIL} no coincide con la identidad admin esperada; "
            "no se sobrescribió."
        )

    me = await repository.get_me(user_id, email=_ADMIN_EMAIL)
    if me is None:
        raise SeedError("No se pudo leer el perfil del admin después de crearlo.")
    if not _confirmed(auth_user) or not me.email_verified:
        await admin.confirm_user_email(user_id)
        me = await repository.get_me(user_id, email=_ADMIN_EMAIL)
        if me is None or not me.email_verified:
            raise SeedError("El trigger de confirmación no verificó el perfil del admin.")

    await _actor_rows(
        user_id,
        "update public.perfiles set rol = 'admin' where id = :id and rol <> 'admin' returning id",
        {"id": user_id},
    )
    return user_id


async def _find_group(
    actor_id: str,
    name: str,
) -> UUID | None:
    rows = await _actor_rows(
        actor_id,
        """
        select id
        from public.conversaciones
        where tipo = 'group'
          and creado_por = :actor_id
          and nombre = :name
          and eliminado_en is null
        order by creado_en, id
        """,
        {"actor_id": actor_id, "name": name},
    )
    if len(rows) > 1:
        raise SeedError(f"Hay más de un grupo demo con el nombre {name!r}; no se eligió uno.")
    return UUID(str(rows[0]["id"])) if rows else None


async def _ensure_group(
    repository: ConversationRepository,
    join_repository: JoinRequestRepository,
    actor_id: str,
    name: str,
    member_ids: list[str],
    accepted_member_ids: set[str] | None = None,
) -> UUID:
    desired = {actor_id, *member_ids}
    accepted_candidates = accepted_member_ids or set()
    if desired & accepted_candidates:
        raise SeedError("La membresía aceptada conocida no puede duplicar un miembro inicial.")
    known_accepted_members: set[str] = set()
    conversation_id = await _find_group(actor_id, name)
    if conversation_id is None:
        for user_id in desired:
            pending = await join_repository.my_pending_request(user_id)
            if pending is not None:
                raise SeedError(
                    "No se crea el grupo demo porque uno de sus futuros miembros ya tiene "
                    "una solicitud pendiente ajena."
                )
        detail = await repository.create_group(actor_id, name, member_ids)
        conversation_id = UUID(str(detail.id))
    else:
        detail = await repository.get_conversation(actor_id, str(conversation_id))
        if detail.type != "group":
            raise SeedError(f"La clave natural {name!r} no apunta a un grupo.")
        active = {str(member.user.id) for member in detail.members if member.active}
        for user_id in accepted_candidates:
            requests = await _join_request_rows(join_repository, user_id, conversation_id)
            accepted = [
                row
                for row in requests
                if row["estado"] == "accepted" and row["motivo_resolucion"] == "accepted_by_admin"
            ]
            if len(accepted) > 1:
                raise SeedError("La membresía aceptada conocida tiene solicitudes duplicadas.")
            if accepted:
                known_accepted_members.add(user_id)
            elif user_id in active:
                raise SeedError(
                    "El grupo demo contiene una membresía adicional sin solicitud aceptada "
                    "conocida."
                )

        unexpected = active - desired - known_accepted_members
        if unexpected:
            raise SeedError(
                f"El grupo demo {name!r} tiene integrantes ajenos al conjunto esperado; "
                "no se retiró a nadie."
            )
        for user_id in sorted(desired - active):
            pending = await join_repository.my_pending_request(user_id)
            if pending is not None:
                raise SeedError(
                    "No se completa el grupo demo porque un integrante pendiente podría "
                    "tener solicitudes de otros grupos."
                )
            await repository.add_member(actor_id, str(conversation_id), user_id)

    detail = await repository.get_conversation(actor_id, str(conversation_id))
    active = {str(member.user.id) for member in detail.members if member.active}
    expected_members = desired | known_accepted_members
    if active != expected_members:
        raise SeedError(f"No se pudo reconciliar la membresía de {name!r}.")
    return conversation_id


async def _ensure_discoverable_group(
    repository: ConversationRepository,
    actor_id: str,
    conversation_id: UUID,
    interest_ids: list[str],
) -> None:
    detail = await repository.get_conversation(actor_id, str(conversation_id))
    current_ids = {str(interest.id) for interest in detail.interests}
    if (
        detail.is_discoverable
        and detail.description == _GROUP_DESCRIPTION
        and current_ids == set(interest_ids)
    ):
        return
    await repository.set_discoverability(
        actor_id,
        str(conversation_id),
        is_discoverable=True,
        description=_GROUP_DESCRIPTION,
        interest_ids=interest_ids,
    )


async def _ensure_text_message(
    repository: MessageRepository,
    *,
    actor_id: str,
    conversation_id: UUID,
    logical_key: str,
    content: str,
    reply_to_message_id: UUID | None = None,
) -> Any:
    result = await repository.send_message(
        actor_id,
        str(conversation_id),
        content,
        _stable_message_id(actor_id, logical_key),
        reply_to_message_id=reply_to_message_id,
    )
    message = result.message
    if (
        message.conversation_id != conversation_id
        or message.type != "text"
        or message.deleted
        or message.content != content
    ):
        raise SeedError(f"El mensaje demo {logical_key!r} ya existe con contenido distinto.")
    reply_id = message.reply_to.id if message.reply_to is not None else None
    if reply_id != reply_to_message_id:
        raise SeedError(f"El reply demo {logical_key!r} apunta a otro mensaje.")
    return message


async def _ensure_edited_message(
    repository: MessageRepository,
    *,
    actor_id: str,
    conversation_id: UUID,
) -> Any:
    logical_key = "group:edited:v1"
    original = "La reunión será el jueves."
    edited = "La reunión será el viernes."
    result = await repository.send_message(
        actor_id,
        str(conversation_id),
        original,
        _stable_message_id(actor_id, logical_key),
    )
    message = result.message
    if message.conversation_id != conversation_id or message.type != "text" or message.deleted:
        raise SeedError("El mensaje de demostración que se edita no es el esperado.")
    if message.content == original:
        message = await repository.edit_message(actor_id, str(message.id), edited)
    elif message.content != edited:
        raise SeedError(
            "El mensaje de demostración editado tiene contenido externo; no se creó otra versión."
        )
    if message.content != edited:
        raise SeedError("No se pudo verificar la edición del mensaje demo.")
    return message


async def _ensure_deleted_message(
    repository: MessageRepository,
    *,
    actor_id: str,
    conversation_id: UUID,
) -> Any:
    logical_key = "group:deleted:v1"
    original = "Este mensaje se eliminará de forma lógica."
    client_message_id = _stable_message_id(actor_id, logical_key)
    result = await repository.send_message(
        actor_id,
        str(conversation_id),
        original,
        client_message_id,
    )
    message = result.message
    if message.conversation_id != conversation_id or message.type != "text":
        raise SeedError("El mensaje demo para borrado ya existe en otra conversación.")
    if not message.deleted:
        if message.content != original:
            raise SeedError("El mensaje demo para borrado tiene contenido distinto; no se alteró.")
        await repository.delete_message(actor_id, str(message.id))
        result = await repository.send_message(
            actor_id,
            str(conversation_id),
            original,
            client_message_id,
        )
        message = result.message
    if not message.deleted:
        raise SeedError("No se pudo verificar el borrado lógico del mensaje demo.")
    return message


async def _ensure_reaction(
    repository: MessageRepository,
    *,
    actor_id: str,
    message_id: UUID,
    emoji: str,
) -> None:
    rows = await _actor_rows(
        actor_id,
        """
        select emoji
        from public.reacciones_mensaje
        where mensaje_id = :message_id
          and usuario_id = :actor_id
          and eliminado_en is null
        """,
        {"message_id": message_id, "actor_id": actor_id},
    )
    if len(rows) > 1:
        raise SeedError("Hay más de una reacción activa para el mismo usuario y mensaje.")
    if rows and rows[0]["emoji"] == emoji:
        return
    await repository.set_reaction(actor_id, str(message_id), emoji)


async def _find_poll(
    actor_id: str,
    conversation_id: UUID,
    question: str,
) -> dict[str, Any] | None:
    rows = await _actor_rows(
        actor_id,
        """
        select e.id, e.estado, e.pregunta,
               e.eliminado_en as poll_deleted,
               m.eliminado_en as message_deleted
        from public.encuestas e
        join public.mensajes m on m.id = e.mensaje_id
        where e.conversacion_id = :conversation_id
          and e.creada_por = :actor_id
          and e.pregunta = :question
        order by e.creado_en, e.id
        """,
        {
            "conversation_id": conversation_id,
            "actor_id": actor_id,
            "question": question,
        },
    )
    if len(rows) > 1:
        raise SeedError(f"La encuesta demo {question!r} no tiene una clave natural única.")
    return rows[0] if rows else None


async def _ensure_poll(
    repository: PollRepository,
    *,
    actor_id: str,
    conversation_id: UUID,
    question: str,
    options: tuple[str, ...],
) -> Any:
    row = await _find_poll(actor_id, conversation_id, question)
    if row is None:
        created = await repository.create_poll(
            actor_id,
            str(conversation_id),
            question,
            list(options),
        )
        return created.poll
    if row["poll_deleted"] is not None or row["message_deleted"] is not None:
        raise SeedError(f"La encuesta demo {question!r} está eliminada; no se recreó.")
    poll = await repository.get_poll(actor_id, str(row["id"]))
    if poll.question != question or tuple(option.text for option in poll.options) != options:
        raise SeedError(f"La encuesta demo {question!r} tiene opciones distintas; no se alteró.")
    return poll


async def _seed_polls(
    repository: PollRepository,
    *,
    actor_ids: dict[str, str],
    conversation_id: UUID,
) -> None:
    owner_id = actor_ids["luna"]
    open_poll = await _ensure_poll(
        repository,
        actor_id=owner_id,
        conversation_id=conversation_id,
        question=_OPEN_POLL_QUESTION,
        options=_OPEN_POLL_OPTIONS,
    )
    if open_poll.status != "open":
        raise SeedError("La encuesta que debe permanecer abierta ya está cerrada.")
    option_ids = {option.text: str(option.id) for option in open_poll.options}
    if set(option_ids) != set(_OPEN_POLL_OPTIONS):
        raise SeedError("La encuesta abierta no tiene las opciones demo esperadas.")
    votes = {
        "mateo": "Café y charla",
        "sol": "Noche de juegos",
        "nico": "Paseo al aire libre",
    }
    for voter_key, option_text in votes.items():
        voter_id = actor_ids[voter_key]
        current = await repository.get_poll(voter_id, str(open_poll.id))
        expected_option_id = UUID(option_ids[option_text])
        if current.my_option_id != expected_option_id:
            await repository.vote_poll(voter_id, str(open_poll.id), option_ids[option_text])

    closed_poll = await _ensure_poll(
        repository,
        actor_id=owner_id,
        conversation_id=conversation_id,
        question=_CLOSED_POLL_QUESTION,
        options=_CLOSED_POLL_OPTIONS,
    )
    if closed_poll.status == "open":
        await repository.close_poll(owner_id, str(closed_poll.id))
    elif closed_poll.status != "closed":
        raise SeedError("La encuesta demo tiene un estado desconocido.")


async def _join_request_rows(
    repository: JoinRequestRepository,
    requester_id: str,
    group_id: UUID,
) -> list[dict[str, Any]]:
    del repository  # La consulta solo completa los lookups históricos ausentes en el repo.
    return await _actor_rows(
        requester_id,
        """
        select id, estado, motivo_resolucion
        from public.solicitudes_union
        where solicitante_id = :requester_id
          and conversacion_id = :group_id
        order by creada_en, id
        """,
        {"requester_id": requester_id, "group_id": group_id},
    )


async def _expire_demo_requests(
    demo_requests: dict[UUID, tuple[str, UUID]],
) -> None:
    """Retrotrae y expira solo IDs demo; cualquier pendiente ajena aborta todo."""
    if not demo_requests:
        return
    expected_ids = set(demo_requests)
    async with get_session_factory()() as session:
        async with session.begin():
            await session.execute(
                text("lock table public.solicitudes_union in share row exclusive mode")
            )
            target_rows = (
                (
                    await session.execute(
                        text(
                            "select id, solicitante_id, conversacion_id, estado "
                            "from public.solicitudes_union "
                            "where id = any(cast(:ids as uuid[])) for update"
                        ),
                        {"ids": [str(request_id) for request_id in expected_ids]},
                    )
                )
                .mappings()
                .all()
            )
            if len(target_rows) != len(expected_ids):
                raise SeedError(
                    "No se encontraron todos los IDs demo antes de expirar solicitudes."
                )
            for row in target_rows:
                request_id = UUID(str(row["id"]))
                expected_requester, expected_group = demo_requests[request_id]
                if (
                    str(row["solicitante_id"]) != expected_requester
                    or UUID(str(row["conversacion_id"])) != expected_group
                    or row["estado"] != "pending"
                ):
                    raise SeedError(
                        "Un ID de expiración no corresponde a una solicitud demo pendiente."
                    )

            due_rows = (
                await session.execute(
                    text(
                        "select id from public.solicitudes_union "
                        "where estado = 'pending' and vence_en <= now() for update"
                    )
                )
            ).all()
            due_ids = {UUID(str(row[0])) for row in due_rows}
            unexpected = due_ids - expected_ids
            if unexpected:
                raise SeedError(
                    "Hay solicitudes pendientes vencidas fuera del seed; no se ejecutó "
                    "la expiración global."
                )

            for request_id in expected_ids:
                result = await session.execute(
                    text(
                        "update public.solicitudes_union "
                        "set creada_en = now() - interval '2 days', "
                        "    vence_en = now() - interval '1 day', "
                        "    actualizado_en = now() "
                        "where id = :id and estado = 'pending' "
                        "returning id"
                    ),
                    {"id": request_id},
                )
                if result.scalar_one_or_none() is None:
                    raise SeedError("No se pudo preparar la solicitud demo para expirar.")

            expected_count = len(expected_ids)
            expired_count = int(
                (
                    await session.execute(text("select app.expire_pending_join_requests()"))
                ).scalar_one()
            )
            if expired_count != expected_count:
                raise SeedError(
                    f"La expiración global afectaría {expired_count} filas; "
                    f"se esperaban exactamente {expected_count}. Se revirtió la transacción."
                )

            final_rows = (
                await session.execute(
                    text(
                        "select id, estado from public.solicitudes_union "
                        "where id = any(cast(:ids as uuid[]))"
                    ),
                    {"ids": [str(request_id) for request_id in expected_ids]},
                )
            ).all()
            final_states = {UUID(str(row[0])): row[1] for row in final_rows}
            if final_states != {request_id: "expired" for request_id in expected_ids}:
                raise SeedError("La función no dejó expirados exactamente los IDs demo esperados.")


async def _ensure_request_state(
    repository: JoinRequestRepository,
    *,
    requester_id: str,
    group_id: UUID,
    admin_id: str,
    desired_state: str,
) -> UUID:
    rows = await _join_request_rows(repository, requester_id, group_id)
    if desired_state == "pending":
        existing_pending = [row for row in rows if row["estado"] == "pending"]
        if len(existing_pending) > 1:
            raise SeedError("El solicitante demo tiene solicitudes pendientes duplicadas.")
        if existing_pending:
            pending = await repository.my_pending_request(requester_id)
            if pending is None or pending.group_id != group_id:
                raise SeedError("La solicitud pendiente demo no coincide con el lookup.")
            return UUID(str(existing_pending[0]["id"]))

    accepted_reasons = {"accepted_by_admin", "direct_add_same_group"}
    matches = [
        row
        for row in rows
        if (
            row["estado"] == desired_state
            and (
                desired_state == "accepted"
                and row["motivo_resolucion"] in accepted_reasons
                or desired_state == "rejected"
                and row["motivo_resolucion"] == "rejected_by_admin"
                or desired_state == "expired"
                and row["motivo_resolucion"] == "expired"
            )
        )
    ]
    if len(matches) > 1:
        raise SeedError(f"Hay solicitudes demo históricas duplicadas para estado {desired_state}.")
    if matches:
        return UUID(str(matches[0]["id"]))

    pending = await repository.my_pending_request(requester_id)
    if pending is not None and pending.group_id != group_id:
        raise SeedError(
            f"La cuenta demo {requester_id} ya tiene una solicitud pendiente a otro grupo."
        )
    if pending is None:
        pending = await repository.create(requester_id, str(group_id))

    request_id = UUID(str(pending.id))
    if desired_state == "pending":
        return request_id
    if desired_state == "accepted":
        result = await repository.accept(admin_id, str(group_id), str(request_id))
        if result.request.status != "accepted" or result.membership is None:
            raise SeedError("La solicitud que debía aceptarse no creó la membresía esperada.")
    elif desired_state == "rejected":
        result = await repository.reject(admin_id, str(group_id), str(request_id))
        if result.status != "rejected":
            raise SeedError("La solicitud que debía rechazarse no quedó rechazada.")
    elif desired_state == "expired":
        await _expire_demo_requests({request_id: (requester_id, group_id)})
    else:
        raise SeedError(f"Estado de solicitud demo no soportado: {desired_state}.")
    return request_id


async def _seed_requests(
    repository: JoinRequestRepository,
    conversation_repository: ConversationRepository,
    *,
    actor_ids: dict[str, str],
    discoverable_group_id: UUID,
) -> None:
    admin_id = actor_ids["luna"]
    scenarios = (
        ("nico", "accepted"),
        ("ines", "rejected"),
        ("leo", "expired"),
        ("ava", "pending"),
    )
    for requester_key, state in scenarios:
        await _ensure_request_state(
            repository,
            requester_id=actor_ids[requester_key],
            group_id=discoverable_group_id,
            admin_id=admin_id,
            desired_state=state,
        )

    detail = await conversation_repository.get_conversation(admin_id, str(discoverable_group_id))
    active_ids = {str(member.user.id) for member in detail.members if member.active}
    if actor_ids["nico"] not in active_ids:
        raise SeedError("El solicitante de la solicitud aceptada no figura como miembro activo.")
    pending = await repository.my_pending_request(actor_ids["ava"])
    if pending is None or pending.group_id != discoverable_group_id:
        raise SeedError("No quedó activa la solicitud pendiente demo esperada.")


async def _seed_messages(
    repository: MessageRepository,
    *,
    actor_ids: dict[str, str],
    direct_conversation_id: UUID,
    group_conversation_id: UUID,
) -> None:
    direct_first = await repository.send_direct_message(
        actor_ids["luna"],
        actor_ids["mateo"],
        "¡Hola! Este es el chat directo de demostración.",
        _stable_message_id(actor_ids["luna"], "direct:first:v1"),
    )
    direct_detail = await get_conversation_repository().get_conversation(
        actor_ids["luna"], str(direct_first.conversation_id)
    )
    direct_members = {str(member.user.id) for member in direct_detail.members if member.active}
    expected_direct_members = {actor_ids["luna"], actor_ids["mateo"]}
    if (
        direct_detail.type != "direct"
        or direct_members != expected_direct_members
        or direct_first.message.content != "¡Hola! Este es el chat directo de demostración."
    ):
        raise SeedError("El chat directo natural no coincide con el par y mensaje demo esperados.")
    if direct_conversation_id != direct_first.conversation_id:
        raise SeedError("El chat directo localizado no coincide con el envío idempotente.")

    await _ensure_text_message(
        repository,
        actor_id=actor_ids["mateo"],
        conversation_id=direct_conversation_id,
        logical_key="direct:reply:v1",
        content="¡Hola! Ya puedo responder desde aquí.",
        reply_to_message_id=direct_first.message.id,
    )

    welcome = await _ensure_text_message(
        repository,
        actor_id=actor_ids["luna"],
        conversation_id=group_conversation_id,
        logical_key="group:welcome:v1",
        content="¡Bienvenidos! Este grupo sirve para probar mensajes y reacciones.",
    )
    reply = await _ensure_text_message(
        repository,
        actor_id=actor_ids["mateo"],
        conversation_id=group_conversation_id,
        logical_key="group:reply:v1",
        content="Gracias, respondo a este mensaje para mostrar el hilo.",
        reply_to_message_id=welcome.id,
    )
    edited = await _ensure_edited_message(
        repository,
        actor_id=actor_ids["luna"],
        conversation_id=group_conversation_id,
    )
    deleted = await _ensure_deleted_message(
        repository,
        actor_id=actor_ids["sol"],
        conversation_id=group_conversation_id,
    )
    if deleted.id == reply.id or edited.id == welcome.id:
        raise SeedError("Las claves deterministas de mensajes demo colisionaron.")

    reactions = (
        ("luna", welcome.id, "👍"),
        ("mateo", welcome.id, "❤️"),
        ("sol", welcome.id, "😂"),
        ("nico", welcome.id, "😮"),
        ("luna", reply.id, "😢"),
        ("mateo", reply.id, "🙏"),
        ("sol", reply.id, "✅"),
    )
    for actor_key, message_id, emoji in reactions:
        await _ensure_reaction(
            repository,
            actor_id=actor_ids[actor_key],
            message_id=message_id,
            emoji=emoji,
        )


async def _seed_direct_conversation(
    repository: ConversationRepository,
    message_repository: MessageRepository,
    *,
    actor_ids: dict[str, str],
) -> UUID:
    response = await repository.get_or_preview_direct(actor_ids["luna"], actor_ids["mateo"])
    if response.conversation_id is not None:
        return UUID(str(response.conversation_id))

    # El primer mensaje crea el directo; get_or_preview_direct no persiste.
    result = await message_repository.send_direct_message(
        actor_ids["luna"],
        actor_ids["mateo"],
        "¡Hola! Este es el chat directo de demostración.",
        _stable_message_id(actor_ids["luna"], "direct:first:v1"),
    )
    return UUID(str(result.conversation_id))


async def _verify_runtime_database() -> None:
    try:
        async with get_app_session_factory()() as session:
            result = await session.execute(
                text("select current_user, rolbypassrls from pg_roles where rolname = current_user")
            )
            row = result.first()
    except SQLAlchemyError as exc:
        raise SeedError("No se pudo verificar el rol efectivo de la base de runtime.") from exc

    if row is None or row[0] != "chatly_app" or row[1] is not False:
        raise SeedError("El seed requiere que el runtime conecte como chatly_app sin BYPASSRLS.")


def _service_role_key(settings: Settings) -> str:
    configured: object = getattr(settings, "supabase_service_role_key", None)
    if configured is None:
        configured = getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", None)
    if isinstance(configured, SecretStr):
        service_role_key = configured.get_secret_value()
    elif isinstance(configured, str):
        service_role_key = configured
    else:
        service_role_key = ""

    if not service_role_key.strip():
        service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not service_role_key.strip():
        raise SeedError("Define SUPABASE_SERVICE_ROLE_KEY solo en el entorno backend del seed.")
    return service_role_key.strip()


async def _run_seed(admin: SupabaseAdminClient) -> None:
    settings = get_settings()
    app_database_url = settings.app_database_url or settings.test_database_url
    if not app_database_url or app_database_url == settings.database_url:
        raise SeedError(
            "Configura APP_DATABASE_URL (rol de aplicación sin BYPASSRLS) antes del seed; "
            "no se usará DATABASE_URL para las operaciones de repositorio."
        )

    await _verify_runtime_database()
    auth_users = await _ensure_auth_users(admin)
    profile_repository = get_profile_repository()
    actor_ids = await _ensure_profiles(admin, auth_users, profile_repository)
    await _ensure_admin_account(admin, profile_repository)

    conversation_repository = get_conversation_repository()
    join_repository = get_join_request_repository()
    message_repository = get_message_repository()
    poll_repository = get_poll_repository()

    all_ids = [actor_ids[account.key] for account in _ACCOUNTS]
    full_group_id = await _ensure_group(
        conversation_repository,
        join_repository,
        actor_ids["luna"],
        _GROUP_FULL_NAME,
        [user_id for user_id in all_ids if user_id != actor_ids["luna"]],
    )
    discoverable_group_id = await _ensure_group(
        conversation_repository,
        join_repository,
        actor_ids["luna"],
        _GROUP_DISCOVERABLE_NAME,
        [actor_ids["mateo"], actor_ids["sol"]],
        accepted_member_ids={actor_ids["nico"]},
    )
    private_group_id = await _ensure_group(
        conversation_repository,
        join_repository,
        actor_ids["mateo"],
        _GROUP_PRIVATE_NAME,
        [actor_ids["luna"], actor_ids["sol"]],
    )

    catalog = await get_interest_repository().list_catalog()
    catalog_ids = {
        interest.name.strip().casefold(): str(interest.id)
        for category in catalog
        for interest in category.interests
    }
    group_interest_ids = [catalog_ids[name.casefold()] for name in _GROUP_INTEREST_NAMES]
    await _ensure_discoverable_group(
        conversation_repository,
        actor_ids["luna"],
        discoverable_group_id,
        group_interest_ids,
    )
    private_detail = await conversation_repository.get_conversation(
        actor_ids["mateo"], str(private_group_id)
    )
    full_detail = await conversation_repository.get_conversation(
        actor_ids["luna"], str(full_group_id)
    )
    if private_detail.is_discoverable or full_detail.is_discoverable:
        raise SeedError("Los grupos privado y completo deben permanecer fuera de Descubrir.")
    if len([member for member in full_detail.members if member.active]) != 10:
        raise SeedError("El grupo completo no tiene exactamente diez miembros activos.")

    await _seed_requests(
        join_repository,
        conversation_repository,
        actor_ids=actor_ids,
        discoverable_group_id=discoverable_group_id,
    )

    direct_conversation_id = await _seed_direct_conversation(
        conversation_repository,
        message_repository,
        actor_ids=actor_ids,
    )
    await _seed_messages(
        message_repository,
        actor_ids=actor_ids,
        direct_conversation_id=direct_conversation_id,
        group_conversation_id=discoverable_group_id,
    )
    await _seed_polls(
        poll_repository,
        actor_ids=actor_ids,
        conversation_id=discoverable_group_id,
    )

    print(
        "Seed demo reconciliado: 10 perfiles verificados, directos y grupos, "
        "mensajes, encuestas y solicitudes, más la cuenta admin "
        f"({_ADMIN_EMAIL}, rol de plataforma, sin chats). "
        "Las contraseñas existentes no se modificaron."
    )


async def main() -> None:
    settings = get_settings()
    service_role_key = _service_role_key(settings)
    try:
        async with SupabaseAdminClient(settings.supabase_url, service_role_key) as admin:
            await _run_seed(admin)
    finally:
        await dispose_engine()


def cli() -> None:
    try:
        asyncio.run(main())
    except SeedError as exc:
        print(f"Error en seed_demo: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    cli()
