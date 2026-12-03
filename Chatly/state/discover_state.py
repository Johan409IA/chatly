"""Estado de la pantalla Descubrir: personas y grupos por intereses (Iteración 8).

Sigue el patrón de `profile_state.py`: `fetch_script` + `parse_response`, flags
de carga, 401 → `/login` y textos de error en español. Las recomendaciones se
recalculan al abrir o actualizar Descubrir (Q164), nunca mientras el usuario
edita sus intereses.

El estado online de las tarjetas llega por Presence: el bridge observa
`presence:user:<uid>` de terceros públicos y el backend empuja los cambios a
`apply_presence` (Q173). Las invalidaciones (`discover.*` de `RealtimeState`)
retiran tarjetas sin recargar toda la lista.
"""

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import reflex as rx

from Chatly.state.api_client import fetch_script, parse_response

_ERROR_TEXTS = {
    "rate_limited": "Has hecho demasiadas consultas. Espera un momento e inténtalo de nuevo.",
    "pending_join_request_exists": "Ya tienes una solicitud pendiente en otro grupo.",
    "join_request_cooldown": "Debes esperar 7 días para volver a solicitar este grupo.",
    "group_full": "El grupo ya está completo.",
    "group_not_discoverable": "Ese grupo ya no está disponible para descubrir.",
    "already_member": "Ya eres integrante de este grupo.",
}
_GENERIC_ERROR = "No se pudo cargar Descubrir. Inténtalo de nuevo."
_NETWORK_ERROR = "Sin conexión con el servidor. Revisa tu red e inténtalo de nuevo."
_SESSION_EXPIRED = "Tu sesión expiró. Inicia sesión de nuevo."


@dataclass(frozen=True)
class PersonCard:
    """Tarjeta de persona recomendada (§16.4): sin alias ni contador (Q119)."""

    id: str
    display_name: str
    initials: str
    avatar_url: str
    shared_interests: str  # nombres separados por «·» para la tarjeta


@dataclass(frozen=True)
class GroupCard:
    """Tarjeta de grupo descubrible (§16.5): sin integrantes ni mensajes (Q132)."""

    id: str
    name: str
    description: str
    interests: str
    members_count: int
    available_places: int
    is_full: bool
    can_request_to_join: bool
    my_request_status: str


@dataclass(frozen=True)
class GroupInterest:
    """Interés del grupo en la vista de información."""

    id: str
    name: str


def _initials(display_name: str) -> str:
    parts = [p for p in display_name.split() if p]
    if not parts:
        return "US"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


