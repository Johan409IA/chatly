"""Estado de la interfaz de conversaciones, alimentado por la API de Chatly.

Las actualizaciones en vivo llegan por Supabase Realtime: el bridge del
navegador envía identificadores a `/api/realtime/ingest` y el backend aplica
el resultado autorizado con `App.modify_state`. No hay sondeo.
"""

import json
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any
from urllib.parse import quote

import reflex as rx

from Chatly.state.api_client import fetch_script, parse_response

_MAX_MESSAGE_LENGTH = 4000
_POLL_QUESTION_MIN = 5
_POLL_QUESTION_MAX = 200
_POLL_OPTIONS_MIN = 2
_POLL_OPTIONS_MAX = 5
_POLL_OPTION_MAX = 80

# Los siete emojis de reacción de V1 (Q12); `❤️` incluye el selector de
# variación (U+2764 U+FE0F): debe enviarse exactamente igual que el backend.
_REACTION_EMOJIS = ("👍", "❤️", "😂", "😮", "😢", "🙏", "✅")

# Textos de los mensajes de sistema en el historial (Q100); los eventos de
# miembros solo traen ids en `datos_evento`, así que se muestran genéricos.
_SYSTEM_EVENT_TEXTS = {
    "conversation_created": "Se creó la conversación",
    "name_changed": "Se cambió el nombre del grupo",
    "member_added": "Se añadió un miembro al grupo",
    "member_removed": "Un miembro fue retirado del grupo",
    "member_left": "Un miembro dejó el grupo",
    "admin_changed": "Hay un administrador nuevo en el grupo",
}

# Motivos de reporte (§18.1): mismo catálogo que `reportes_mensaje.motivo`.
_REPORT_REASONS = ("insulto", "amenaza", "acoso", "otro")


@dataclass(frozen=True)
class GroupInterestOption:
    """Interés del catálogo para el compositor de grupos (Iteración 11)."""

    id: str
    name: str


@dataclass(frozen=True)
class GroupMemberItem:
    """Integrante del detalle de grupo (§7.4) para el panel de información."""

    user_id: str
    display_name: str
    alias: str
    avatar_url: str
    initials: str
    role: str
    active: bool


@dataclass(frozen=True)
class ConversationItem:
    """Campos del resumen de conversación definido en el contrato de API."""

    id: str
    name: str
    initials: str
    avatar_url: str
    preview: str
    last_message_at: str
    unread_count: int
    members_count: int
    # Marca de tiempo ISO sin formatear: el merge en vivo reordena la
    # bandeja por ella (el texto «18:25» no ordena bien entre días).
    sort_key: str = ""


@dataclass(frozen=True)
class ReactionItem:
    """Resumen de una reacción vigente sobre un mensaje (§3.4.1)."""

    emoji: str
    count: int
    reacted_by_me: bool


@dataclass(frozen=True)
class PollOptionItem:
    """Opción de encuesta para renderizado en la card (§3.5)."""

    id: str
    text: str
    votes: int = 0
    percentage: int = 0
    voted_by_me: bool = False
    voter_ids: list[str] = field(default_factory=list)
    voter_names: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PollItem:
    """Estado serializable de una encuesta en el historial (§3.5)."""

    id: str = ""
    message_id: str = ""
    question: str = ""
    status: str = "open"
    created_by: str = ""
    created_at: str = ""
    closed_at: str = ""
    total_votes: int = 0
    options: list[PollOptionItem] = field(default_factory=list)
    my_option_id: str = ""
    can_edit: bool = False
    can_close: bool = False
    can_delete: bool = False


@dataclass(frozen=True)
class MessageItem:
    """Campos del mensaje necesarios para mostrar el historial."""

    id: str
    author_id: str
    author_alias: str
    content: str
    created_at: str
    message_type: str
    deleted: bool
    reply_alias: str = ""
    reply_preview: str = ""
    # ✓✓ (§3.4, Q101): True cuando el backend confirma que todos los
    # integrantes elegibles ya leyeron; solo aplica a mensajes propios.
    read: bool = False
    # Edición (§8.3, Q33): el backend guarda la versión anterior en
    # `versiones_mensaje`; aquí solo se muestra la vigente con «editado».
    edited: bool = False
    # Reportado por este usuario (Iteración 10): el botón cambia a «reportado»
    # y evita duplicar la queja; el backend además la rechazaría.
    reported: bool = False
    # Reacciones vigentes (§8.5): chips emoji + count bajo la burbuja.
    reactions: list[ReactionItem] = field(default_factory=list)
    # Encuesta (§3.5): `None` cuando el mensaje es texto, sistema o eliminado.
    poll: PollItem | None = None


@dataclass(frozen=True)
class UserItem:
    """Resultado de la búsqueda de usuarios (§6.1): nunca incluye el correo."""

    id: str
    alias: str
    display_name: str
    initials: str
    avatar_url: str


