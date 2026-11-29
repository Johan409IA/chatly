import os
from typing import Optional
import httpx
import reflex as rx

API_BASE_URL = os.getenv("CHAT_API_URL", "http://localhost:8000/api")
ALLOWED_EMOJIS = ["👍", "❤️", "😂", "😮", "😢", "🙏", "🔥"]


class ReactionItem(rx.Base):
    emoji: str
    count: int
    user_reacted: bool


class ReplyItem(rx.Base):
    id: str
    sender_name: str
    content: str
    is_deleted: bool = False


class MessageItem(rx.Base):
    id: str
    sender_id: str
    sender_name: str
    content: str
    created_at: str
    edited_at: Optional[str] = None
    is_deleted: bool = False
    reply_to: Optional[ReplyItem] = None
    reactions: list[ReactionItem] = []


class ChatState(rx.State):
    conversation_id: str = "conv-1"
    current_user_id: str = "user-1"
    auth_token: str = ""

    messages: list[MessageItem] = []
    input_text: str = ""
    loading: bool = False
    error_msg: str = ""

    # Estado de respuesta activa
    replying_to: Optional[MessageItem] = None

    # Estado del modal de edición
    edit_modal_open: bool = False
    editing_message_id: str = ""
    editing_original_content: str = ""
    edit_draft_text: str = ""
    saving_edit: bool = False

    # Menú contextual y selector de emojis por message_id
    open_menu_id: str = ""
    open_picker_id: str = ""

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    async def load_messages(self):
        self.loading = True
        self.error_msg = ""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{API_BASE_URL}/conversations/{self.conversation_id}/messages",
                    headers=self._headers(),
                )
                resp.raise_for_status()
                data = resp.json()
                self.messages = [MessageItem(**m) for m in data]
        except Exception as exc:
            self.error_msg = f"No se pudieron cargar los mensajes: {exc}"
        finally:
            self.loading = False

    def set_reply_target(self, msg: MessageItem):
        self.replying_to = msg
        self.open_menu_id = ""
        self.open_picker_id = ""

    def clear_reply_target(self):
        self.replying_to = None

    def toggle_menu(self, message_id: str):
        self.open_picker_id = ""
        self.open_menu_id = "" if self.open_menu_id == message_id else message_id

    def toggle_picker(self, message_id: str):
        self.open_menu_id = ""
        self.open_picker_id = "" if self.open_picker_id == message_id else message_id

    def close_overlays(self):
        self.open_menu_id = ""
        self.open_picker_id = ""

    async def send_message(self):
        text = self.input_text.strip()
        if not text:
            return

        reply_id = self.replying_to.id if self.replying_to else None
        self.input_text = ""
        self.replying_to = None
        self.error_msg = ""

        payload = {"content": text}
        if reply_id:
            payload["reply_to_id"] = reply_id

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{API_BASE_URL}/conversations/{self.conversation_id}/messages",
                    headers=self._headers(),
                    json=payload,
                )
                resp.raise_for_status()
                created = MessageItem(**resp.json())
                self.messages.append(created)
        except Exception as exc:
            self.error_msg = f"Error al enviar mensaje: {exc}"

    # --- 1. EDICIÓN ---
    def open_edit_modal(self, msg: MessageItem):
        self.open_menu_id = ""
        self.editing_message_id = msg.id
        self.editing_original_content = msg.content
        self.edit_draft_text = msg.content
        self.edit_modal_open = True

    def close_edit_modal(self):
        self.edit_modal_open = False
        self.editing_message_id = ""
        self.editing_original_content = ""
        self.edit_draft_text = ""

    async def save_edited_message(self):
        trimmed = self.edit_draft_text.strip()
        if not trimmed or trimmed == self.editing_original_content:
            self.close_edit_modal()
            return

        self.saving_edit = True
        self.error_msg = ""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.patch(
                    f"{API_BASE_URL}/messages/{self.editing_message_id}",
                    headers=self._headers(),
                    json={"content": trimmed},
                )
                resp.raise_for_status()
                updated_data = resp.json()

            new_content = updated_data.get("content", trimmed)
            new_edited_at = updated_data.get("edited_at") or "editado"

            for idx, msg in enumerate(self.messages):
                if msg.id == self.editing_message_id:
                    self.messages[idx] = msg.copy(
                        update={"content": new_content, "edited_at": new_edited_at}
                    )
                    break

            self.close_edit_modal()
        except Exception as exc:
            self.error_msg = f"Error al editar mensaje: {exc}"
        finally:
            self.saving_edit = False

    # --- 2. ELIMINACIÓN ---
    async def delete_message(self, message_id: str):
        self.open_menu_id = ""
        self.error_msg = ""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.delete(
                    f"{API_BASE_URL}/messages/{message_id}",
                    headers=self._headers(),
                )
                resp.raise_for_status()

            updated_list: list[MessageItem] = []
            for msg in self.messages:
                if msg.id == message_id:
                    msg = msg.copy(
                        update={
                            "is_deleted": True,
                            "content": "",
                            "reactions": [],
                        }
                    )
                elif msg.reply_to is not None and msg.reply_to.id == message_id:
                    msg = msg.copy(
                        update={
                            "reply_to": msg.reply_to.copy(
                                update={"is_deleted": True, "content": ""}
                            )
                        }
                    )
                updated_list.append(msg)

            self.messages = updated_list
        except Exception as exc:
            self.error_msg = f"Error al eliminar mensaje: {exc}"

    # --- 3. REACCIONES ---
    def _apply_local_reaction(self, reactions: list[ReactionItem], emoji: str) -> list[ReactionItem]:
        next_reactions: list[ReactionItem] = []
        found = False

        for r in reactions:
            if r.emoji == emoji:
                found = True
                if r.user_reacted:
                    new_count = r.count - 1
                    if new_count > 0:
                        next_reactions.append(
                            ReactionItem(emoji=r.emoji, count=new_count, user_reacted=False)
                        )
                else:
                    next_reactions.append(
                        ReactionItem(emoji=r.emoji, count=r.count + 1, user_reacted=True)
                    )
            else:
                next_reactions.append(r)

        if not found:
            next_reactions.append(ReactionItem(emoji=emoji, count=1, user_reacted=True))

        return next_reactions

    async def toggle_reaction(self, message_id: str, emoji: str):
        self.open_picker_id = ""
        self.error_msg = ""

        # Actualización optimista inmediata
        for idx, msg in enumerate(self.messages):
            if msg.id == message_id:
                self.messages[idx] = msg.copy(
                    update={"reactions": self._apply_local_reaction(msg.reactions, emoji)}
                )
                break

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{API_BASE_URL}/messages/{message_id}/reactions",
                    headers=self._headers(),
                    json={"emoji": emoji},
                )
                resp.raise_for_status()
                server_data = resp.json()

            server_reactions = [ReactionItem(**item) for item in server_data]
            for idx, msg in enumerate(self.messages):
                if msg.id == message_id:
                    self.messages[idx] = msg.copy(update={"reactions": server_reactions})
                    break
        except Exception as exc:
            self.error_msg = f"Error al sincronizar reacción: {exc}"
            await self.load_messages()


