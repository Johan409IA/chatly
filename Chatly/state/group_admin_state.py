"""Estado de administración de grupo: descubribilidad y solicitudes (§16.6–§16.7).

Se monta en el panel de información del grupo. Solo el administrador activo
puede publicar/retirar el grupo de Descubrir y resolver solicitudes; las
decisiones las valida el backend (RLS + repositorio) y aquí solo se reflejan.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import reflex as rx

from Chatly.state.api_client import fetch_script, parse_response

_ERROR_TEXTS = {
    "forbidden": "Solo el administrador del grupo puede hacer esto.",
    "invalid_discovery_profile": "Revisa la descripción (10–300) y los intereses (1–5).",
    "join_request_not_pending": "Esa solicitud ya se resolvió.",
}
_GENERIC_ERROR = "No se pudo completar la operación. Inténtalo de nuevo."


@dataclass(frozen=True)
class AdminRequestItem:
    """Solicitud pendiente para la bandeja del administrador (Q157)."""

    id: str
    requester_id: str
    requester_name: str
    requester_alias: str
    requester_initials: str
    shared_interests: str
    created_at: str


@dataclass(frozen=True)
class CatalogInterest:
    """Interés del catálogo para asignar al grupo (1–5, Q121)."""

    id: str
    name: str


@dataclass(frozen=True)
class AddMemberCandidate:
    """Resultado de búsqueda para añadir un integrante (Iteración 11)."""

    id: str
    display_name: str
    alias: str
    initials: str


class GroupAdminState(rx.State):
    """Panel del administrador en la información del grupo."""

    conversation_id: str = ""
    is_admin: bool = False
    is_discoverable: bool = False
    description: str = ""
    selected_interest_ids: list[str] = []
    catalog: list[CatalogInterest] = []
    requests: list[AdminRequestItem] = []

    is_loading: bool = False
    is_saving: bool = False
    admin_error: str = ""
    admin_message: str = ""

    # Edición de la info del grupo (Iteración 11): nombre, descripción e
    # intereses sin pasar por el flujo de publicación.
    group_name: str = ""
    group_name_draft: str = ""
    # Confirmaciones duras: expulsar integrante o salir del grupo.
    confirm_kind: str = ""  # "" | "kick" | "leave"
    confirm_target: str = ""
    confirm_name: str = ""
    # Añadir integrante: buscador dentro del panel.
    is_add_open: bool = False
    add_query: str = ""
    add_results: list[AddMemberCandidate] = []
    is_searching_add: bool = False
    is_working: bool = False

    @rx.var
    def has_requests(self) -> bool:
        return len(self.requests) > 0

    @rx.var
    def selection_count_text(self) -> str:
        return f"{len(self.selected_interest_ids)}/5"

    @rx.var
    def selection_ids_text(self) -> str:
        return ",".join(self.selected_interest_ids)

    @rx.var
    def selected_interest_names(self) -> list[str]:
        """Nombres de los intereses del grupo para el resumen del panel."""
        by_id = {item.id: item.name for item in self.catalog}
        return [by_id[item] for item in self.selected_interest_ids if item in by_id]

    def _reset(self) -> None:
        self.conversation_id = ""
        self.is_admin = False
        self.is_discoverable = False
        self.description = ""
        self.selected_interest_ids = []
        self.requests = []
        self.admin_error = ""
        self.admin_message = ""
        self.group_name = ""
        self.group_name_draft = ""
        self.confirm_kind = ""
        self.confirm_target = ""
        self.confirm_name = ""
        self.is_add_open = False
        self.add_query = ""
        self.add_results = []

    # ------------------------------------------------------------------
    # Carga del panel
    # ------------------------------------------------------------------

    @rx.event
    def load_panel(self, conversation_id: str) -> list[rx.event.EventSpec]:
        """Carga el detalle (rol y descubribilidad) y las solicitudes."""
        if not conversation_id:
            self._reset()
            return []
        if conversation_id != self.conversation_id:
            self.admin_message = ""
            self.admin_error = ""
        self.conversation_id = conversation_id
        self.is_loading = True
        return [
            rx.call_script(
                fetch_script(
                    f"/api/conversations/{quote(conversation_id, safe='')}",
                    request_id=f"detail-{conversation_id}",
                ),
                callback=GroupAdminState.handle_detail_result,
            )
        ]

    @rx.event
    def handle_detail_result(self, result: Any) -> list[rx.event.EventSpec]:
        """Extrae rol propio y configuración de descubribilidad (§7.4)."""
        status, body, request_id = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        if status != 200 or request_id != f"detail-{self.conversation_id}":
            self.is_admin = False
            self.is_loading = False
            return []
        my_membership = body.get("my_membership") or {}
        self.is_admin = str(my_membership.get("role") or "") == "admin" and bool(
            my_membership.get("active")
        )
        self.is_discoverable = bool(body.get("is_discoverable"))
        self.description = str(body.get("description") or "")
        self.group_name = str(body.get("name") or "")
        if not self.is_add_open:
            self.group_name_draft = self.group_name
        self.selected_interest_ids = [
            str(i.get("id")) for i in (body.get("interests") or []) if isinstance(i, dict)
        ]
        if not self.is_admin:
            self.requests = []
            self.is_loading = False
            # El catálogo también alimenta el resumen de intereses de la info
            # del grupo para cualquier integrante (Iteración 11).
            return [GroupAdminState.load_catalog()]
        return [
            rx.call_script(
                fetch_script(
                    f"/api/conversations/{quote(self.conversation_id, safe='')}/join-requests",
                    request_id=f"requests-{self.conversation_id}",
                ),
                callback=GroupAdminState.handle_requests_result,
            ),
            GroupAdminState.load_catalog(),
        ]

    @rx.event
    def load_catalog(self) -> rx.event.EventSpec:
        """Catálogo para el selector de intereses (mismo de /profile)."""
        return rx.call_script(
            fetch_script("/api/interests"),
            callback=GroupAdminState.handle_catalog_result,
        )

    @rx.event
    def handle_catalog_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status != 200 or not isinstance(body, list):
            return []
        items: list[CatalogInterest] = []
        for categoria in body:
            if not isinstance(categoria, dict):
                continue
            for interes in categoria.get("interests") or []:
                if isinstance(interes, dict) and interes.get("id"):
                    items.append(CatalogInterest(id=str(interes["id"]), name=str(interes["name"])))
        self.catalog = items
        return []

    @rx.event
    def handle_requests_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_loading = False
        if status == 401:
            return rx.redirect("/login")
        if request_id != f"requests-{self.conversation_id}":
            return []
        if status != 200:
            self.admin_error = self._error_text(body, status)
            return []
        items = body.get("items") if isinstance(body, dict) else None
        parsed: list[AdminRequestItem] = []
        for item in items or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            requester = item.get("requester") or {}
            nombre = str(requester.get("display_name") or "")
            partes = [p for p in nombre.split() if p]
            iniciales = (
                nombre[:2].upper() if len(partes) < 2 else (partes[0][0] + partes[1][0]).upper()
            ) or "US"
            intereses = [
                str(i.get("name"))
                for i in (item.get("shared_interests") or [])
                if isinstance(i, dict) and i.get("name")
            ]
            parsed.append(
                AdminRequestItem(
                    id=str(item["id"]),
                    requester_id=str(requester.get("id") or ""),
                    requester_name=nombre or "Usuario",
                    requester_alias=str(requester.get("alias") or ""),
                    requester_initials=iniciales,
                    shared_interests=" · ".join(intereses),
                    created_at=str(item.get("created_at") or ""),
                )
            )
        self.requests = parsed
        return []

    # ------------------------------------------------------------------
    # Descubribilidad (§16.6)
    # ------------------------------------------------------------------

    @rx.event
    def set_description(self, value: str) -> None:
        self.description = value

    @rx.event
    def toggle_interest(self, interest_id: str) -> None:
        """Selecciona/deselecciona; máximo 5 (Q121)."""
        if interest_id in self.selected_interest_ids:
            self.selected_interest_ids = [i for i in self.selected_interest_ids if i != interest_id]
        elif len(self.selected_interest_ids) < 5:
            self.selected_interest_ids = [*self.selected_interest_ids, interest_id]

    @rx.event
    def publish_group(self) -> list[rx.event.EventSpec] | None:
        """Publica el grupo con descripción e intereses (Q134, Q121)."""
        if not self.conversation_id or self.is_saving:
            return None
        self.is_saving = True
        self.admin_error = ""
        self.admin_message = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}/discoverability",
                method="PUT",
                payload={
                    "is_discoverable": True,
                    "description": self.description,
                    "interest_ids": self.selected_interest_ids,
                },
                request_id=f"publish-{self.conversation_id}",
            ),
            callback=GroupAdminState.handle_discoverability_result,
        )

    @rx.event
    def unpublish_group(self) -> list[rx.event.EventSpec] | None:
        """Retira el grupo de Descubrir; las pendientes se rechazan (Q137)."""
        if not self.conversation_id or self.is_saving:
            return None
        self.is_saving = True
        self.admin_error = ""
        self.admin_message = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}/discoverability",
                method="PUT",
                payload={"is_discoverable": False},
                request_id=f"unpublish-{self.conversation_id}",
            ),
            callback=GroupAdminState.handle_discoverability_result,
        )

    @rx.event
    def handle_discoverability_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_saving = False
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.admin_error = self._error_text(body, status)
            return []
        self.is_discoverable = bool(body.get("is_discoverable"))
        self.description = str(body.get("description") or "")
        self.selected_interest_ids = [
            str(i.get("id")) for i in (body.get("interests") or []) if isinstance(i, dict)
        ]
        self.admin_message = (
            "El grupo ya es descubrible."
            if self.is_discoverable
            else "El grupo ya no es descubrible."
        )
        if not self.is_discoverable:
            # Las pendientes se rechazaron por grupo privado: refrescar bandeja.
            return GroupAdminState.load_panel(self.conversation_id)
        return []

    # ------------------------------------------------------------------
    # Resolución de solicitudes (§16.7)
    # ------------------------------------------------------------------

    @rx.event
    def accept_request(self, request_id: str) -> list[rx.event.EventSpec] | None:
        if not self.conversation_id or not request_id:
            return None
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}"
                f"/join-requests/{quote(request_id, safe='')}/accept",
                method="POST",
                request_id=f"accept-{request_id}",
            ),
            callback=GroupAdminState.handle_resolve_result,
        )

    @rx.event
    def reject_request(self, request_id: str) -> list[rx.event.EventSpec] | None:
        if not self.conversation_id or not request_id:
            return None
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}"
                f"/join-requests/{quote(request_id, safe='')}/reject",
                method="POST",
                request_id=f"reject-{request_id}",
            ),
            callback=GroupAdminState.handle_resolve_result,
        )

    @rx.event
    def handle_resolve_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.admin_error = self._error_text(body, status)
            return []
        self.admin_message = "Solicitud resuelta."
        return GroupAdminState.load_panel(self.conversation_id)

    # ------------------------------------------------------------------
    # Edición de la info del grupo (Iteración 11, §7.5)
    # ------------------------------------------------------------------

    @rx.event
    def set_group_name_draft(self, value: str) -> None:
        self.group_name_draft = value
        self.admin_error = ""

    @rx.event
    def save_group_changes(self) -> list[rx.event.EventSpec] | None:
        """Guarda nombre, descripción e intereses con `PATCH /api/conversations/{id}`."""
        if not self.conversation_id or not self.is_admin or self.is_saving:
            return None
        self.is_saving = True
        self.admin_error = ""
        self.admin_message = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}",
                method="PATCH",
                payload={
                    "name": self.group_name_draft.strip(),
                    "description": self.description.strip(),
                    "interest_ids": self.selected_interest_ids,
                },
                request_id=f"update-{self.conversation_id}",
            ),
            callback=GroupAdminState.handle_group_update_result,
        )

    @rx.event
    def handle_group_update_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_saving = False
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.admin_error = self._error_text(body, status)
            return []
        self.group_name = str(body.get("name") or self.group_name)
        self.group_name_draft = self.group_name
        self.description = str(body.get("description") or "")
        self.selected_interest_ids = [
            str(i.get("id")) for i in (body.get("interests") or []) if isinstance(i, dict)
        ]
        self.admin_message = "Grupo actualizado."
        from Chatly.state.conversation_state import ConversationState

        return [ConversationState.load_conversation_detail()]

    # ------------------------------------------------------------------
    # Integrantes: expulsar, añadir y salir (Iteración 11, §7.6–§7.8)
    # ------------------------------------------------------------------

    @rx.event
    def ask_kick(self, user_id: str, display_name: str) -> None:
        """Pide confirmación antes de expulsar a un integrante."""
        self.confirm_kind = "kick"
        self.confirm_target = user_id
        self.confirm_name = display_name
        self.admin_error = ""

    @rx.event
    def ask_leave(self) -> None:
        """Pide confirmación antes de salir del grupo."""
        self.confirm_kind = "leave"
        self.confirm_target = ""
        self.confirm_name = ""
        self.admin_error = ""

    @rx.event
    def cancel_confirm(self) -> None:
        self.confirm_kind = ""
        self.confirm_target = ""
        self.confirm_name = ""

    @rx.event
    def confirm_kick(self) -> rx.event.EventSpec | None:
        """Expulsa al integrante confirmado (`DELETE .../members/{user_id}`)."""
        if not self.conversation_id or not self.confirm_target:
            return None
        user_id = self.confirm_target
        self.confirm_kind = ""
        self.confirm_target = ""
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}"
                f"/members/{quote(user_id, safe='')}",
                method="DELETE",
                request_id=f"kick-{user_id}",
            ),
            callback=GroupAdminState.handle_member_action_result,
        )

    @rx.event
    def open_add_member(self) -> None:
        self.is_add_open = True
        self.add_query = ""
        self.add_results = []
        self.admin_error = ""

    @rx.event
    def close_add_member(self) -> None:
        self.is_add_open = False
        self.add_query = ""
        self.add_results = []

    @rx.event
    def set_add_query(self, value: str) -> None:
        self.add_query = value

    @rx.event
    def search_add_candidates(self) -> rx.event.EventSpec | None:
        """Busca personas por alias para añadirlas al grupo (§6.1)."""
        query = self.add_query.strip()
        if len(query) < 2:
            self.add_results = []
            return None
        self.is_searching_add = True
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/users/search?q={quote(query)}",
                request_id=f"add-search-{self.conversation_id}",
            ),
            callback=GroupAdminState.handle_add_search_result,
        )

    @rx.event
    def handle_add_search_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_searching_add = False
        if status != 200:
            self.admin_error = self._error_text(body, status)
            self.add_results = []
            return []
        parsed: list[AddMemberCandidate] = []
        for item in body.get("results") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            name = str(item.get("display_name") or "").strip() or "Usuario"
            partes = [parte for parte in name.split() if parte]
            initials = (
                (partes[0][0] + partes[1][0]).upper()
                if len(partes) >= 2
                else (name[:2].upper() or "US")
            )
            parsed.append(
                AddMemberCandidate(
                    id=str(item["id"]),
                    display_name=name,
                    alias=str(item.get("alias") or ""),
                    initials=initials,
                )
            )
        self.add_results = parsed
        return []

    @rx.event
    def submit_add_member(self, user_id: str) -> rx.event.EventSpec | None:
        """Añade al integrante elegido (`POST .../members`)."""
        if not self.conversation_id or not user_id:
            return None
        self.is_working = True
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}/members",
                method="POST",
                payload={"user_id": user_id},
                request_id=f"add-{user_id}",
            ),
            callback=GroupAdminState.handle_member_action_result,
        )

    @rx.event
    def handle_member_action_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_working = False
        if status == 401:
            return rx.redirect("/login")
        # Expulsar responde 204 y añadir 201: ambos son éxito.
        if status not in (200, 201, 204):
            self.admin_error = self._error_text(body, status)
            return []
        self.admin_message = "Integrantes actualizados."
        self.is_add_open = False
        self.add_results = []
        self.add_query = ""
        from Chatly.state.conversation_state import ConversationState

        return [ConversationState.load_conversation_detail()]

    @rx.event
    def confirm_leave(self) -> rx.event.EventSpec | None:
        """Sale del grupo conservando el historial (`POST .../leave`)."""
        if not self.conversation_id:
            return None
        self.confirm_kind = ""
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.conversation_id, safe='')}/leave",
                method="POST",
                payload={"mode": "keep_history"},
                request_id=f"leave-{self.conversation_id}",
            ),
            callback=GroupAdminState.handle_leave_result,
        )

    @rx.event
    def handle_leave_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        if status != 200:
            self.admin_error = self._error_text(body, status)
            return []
        self._reset()
        from Chatly.state.conversation_state import ConversationState

        return [ConversationState.close_conversation(), ConversationState.load_conversations()]

    @staticmethod
    def _error_text(body: dict, status: int) -> str:
        if status == 0:
            return _GENERIC_ERROR
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                code = str(error.get("code") or "")
                if code in _ERROR_TEXTS:
                    return _ERROR_TEXTS[code]
                message = str(error.get("message") or "")
                if message:
                    return message
        return _GENERIC_ERROR