class DiscoverState(rx.State):
    """Pestañas Personas/Grupos, recomendaciones, búsqueda y solicitudes."""

    # ---------- Pestaña y datos ----------
    tab: str = "people"  # "people" | "groups"
    people: list[PersonCard] = []
    groups: list[GroupCard] = []
    online_ids: list[str] = []

    # ---------- Búsqueda manual de grupos (Q140) ----------
    group_query: str = ""
    is_search_mode: bool = False

    # ---------- Paginación (cursor firmado) ----------
    people_cursor: str = ""
    groups_cursor: str = ""
    has_more_people: bool = False
    has_more_groups: bool = False

    # ---------- Solicitud propia (Q159: una pendiente global) ----------
    my_request_group_id: str = ""
    my_request_status: str = ""

    # ---------- Detalle de grupo seleccionado ----------
    detail_group_id: str = ""
    detail_name: str = ""
    detail_description: str = ""
    detail_interests: list[GroupInterest] = []
    detail_members_count: int = 0
    detail_available_places: int = 0
    detail_is_full: bool = False
    detail_can_request: bool = False
    detail_my_status: str = ""

    # ---------- Estados de UI ----------
    is_loading: bool = False
    is_loading_more: bool = False
    is_sending_request: bool = False
    discover_error: str = ""
    discover_message: str = ""

    @rx.var
    def has_people(self) -> bool:
        return len(self.people) > 0

    @rx.var
    def has_groups(self) -> bool:
        return len(self.groups) > 0

    @rx.var
    def is_people_tab(self) -> bool:
        return self.tab == "people"

    @rx.var
    def has_pending_request(self) -> bool:
        return self.my_request_group_id != "" and self.my_request_status == "pending"

    @rx.var
    def has_detail(self) -> bool:
        return self.detail_group_id != ""

    # ------------------------------------------------------------------
    # Carga de recomendaciones (§16.4–§16.5)
    # ------------------------------------------------------------------

    @rx.event
    def set_tab(self, tab: str) -> list[rx.event.EventSpec]:
        """Cambia entre Personas y Grupos; cada pestaña mantiene su lista."""
        if tab not in ("people", "groups") or tab == self.tab:
            return []
        self.tab = tab
        self.discover_error = ""
        if not self.people and tab == "people":
            return DiscoverState.load_people()
        if not self.groups and tab == "groups":
            return DiscoverState.load_groups()
        return []

    @rx.event
    def apply_initial_tab(self) -> None:
        """Fija la pestaña inicial desde el query param (?tab=people|groups)."""
        tab = self.router.page.params.get("tab", "")
        if tab in ("people", "groups"):
            self.tab = tab

    @rx.event
    def load_people(self) -> list[rx.event.EventSpec]:
        """Primera página de personas recomendadas (renueva la semilla)."""
        self.is_loading = True
        self.discover_error = ""
        return rx.call_script(
            fetch_script("/api/discover/people?limit=20", request_id="people-0"),
            callback=DiscoverState.handle_people_result,
        )

    @rx.event
    def load_more_people(self) -> rx.event.EventSpec | None:
        """Carga otros 20 con el cursor firmado (Q148)."""
        if not self.has_more_people or self.is_loading_more or not self.people_cursor:
            return None
        self.is_loading_more = True
        return rx.call_script(
            fetch_script(
                "/api/discover/people?limit=20&cursor=" + quote(self.people_cursor, safe=""),
                request_id="people-more",
            ),
            callback=DiscoverState.handle_people_more_result,
        )

    @rx.event
    def load_groups(self) -> list[rx.event.EventSpec]:
        """Primera página de grupos recomendados (renueva la semilla)."""
        self.is_loading = True
        self.discover_error = ""
        return rx.call_script(
            fetch_script("/api/discover/groups?limit=20", request_id="groups-0"),
            callback=DiscoverState.handle_groups_result,
        )

    @rx.event
    def load_more_groups(self) -> rx.event.EventSpec | None:
        if not self.has_more_groups or self.is_loading_more or not self.groups_cursor:
            return None
        self.is_loading_more = True
        return rx.call_script(
            fetch_script(
                "/api/discover/groups?limit=20&cursor=" + quote(self.groups_cursor, safe=""),
                request_id="groups-more",
            ),
            callback=DiscoverState.handle_groups_more_result,
        )

    @rx.event
    def refresh(self) -> list[rx.event.EventSpec]:
        """Recalcula recomendaciones de la pestaña activa (Q164)."""
        if self.tab == "people":
            return DiscoverState.load_people()
        if self.is_search_mode and self.group_query.strip():
            return DiscoverState.search_groups()
        return DiscoverState.load_groups()

    @rx.event
    def handle_people_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        if request_id == "people-more":
            self.is_loading_more = False
        else:
            self.is_loading = False
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.discover_error = self._error_text(body, status)
            return []
        if request_id == "people-more":
            nuevos = self._parse_people(body)
            self.people = [*self.people, *nuevos]
        else:
            self.people = self._parse_people(body)
        self.people_cursor = str(body.get("next_cursor") or "")
        self.has_more_people = self.people_cursor != ""
        return [
            self._bridge_script("watchPresence(" + json.dumps([p.id for p in self.people]) + ")")
        ]

    @rx.event
    def handle_people_more_result(self, result: Any) -> list[rx.event.EventSpec]:
        return self.handle_people_result(result)

    @rx.event
    def handle_groups_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        if request_id == "groups-more":
            self.is_loading_more = False
        else:
            # Incluye «groups-search»: la búsqueda pinta el spinner con
            # `is_loading` y, si no se apaga aquí, nunca muestra resultados.
            self.is_loading = False
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.discover_error = self._error_text(body, status)
            return []
        if request_id == "groups-more":
            nuevos = self._parse_groups(body)
            self.groups = [*self.groups, *nuevos]
        else:
            # La primera página y la búsqueda reemplazan la lista: acumular
            # dejaría visibles las recomendaciones previas (p. ej. al buscar
            # un texto sin resultados).
            self.groups = self._parse_groups(body)
        self.groups_cursor = str(body.get("next_cursor") or "")
        self.has_more_groups = (
            self.groups_cursor != "" and request_id != "groups-search"
        )
        return []

    @rx.event
    def handle_groups_more_result(self, result: Any) -> list[rx.event.EventSpec]:
        return self.handle_groups_result(result)

    # ------------------------------------------------------------------
    # Búsqueda manual de grupos (§16.5, Q136, Q140)
    # ------------------------------------------------------------------

    @rx.event
    def set_group_query(self, value: str) -> rx.event.EventSpec | None:
        """Texto de búsqueda; desde 2 caracteres consulta el servidor."""
        self.group_query = value
        query = value.strip()
        if len(query) < 2:
            self.is_search_mode = False
            self.groups = []
            self.groups_cursor = ""
            self.has_more_groups = False
            return None
        self.is_search_mode = True
        self.is_loading = True
        return rx.call_script(
            fetch_script(
                "/api/discover/groups/search?q=" + quote(query, safe="") + "&limit=20",
                request_id="groups-search",
            ),
            callback=DiscoverState.handle_groups_result,
        )

    @rx.event
    def clear_search(self) -> list[rx.event.EventSpec]:
        """Vuelve a las recomendaciones de grupos."""
        self.is_search_mode = False
        self.group_query = ""
        return DiscoverState.load_groups()

    @rx.event
    def search_groups(self) -> list[rx.event.EventSpec]:
        query = self.group_query.strip()
        if len(query) < 2:
            return []
        self.is_loading = True
        return rx.call_script(
            fetch_script(
                "/api/discover/groups/search?q=" + quote(query, safe="") + "&limit=20",
                request_id="groups-search",
            ),
            callback=DiscoverState.handle_groups_result,
        )

    # ------------------------------------------------------------------
    # Solicitud propia y detalle de grupo (§16.7)
    # ------------------------------------------------------------------

    @rx.event
    def load_my_request(self) -> rx.event.EventSpec:
        """Consulta la solicitud pendiente propia (una global, Q159)."""
        return rx.call_script(
            fetch_script("/api/me/join-request", request_id="my-request"),
            callback=DiscoverState.handle_my_request_result,
        )

    @rx.event
    def handle_my_request_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        if status != 200 or not isinstance(body, dict) or body is None:
            self.my_request_group_id = ""
            self.my_request_status = ""
            return []
        group_id = str(body.get("group_id") or "")
        self.my_request_group_id = group_id
        self.my_request_status = str(body.get("status") or "")
        if group_id:
            self._apply_pending_flags(group_id)
        return []

    @rx.event
    def open_group_detail(self, group_id: str) -> rx.event.EventSpec | None:
        """Abre la vista de información antes de `Solicitar unirse` (§B)."""
        if not group_id:
            return None
        self.detail_group_id = ""
        self.detail_interests = []
        self.discover_message = ""
        return rx.call_script(
            fetch_script(f"/api/discover/groups/{quote(group_id, safe='')}"),
            callback=DiscoverState.handle_group_detail_result,
        )

    @rx.event
    def close_group_detail(self) -> None:
        self.detail_group_id = ""
        self.detail_name = ""

    @rx.event
    def handle_group_detail_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.discover_error = self._error_text(body, status)
            return []
        self.detail_group_id = str(body.get("id") or "")
        self.detail_name = str(body.get("name") or "")
        self.detail_description = str(body.get("description") or "")
        self.detail_members_count = int(body.get("members_count") or 0)
        self.detail_available_places = int(body.get("available_places") or 0)
        self.detail_is_full = bool(body.get("is_full"))
        self.detail_can_request = bool(body.get("can_request_to_join"))
        self.detail_my_status = str(body.get("my_request_status") or "")
        intereses = body.get("interests")
        self.detail_interests = [
            GroupInterest(id=str(i.get("id")), name=str(i.get("name")))
            for i in (intereses or [])
            if isinstance(i, dict) and i.get("id")
        ]
        return []

    @rx.event
    def create_join_request(self) -> list[rx.event.EventSpec] | rx.event.EventSpec | None:
        """Crea la solicitud para el grupo del detalle (§16.7)."""
        group_id = self.detail_group_id
        if not group_id or self.is_sending_request:
            return None
        self.is_sending_request = True
        self.discover_message = ""
        self.discover_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/discover/groups/{quote(group_id, safe='')}/join-requests",
                method="POST",
                request_id="create-request",
            ),
            callback=DiscoverState.handle_create_request_result,
        )

    @rx.event
    def handle_create_request_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_sending_request = False
        if status == 401:
            return rx.redirect("/login")
        if status != 201:
            self.discover_error = self._error_text(body, status)
            return []
        request = body.get("request") or {}
        self.my_request_group_id = str(request.get("group_id") or self.detail_group_id)
        self.my_request_status = str(request.get("status") or "pending")
        self.detail_my_status = self.my_request_status
        self.detail_can_request = False
        self.discover_message = "Solicitud enviada. El administrador la revisará."
        self._apply_pending_flags(self.my_request_group_id)
        return []

    def _apply_pending_flags(self, pending_group_id: str) -> None:
        """Con una pendiente global, deshabilita el botón en todas (Q159)."""
        self.groups = [
            GroupCard(
                id=g.id,
                name=g.name,
                description=g.description,
                interests=g.interests,
                members_count=g.members_count,
                available_places=g.available_places,
                is_full=g.is_full,
                can_request_to_join=(
                    g.can_request_to_join
                    and self.my_request_status != "pending"
                    and g.id != pending_group_id
                ),
                my_request_status="pending" if g.id == pending_group_id else g.my_request_status,
            )
            for g in self.groups
        ]

    # ------------------------------------------------------------------
    # Presencia de terceros (Q173) e invalidaciones (Iteración 6)
    # ------------------------------------------------------------------

    def apply_presence(self, user_id: str, online: bool) -> None:
        """Aplica el estado online reportado por el backend (solo servidor)."""
        if not user_id:
            return
        actuales = [uid for uid in self.online_ids if uid != user_id]
        if online:
            actuales.append(user_id)
        self.online_ids = actuales

    def apply_invalidations(self, people_ids: list[str], group_ids: list[str]) -> None:
        """Retira perfiles/grupos que Realtime marcó como invalidados (§6).

        `discover.person_hidden` y `discover.group_unpublished` no cambian el
        estado persistido del actor: solo indican que una tarjeta ya no debe
        mostrarse. Se eliminan localmente; el refresco recalcula la lista.
        """
        ocultos = set(people_ids)
        grupos = set(group_ids)
        if ocultos:
            self.people = [p for p in self.people if p.id not in ocultos]
        if grupos:
            self.groups = [g for g in self.groups if g.id not in grupos]
            if self.detail_group_id in grupos:
                self.detail_group_id = ""
                self.detail_name = ""

    # ------------------------------------------------------------------
    # Navegación a chat desde tarjeta de persona (§A, Q146)
    # ------------------------------------------------------------------

    @rx.event
    def open_person_chat(
        self, user_id: str, display_name: str, avatar_url: str
    ) -> list[rx.event.EventSpec]:
        """Abre el chat privado; la conversación se crea al primer mensaje."""
        from Chatly.state.conversation_state import ConversationState

        self.detail_group_id = ""
        return [
            ConversationState.select_user(user_id, "", display_name, avatar_url),
            rx.redirect("/conversations"),
        ]

    # ------------------------------------------------------------------
    # Ayudas
    # ------------------------------------------------------------------

    @staticmethod
    def _bridge_script(code: str) -> rx.event.EventSpec:
        """Invoca una función del bridge JS sin romper la UI si no cargó."""
        return rx.call_script(
            "(function(){try{if(window.ChatlyRealtime){window.ChatlyRealtime."
            + code
            + ";}}catch(e){}})()"
        )

    @staticmethod
    def _error_text(body: dict, status: int) -> str:
        if status == 0:
            return _NETWORK_ERROR
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                code = str(error.get("code") or "")
                if code in _ERROR_TEXTS:
                    return _ERROR_TEXTS[code]
                message = str(error.get("message") or "")
                if message:
                    return message
        if status == 401:
            return _SESSION_EXPIRED
        return _GENERIC_ERROR

    @staticmethod
    def _parse_people(body: dict) -> list[PersonCard]:
        items = body.get("items")
        if not isinstance(items, list):
            return []
        parsed: list[PersonCard] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            name = str(item.get("display_name") or "Usuario")
            intereses = [
                str(i.get("name"))
                for i in (item.get("shared_interests") or [])
                if isinstance(i, dict) and i.get("name")
            ]
            parsed.append(
                PersonCard(
                    id=str(item["id"]),
                    display_name=name,
                    initials=_initials(name),
                    avatar_url=str(item.get("avatar_url") or ""),
                    shared_interests=" · ".join(intereses),
                )
            )
        return parsed

    @staticmethod
    def _parse_groups(body: dict) -> list[GroupCard]:
        items = body.get("items")
        if not isinstance(items, list):
            return []
        parsed: list[GroupCard] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            intereses = [
                str(i.get("name"))
                for i in (item.get("interests") or [])
                if isinstance(i, dict) and i.get("name")
            ]
            parsed.append(
                GroupCard(
                    id=str(item["id"]),
                    name=str(item.get("name") or ""),
                    description=str(item.get("description") or ""),
                    interests=" · ".join(intereses),
                    members_count=int(item.get("members_count") or 0),
                    available_places=int(item.get("available_places") or 0),
                    is_full=bool(item.get("is_full")),
                    can_request_to_join=bool(item.get("can_request_to_join")),
                    my_request_status=str(item.get("my_request_status") or ""),
                )
            )
        return parsed