def render_emoji_picker(msg: MessageItem) -> rx.Component:
    return rx.cond(
        ChatState.open_picker_id == msg.id,
        rx.hstack(
            *[
                rx.button(
                    emoji,
                    size="1",
                    variant="ghost",
                    on_click=lambda e=emoji, mid=msg.id: ChatState.toggle_reaction(mid, e),
                    style={"cursor": "pointer", "font_size": "16px"},
                )
                for emoji in ALLOWED_EMOJIS
            ],
            spacing="1",
            padding="4px 8px",
            border_radius="999px",
            bg="white",
            border="1px solid #e2e8f0",
            box_shadow="md",
        ),
        rx.fragment(),
    )


def render_context_menu(msg: MessageItem) -> rx.Component:
    is_own = msg.sender_id == ChatState.current_user_id
    return rx.cond(
        ChatState.open_menu_id == msg.id,
        rx.vstack(
            rx.button(
                "Responder",
                size="2",
                variant="ghost",
                width="100%",
                justify_content="start",
                on_click=lambda m=msg: ChatState.set_reply_target(m),
            ),
            rx.cond(
                is_own,
                rx.vstack(
                    rx.button(
                        "Editar",
                        size="2",
                        variant="ghost",
                        width="100%",
                        justify_content="start",
                        on_click=lambda m=msg: ChatState.open_edit_modal(m),
                    ),
                    rx.button(
                        "Eliminar",
                        size="2",
                        variant="ghost",
                        color_scheme="red",
                        width="100%",
                        justify_content="start",
                        on_click=lambda mid=msg.id: ChatState.delete_message(mid),
                    ),
                    spacing="0",
                    width="100%",
                ),
                rx.fragment(),
            ),
            spacing="1",
            padding="6px",
            min_width="135px",
            border_radius="12px",
            bg="white",
            border="1px solid #e2e8f0",
            box_shadow="lg",
        ),
        rx.fragment(),
    )