class ConversationState(rx.State):
    """Datos visibles de la lista y de la conversación seleccionada."""

    conversations: list[ConversationItem] = []
    messages: list[MessageItem] = []
    selected_conversation_id: str = ""
    selected_conversation_name: str = ""
    selected_conversation_initials: str = "CH"
    selected_conversation_avatar_url: str = ""
    selected_conversation_members_count: int = 0
    # Tipo de la conversación abierta (`direct` | `group`), del detalle (§7.4).
    selected_conversation_type: str = ""
    # Integrantes del grupo abierto (panel de información, Iteración 11).
    group_members: list[GroupMemberItem] = []
    current_alias: str = ""
    current_display_name: str = ""
    current_avatar_url: str = ""
    current_user_id: str = ""
    # Rol de plataforma (§18): `admin` ve el centro de administración y no
    # chatea; el valor lo aporta `GET /api/me` (`role`).
    current_role: str = "user"
    # El «peer» del chat directo abierto: habilita el perfil de terceros
    # desde cualquier conversación de la bandeja (Iteración 11).
    peer_id: str = ""
    peer_alias: str = ""
    peer_name: str = ""
    peer_initials: str = "CH"
    peer_avatar_url: str = ""
    # Panel de información como drawer en pantallas estrechas (Iteración 11).
    is_info_open: bool = False
    profile_error: str = ""
    search_query: str = ""
    message_draft: str = ""
    list_error: str = ""
    messages_error: str = ""
    is_loading_conversations: bool = False
    is_loading_messages: bool = False
    is_loading_older: bool = False
    is_sending: bool = False
    total_unread: int = 0
    # Cursor de paginación hacia atrás (§8.1): (creado_en, id) del mensaje
    # más antiguo cargado; vacío cuando no hay más páginas.
    cursor_created_at: str = ""
    cursor_id: str = ""
    # Respuesta en curso (Q75): se muestra como chip sobre el compositor.
    reply_to_id: str = ""
    reply_to_alias: str = ""
    reply_to_preview: str = ""
    # Acciones sobre un mensaje (Iteración 5): edición inline en el
    # compositor, confirmación de borrado y picker de reacciones; solo
    # una activa a la vez sobre la burbuja.
    editing_message_id: str = ""
    deleting_message_id: str = ""
    reacting_message_id: str = ""
    # Notificación visual interna (roadmap Iteración 5, sin push ni sonido):
    # mensajes que llegaron mientras el usuario no estaba al final.
    new_message_ids: list[str] = []
    new_messages_count: int = 0
    # Envío optimista: el texto se muestra con reloj mientras el servidor
    # responde; al confirmar se recarga el historial y aparece con ✓.
    pending_message: str = ""
    # Búsqueda de personas (§6.1) y chat aún sin conversación persistida
    # (Q146): el primer mensaje crea la conversación vía
    # `POST /api/messages/direct`.
    user_results: list[UserItem] = []
    is_searching_users: bool = False
    selected_recipient_id: str = ""
    selected_recipient_alias: str = ""
    selected_recipient_name: str = ""
    selected_recipient_initials: str = "CH"
    selected_recipient_avatar_url: str = ""
    # Nombres de quienes están escribiendo en el chat abierto; el bridge los
    # resuelve desde el mapa de integrantes y expiran a los 5 s (Q77/Q96).
    typing_names: list[str] = []
    # La carga inicial (y el envío) pegan la vista al último mensaje; los
    # eventos en vivo solo bajan si el usuario ya estaba cerca del final.
    force_scroll_next: bool = False
    # Nombres de integrantes del chat abierto (para mostrar votantes, Q9).
    member_names_by_id: dict[str, str] = {}
    # Creación inline de encuestas (§8.7) y edición/cierre/borrado (§8.9–8.12).
    is_poll_composer_open: bool = False
    poll_question_draft: str = ""
    poll_option_drafts: list[str] = ["", ""]
    poll_form_error: str = ""
    is_submitting_poll: bool = False
    editing_poll_id: str = ""
    edit_poll_question: str = ""
    edit_poll_options: list[str] = []
    edit_poll_error: str = ""
    deleting_poll_id: str = ""
    expanded_voters_option_id: str = ""
    # Creación de grupos (§7.3): modal con nombre y búsqueda de integrantes;
    # el backend exige 3–10 integrantes contando al creador (admin).
    is_group_composer_open: bool = False
    group_name_draft: str = ""
    group_member_query: str = ""
    group_member_results: list[UserItem] = []
    group_selected_ids: list[str] = []
    group_selected_members: list[UserItem] = []
    is_searching_group_members: bool = False
    is_creating_group: bool = False
    group_form_error: str = ""
    # Intereses del grupo al crearlo (Iteración 11, 0–5).
    group_interest_catalog: list[GroupInterestOption] = []
    group_selected_interest_ids: list[str] = []
    # Respaldo temporal para revertir voto optimista si el backend rechaza.
    _pending_vote_backup: dict[str, PollItem] = {}

    @rx.var
    def filtered_conversations(self) -> list[ConversationItem]:
        """Filtra localmente los resúmenes ya autorizados por el backend."""
        query = self.search_query.strip().casefold()
        if not query:
            return self.conversations
        return [
            conversation
            for conversation in self.conversations
            if query in conversation.name.casefold() or query in conversation.preview.casefold()
        ]

    @rx.var
    def has_filtered_conversations(self) -> bool:
        return bool(self.filtered_conversations)

    @rx.var
    def has_older_messages(self) -> bool:
        return self.cursor_id != ""

    @rx.var
    def has_selected_chat(self) -> bool:
        """Hay panel de conversación: conversación abierta o chat nuevo."""
        return self.selected_conversation_id != "" or self.selected_recipient_id != ""

    @rx.var
    def is_group_chat(self) -> bool:
        """El chat abierto es un grupo (info con integrantes, Iteración 11)."""
        return self.selected_conversation_type == "group"

    @rx.var
    def has_group_members(self) -> bool:
        return len(self.group_members) > 0

    @rx.var
    def has_peer(self) -> bool:
        """Hay un peer resoluble para abrir su perfil público."""
        return self.peer_id != ""

    @rx.event
    def open_current_profile(self) -> rx.event.EventSpec | list:
        """Abre el perfil público del peer del chat directo abierto."""
        target = self.peer_id or self.selected_recipient_id
        if not target:
            return []
        from Chatly.state.public_profile_state import PublicProfileState

        return PublicProfileState.load_profile(target)

    @rx.event
    def toggle_info_panel(self) -> None:
        """Muestra/oculta la info del chat como drawer (pantallas estrechas)."""
        self.is_info_open = not self.is_info_open

    @rx.event
    def close_info_panel(self) -> None:
        self.is_info_open = False

    @rx.var
    def has_user_results(self) -> bool:
        return bool(self.user_results)

    @rx.var
    def can_send_message(self) -> bool:
        return (
            bool(self.message_draft.strip())
            and len(self.message_draft) <= _MAX_MESSAGE_LENGTH
            and not self.is_sending
        )

    @rx.var
    def draft_length(self) -> int:
        return len(self.message_draft)

    @rx.var
    def current_initials(self) -> str:
        name = self.current_display_name.strip() or self.current_alias.strip()
        return "".join(part[0] for part in name.split()[:2]).upper() or "CH"

    @rx.var
    def poll_question_length(self) -> int:
        return len(self.poll_question_draft)

    @rx.var
    def poll_options_count(self) -> int:
        return len(self.poll_option_drafts)

    @rx.var
    def can_add_poll_option(self) -> bool:
        return len(self.poll_option_drafts) < _POLL_OPTIONS_MAX

    @rx.var
    def can_remove_poll_option(self) -> bool:
        return len(self.poll_option_drafts) > _POLL_OPTIONS_MIN

    @rx.var
    def can_submit_poll(self) -> bool:
        return (
            self.selected_conversation_id != ""
            and not self.is_submitting_poll
            and len(self.poll_question_draft.strip()) >= _POLL_QUESTION_MIN
            and len(self.poll_option_drafts) >= _POLL_OPTIONS_MIN
            and all(bool(opt.strip()) for opt in self.poll_option_drafts)
        )

    @rx.var
    def can_add_edit_poll_option(self) -> bool:
        return len(self.edit_poll_options) < _POLL_OPTIONS_MAX

    @rx.var
    def can_remove_edit_poll_option(self) -> bool:
        return len(self.edit_poll_options) > _POLL_OPTIONS_MIN

    @rx.var
    def group_members_count(self) -> int:
        return len(self.group_selected_ids) + 1

    @rx.var
    def group_interests_count_text(self) -> str:
        return f"{len(self.group_selected_interest_ids)}/5"

    @rx.var
    def can_submit_group(self) -> bool:
        return (
            len(self.group_name_draft.strip()) >= 3
            and len(self.group_selected_ids) >= 2
            and not self.is_creating_group
        )

    @rx.event
    def load_profile(self) -> rx.event.EventSpec:
        """Carga el nombre y el avatar del actor desde `GET /api/me`."""
        self.profile_error = ""
        return rx.call_script(
            fetch_script("/api/me"),
            callback=ConversationState.handle_profile_result,
        )

    @rx.event
    def handle_profile_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, _ = parse_response(result)
        if status != 200:
            self.profile_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []
        alias = body.get("alias")
        display_name = body.get("display_name")
        if not isinstance(alias, str) or not isinstance(display_name, str):
            self.profile_error = "El servidor devolvió un perfil no válido."
            return []
        self.current_alias = alias
        self.current_display_name = display_name
        avatar_url = body.get("avatar_url")
        self.current_avatar_url = avatar_url if isinstance(avatar_url, str) else ""
        user_id = body.get("id")
        self.current_user_id = user_id if isinstance(user_id, str) else ""
        role = body.get("role")
        self.current_role = role if isinstance(role, str) and role else "user"
        # El admin de plataforma no chatea: las pantallas de chat lo mandan a
        # su centro de administración en cuanto conocen su rol (Iteración 10).
        # La ruta llega con barra final al recargar (`/conversations/`), así que
        # se normaliza antes de comparar.
        current_path = self.router.page.raw_path.rstrip("/") or "/"
        if self.current_role == "admin" and current_path in ("/", "/conversations"):
            return rx.redirect("/admin")
        return []

    @rx.event
    def load_conversations(self) -> rx.event.EventSpec:
        """Carga la bandeja desde `GET /api/conversations`."""
        self.is_loading_conversations = True
        self.list_error = ""
        return rx.call_script(
            fetch_script("/api/conversations"),
            callback=ConversationState.handle_conversations_result,
        )

    @rx.event
    def handle_conversations_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        self.is_loading_conversations = False
        status, body, _ = parse_response(result)
        if status != 200:
            self.list_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []

        items = body.get("items")
        if not isinstance(items, list):
            self.list_error = "El servidor devolvió una lista de conversaciones no válida."
            return []

        parsed: list[ConversationItem] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                self.list_error = "El servidor devolvió una conversación no válida."
                return []
            parsed.append(
                ConversationItem(
                    id=str(item["id"]),
                    name=str(item.get("name") or "Conversación"),
                    initials=str(item.get("initials") or "CH"),
                    avatar_url=str(item.get("avatar_url") or ""),
                    preview=str(item.get("last_message_preview") or "Sin mensajes aún"),
                    last_message_at=self._format_time(str(item.get("last_message_at") or "")),
                    unread_count=self._int_value(item.get("unread_count")),
                    members_count=self._int_value(item.get("members_count")),
                    sort_key=str(item.get("last_message_at") or ""),
                )
            )

        self.conversations = parsed
        self.total_unread = self._int_value(body.get("total_unread"))
        sync = self._bridge_script(
            f"setConversations({json.dumps([conversation.id for conversation in parsed])})"
        )
        selected = next(
            (
                conversation
                for conversation in parsed
                if conversation.id == self.selected_conversation_id
            ),
            None,
        )
        if selected is not None:
            self.selected_conversation_name = selected.name
            self.selected_conversation_initials = selected.initials
            self.selected_conversation_avatar_url = selected.avatar_url
            self.selected_conversation_members_count = selected.members_count
            return [sync]
        self.selected_conversation_id = ""
        self.selected_conversation_name = ""
        self.selected_conversation_initials = "CH"
        self.selected_conversation_avatar_url = ""
        self.selected_conversation_members_count = 0
        self.messages = []
        return [sync]

    @rx.event
    def select_conversation(self, conversation_id: str) -> rx.event.EventSpec | list:
        """Abre solo conversaciones que ya están en la respuesta del backend."""
        conversation = next(
            (item for item in self.conversations if item.id == conversation_id),
            None,
        )
        if conversation is None:
            return []
        return self._select_and_load(conversation)

    @rx.event
    def close_conversation(self) -> list[rx.event.EventSpec]:
        """Vuelve a la lista en pantallas pequeñas."""
        self._reset_selected_chat()
        self.typing_names = []
        self.selected_recipient_id = ""
        self.selected_recipient_alias = ""
        self.selected_recipient_name = ""
        self.selected_recipient_initials = "CH"
        self.selected_recipient_avatar_url = ""
        return [self._bridge_script("setActiveConversation('')")]

    def _reset_selected_chat(self) -> None:
        """Limpia la conversación abierta y su historial local."""
        self.selected_conversation_id = ""
        self.is_info_open = False
        self.selected_conversation_name = ""
        self.selected_conversation_initials = "CH"
        self.selected_conversation_avatar_url = ""
        self.selected_conversation_members_count = 0
        self.selected_conversation_type = ""
        self.group_members = []
        self.peer_id = ""
        self.peer_alias = ""
        self.peer_name = ""
        self.peer_initials = "CH"
        self.peer_avatar_url = ""
        self.messages = []
        self.messages_error = ""
        self.cursor_created_at = ""
        self.cursor_id = ""
        self.cancel_reply()
        self.pending_message = ""
        self.editing_message_id = ""
        self.deleting_message_id = ""
        self.reacting_message_id = ""
        self.new_message_ids = []
        self.new_messages_count = 0
        self.member_names_by_id = {}
        self._reset_poll_ui_state()

    def _reset_poll_ui_state(self) -> None:
        """Limpia formularios e interacciones de encuestas en curso."""
        self.is_poll_composer_open = False
        self.poll_question_draft = ""
        self.poll_option_drafts = ["", ""]
        self.poll_form_error = ""
        self.is_submitting_poll = False
        self.editing_poll_id = ""
        self.edit_poll_question = ""
        self.edit_poll_options = []
        self.edit_poll_error = ""
        self.deleting_poll_id = ""
        self.expanded_voters_option_id = ""
        self._pending_vote_backup = {}

    @rx.event
    def load_messages(self) -> rx.event.EventSpec | list:
        """Recarga el historial de la conversación activa desde REST."""
        if not self.selected_conversation_id:
            return []
        self.is_loading_messages = True
        self.messages_error = ""
        self.cursor_created_at = ""
        self.cursor_id = ""
        path = (
            f"/api/conversations/{quote(self.selected_conversation_id, safe='')}/messages?limit=50"
        )
        return rx.call_script(
            fetch_script(path, request_id=self.selected_conversation_id),
            callback=ConversationState.handle_messages_result,
        )

    @rx.event
    def load_older_messages(self) -> rx.event.EventSpec | list:
        """Carga la página anterior con el cursor (§8.1, Q94)."""
        if not self.selected_conversation_id or not self.cursor_id:
            return []
        self.is_loading_older = True
        self.messages_error = ""
        path = (
            f"/api/conversations/{quote(self.selected_conversation_id, safe='')}/messages"
            f"?before_created_at={quote(self.cursor_created_at, safe='')}"
            f"&before_id={quote(self.cursor_id, safe='')}"
        )
        return rx.call_script(
            fetch_script(path, request_id=self.selected_conversation_id),
            callback=ConversationState.handle_older_result,
        )

    @rx.event
    def handle_older_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        """Antepone la página anterior al historial ya cargado."""
        status, body, request_id = parse_response(result)
        if request_id != self.selected_conversation_id:
            return []
        self.is_loading_older = False
        if status != 200:
            self.messages_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []
        older, next_created_at, next_id = self._parse_message_page(body)
        if older is None:
            return []
        # La página anterior llega ordenada ascendente y va delante de todo.
        self.messages = older + self.messages
        self._refresh_poll_voter_names()
        self.cursor_created_at = next_created_at
        self.cursor_id = next_id
        return []

    @rx.event
    def handle_messages_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        if request_id != self.selected_conversation_id:
            return []
        self.is_loading_messages = False
        if status != 200:
            self.messages_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []

        parsed, next_created_at, next_id = self._parse_message_page(body)
        if parsed is None:
            self.messages_error = "El servidor devolvió un historial de mensajes no válido."
            return []
        self.messages = parsed
        self._refresh_poll_voter_names()
        self.cursor_created_at = next_created_at
        self.cursor_id = next_id
        # Un solo evento por callback: la lectura encadena el scroll
        # (handle_read_result); una lista aquí solo despacha el primero.
        self.force_scroll_next = True
        self.new_message_ids = []
        self.new_messages_count = 0
        self.member_names_by_id = {}
        self._reset_poll_ui_state()

    def _reset_poll_ui_state(self) -> None:
        """Limpia formularios e interacciones de encuestas en curso."""
        self.is_poll_composer_open = False
        self.poll_question_draft = ""
        self.poll_option_drafts = ["", ""]
        self.poll_form_error = ""
        self.is_submitting_poll = False
        self.editing_poll_id = ""
        self.edit_poll_question = ""
        self.edit_poll_options = []
        self.edit_poll_error = ""
        self.deleting_poll_id = ""
        self.expanded_voters_option_id = ""
        self._pending_vote_backup = {}
        return self.mark_conversation_read()

    @staticmethod
    def _parse_message_page(body: dict[str, Any]) -> tuple[list[MessageItem] | None, str, str]:
        """Convierte la respuesta §8.1 en items y el cursor de la página.

        Devuelve `(items, cursor_created_at, cursor_id)`; los items vacíos
        con `None` indican una respuesta malformada.
        """
        items = body.get("items")
        if not isinstance(items, list):
            return None, "", ""
        parsed: list[MessageItem] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                return None, "", ""
            message = ConversationState._message_from_dto(item)
            if message is None:
                return None, "", ""
            parsed.append(message)
        cursor = body.get("next_cursor")
        if isinstance(cursor, dict) and cursor.get("id"):
            return parsed, str(cursor.get("created_at") or ""), str(cursor["id"])
        return parsed, "", ""

    @staticmethod
    def _message_from_dto(
        item: dict[str, Any], member_names: dict[str, str] | None = None
    ) -> MessageItem | None:
        """Convierte un `Message` del contrato (§3.4) en item del historial."""
        author = item.get("author")
        if author is not None and not isinstance(author, dict):
            return None
        poll = item.get("poll")
        content = item.get("content")
        if item.get("deleted"):
            display_content = "Se eliminó un mensaje"
        elif item.get("type") == "system":
            display_content = ConversationState._system_display_text(
                str(item.get("system_event") or ""), item.get("system_data")
            )
        elif item.get("type") == "poll":
            display_content = (
                str(poll.get("question") or "Encuesta compartida")
                if isinstance(poll, dict)
                else "Encuesta compartida"
            )
        else:
            display_content = str(content or "")
        reply = item.get("reply_to")
        reply_alias = ""
        reply_preview = ""
        if isinstance(reply, dict):
            reply_alias = str(reply.get("author_alias") or "")
            raw_preview = str(reply.get("preview") or "")
            if item.get("deleted"):
                reply_preview = "Se eliminó un mensaje"
            else:
                reply_preview = raw_preview
        read_info = item.get("read")
        read = bool(isinstance(read_info, dict) and read_info.get("all_read"))
        parsed_poll = (
            None if item.get("deleted") else ConversationState._poll_from_dto(poll, member_names)
        )
        return MessageItem(
            id=str(item["id"]),
            author_id=str(author.get("id") or "") if author else "",
            author_alias=str(author.get("alias") or "") if author else "",
            content=display_content,
            created_at=ConversationState._format_time(str(item.get("created_at") or "")),
            message_type=str(item.get("type") or "text"),
            deleted=bool(item.get("deleted")),
            reply_alias=reply_alias,
            reply_preview=reply_preview,
            read=read,
            edited=bool(item.get("edited_at")),
            reactions=ConversationState._reactions_from_dto(item.get("reactions")),
            poll=parsed_poll,
        )

    @staticmethod
    def _poll_from_dto(raw: object, member_names: dict[str, str] | None = None) -> PollItem | None:
        """Convierte `Poll` del contrato (§3.5) en `PollItem` con porcentajes."""
        if not isinstance(raw, dict) or not raw.get("id"):
            return None
        raw_options = raw.get("options")
        if not isinstance(raw_options, list):
            raw_options = []
        total_votes = 0
        for opt in raw_options:
            if isinstance(opt, dict):
                total_votes += ConversationState._int_value(opt.get("votes"))
        my_option_id = str(raw.get("my_option_id") or "")
        names_map = member_names or {}
        options: list[PollOptionItem] = []
        for opt in raw_options:
            if not isinstance(opt, dict) or not opt.get("id"):
                continue
            opt_id = str(opt["id"])
            votes = ConversationState._int_value(opt.get("votes"))
            percentage = round(votes * 100 / total_votes) if total_votes > 0 else 0
            raw_voters = opt.get("voter_ids")
            voter_ids = (
                [str(uid) for uid in raw_voters if uid] if isinstance(raw_voters, list) else []
            )
            voter_names = [names_map.get(uid, "Participante") for uid in voter_ids]
            options.append(
                PollOptionItem(
                    id=opt_id,
                    text=str(opt.get("text") or ""),
                    votes=votes,
                    percentage=percentage,
                    voted_by_me=bool(my_option_id and opt_id == my_option_id),
                    voter_ids=voter_ids,
                    voter_names=voter_names,
                )
            )
        return PollItem(
            id=str(raw["id"]),
            message_id=str(raw.get("message_id") or ""),
            question=str(raw.get("question") or ""),
            status=str(raw.get("status") or "open"),
            created_by=str(raw.get("created_by") or ""),
            created_at=ConversationState._format_time(str(raw.get("created_at") or "")),
            closed_at=ConversationState._format_time(str(raw.get("closed_at") or "")),
            total_votes=total_votes,
            options=options,
            my_option_id=my_option_id,
            can_edit=bool(raw.get("can_edit")),
            can_close=bool(raw.get("can_close")),
            can_delete=bool(raw.get("can_delete")),
        )

    @staticmethod
    def _system_display_text(event: str, data: object) -> str:
        """Texto en español de un mensaje de sistema (Q100) con su contexto."""
        data_map = data if isinstance(data, dict) else {}
        if event == "conversation_created":
            name = str(data_map.get("nombre") or "")
            return f"Se creó el grupo «{name}»" if name else _SYSTEM_EVENT_TEXTS[event]
        if event == "name_changed":
            new_name = str(data_map.get("nombre_nuevo") or "")
            return (
                f"El grupo ahora se llama «{new_name}»" if new_name else _SYSTEM_EVENT_TEXTS[event]
            )
        return _SYSTEM_EVENT_TEXTS.get(event, "Actualización de la conversación")

    @staticmethod
    def _reactions_from_dto(raw: object) -> list[ReactionItem]:
        """Chips de reacciones (§3.4.1); las entradas malas se ignoran."""
        if not isinstance(raw, list):
            return []
        reactions: list[ReactionItem] = []
        for entry in raw:
            if not isinstance(entry, dict) or not entry.get("emoji"):
                continue
            reactions.append(
                ReactionItem(
                    emoji=str(entry["emoji"]),
                    count=ConversationState._int_value(entry.get("count")) or 1,
                    reacted_by_me=bool(entry.get("reacted_by_me")),
                )
            )
        return reactions

    @rx.event
    def start_reply(self, message_id: str, alias: str, content: str) -> None:
        """Fija la respuesta en curso (Q75) para el chip del compositor."""
        self.reply_to_id = message_id
        self.reply_to_alias = alias
        preview = " ".join(content.split())
        self.reply_to_preview = preview[:80]
        # Responder y editar comparten el compositor: no a la vez.
        self.editing_message_id = ""
        self.deleting_message_id = ""
        self.reacting_message_id = ""

    @rx.event
    def cancel_reply(self) -> None:
        """Quita la respuesta en curso."""
        self.reply_to_id = ""
        self.reply_to_alias = ""
        self.reply_to_preview = ""

    # ------------------------------------------------------------------
    # Edición (§8.3): solo el autor, mientras sea miembro activo, sin
    # límite de tiempo (Q11, Q84). Se reutiliza el compositor en modo
    # edición con el chip «Editando mensaje».
    # ------------------------------------------------------------------

    @rx.event
    def start_edit(self, message_id: str, content: str) -> None:
        """Entra en modo edición precargando el texto en el compositor."""
        self.editing_message_id = message_id
        self.message_draft = content
        self.reply_to_id = ""
        self.reply_to_alias = ""
        self.reply_to_preview = ""
        self.deleting_message_id = ""
        self.reacting_message_id = ""
        self.messages_error = ""

    @rx.event
    def cancel_edit(self) -> None:
        """Sale del modo edición sin guardar cambios."""
        self.editing_message_id = ""
        self.message_draft = ""

    @rx.event
    def submit_edit(self) -> rx.event.EventSpec | list:
        """Guarda la edición (el backend archiva la versión anterior, Q33)."""
        message_id = self.editing_message_id
        if not message_id:
            return []
        content = self.message_draft.strip()
        if not content:
            self.messages_error = "El mensaje no puede quedar vacío."
            return []
        if len(content) > _MAX_MESSAGE_LENGTH:
            self.messages_error = "El mensaje no puede superar los 4.000 caracteres."
            return []
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/messages/{quote(message_id, safe='')}",
                method="PATCH",
                payload={"content": content},
                request_id=message_id,
            ),
            callback=ConversationState.handle_edit_result,
        )

    @rx.event
    def handle_edit_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        if request_id != self.editing_message_id:
            return []
        self.editing_message_id = ""
        self.message_draft = ""
        if status != 200:
            error_body = body if isinstance(body, dict) else {}
            self.messages_error = self._error_message(error_body, status)
            if status == 401:
                return rx.redirect("/login")
            return []
        if isinstance(body, dict) and body.get("id"):
            self._replace_message(str(body["id"]), body)
        return []

    # ------------------------------------------------------------------
    # Eliminación lógica (§8.4, Q31, Q85): confirmación inline y soft
    # delete; la UI muestra «Se eliminó un mensaje» y las respuestas
    # existentes conservan su referencia con el marcador (Q75).
    # ------------------------------------------------------------------

    @rx.event
    def ask_delete(self, message_id: str) -> None:
        """Pide confirmación antes del borrado lógico."""
        self.deleting_message_id = message_id
        self.reacting_message_id = ""

    @rx.event
    def cancel_delete(self) -> None:
        """Cierra la confirmación de borrado."""
        self.deleting_message_id = ""

    @rx.event
    def confirm_delete(self) -> rx.event.EventSpec | list:
        """Elimina el mensaje propio (borrado lógico en el backend)."""
        message_id = self.deleting_message_id
        if not message_id:
            return []
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/messages/{quote(message_id, safe='')}",
                method="DELETE",
                request_id=message_id,
            ),
            callback=ConversationState.handle_delete_result,
        )

    @rx.event
    def handle_delete_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        if request_id != self.deleting_message_id:
            return []
        self.deleting_message_id = ""
        if status != 204:
            error_body = body if isinstance(body, dict) else {}
            self.messages_error = self._error_message(error_body, status)
            if status == 401:
                return [rx.redirect("/login")]
            return []
        self.messages = [
            message
            if message.id != request_id
            else replace(
                message,
                content="Se eliminó un mensaje",
                deleted=True,
                reactions=[],
                poll=None,
            )
            for message in self.messages
        ]
        return []

    # ------------------------------------------------------------------
    # Reporte de mensajes (Iteración 10): confirmación inline con motivo
    # tipificado; el backend congela la instantánea y notifica al admin de
    # plataforma vía Realtime. Solo un reporte por usuario y mensaje.
    # ------------------------------------------------------------------

    reporting_message_id: str = ""
    report_reason: str = "insulto"
    report_detail: str = ""
    is_submitting_report: bool = False

    @rx.event
    def open_report(self, message_id: str) -> None:
        """Abre el panel de reporte sobre una burbuja ajena."""
        self.reporting_message_id = message_id
        self.report_reason = "insulto"
        self.report_detail = ""
        self.reacting_message_id = ""
        self.deleting_message_id = ""

    @rx.event
    def cancel_report(self) -> None:
        """Cierra el panel de reporte."""
        self.reporting_message_id = ""
        self.report_detail = ""

    @rx.event
    def set_report_reason(self, reason: str) -> None:
        """Fija el motivo tipificado del reporte."""
        if reason in _REPORT_REASONS:
            self.report_reason = reason

    @rx.event
    def set_report_detail(self, detail: str) -> None:
        """Guarda el detalle opcional (máximo 500 caracteres)."""
        self.report_detail = detail[:500]

    @rx.event
    def submit_report(self) -> rx.event.EventSpec | list:
        """Envía el reporte del mensaje ajeno al backend (§18.1)."""
        message_id = self.reporting_message_id
        if not message_id:
            return []
        self.is_submitting_report = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/messages/{quote(message_id, safe='')}/report",
                method="POST",
                payload={
                    "reason": self.report_reason,
                    "detail": self.report_detail.strip() or None,
                },
                request_id=message_id,
            ),
            callback=ConversationState.handle_report_result,
        )

    @rx.event
    def handle_report_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_submitting_report = False
        if request_id != self.reporting_message_id:
            return []
        if status in (200, 201):
            self.reporting_message_id = ""
            self.report_detail = ""
            self.messages = [
                replace(message, reported=True) if message.id == request_id else message
                for message in self.messages
            ]
            return []
        error_body = body if isinstance(body, dict) else {}
        self.messages_error = self._error_message(error_body, status)
        self.reporting_message_id = ""
        if status == 401:
            return [rx.redirect("/login")]
        return []

    # ------------------------------------------------------------------
    # Reacciones (§8.5–§8.6, Q12, Q70): una vigente por usuario y mensaje;
    # cambiar reemplaza (PUT) y quitar es borrado lógico (DELETE, 204).
    # ------------------------------------------------------------------

    @rx.event
    def open_reactions(self, message_id: str) -> None:
        """Abre el picker de reacciones sobre una burbuja."""
        self.reacting_message_id = message_id
        self.deleting_message_id = ""

    @rx.event
    def close_reactions(self) -> None:
        """Cierra el picker de reacciones."""
        self.reacting_message_id = ""

    @rx.event
    def toggle_reaction(self, message_id: str, emoji: str) -> rx.event.EventSpec | list:
        """Pone, cambia o quita la reacción propia según el estado actual."""
        if emoji not in _REACTION_EMOJIS or not self.selected_conversation_id:
            return []
        message = next((item for item in self.messages if item.id == message_id), None)
        already_mine = bool(
            message
            and any(
                reaction.emoji == emoji and reaction.reacted_by_me for reaction in message.reactions
            )
        )
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/messages/{quote(message_id, safe='')}/reaction",
                method="DELETE" if already_mine else "PUT",
                payload=None if already_mine else {"emoji": emoji},
                request_id=message_id,
            ),
            callback=ConversationState.handle_reaction_result,
        )

    @rx.event
    def handle_reaction_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        if request_id != self.reacting_message_id:
            return []
        self.reacting_message_id = ""
        if status == 200:
            # PUT devuelve el resumen completo del mensaje (§8.5).
            self._set_reactions(request_id, self._reactions_from_dto(body))
            return []
        if status == 204:
            # DELETE no devuelve cuerpo: se actualiza el chip propio en
            # local y el ingest reconcilia con el resumen del servidor.
            self._remove_own_reaction(request_id)
            return []
        self.messages_error = self._error_message(body if isinstance(body, dict) else {}, status)
        if status == 401:
            return [rx.redirect("/login")]
        return []

    @rx.event
    def send_message(self, _form_data: dict | None = None) -> rx.event.EventSpec | list:
        """Envía un texto y vuelve a leerlo del backend para mostrar el estado real."""
        if self.editing_message_id:
            # El mismo form guarda la edición cuando el chip está activo.
            return self.submit_edit()
        content = self.message_draft.strip()
        if not self.selected_conversation_id and not self.selected_recipient_id:
            self.messages_error = "Selecciona una conversación para enviar un mensaje."
            return []
        if not content:
            self.messages_error = "Escribe un mensaje antes de enviarlo."
            return []
        if len(content) > _MAX_MESSAGE_LENGTH:
            self.messages_error = "El mensaje no puede superar los 4.000 caracteres."
            return []

        self.is_sending = True
        self.messages_error = ""
        # Envío optimista: burbuja propia con reloj hasta la confirmación.
        self.pending_message = content
        payload: dict[str, Any] = {
            "content": content,
            "client_message_id": "__GENERATE_UUID__",
        }
        if self.selected_conversation_id:
            if self.reply_to_id:
                payload["reply_to_message_id"] = self.reply_to_id
            path = f"/api/conversations/{quote(self.selected_conversation_id, safe='')}/messages"
        else:
            # Primer mensaje de un chat nuevo (§7.2.1, Q146): el servidor
            # crea la conversación y las membresías en la misma transacción.
            payload["recipient_id"] = self.selected_recipient_id
            path = "/api/messages/direct"
        return rx.call_script(
            fetch_script(
                path,
                method="POST",
                payload=payload,
                request_id=self.selected_conversation_id or self.selected_recipient_id,
            ).replace(
                json.dumps("__GENERATE_UUID__"),
                "crypto.randomUUID()",
            ),
            callback=ConversationState.handle_send_result,
        )

    @rx.event
    def handle_send_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        if request_id != self.selected_conversation_id and request_id != self.selected_recipient_id:
            return []
        self.is_sending = False
        self.pending_message = ""
        if status not in (200, 201):
            self.messages_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []
        message = body.get("message")
        if not isinstance(message, dict) or not message.get("id"):
            self.messages_error = "El servidor no confirmó el mensaje enviado."
            return []
        self.message_draft = ""
        self.cancel_reply()
        if self.selected_conversation_id:
            return [self._bridge_script("typing('')"), self.load_messages()]
        # Primer mensaje del chat nuevo (§7.2.1): la conversación ya existe y
        # el bridge empieza a seguir su topic de Realtime.
        conversation_id = body.get("conversation_id")
        if isinstance(conversation_id, str) and conversation_id:
            self.selected_conversation_id = conversation_id
            self.selected_recipient_id = ""
            return [
                self._bridge_script("typing('')"),
                self._bridge_script(f"setActiveConversation({json.dumps(conversation_id)})"),
                self.load_messages(),
            ]
        return [self._bridge_script("typing('')")]

    @rx.event
    def set_search_query(self, value: str) -> rx.event.EventSpec | None:
        """Filtra los chats en local y busca personas por alias (§6.1, Q112)."""
        self.search_query = value
        query = value.strip()
        if len(query) < 2:
            self.user_results = []
            self.is_searching_users = False
            return None
        self.is_searching_users = True
        return rx.call_script(
            fetch_script(f"/api/users/search?q={quote(query, safe='')}"),
            callback=ConversationState.handle_users_result,
        )

    @rx.event
    def handle_users_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, _ = parse_response(result)
        self.is_searching_users = False
        if status != 200:
            if status == 401:
                return rx.redirect("/login")
            self.user_results = []
            return []
        results = body.get("results")
        if not isinstance(results, list):
            self.user_results = []
            return []
        parsed: list[UserItem] = []
        for item in results:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            display_name = str(item.get("display_name") or item.get("alias") or "Usuario")
            parsed.append(
                UserItem(
                    id=str(item["id"]),
                    alias=str(item.get("alias") or ""),
                    display_name=display_name,
                    initials=self._initials_from_name(display_name),
                    avatar_url=str(item.get("avatar_url") or ""),
                )
            )
        self.user_results = parsed
        return []

    @rx.event
    def select_user(
        self, user_id: str, alias: str, display_name: str, avatar_url: str
    ) -> rx.event.EventSpec | list:
        """Abre el chat privado existente o la vista previa temporal (§7.2, Q20)."""
        if not user_id:
            return []
        self.typing_names = []
        self.search_query = ""
        self.user_results = []
        self.selected_conversation_id = ""
        self.selected_conversation_name = ""
        self.selected_conversation_initials = "CH"
        self.selected_conversation_avatar_url = ""
        self.selected_conversation_members_count = 0
        self.selected_recipient_id = user_id
        self.selected_recipient_alias = alias
        self.selected_recipient_name = display_name
        self.selected_recipient_initials = self._initials_from_name(display_name)
        self.selected_recipient_avatar_url = avatar_url
        self.messages = []
        self.messages_error = ""
        self.cursor_created_at = ""
        self.cursor_id = ""
        self.cancel_reply()
        self.pending_message = ""
        self.editing_message_id = ""
        self.deleting_message_id = ""
        self.reacting_message_id = ""
        self.new_message_ids = []
        self.new_messages_count = 0
        self.member_names_by_id = {}
        self._reset_poll_ui_state()
        return [
            self._bridge_script("setActiveConversation('')"),
            rx.call_script(
                fetch_script(
                    "/api/conversations/direct",
                    method="POST",
                    payload={"recipient_id": user_id},
                    request_id=user_id,
                ),
                callback=ConversationState.handle_select_user_result,
            ),
        ]

    @rx.event
    def handle_select_user_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        """Reutiliza la conversación existente o queda en modo temporal."""
        status, body, request_id = parse_response(result)
        if request_id != self.selected_recipient_id:
            return []
        if status != 200:
            self.messages_error = self._error_message(body, status)
            if status == 401:
                return rx.redirect("/login")
            return []
        conversation_id = body.get("conversation_id")
        if not isinstance(conversation_id, str) or not conversation_id:
            # Chat temporal (Q146): la conversación nace con el primer mensaje.
            return []
        self.selected_conversation_id = conversation_id
        conversation = body.get("conversation")
        if isinstance(conversation, dict):
            self.selected_conversation_name = str(
                conversation.get("name") or self.selected_recipient_name
            )
            self.selected_conversation_initials = str(
                conversation.get("initials") or self.selected_recipient_initials
            )
            avatar = conversation.get("avatar_url")
            self.selected_conversation_avatar_url = avatar if isinstance(avatar, str) else ""
            self.selected_conversation_members_count = self._int_value(
                conversation.get("members_count")
            )
        else:
            self.selected_conversation_name = self.selected_recipient_name
            self.selected_conversation_initials = self.selected_recipient_initials
            self.selected_conversation_avatar_url = self.selected_recipient_avatar_url
        self.selected_recipient_id = ""
        # Un solo callback: primero suscribe el topic y luego carga historial.
        return [
            self._bridge_script(f"setActiveConversation({json.dumps(conversation_id)})"),
            self.load_conversation_detail(),
            self.load_messages(),
        ]

    # ------------------------------------------------------------------
    # Creación de grupos (§7.3)
    # ------------------------------------------------------------------

    def _reset_group_composer(self) -> None:
        self.is_group_composer_open = False
        self.group_name_draft = ""
        self.group_member_query = ""
        self.group_member_results = []
        self.group_selected_ids = []
        self.group_selected_members = []
        self.group_selected_interest_ids = []
        self.is_searching_group_members = False
        self.is_creating_group = False
        self.group_form_error = ""

    @rx.event
    def open_group_composer(self) -> rx.event.EventSpec | list:
        self._reset_group_composer()
        self.is_group_composer_open = True
        # Intereses del catálogo para asignarlos ya en la creación (Iter. 11).
        return rx.call_script(
            fetch_script("/api/interests"),
            callback=ConversationState.handle_group_interest_catalog,
        )

    @rx.event
    def handle_group_interest_catalog(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        if status != 200 or not isinstance(body, list):
            return []
        items: list[GroupInterestOption] = []
        for categoria in body:
            if not isinstance(categoria, dict):
                continue
            for interes in categoria.get("interests") or []:
                if isinstance(interes, dict) and interes.get("id"):
                    items.append(
                        GroupInterestOption(
                            id=str(interes["id"]), name=str(interes.get("name") or "")
                        )
                    )
        self.group_interest_catalog = items
        return []

    @rx.event
    def toggle_group_interest(self, interest_id: str) -> None:
        """Selecciona/deselecciona intereses del grupo; máximo 5 (Q121)."""
        if interest_id in self.group_selected_interest_ids:
            self.group_selected_interest_ids = [
                item for item in self.group_selected_interest_ids if item != interest_id
            ]
        elif len(self.group_selected_interest_ids) < 5:
            self.group_selected_interest_ids = [
                *self.group_selected_interest_ids,
                interest_id,
            ]

    @rx.event
    def close_group_composer(self) -> None:
        self._reset_group_composer()

    @rx.event
    def set_group_name(self, value: str) -> None:
        self.group_name_draft = value
        if self.group_form_error and len(value.strip()) >= 3:
            self.group_form_error = ""

    @rx.event
    def set_group_member_query(self, value: str) -> rx.event.EventSpec | None:
        self.group_member_query = value
        query = value.strip()
        if len(query) < 2:
            self.group_member_results = []
            self.is_searching_group_members = False
            return None
        self.is_searching_group_members = True
        return rx.call_script(
            fetch_script(f"/api/users/search?q={quote(query, safe='')}"),
            callback=ConversationState.handle_group_member_results,
        )

    @rx.event
    def handle_group_member_results(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, _ = parse_response(result)
        self.is_searching_group_members = False
        if status != 200:
            if status == 401:
                return rx.redirect("/login")
            self.group_member_results = []
            return []
        results = body.get("results")
        if not isinstance(results, list):
            self.group_member_results = []
            return []
        parsed: list[UserItem] = []
        for item in results:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            display_name = str(item.get("display_name") or item.get("alias") or "Usuario")
            parsed.append(
                UserItem(
                    id=str(item["id"]),
                    alias=str(item.get("alias") or ""),
                    display_name=display_name,
                    initials=self._initials_from_name(display_name),
                    avatar_url=str(item.get("avatar_url") or ""),
                )
            )
        self.group_member_results = parsed
        return []

    @rx.event
    def toggle_group_member(
        self, user_id: str, alias: str, display_name: str, avatar_url: str
    ) -> None:
        if not user_id:
            return
        if user_id in self.group_selected_ids:
            self.group_selected_ids = [uid for uid in self.group_selected_ids if uid != user_id]
            self.group_selected_members = [
                member for member in self.group_selected_members if member.id != user_id
            ]
            self.group_form_error = ""
            return
        if len(self.group_selected_ids) >= 9:
            self.group_form_error = "Un grupo no puede superar 10 integrantes contándote."
            return
        label = display_name.strip() or (f"@{alias}" if alias else "Usuario")
        self.group_selected_ids = [*self.group_selected_ids, user_id]
        self.group_selected_members = [
            *self.group_selected_members,
            UserItem(
                id=user_id,
                alias=alias,
                display_name=label,
                initials=self._initials_from_name(label),
                avatar_url=avatar_url,
            ),
        ]
        self.group_form_error = ""

    @rx.event
    def remove_group_member(self, user_id: str) -> None:
        self.group_selected_ids = [uid for uid in self.group_selected_ids if uid != user_id]
        self.group_selected_members = [
            member for member in self.group_selected_members if member.id != user_id
        ]

    @rx.event
    def create_group(self) -> rx.event.EventSpec | list:
        name = " ".join(self.group_name_draft.split())
        if len(name) < 3:
            self.group_form_error = "El nombre del grupo necesita al menos 3 caracteres."
            return []
        if len(self.group_selected_ids) < 2:
            self.group_form_error = "Un grupo necesita al menos 3 integrantes contándote."
            return []
        if self.is_creating_group:
            return []
        self.group_form_error = ""
        self.is_creating_group = True
        return rx.call_script(
            fetch_script(
                "/api/conversations/groups",
                method="POST",
                payload={
                    "name": name,
                    "member_ids": self.group_selected_ids,
                    "interest_ids": self.group_selected_interest_ids,
                },
                request_id="create-group",
            ),
            callback=ConversationState.handle_create_group_result,
        )

    @rx.event
    def handle_create_group_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, _ = parse_response(result)
        self.is_creating_group = False
        if status == 401:
            return rx.redirect("/login")
        if status != 201:
            self.group_form_error = self._error_message(body, status)
            return []
        conversation_id = str(body.get("id") or "")
        name = str(body.get("name") or "").strip()
        members = body.get("members")
        members_count = (
            len(members)
            if isinstance(members, list) and members
            else len(self.group_selected_ids) + 1
        )
        if not conversation_id or not name:
            self.group_form_error = "El servidor devolvió una respuesta no válida."
            return []
        self._reset_group_composer()
        conversation = ConversationItem(
            id=conversation_id,
            name=name,
            initials=self._initials_from_name(name),
            avatar_url="",
            preview="Sin mensajes aún",
            last_message_at="",
            unread_count=0,
            members_count=members_count,
            sort_key="",
        )
        return [*self._select_and_load(conversation), self.load_conversations()]

    @rx.event
    def set_message_draft(self, value: str) -> rx.event.EventSpec | None:
        """Guarda el borrador y avisa al bridge para emitir `typing` (Q96)."""
        self.message_draft = value
        return self._bridge_script(f"typing({json.dumps(value)})")

    # ------------------------------------------------------------------
    # Actualizaciones en vivo (Supabase Realtime → ingest → modify_state)
    # ------------------------------------------------------------------

    def apply_realtime_update(self, update: dict[str, Any]) -> None:
        """Aplica un cambio ya autorizado y releído por el backend (§9.2).

        Corre dentro de `App.modify_state`, así que cada asignación marca el
        delta que Reflex entrega al navegador. `summary` manda sobre la
        bandeja (preview, no leídos, orden); `message`/`messages` mantienen
        el historial abierto al día.
        """
        conversation_id = str(update.get("conversation_id") or "")
        if not conversation_id:
            return

        if update.get("remove"):
            self._remove_conversation(conversation_id)
            return

        summary = update.get("summary")
        if isinstance(summary, dict):
            self._merge_summary(summary)

        if conversation_id != self.selected_conversation_id:
            return

        kind = str(update.get("kind") or "")
        if kind == "typing":
            names = update.get("names")
            self.typing_names = (
                [str(name) for name in names if name] if isinstance(names, list) else []
            )
            return
        if kind == "membership":
            incoming = update.get("messages")
            if isinstance(incoming, list):
                self._merge_read_states(incoming)
            return
        if kind == "conversation":
            return

        message = update.get("message")
        if isinstance(message, dict):
            # Pista de UX (§9): si el usuario estaba al final del chat, el
            # mensaje nuevo se ve de inmediato y no hace falta la píldora.
            at_bottom = update.get("viewport") == "bottom"
            self._upsert_live_message(message, notify=not at_bottom)

    def _merge_summary(self, summary: dict[str, Any]) -> None:
        """Reemplaza o inserta el resumen de la bandeja y reordena por fecha."""
        item = self._conversation_from_dto(summary)
        if item is None:
            return
        others = [conversation for conversation in self.conversations if conversation.id != item.id]
        self.conversations = sorted(
            [*others, item],
            key=lambda conversation: conversation.sort_key,
            reverse=True,
        )
        self.total_unread = sum(conversation.unread_count for conversation in self.conversations)
        if item.id == self.selected_conversation_id:
            self.selected_conversation_name = item.name
            self.selected_conversation_initials = item.initials
            self.selected_conversation_avatar_url = item.avatar_url
            self.selected_conversation_members_count = item.members_count

    def _remove_conversation(self, conversation_id: str) -> None:
        """Quita una conversación revocada/oculta de la bandeja y del chat."""
        self.conversations = [
            conversation
            for conversation in self.conversations
            if conversation.id != conversation_id
        ]
        self.total_unread = sum(conversation.unread_count for conversation in self.conversations)
        if conversation_id == self.selected_conversation_id:
            self._reset_selected_chat()
            self.typing_names = []

    def _upsert_live_message(self, dto: dict[str, Any], *, notify: bool = True) -> None:
        """Inserta o reemplaza un mensaje del historial abierto."""
        message = self._message_from_dto(dto, self.member_names_by_id)
        if message is None:
            return
        known = {item.id for item in self.messages}
        if message.id in known:
            # El DTO del ingest ya trae el estado vigente (editado, borrado,
            # reacciones y lectura): reemplazar es correcto.
            self.messages = [message if item.id == message.id else item for item in self.messages]
            return
        self.messages = [*self.messages, message]
        if notify and not self._is_own_message(message):
            self.new_message_ids = [*self.new_message_ids, message.id]
            self.new_messages_count = len(self.new_message_ids)

    def _merge_read_states(self, items: list[Any]) -> None:
        """Actualiza ✓✓ de los mensajes visibles sin tocar el historial."""
        reads = {
            str(item.get("id")): item for item in items if isinstance(item, dict) and item.get("id")
        }
        merged: list[MessageItem] = []
        for current in self.messages:
            fresh = reads.get(current.id)
            parsed = self._message_from_dto(fresh) if isinstance(fresh, dict) else None
            merged.append(replace(current, read=parsed.read) if parsed is not None else current)
        self.messages = merged

    def _is_own_message(self, message: MessageItem) -> bool:
        """Si el mensaje lo escribió este usuario (no dispara la píldora)."""
        return bool(self.current_alias) and message.author_alias == self.current_alias

    def _conversation_from_dto(self, item: dict[str, Any]) -> ConversationItem | None:
        """Resumen de la bandeja (§3.6) a item de la lista."""
        if not item.get("id"):
            return None
        return ConversationItem(
            id=str(item["id"]),
            name=str(item.get("name") or "Conversación"),
            initials=str(item.get("initials") or "CH"),
            avatar_url=str(item.get("avatar_url") or ""),
            preview=str(item.get("last_message_preview") or "Sin mensajes aún"),
            last_message_at=self._format_time(str(item.get("last_message_at") or "")),
            unread_count=self._int_value(item.get("unread_count")),
            members_count=self._int_value(item.get("members_count")),
            sort_key=str(item.get("last_message_at") or ""),
        )

    @rx.event
    def handle_refresh_result(self, result: Any) -> list[rx.event.EventSpec]:
        """Resincroniza el historial tras reconectar o perder un canal."""
        status, body, request_id = parse_response(result)
        if request_id != self.selected_conversation_id:
            return []
        if status != 200:
            if status == 401:
                return [rx.redirect("/login")]
            return []
        parsed, next_created_at, next_id = self._parse_message_page(body)
        if parsed is None:
            return []
        known = {message.id for message in self.messages}
        if len(self.messages) > len(parsed):
            # El usuario cargó páginas anteriores: conserva el historial y
            # solo añade los mensajes nuevos que falten al final.
            self.messages = [
                *self.messages,
                *[message for message in parsed if message.id not in known],
            ]
        else:
            # La lista se reemplaza por la página más reciente: el cursor debe
            # seguirla. Si no, cuando el chat crece estando abierto el botón
            # «Cargar mensajes anteriores» desaparece aunque haya historial.
            self.messages = parsed
            self.cursor_created_at = next_created_at
            self.cursor_id = next_id
        fresh = [message.id for message in parsed if message.id not in known]
        if fresh:
            # Notificación visual interna (roadmap Iteración 5): el script de
            # scroll confirma si la vista estaba al final; si no, la píldora
            # avisa y las burbujas nuevas quedan resaltadas.
            self.new_message_ids = fresh
            self.new_messages_count = len(fresh)
        self._refresh_poll_voter_names()
        return self.mark_conversation_read()

    @rx.event
    def mark_conversation_read(self) -> rx.event.EventSpec | list:
        """Marca la lectura del último mensaje visible (§7.10, Q60).

        Solo con la pestaña visible (`only_if_visible`) y sin conversación
        temporal (aún no hay nada que marcar). El backend nunca retrocede
        la marca, así que repetir la llamada es inocuo.
        """
        if not self.selected_conversation_id or not self.messages:
            return []
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.selected_conversation_id, safe='')}/read",
                method="POST",
                payload={"message_id": self.last_message_id},
                request_id=self.selected_conversation_id,
                only_if_visible=True,
            ),
            callback=ConversationState.handle_read_result,
        )

    @rx.event
    def handle_read_result(self, result: Any) -> rx.event.EventSpec | list:
        status, _, _ = parse_response(result)
        if status == 401:
            return rx.redirect("/login")
        # Tras marcar la lectura, la vista baja al último mensaje (o se
        # queda si el usuario estaba leyendo arriba).
        force = self.force_scroll_next
        self.force_scroll_next = False
        return self._scroll_script(force)

    def _scroll_script(self, force: bool) -> rx.event.EventSpec:
        """Pega la vista al último mensaje tras cargar o refrescar.

        Con `force` (primera carga, envío) baja en cuanto haya desbordamiento,
        reintentando hasta 4 s porque React puede pintar los mensajes después
        del evento; en los eventos en vivo solo baja si el usuario ya estaba
        cerca del final, para no arrastrarle la vista mientras lee mensajes
        antiguos. El resultado («scrolled»/«kept») decide si la píldora de
        mensajes nuevos se queda o se limpia.
        """
        condition = "true" if force else "cerca"
        return rx.call_script(
            "(function(){let intentos=0;"
            "const baja=function(){"
            "const box=document.querySelector('.chatly-chat__messages');"
            "if(!box){if(++intentos<40){setTimeout(baja,100);}return;}"
            "if(box.scrollHeight<=box.clientHeight+10){"
            "if(++intentos<40){setTimeout(baja,100);}return;}"
            "const cerca=box.scrollHeight-box.scrollTop-box.clientHeight<120;"
            "if(" + condition + "){box.scrollTop=box.scrollHeight;return 'scrolled';}"
            "return 'kept';};"
            "return baja()||'pending';})()",
            callback=ConversationState.handle_scroll_done,
        )

    @rx.event
    def handle_scroll_done(self, result: Any) -> None:
        """Limpia la píldora de mensajes nuevos si la vista ya bajó al final."""
        if result == "scrolled":
            self.new_message_ids = []
            self.new_messages_count = 0

    @rx.event
    def scroll_to_new_messages(self) -> rx.event.EventSpec:
        """Baja a los mensajes nuevos señalados por la píldora."""
        return self._scroll_script(True)

    @rx.var
    def last_message_id(self) -> str:
        """Id del último mensaje cargado, para marcar la lectura (§7.10)."""
        return self.messages[-1].id if self.messages else ""

    def _replace_message(self, message_id: str, dto: dict[str, Any]) -> None:
        """Sustituye un mensaje del historial por el `Message` actualizado."""
        message = self._message_from_dto(dto, self.member_names_by_id)
        if message is None:
            return
        self.messages = [message if item.id == message_id else item for item in self.messages]

    def _set_reactions(self, message_id: str, reactions: list[ReactionItem]) -> None:
        """Actualiza los chips de reacciones de un mensaje (respuesta §8.5)."""
        self.messages = [
            item if item.id != message_id else replace(item, reactions=reactions)
            for item in self.messages
        ]

    def _remove_own_reaction(self, message_id: str) -> None:
        """Quita el chip propio tras un `DELETE` de reacción (204 sin cuerpo)."""
        self.messages = [
            item
            if item.id != message_id
            else replace(
                item,
                reactions=[
                    replace(reaction, count=reaction.count - 1, reacted_by_me=False)
                    if reaction.reacted_by_me and reaction.count > 1
                    else reaction
                    for reaction in item.reactions
                    if not (reaction.reacted_by_me and reaction.count <= 1)
                ],
            )
            for item in self.messages
        ]

    def _select_and_load(self, conversation: ConversationItem) -> rx.event.EventSpec | list:
        self.typing_names = []
        self.selected_conversation_id = conversation.id
        self.selected_conversation_name = conversation.name
        self.selected_conversation_initials = conversation.initials
        self.selected_conversation_avatar_url = conversation.avatar_url
        self.selected_conversation_members_count = conversation.members_count
        self.messages = []
        self.messages_error = ""
        self.cursor_created_at = ""
        self.cursor_id = ""
        self.cancel_reply()
        self.pending_message = ""
        self.editing_message_id = ""
        self.deleting_message_id = ""
        self.reacting_message_id = ""
        self.new_message_ids = []
        self.new_messages_count = 0
        self.member_names_by_id = {}
        self._reset_poll_ui_state()
        self.is_loading_messages = True
        path = f"/api/conversations/{quote(conversation.id, safe='')}/messages?limit=50"
        return [
            self._bridge_script(f"setActiveConversation({json.dumps(conversation.id)})"),
            self.load_conversation_detail(),
            rx.call_script(
                fetch_script(path, request_id=conversation.id),
                callback=ConversationState.handle_messages_result,
            ),
        ]

    # ------------------------------------------------------------------
    # Encuestas y votaciones (§8.7–§8.12)
    # ------------------------------------------------------------------

    @rx.event
    def load_conversation_detail(self) -> rx.event.EventSpec | list:
        """Carga los integrantes del chat para mostrar nombres de votantes (Q9)."""
        if not self.selected_conversation_id:
            return []
        path = f"/api/conversations/{quote(self.selected_conversation_id, safe='')}"
        return rx.call_script(
            fetch_script(path, request_id=self.selected_conversation_id),
            callback=ConversationState.handle_conversation_detail_result,
        )

    @rx.event
    def handle_conversation_detail_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        if request_id != self.selected_conversation_id or status != 200:
            return []
        conversation_type = str(body.get("type") or "")
        self.selected_conversation_type = conversation_type
        members = body.get("members")
        if not isinstance(members, list):
            return []
        names: dict[str, str] = {}
        group_rows: list[GroupMemberItem] = []
        peer: dict[str, Any] | None = None
        for entry in members:
            if not isinstance(entry, dict):
                continue
            user = entry.get("user")
            if not isinstance(user, dict) or not user.get("id"):
                continue
            display_name = str(user.get("display_name") or "").strip()
            alias = str(user.get("alias") or "").strip()
            label = display_name or (f"@{alias}" if alias else "Participante")
            user_id = str(user["id"])
            names[user_id] = label
            active = bool(entry.get("active"))
            if conversation_type == "group" and active:
                partes = [parte for parte in display_name.split() if parte]
                initials = (
                    (partes[0][0] + partes[1][0]).upper()
                    if len(partes) >= 2
                    else (display_name[:2].upper() or "US")
                )
                group_rows.append(
                    GroupMemberItem(
                        user_id=user_id,
                        display_name=label,
                        alias=alias,
                        avatar_url=str(user.get("avatar_url") or ""),
                        initials=initials,
                        role=str(entry.get("role") or "member"),
                        active=True,
                    )
                )
            if (
                conversation_type == "direct"
                and active
                and self.current_user_id
                and user_id != self.current_user_id
            ):
                peer = user
        self.member_names_by_id = names
        self.group_members = sorted(
            group_rows,
            key=lambda row: (row.role != "admin", row.display_name.casefold()),
        )
        if conversation_type == "direct" and peer is not None:
            peer_name = str(peer.get("display_name") or "").strip() or str(
                peer.get("alias") or "Usuario"
            )
            partes = [parte for parte in peer_name.split() if parte]
            self.peer_id = str(peer.get("id") or "")
            self.peer_alias = str(peer.get("alias") or "")
            self.peer_name = peer_name
            self.peer_initials = (
                (partes[0][0] + partes[1][0]).upper()
                if len(partes) >= 2
                else (peer_name[:2].upper() or "CH")
            )
            self.peer_avatar_url = str(peer.get("avatar_url") or "")
        else:
            self.peer_id = ""
            self.peer_alias = ""
            self.peer_name = ""
            self.peer_initials = "CH"
            self.peer_avatar_url = ""
        self._refresh_poll_voter_names()
        # El panel del administrador (descubribilidad y solicitudes) comparte
        # esta lectura del detalle; solo se activa en grupos (Iteración 8).
        if str(body.get("type") or "") == "group":
            from Chatly.state.group_admin_state import GroupAdminState

            return GroupAdminState.load_panel(self.selected_conversation_id)
        return []

    @rx.event
    def open_poll_composer(self) -> None:
        """Abre el formulario inline para crear una encuesta (§8.7)."""
        if not self.selected_conversation_id:
            return
        self.cancel_reply()
        self.cancel_edit()
        self.is_poll_composer_open = True
        self.poll_question_draft = ""
        self.poll_option_drafts = ["", ""]
        self.poll_form_error = ""

    @rx.event
    def close_poll_composer(self) -> None:
        """Cierra el formulario inline de creación de encuesta."""
        self.is_poll_composer_open = False
        self.poll_question_draft = ""
        self.poll_option_drafts = ["", ""]
        self.poll_form_error = ""

    @rx.event
    def set_poll_question_draft(self, value: str) -> None:
        self.poll_question_draft = value
        self.poll_form_error = ""

    @rx.event
    def set_poll_option_draft(self, index: int, value: str) -> None:
        if 0 <= index < len(self.poll_option_drafts):
            updated = list(self.poll_option_drafts)
            updated[index] = value
            self.poll_option_drafts = updated
            self.poll_form_error = ""

    @rx.event
    def add_poll_option(self) -> None:
        if len(self.poll_option_drafts) < _POLL_OPTIONS_MAX:
            self.poll_option_drafts = [*self.poll_option_drafts, ""]
            self.poll_form_error = ""

    @rx.event
    def remove_poll_option(self, index: int) -> None:
        if len(self.poll_option_drafts) > _POLL_OPTIONS_MIN and 0 <= index < len(
            self.poll_option_drafts
        ):
            self.poll_option_drafts = [
                opt for idx, opt in enumerate(self.poll_option_drafts) if idx != index
            ]
            self.poll_form_error = ""

    @rx.event
    def create_poll(self, _form_data: dict | None = None) -> rx.event.EventSpec | list:
        """Envía `POST /api/conversations/{id}/polls` (§8.7)."""
        if not self.selected_conversation_id or self.is_submitting_poll:
            return []
        error = self._validate_poll_draft(self.poll_question_draft, self.poll_option_drafts)
        if error:
            self.poll_form_error = error
            return []
        clean_question = self.poll_question_draft.strip()
        clean_options = [opt.strip() for opt in self.poll_option_drafts]
        self.is_submitting_poll = True
        self.poll_form_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/conversations/{quote(self.selected_conversation_id, safe='')}/polls",
                method="POST",
                payload={"question": clean_question, "options": clean_options},
                request_id=self.selected_conversation_id,
            ),
            callback=ConversationState.handle_create_poll_result,
        )

    @rx.event
    def handle_create_poll_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        self.is_submitting_poll = False
        if request_id != self.selected_conversation_id:
            return []
        if status != 201:
            self.poll_form_error = self._error_message(
                body if isinstance(body, dict) else {}, status
            )
            if status == 401:
                return rx.redirect("/login")
            return []
        self.close_poll_composer()
        message_dto = body.get("message") if isinstance(body, dict) else None
        if isinstance(message_dto, dict) and message_dto.get("id"):
            self._upsert_live_message(message_dto, notify=False)
            self.force_scroll_next = True
            return self.mark_conversation_read()
        return self.load_messages()

    @rx.event
    def toggle_poll_voters(self, option_id: str) -> None:
        """Expande o contrae la lista de votantes de una opción (Q9)."""
        if not option_id:
            return
        self.expanded_voters_option_id = (
            "" if self.expanded_voters_option_id == option_id else option_id
        )

    @rx.event
    def vote_poll(self, poll_id: str, option_id: str) -> rx.event.EventSpec | list:
        """Emite o cambia el voto con actualización optimista (§8.12, Q23/Q69)."""
        if not poll_id or not option_id or self.is_sending:
            return []
        current_poll = self._find_poll(poll_id)
        if current_poll is None or current_poll.status != "open":
            return []
        if current_poll.my_option_id == option_id:
            return []

        self._pending_vote_backup = {**self._pending_vote_backup, poll_id: current_poll}
        self._apply_poll_to_messages(poll_id, self._optimistic_vote_poll(current_poll, option_id))
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/polls/{quote(poll_id, safe='')}/vote",
                method="PUT",
                payload={"option_id": option_id},
                request_id=poll_id,
            ),
            callback=ConversationState.handle_vote_poll_result,
        )

    @rx.event
    def handle_vote_poll_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        backup = self._pending_vote_backup.pop(request_id, None)
        if status != 200:
            if backup is not None:
                self._apply_poll_to_messages(request_id, backup)
            self.messages_error = self._error_message(
                body if isinstance(body, dict) else {}, status
            )
            if status == 401:
                return rx.redirect("/login")
            return []
        parsed = self._poll_from_dto(body, self.member_names_by_id)
        if parsed is not None:
            self._apply_poll_to_messages(parsed.id, parsed)
        return []

    @rx.event
    def start_edit_poll(self, poll_id: str) -> None:
        """Entra en modo edición inline de pregunta y opciones antes de votos (§8.9)."""
        poll = self._find_poll(poll_id)
        if poll is None or not poll.can_edit:
            return
        self.editing_poll_id = poll.id
        self.edit_poll_question = poll.question
        self.edit_poll_options = [opt.text for opt in poll.options] or ["", ""]
        self.edit_poll_error = ""
        self.deleting_poll_id = ""

    @rx.event
    def cancel_edit_poll(self) -> None:
        self.editing_poll_id = ""
        self.edit_poll_question = ""
        self.edit_poll_options = []
        self.edit_poll_error = ""

    @rx.event
    def set_edit_poll_question(self, value: str) -> None:
        self.edit_poll_question = value
        self.edit_poll_error = ""

    @rx.event
    def set_edit_poll_option(self, index: int, value: str) -> None:
        if 0 <= index < len(self.edit_poll_options):
            updated = list(self.edit_poll_options)
            updated[index] = value
            self.edit_poll_options = updated
            self.edit_poll_error = ""

    @rx.event
    def add_edit_poll_option(self) -> None:
        if len(self.edit_poll_options) < _POLL_OPTIONS_MAX:
            self.edit_poll_options = [*self.edit_poll_options, ""]
            self.edit_poll_error = ""

    @rx.event
    def remove_edit_poll_option(self, index: int) -> None:
        if len(self.edit_poll_options) > _POLL_OPTIONS_MIN and 0 <= index < len(
            self.edit_poll_options
        ):
            self.edit_poll_options = [
                opt for idx, opt in enumerate(self.edit_poll_options) if idx != index
            ]
            self.edit_poll_error = ""

    @rx.event
    def submit_edit_poll(self, _form_data: dict | None = None) -> rx.event.EventSpec | list:
        """Guarda cambios de pregunta/opciones (`PATCH /api/polls/{id}`, §8.9)."""
        poll_id = self.editing_poll_id
        if not poll_id or self.is_sending:
            return []
        error = self._validate_poll_draft(self.edit_poll_question, self.edit_poll_options)
        if error:
            self.edit_poll_error = error
            return []
        self.is_sending = True
        self.edit_poll_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/polls/{quote(poll_id, safe='')}",
                method="PATCH",
                payload={
                    "question": self.edit_poll_question.strip(),
                    "options": [opt.strip() for opt in self.edit_poll_options],
                },
                request_id=poll_id,
            ),
            callback=ConversationState.handle_edit_poll_result,
        )

    @rx.event
    def handle_edit_poll_result(self, result: Any) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        if request_id != self.editing_poll_id:
            return []
        if status != 200:
            self.edit_poll_error = self._error_message(
                body if isinstance(body, dict) else {}, status
            )
            if status == 401:
                return rx.redirect("/login")
            return []
        self.cancel_edit_poll()
        parsed = self._poll_from_dto(body, self.member_names_by_id)
        if parsed is not None:
            self._apply_poll_to_messages(parsed.id, parsed)
        return []

    @rx.event
    def close_poll(self, poll_id: str) -> rx.event.EventSpec | list:
        """Cierra la encuesta definitivamente (`POST /api/polls/{id}/close`, §8.10)."""
        if not poll_id or self.is_sending:
            return []
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/polls/{quote(poll_id, safe='')}/close",
                method="POST",
                request_id=poll_id,
            ),
            callback=ConversationState.handle_close_poll_result,
        )

    @rx.event
    def handle_close_poll_result(
        self, result: Any
    ) -> list[rx.event.EventSpec] | rx.event.EventSpec:
        status, body, _ = parse_response(result)
        self.is_sending = False
        if status != 200:
            self.messages_error = self._error_message(
                body if isinstance(body, dict) else {}, status
            )
            if status == 401:
                return rx.redirect("/login")
            return []
        parsed = self._poll_from_dto(body, self.member_names_by_id)
        if parsed is not None:
            self._apply_poll_to_messages(parsed.id, parsed)
        return []

    @rx.event
    def ask_delete_poll(self, poll_id: str) -> None:
        self.deleting_poll_id = poll_id
        self.editing_poll_id = ""

    @rx.event
    def cancel_delete_poll(self) -> None:
        self.deleting_poll_id = ""

    @rx.event
    def confirm_delete_poll(self) -> rx.event.EventSpec | list:
        """Elimina lógicamente una encuesta sin votos (`DELETE /api/polls/{id}`, §8.11)."""
        poll_id = self.deleting_poll_id
        if not poll_id or self.is_sending:
            return []
        self.is_sending = True
        self.messages_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/polls/{quote(poll_id, safe='')}",
                method="DELETE",
                request_id=poll_id,
            ),
            callback=ConversationState.handle_delete_poll_result,
        )

    @rx.event
    def handle_delete_poll_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_sending = False
        if request_id != self.deleting_poll_id:
            return []
        self.deleting_poll_id = ""
        if status != 204:
            self.messages_error = self._error_message(
                body if isinstance(body, dict) else {}, status
            )
            if status == 401:
                return [rx.redirect("/login")]
            return []
        self.messages = [
            item
            if not (item.poll is not None and item.poll.id == request_id)
            else replace(
                item,
                content="Se eliminó un mensaje",
                deleted=True,
                reactions=[],
                poll=None,
            )
            for item in self.messages
        ]
        return []

    @staticmethod
    def _validate_poll_draft(question: str, options: list[str]) -> str:
        """Validación en español compartida entre creación y edición (Q88)."""
        clean_question = question.strip()
        if not _POLL_QUESTION_MIN <= len(clean_question) <= _POLL_QUESTION_MAX:
            return (
                f"La pregunta debe tener entre {_POLL_QUESTION_MIN} y "
                f"{_POLL_QUESTION_MAX} caracteres."
            )
        if not _POLL_OPTIONS_MIN <= len(options) <= _POLL_OPTIONS_MAX:
            return (
                f"La encuesta debe tener entre {_POLL_OPTIONS_MIN} y {_POLL_OPTIONS_MAX} opciones."
            )
        seen: set[str] = set()
        for option in options:
            clean_opt = option.strip()
            if not _POLL_OPTION_MAX >= len(clean_opt) >= 1:
                return f"Cada opción debe tener entre 1 y {_POLL_OPTION_MAX} caracteres."
            key = clean_opt.casefold()
            if key in seen:
                return "No puedes repetir opciones en la misma encuesta."
            seen.add(key)
        return ""

    def _find_poll(self, poll_id: str) -> PollItem | None:
        for item in self.messages:
            if item.poll is not None and item.poll.id == poll_id:
                return item.poll
        return None

    def _apply_poll_to_messages(self, poll_id: str, poll: PollItem) -> None:
        self.messages = [
            item
            if not (item.poll is not None and item.poll.id == poll_id)
            else replace(item, content=poll.question, poll=poll)
            for item in self.messages
        ]

    def _optimistic_vote_poll(self, poll: PollItem, option_id: str) -> PollItem:
        previous_id = poll.my_option_id
        new_total = poll.total_votes + (0 if previous_id else 1)
        updated_options: list[PollOptionItem] = []
        for opt in poll.options:
            votes = opt.votes
            if opt.id == previous_id and votes > 0:
                votes -= 1
            if opt.id == option_id:
                votes += 1
            pct = round(votes * 100 / new_total) if new_total > 0 else 0
            updated_options.append(
                replace(
                    opt,
                    votes=votes,
                    percentage=pct,
                    voted_by_me=(opt.id == option_id),
                )
            )
        return replace(
            poll,
            options=updated_options,
            total_votes=new_total,
            my_option_id=option_id,
            can_edit=False,
            can_delete=False,
        )

    def _refresh_poll_voter_names(self) -> None:
        """Actualiza los nombres de votantes en las encuestas cargadas."""
        if not self.member_names_by_id:
            return
        names_map = self.member_names_by_id
        updated_messages: list[MessageItem] = []
        for item in self.messages:
            if item.poll is None:
                updated_messages.append(item)
                continue
            updated_options = [
                replace(
                    opt,
                    voter_names=[names_map.get(uid, "Participante") for uid in opt.voter_ids],
                )
                for opt in item.poll.options
            ]
            updated_messages.append(replace(item, poll=replace(item.poll, options=updated_options)))
        self.messages = updated_messages

    @staticmethod
    def _bridge_script(code: str) -> rx.event.EventSpec:
        """Invoca una función del bridge JS sin romper la UI si no cargó.

        El bridge vive en `assets/js/realtime-bridge.js` y se expone como
        `window.ChatlyRealtime`; el script se evalúa como expresión, así que
        la llamada va dentro de una IIFE que protege con `try`.
        """
        return rx.call_script(
            "(function(){try{if(window.ChatlyRealtime){window.ChatlyRealtime."
            + code
            + ";}}catch(e){}})()"
        )

    @staticmethod
    def _initials_from_name(name: str) -> str:
        """Iniciales para el avatar de un resultado de búsqueda."""
        words = name.split()
        if not words:
            return "CH"
        if len(words) == 1:
            return words[0][:2].upper()
        return (words[0][0] + words[1][0]).upper()

    @staticmethod
    def _error_message(body: dict[str, Any], status: int) -> str:
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return str(error["message"])
        if status == 0:
            return (
                "No se pudo conectar con el servidor. Comprueba tu conexión e inténtalo otra vez."
            )
        if status == 401:
            return "Tu sesión ha caducado. Inicia sesión de nuevo."
        if status == 403:
            return "No tienes permiso para consultar esta conversación."
        if status == 404:
            return "La conversación ya no está disponible."
        return "No se pudo completar la solicitud. Inténtalo otra vez."

    @staticmethod
    def _int_value(value: object) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    @staticmethod
    def _format_time(value: str) -> str:
        if not value:
            return ""
        try:
            timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
        if timestamp.tzinfo:
            return timestamp.astimezone().strftime("%H:%M")
        return timestamp.strftime("%H:%M")