def render_reply_preview(msg: MessageItem) -> rx.Component:
    return rx.cond(
        msg.reply_to is not None,
        rx.box(
            rx.text(
                msg.reply_to.sender_name,
                font_size="11px",
                font_weight="bold",
                color="#2563eb",
            ),
            rx.cond(
                msg.reply_to.is_deleted,
                rx.text(
                    "🚫 Se eliminó el mensaje original",
                    font_size="12px",
                    font_style="italic",
                    opacity="0.8",
                ),
                rx.text(
                    msg.reply_to.content,
                    font_size="12px",
                    no_of_lines=2,
                ),
            ),
            padding="6px 10px",
            margin_bottom="6px",
            border_radius="8px",
            border_left="3px solid #3b82f6",
            bg="rgba(0, 0, 0, 0.05)",
        ),
        rx.fragment(),
    )


def render_reactions_bar(msg: MessageItem) -> rx.Component:
    return rx.cond(
        msg.reactions.length() > 0,
        rx.flex(
            rx.foreach(
                msg.reactions,
                lambda r: rx.button(
                    rx.hstack(
                        rx.text(r.emoji, font_size="13px"),
                        rx.text(r.count, font_size="12px", font_weight="medium"),
                        spacing="1",
                        align="center",
                    ),
                    size="1",
                    variant="soft",
                    color_scheme=rx.cond(r.user_reacted, "blue", "gray"),
                    border=rx.cond(r.user_reacted, "1px solid #2563eb", "1px solid #e2e8f0"),
                    border_radius="999px",
                    on_click=lambda mid=msg.id, em=r.emoji: ChatState.toggle_reaction(mid, em),
                    style={"cursor": "pointer"},
                ),
            ),
            gap="4px",
            flex_wrap="wrap",
            margin_top="4px",
        ),
        rx.fragment(),
    )


def render_message_bubble(msg: MessageItem) -> rx.Component:
    is_own = msg.sender_id == ChatState.current_user_id

    # Placeholder cuando el mensaje fue eliminado
    deleted_bubble = rx.hstack(
        rx.box(
            rx.hstack(
                rx.icon("ban", size=14),
                rx.text("Se eliminó un mensaje", font_size="13px", font_style="italic"),
                spacing="2",
                align="center",
            ),
            padding="10px 14px",
            border_radius="16px",
            bg="#f1f5f9",
            color="#94a3b8",
            border="1px solid #e2e8f0",
        ),
        justify=rx.cond(is_own, "end", "start"),
        width="100%",
        padding_y="4px",
    )

    active_bubble = rx.vstack(
        rx.hstack(
            # Acciones rápidas (emoji + menú)
            rx.hstack(
                rx.button(
                    rx.icon("smile", size=15),
                    size="1",
                    variant="ghost",
                    color_scheme="gray",
                    on_click=lambda mid=msg.id: ChatState.toggle_picker(mid),
                ),
                rx.button(
                    rx.icon("ellipsis-vertical", size=15),
                    size="1",
                    variant="ghost",
                    color_scheme="gray",
                    on_click=lambda mid=msg.id: ChatState.toggle_menu(mid),
                ),
                spacing="1",
            ),
            # Burbuja principal
            rx.box(
                rx.cond(
                    ~is_own,
                    rx.text(
                        msg.sender_name,
                        font_size="11px",
                        font_weight="bold",
                        color="#2563eb",
                        margin_bottom="4px",
                    ),
                    rx.fragment(),
                ),
                render_reply_preview(msg),
                rx.text(
                    msg.content,
                    font_size="14px",
                    white_space="pre-wrap",
                ),
                rx.hstack(
                    rx.cond(
                        msg.edited_at is not None,
                        rx.text("editado", font_size="11px", font_style="italic", opacity="0.8"),
                        rx.fragment(),
                    ),
                    rx.text(msg.created_at, font_size="11px", opacity="0.75"),
                    spacing="2",
                    justify="end",
                    margin_top="4px",
                ),
                max_width="460px",
                padding="10px 14px",
                border_radius="16px",
                bg=rx.cond(is_own, "#2563eb", "#ffffff"),
                color=rx.cond(is_own, "#ffffff", "#1e293b"),
                border=rx.cond(is_own, "none", "1px solid #e2e8f0"),
                box_shadow="xs",
            ),
            align="center",
            justify=rx.cond(is_own, "end", "start"),
            width="100%",
        ),
        rx.hstack(
            render_emoji_picker(msg),
            render_context_menu(msg),
            justify=rx.cond(is_own, "end", "start"),
            width="100%",
        ),
        rx.hstack(
            render_reactions_bar(msg),
            justify=rx.cond(is_own, "end", "start"),
            width="100%",
        ),
        spacing="1",
        width="100%",
        padding_y="6px",
    )

    return rx.cond(msg.is_deleted, deleted_bubble, active_bubble)


def edit_modal() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Editar mensaje"),
            rx.text_area(
                value=ChatState.edit_draft_text,
                on_change=ChatState.set_edit_draft_text,
                rows="4",
                width="100%",
                margin_top="8px",
            ),
            rx.hstack(
                rx.dialog.close(
                    rx.button(
                        "Cancelar",
                        variant="soft",
                        color_scheme="gray",
                        on_click=ChatState.close_edit_modal,
                    )
                ),
                rx.button(
                    rx.cond(ChatState.saving_edit, "Guardando...", "Guardar cambios"),
                    disabled=ChatState.saving_edit,
                    on_click=ChatState.save_edited_message,
                ),
                spacing="3",
                justify="end",
                margin_top="14px",
            ),
            max_width="440px",
        ),
        open=ChatState.edit_modal_open,
    )


def index() -> rx.Component:
    return rx.center(
        rx.vstack(
            # Cabecera
            rx.hstack(
                rx.heading("Sala de Chat", size="5"),
                rx.button(
                    rx.icon("refresh-cw", size=15),
                    "Recargar",
                    size="2",
                    variant="soft",
                    on_click=ChatState.load_messages,
                ),
                justify="between",
                align="center",
                width="100%",
                padding="14px 20px",
                bg="white",
                border_bottom="1px solid #e2e8f0",
            ),
            # Banner de error si falla la API
            rx.cond(
                ChatState.error_msg != "",
                rx.callout(
                    ChatState.error_msg,
                    icon="triangle-alert",
                    color_scheme="red",
                    width="100%",
                    border_radius="0",
                ),
                rx.fragment(),
            ),
            # Área de mensajes
            rx.box(
                rx.cond(
                    ChatState.loading,
                    rx.center(rx.spinner(size="3"), padding_y="40px"),
                    rx.vstack(
                        rx.foreach(ChatState.messages, render_message_bubble),
                        spacing="1",
                        width="100%",
                    ),
                ),
                flex="1",
                width="100%",
                overflow_y="auto",
                padding="16px 20px",
                bg="#f8fafc",
                on_click=ChatState.close_overlays,
            ),
            # Barra de respuesta activa
            rx.cond(
                ChatState.replying_to is not None,
                rx.hstack(
                    rx.text(
                        "Respondiendo a ",
                        rx.text.strong(ChatState.replying_to.sender_name),
                        ": ",
                        ChatState.replying_to.content,
                        font_size="12px",
                        color="#475569",
                        no_of_lines=1,
                    ),
                    rx.button(
                        rx.icon("x", size=14),
                        size="1",
                        variant="ghost",
                        color_scheme="gray",
                        on_click=ChatState.clear_reply_target,
                    ),
                    justify="between",
                    align="center",
                    width="100%",
                    padding="8px 16px",
                    bg="#f1f5f9",
                    border_top="1px solid #e2e8f0",
                ),
                rx.fragment(),
            ),
            # Input de envío
            rx.hstack(
                rx.input(
                    value=ChatState.input_text,
                    on_change=ChatState.set_input_text,
                    placeholder="Escribe un mensaje...",
                    flex="1",
                    size="3",
                    on_key_down=lambda key: rx.cond(
                        key == "Enter", ChatState.send_message(), rx.noop()
                    ),
                ),
                rx.button(
                    "Enviar",
                    size="3",
                    on_click=ChatState.send_message,
                ),
                spacing="2",
                width="100%",
                padding="12px 16px",
                bg="white",
                border_top="1px solid #e2e8f0",
            ),
            edit_modal(),
            spacing="0",
            height="88vh",
            max_height="820px",
            width="100%",
            max_width="820px",
            border_radius="16px",
            border="1px solid #e2e8f0",
            overflow="hidden",
            box_shadow="sm",
        ),
        padding="20px",
        min_height="100vh",
        bg="#eef2f6",
        on_mount=ChatState.load_messages,
    )


app = rx.App()
app.add_page(index, title="Chat en Python")

#interface de chat brubuja
