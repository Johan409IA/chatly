"""Componentes de la bandeja y el historial de conversaciones."""

import reflex as rx

from Chatly.components.discover.public_profile_panel import public_profile_panel
from Chatly.components.groups.group_admin_panel import group_admin_panel
from Chatly.components.polls.poll_card import poll_card, poll_composer
from Chatly.components.realtime_bridge import realtime_bridge
from Chatly.state.conversation_state import (
    _REACTION_EMOJIS,
    ConversationItem,
    ConversationState,
    GroupInterestOption,
    GroupMemberItem,
    MessageItem,
    ReactionItem,
    UserItem,
)
from Chatly.state.group_admin_state import AddMemberCandidate, GroupAdminState
from Chatly.state.realtime_state import RealtimeState
from Chatly.state.session_state import SessionState

# Catálogo de motivos del reporte (§18.1): mismo orden y valores que
# `reportes_mensaje.motivo` (backend) y `_REPORT_REASONS` (estado).
_REPORT_REASON_LABELS: tuple[tuple[str, str], ...] = (
    ("insulto", "Insulto"),
    ("amenaza", "Amenaza"),
    ("acoso", "Acoso"),
    ("otro", "Otro"),
)

# Red de nodos del panel central: decorativa, puramente visual.
_NETWORK_NODES: tuple[tuple[int, int, float, str], ...] = (
    (52, 100, 3, "soft"),
    (134, 62, 2.4, "bright"),
    (214, 140, 4.2, "hot"),
    (296, 74, 2.6, "cyan"),
    (372, 168, 3.2, "bright"),
    (452, 96, 2.4, "soft"),
    (530, 186, 4.4, "hot"),
    (612, 112, 2.6, "cyan"),
    (666, 232, 3.2, "bright"),
    (566, 292, 2.4, "soft"),
    (462, 250, 3.2, "bright"),
    (374, 330, 4.2, "hot"),
    (286, 262, 2.6, "cyan"),
    (178, 316, 3.2, "bright"),
    (92, 384, 4.2, "hot"),
    (54, 500, 2.6, "cyan"),
    (150, 448, 3.2, "bright"),
    (230, 388, 2.4, "soft"),
    (312, 462, 4, "bright"),
    (408, 410, 3, "cyan"),
    (500, 478, 2.4, "soft"),
    (588, 404, 4.2, "hot"),
    (656, 500, 3, "cyan"),
    (546, 584, 2.6, "soft"),
    (438, 566, 3.2, "bright"),
    (338, 640, 4, "hot"),
    (232, 566, 2.6, "cyan"),
    (124, 652, 3.2, "bright"),
    (62, 720, 2.4, "soft"),
    (280, 704, 2.6, "cyan"),
    (404, 702, 3, "bright"),
    (620, 680, 2.6, "soft"),
)

_NETWORK_EDGES: tuple[tuple[int, int], ...] = (
    (0, 1),
    (1, 2),
    (2, 3),
    (3, 4),
    (4, 5),
    (5, 6),
    (6, 7),
    (7, 8),
    (8, 9),
    (9, 10),
    (10, 11),
    (11, 12),
    (12, 13),
    (13, 14),
    (14, 15),
    (15, 16),
    (16, 17),
    (17, 18),
    (18, 19),
    (19, 20),
    (20, 21),
    (21, 22),
    (22, 23),
    (23, 24),
    (24, 25),
    (25, 26),
    (26, 27),
    (27, 28),
    (2, 12),
    (4, 10),
    (6, 8),
    (9, 21),
    (13, 17),
    (16, 18),
    (19, 24),
    (20, 23),
    (21, 25),
    (24, 30),
    (26, 29),
    (29, 30),
    (30, 25),
    (27, 26),
    (1, 13),
    (3, 11),
    (7, 10),
    (10, 18),
    (12, 19),
    (14, 16),
    (17, 23),
    (22, 30),
    (23, 31),
    (31, 22),
)

_NETWORK_STREAKS: tuple[tuple[int, int], ...] = ((2, 1), (6, 8), (19, 24))


def _network_segment(pair: tuple[int, int]) -> str:
    start = _NETWORK_NODES[pair[0]]
    end = _NETWORK_NODES[pair[1]]
    return f'<line x1="{start[0]}" y1="{start[1]}" x2="{end[0]}" y2="{end[1]}"></line>'


def _network_svg() -> str:
    edges = "".join(_network_segment(pair) for pair in _NETWORK_EDGES)
    streaks = "".join(_network_segment(pair) for pair in _NETWORK_STREAKS)
    nodes = "".join(
        f'<circle class="chatly-chat__net-node chatly-chat__net-node--{tone}" '
        f'cx="{x}" cy="{y}" r="{radius}" '
        f'style="animation-delay:{index * 0.43:.2f}s"></circle>'
        for index, (x, y, radius, tone) in enumerate(_NETWORK_NODES)
    )
    return (
        '<svg class="chatly-chat__network" viewBox="0 0 700 780" '
        'preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">'
        f'<g class="chatly-chat__net-edges">{edges}</g>'
        f'<g class="chatly-chat__net-streaks">{streaks}</g>'
        f'<g class="chatly-chat__net-nodes">{nodes}</g>'
        "</svg>"
    )


def _network_backdrop() -> rx.Component:
    """Fondo de constelación detrás del historial (solo decorativo)."""
    return rx.box(rx.html(_network_svg()), class_name="chatly-chat__network-layer")


def _navigation_item(icon: str, label: str, active: bool = False, href: str = "") -> rx.Component:
    content = rx.vstack(
        rx.icon(icon, size=21),
        rx.text(label, class_name="chatly-chat__nav-label"),
        align="center",
        spacing="1",
    )
    if active or href:
        return rx.link(
            content,
            href=href or "/conversations",
            class_name=rx.cond(
                active,
                "chatly-chat__nav-item chatly-chat__nav-item--active",
                "chatly-chat__nav-item",
            ),
            aria_label=label,
        )
    return rx.button(
        content,
        class_name="chatly-chat__nav-item chatly-chat__nav-item--disabled",
        disabled=True,
        title=f"{label}: próximamente",
        aria_label=f"{label}, próximamente",
        variant="ghost",
        type="button",
    )


def _navigation_rail() -> rx.Component:
    return rx.box(
        rx.box(
            rx.image(
                src="/icons/chatly_logo.png",
                alt="Chatly",
                class_name="chatly-chat__rail-logo",
            ),
            class_name="chatly-chat__rail-brand",
            aria_label="Chatly",
        ),
        rx.vstack(
            # El admin de plataforma solo administra (Iteración 10): no ve
            # Chats ni Descubrir porque su cuenta no participa en los chats.
            rx.cond(
                ConversationState.current_role == "admin",
                rx.fragment(
                    _navigation_item("shield", "Administración", active=True, href="/admin"),
                    _navigation_item("user_round", "Perfil", href="/profile"),
                ),
                rx.fragment(
                    _navigation_item("messages_square", "Chats", active=True),
                    _navigation_item("compass", "Descubrir", href="/discover"),
                    _navigation_item("users_round", "Comunidades", href="/discover?tab=groups"),
                    _navigation_item("user_round", "Perfil", href="/profile"),
                ),
            ),
            class_name="chatly-chat__navigation",
            spacing="2",
            width="100%",
        ),
        class_name="chatly-chat__rail",
    )


def _avatar(initials: rx.Var[str], avatar_url: rx.Var[str], size: str = "2.75rem") -> rx.Component:
    return rx.box(
        rx.cond(
            avatar_url != "",
            rx.image(
                src=avatar_url,
                alt="",
                width=size,
                height=size,
                object_fit="cover",
                border_radius="50%",
            ),
            rx.text(initials, class_name="chatly-chat__avatar-initials"),
        ),
        class_name="chatly-chat__avatar",
        width=size,
        height=size,
    )


def _conversation_row(conversation: ConversationItem) -> rx.Component:
    return rx.button(
        rx.hstack(
            _avatar(conversation.initials, conversation.avatar_url),
            rx.vstack(
                rx.hstack(
                    rx.text(
                        conversation.name,
                        class_name="chatly-chat__conversation-name",
                    ),
                    rx.spacer(),
                    rx.text(
                        conversation.last_message_at,
                        class_name="chatly-chat__conversation-time",
                    ),
                    width="100%",
                    align="center",
                ),
                rx.text(
                    conversation.preview,
                    class_name="chatly-chat__conversation-preview",
                    width="100%",
                ),
                spacing="1",
                align="start",
                min_width="0",
                flex="1",
            ),
            rx.cond(
                conversation.unread_count > 0,
                rx.badge(
                    conversation.unread_count,
                    class_name="chatly-chat__unread-badge",
                ),
                rx.fragment(),
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        on_click=ConversationState.select_conversation(conversation.id),
        class_name=rx.cond(
            conversation.id == ConversationState.selected_conversation_id,
            "chatly-chat__conversation chatly-chat__conversation--active",
            "chatly-chat__conversation",
        ),
        variant="ghost",
        width="100%",
        type="button",
    )


def _user_row(user: UserItem) -> rx.Component:
    """Resultado de búsqueda de personas (§6.1): inicia un chat privado."""
    return rx.button(
        rx.hstack(
            _avatar(user.initials, user.avatar_url, "2.5rem"),
            rx.vstack(
                rx.text(user.display_name, class_name="chatly-chat__conversation-name"),
                rx.text(
                    rx.cond(user.alias != "", "@" + user.alias, "Sin alias visible"),
                    class_name="chatly-chat__conversation-preview",
                ),
                spacing="0",
                align="start",
                min_width="0",
                flex="1",
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        on_click=ConversationState.select_user(
            user.id, user.alias, user.display_name, user.avatar_url
        ),
        class_name="chatly-chat__conversation",
        variant="ghost",
        width="100%",
        type="button",
    )


def _people_results() -> rx.Component:
    """Personas encontradas por alias mientras se escribe (Q112)."""
    return rx.cond(
        ConversationState.is_searching_users,
        rx.text("Buscando personas…", class_name="chatly-chat__searching-users"),
        rx.cond(
            ConversationState.has_user_results,
            rx.vstack(
                rx.text("PERSONAS", class_name="chatly-chat__section-label"),
                rx.foreach(ConversationState.user_results, _user_row),
                spacing="1",
                width="100%",
                class_name="chatly-chat__people-section",
            ),
            rx.fragment(),
        ),
    )


def _conversation_list() -> rx.Component:
    return rx.box(
        rx.hstack(
            rx.image(
                src="/icons/chatly_logo.png",
                alt="Chatly",
                class_name="chatly-chat__brand-logo",
            ),
            rx.spacer(),
            rx.badge(
                ConversationState.total_unread,
                class_name="chatly-chat__total-unread",
            ),
            class_name="chatly-chat__sidebar-brand",
            align="center",
            width="100%",
        ),
        rx.text("Chats", class_name="chatly-chat__list-title"),
        rx.box(
            rx.icon("search", size=17),
            rx.input(
                value=ConversationState.search_query,
                on_change=ConversationState.set_search_query,
                placeholder="Buscar chats o personas",
                aria_label="Buscar conversaciones o personas",
                class_name="chatly-chat__search-input",
            ),
            class_name="chatly-chat__search",
        ),
        _people_results(),
        rx.hstack(
            rx.text("MENSAJES", class_name="chatly-chat__section-label"),
            rx.spacer(),
            rx.button(
                rx.icon("users_round", size=15),
                on_click=ConversationState.open_group_composer,
                class_name="chatly-chat__refresh",
                variant="ghost",
                type="button",
                aria_label="Crear grupo",
                title="Crear grupo",
            ),
            rx.button(
                rx.icon("refresh_cw", size=15),
                on_click=ConversationState.load_conversations,
                class_name="chatly-chat__refresh",
                variant="ghost",
                type="button",
                aria_label="Actualizar conversaciones",
            ),
            width="100%",
            align="center",
        ),
        rx.cond(
            ConversationState.is_loading_conversations,
            rx.center(rx.spinner(size="3"), class_name="chatly-chat__list-status"),
            rx.cond(
                ConversationState.list_error != "",
                rx.vstack(
                    rx.callout(
                        ConversationState.list_error,
                        icon="triangle_alert",
                        color_scheme="red",
                        size="1",
                    ),
                    rx.button(
                        "Intentar de nuevo",
                        on_click=ConversationState.load_conversations,
                        variant="soft",
                        size="2",
                    ),
                    class_name="chatly-chat__list-status",
                    align="center",
                    width="100%",
                ),
                rx.cond(
                    ConversationState.has_filtered_conversations,
                    rx.vstack(
                        rx.foreach(
                            ConversationState.filtered_conversations,
                            _conversation_row,
                        ),
                        class_name="chatly-chat__conversation-list",
                        spacing="1",
                        width="100%",
                    ),
                    rx.center(
                        rx.vstack(
                            rx.icon("messages_square", size=28),
                            rx.text(
                                rx.cond(
                                    ConversationState.search_query != "",
                                    "No encontramos coincidencias",
                                    "Aún no tienes conversaciones",
                                ),
                                class_name="chatly-chat__empty-list-title",
                            ),
                            rx.text(
                                rx.cond(
                                    ConversationState.search_query != "",
                                    "Prueba con otro nombre.",
                                    "Cuando inicies un chat, aparecerá aquí.",
                                ),
                                class_name="chatly-chat__empty-list-copy",
                                text_align="center",
                            ),
                            spacing="2",
                            align="center",
                        ),
                        class_name="chatly-chat__list-status",
                    ),
                ),
            ),
        ),
        rx.box(
            _avatar(
                ConversationState.current_initials,
                ConversationState.current_avatar_url,
                "2rem",
            ),
            rx.vstack(
                rx.text(
                    rx.cond(
                        ConversationState.current_display_name != "",
                        ConversationState.current_display_name,
                        "Tu cuenta",
                    ),
                    class_name="chatly-chat__profile-name",
                ),
                rx.text(
                    rx.cond(
                        ConversationState.current_alias != "",
                        "@" + ConversationState.current_alias,
                        "Perfil",
                    ),
                    class_name="chatly-chat__profile-caption",
                ),
                align="start",
                spacing="0",
            ),
            rx.button(
                rx.icon("log_out", size=17),
                on_click=SessionState.logout,
                class_name="chatly-chat__logout",
                variant="ghost",
                type="button",
                disabled=SessionState.is_logging_out,
                aria_label="Cerrar sesión",
                title="Cerrar sesión",
            ),
            class_name="chatly-chat__profile",
        ),
        rx.cond(
            SessionState.logout_error != "",
            rx.text(
                SessionState.logout_error,
                class_name="chatly-chat__profile-error",
            ),
            rx.cond(
                ConversationState.profile_error != "",
                rx.text(
                    ConversationState.profile_error,
                    class_name="chatly-chat__profile-error",
                ),
                rx.fragment(),
            ),
        ),
        class_name="chatly-chat__sidebar",
    )


def _reaction_chip(message_id: str, reaction: ReactionItem) -> rx.Component:
    """Chip de reacción (§3.4.1): emoji + count; el propio va resaltado."""
    return rx.button(
        reaction.emoji,
        rx.cond(
            reaction.count > 1,
            rx.text(reaction.count, class_name="chatly-chat__reaction-count"),
            rx.fragment(),
        ),
        class_name=rx.cond(
            reaction.reacted_by_me,
            "chatly-chat__reaction-chip chatly-chat__reaction-chip--mine",
            "chatly-chat__reaction-chip",
        ),
        on_click=ConversationState.toggle_reaction(message_id, reaction.emoji),
        variant="ghost",
        type="button",
        aria_label="Reaccionar",
    )


def _reaction_picker(message: MessageItem) -> rx.Component:
    """Selector con los siete emojis de V1 (Q12), en línea sobre la burbuja."""
    return rx.hstack(
        *[
            rx.button(
                emoji,
                on_click=ConversationState.toggle_reaction(message.id, emoji),
                class_name="chatly-chat__reaction-option",
                variant="ghost",
                type="button",
                aria_label=f"Reaccionar con {emoji}",
            )
            for emoji in _REACTION_EMOJIS
        ],
        rx.button(
            rx.icon("x", size=13),
            on_click=ConversationState.close_reactions,
            class_name="chatly-chat__reaction-option chatly-chat__reaction-option--close",
            variant="ghost",
            type="button",
            aria_label="Cerrar reacciones",
        ),
        class_name="chatly-chat__reaction-picker",
        spacing="1",
        align="center",
    )


def _delete_confirm(message_id: str) -> rx.Component:
    """Confirmación inline del borrado lógico (Q31, Q85)."""
    return rx.hstack(
        rx.text("¿Eliminar este mensaje?", class_name="chatly-chat__delete-label"),
        rx.button(
            "Eliminar",
            on_click=ConversationState.confirm_delete,
            class_name="chatly-chat__delete-accept",
            variant="solid",
            size="1",
            type="button",
        ),
        rx.button(
            "Cancelar",
            on_click=ConversationState.cancel_delete,
            class_name="chatly-chat__delete-cancel",
            variant="ghost",
            size="1",
            type="button",
        ),
        class_name="chatly-chat__delete-confirm",
        spacing="2",
        align="center",
    )


def _report_confirm(message: MessageItem) -> rx.Component:
    """Confirmación inline del reporte (Iteración 10): motivo + detalle."""
    return rx.vstack(
        rx.hstack(
            rx.icon("flag", size=14, class_name="chatly-chat__report-icon"),
            rx.text("Reportar este mensaje", class_name="chatly-chat__report-title"),
            spacing="2",
            align="center",
        ),
        rx.hstack(
            *[
                rx.button(
                    label,
                    on_click=ConversationState.set_report_reason(value),
                    class_name=rx.cond(
                        ConversationState.report_reason == value,
                        "chatly-chat__report-reason chatly-chat__report-reason--on",
                        "chatly-chat__report-reason",
                    ),
                    variant="ghost",
                    type="button",
                )
                for value, label in _REPORT_REASON_LABELS
            ],
            spacing="1",
            wrap="wrap",
        ),
        rx.input(
            placeholder="Detalle opcional (máximo 500 caracteres)",
            value=ConversationState.report_detail,
            on_change=ConversationState.set_report_detail,
            max_length=500,
            class_name="chatly-chat__report-input",
        ),
        rx.hstack(
            rx.button(
                rx.cond(
                    ConversationState.is_submitting_report,
                    rx.spinner(size="2"),
                    "Enviar reporte",
                ),
                on_click=ConversationState.submit_report,
                disabled=ConversationState.is_submitting_report,
                class_name="chatly-chat__report-send",
                variant="solid",
                size="1",
                type="button",
            ),
            rx.button(
                "Cancelar",
                on_click=ConversationState.cancel_report,
                class_name="chatly-chat__delete-cancel",
                variant="ghost",
                size="1",
                type="button",
            ),
            spacing="2",
            align="center",
        ),
        class_name="chatly-chat__report-confirm",
        align="stretch",
        spacing="2",
        width="100%",
    )


def _message_actions(message: MessageItem, is_own: rx.Var[bool]) -> rx.Component:
    """Fila de acciones en hover (Iteración 5): reaccionar, responder,
    editar, eliminar y reportar; editar/eliminar solo para el autor (Q11, Q84)
    y reportar solo para mensajes ajenos (Iteración 10)."""
    is_text = message.message_type == "text"
    accepts_actions = is_text | (message.message_type == "poll")
    return rx.hstack(
        rx.cond(
            accepts_actions,
            rx.tooltip(
                rx.button(
                    rx.icon("smile_plus", size=15),
                    on_click=ConversationState.open_reactions(message.id),
                    class_name="chatly-chat__message-action",
                    variant="ghost",
                    type="button",
                    aria_label="Reaccionar a este mensaje",
                ),
                content="Reaccionar",
            ),
            rx.fragment(),
        ),
        rx.cond(
            is_text,
            rx.tooltip(
                rx.button(
                    rx.icon("corner_up_left", size=15),
                    on_click=ConversationState.start_reply(
                        message.id, message.author_alias, message.content
                    ),
                    class_name="chatly-chat__message-action",
                    variant="ghost",
                    type="button",
                    aria_label="Responder a este mensaje",
                ),
                content="Responder",
            ),
            rx.fragment(),
        ),
        rx.cond(
            is_own & is_text,
            rx.tooltip(
                rx.button(
                    rx.icon("square_pen", size=15),
                    on_click=ConversationState.start_edit(message.id, message.content),
                    class_name="chatly-chat__message-action",
                    variant="ghost",
                    type="button",
                    aria_label="Editar este mensaje",
                ),
                content="Editar",
            ),
            rx.fragment(),
        ),
        rx.cond(
            is_own & accepts_actions,
            rx.tooltip(
                rx.button(
                    rx.icon("trash_2", size=15),
                    on_click=ConversationState.ask_delete(message.id),
                    class_name="chatly-chat__message-action",
                    variant="ghost",
                    type="button",
                    aria_label="Eliminar este mensaje",
                ),
                content="Eliminar",
            ),
            rx.fragment(),
        ),
        rx.cond(
            ~is_own & accepts_actions & ~message.reported,
            rx.tooltip(
                rx.button(
                    rx.icon("flag", size=15),
                    on_click=ConversationState.open_report(message.id),
                    class_name="chatly-chat__message-action",
                    variant="ghost",
                    type="button",
                    aria_label="Reportar este mensaje",
                ),
                content="Reportar",
            ),
            rx.fragment(),
        ),
        spacing="1",
        align="center",
    )


def _message(message: MessageItem) -> rx.Component:
    is_own_message = message.author_id == SessionState.actor_id
    bubble_class = rx.cond(
        is_own_message,
        "chatly-chat__message-bubble chatly-chat__message-bubble--own",
        "chatly-chat__message-bubble",
    )
    row_class = rx.cond(
        message.message_type == "system",
        "chatly-chat__message-row chatly-chat__message-row--system",
        rx.cond(
            is_own_message,
            "chatly-chat__message-row chatly-chat__message-row--own",
            "chatly-chat__message-row",
        ),
    )
    return rx.hstack(
        rx.cond(
            message.message_type == "system",
            rx.text(
                message.content,
                class_name="chatly-chat__system-message",
                text_align="center",
            ),
            rx.vstack(
                rx.cond(
                    (message.reply_alias != "") | (message.reply_preview != ""),
                    rx.vstack(
                        rx.text(
                            rx.cond(
                                message.reply_alias != "",
                                "Respondiendo a @" + message.reply_alias,
                                "Respondiendo",
                            ),
                            class_name="chatly-chat__reply-quote-author",
                        ),
                        rx.text(
                            message.reply_preview,
                            class_name="chatly-chat__reply-quote-preview",
                        ),
                        class_name="chatly-chat__reply-quote",
                        align="start",
                        spacing="0",
                    ),
                    rx.fragment(),
                ),
                rx.cond(
                    is_own_message | (message.author_alias == ""),
                    rx.fragment(),
                    rx.text(
                        "@" + message.author_alias,
                        class_name="chatly-chat__message-author",
                    ),
                ),
                rx.cond(
                    (message.message_type == "poll") & ~message.deleted,
                    poll_card(message),
                    rx.text(message.content, class_name="chatly-chat__message-content"),
                ),
                rx.hstack(
                    rx.cond(
                        message.edited & ~message.deleted,
                        rx.text("editado", class_name="chatly-chat__message-edited"),
                        rx.fragment(),
                    ),
                    rx.text(message.created_at, class_name="chatly-chat__message-time"),
                    rx.cond(
                        is_own_message,
                        rx.cond(
                            message.read,
                            rx.icon(
                                "check_check",
                                size=13,
                                class_name="chatly-chat__message-status",
                            ),
                            rx.icon(
                                "check",
                                size=13,
                                class_name="chatly-chat__message-status",
                            ),
                        ),
                        rx.fragment(),
                    ),
                    spacing="1",
                    align="center",
                ),
                rx.cond(
                    message.reactions.length() > 0,
                    rx.hstack(
                        rx.foreach(
                            message.reactions,
                            lambda reaction: _reaction_chip(message.id, reaction),
                        ),
                        spacing="1",
                        wrap="wrap",
                    ),
                    rx.fragment(),
                ),
                class_name=rx.cond(
                    message.deleted,
                    bubble_class + " chatly-chat__message-bubble--deleted",
                    bubble_class,
                ),
                align=rx.cond(is_own_message, "end", "start"),
                spacing="1",
            ),
        ),
        rx.cond(
            (message.message_type == "system") | message.deleted,
            rx.fragment(),
            rx.cond(
                ConversationState.reacting_message_id == message.id,
                _reaction_picker(message),
                rx.cond(
                    ConversationState.deleting_message_id == message.id,
                    _delete_confirm(message.id),
                    rx.cond(
                        ConversationState.reporting_message_id == message.id,
                        _report_confirm(message),
                        _message_actions(message, is_own_message),
                    ),
                ),
            ),
        ),
        class_name=rx.cond(
            ConversationState.new_message_ids.contains(message.id),
            row_class + " chatly-chat__message-row--fresh",
            row_class,
        ),
        width="100%",
        align="center",
        spacing="2",
    )


def _pending_bubble() -> rx.Component:
    """Envío optimista: burbuja propia con reloj hasta la confirmación."""
    return rx.cond(
        ConversationState.pending_message != "",
        rx.box(
            rx.vstack(
                rx.text(
                    ConversationState.pending_message,
                    class_name="chatly-chat__message-content",
                ),
                rx.hstack(
                    rx.icon("clock", size=12, class_name="chatly-chat__message-pending"),
                    rx.text(
                        "Enviando…",
                        class_name="chatly-chat__message-pending",
                    ),
                    spacing="1",
                    align="center",
                ),
                class_name=(
                    "chatly-chat__message-bubble chatly-chat__message-bubble--own"
                    " chatly-chat__message-bubble--pending"
                ),
                align="end",
                spacing="1",
            ),
            class_name="chatly-chat__message-row chatly-chat__message-row--own",
            width="100%",
        ),
        rx.fragment(),
    )


def _load_older_button() -> rx.Component:
    """Paginación hacia atrás: los 30 mensajes anteriores (Q94)."""
    return rx.cond(
        ConversationState.has_older_messages,
        rx.center(
            rx.button(
                rx.cond(
                    ConversationState.is_loading_older,
                    rx.spinner(size="2"),
                    "Cargar mensajes anteriores",
                ),
                on_click=ConversationState.load_older_messages,
                class_name="chatly-chat__load-older",
                variant="ghost",
                type="button",
                disabled=ConversationState.is_loading_older,
            ),
            width="100%",
        ),
        rx.fragment(),
    )


def _reply_chip() -> rx.Component:
    """Chip de la respuesta en curso sobre el compositor (Q75)."""
    return rx.cond(
        ConversationState.reply_to_id != "",
        rx.hstack(
            rx.icon("corner_up_left", size=15, class_name="chatly-chat__reply-chip-icon"),
            rx.vstack(
                rx.text(
                    rx.cond(
                        ConversationState.reply_to_alias != "",
                        "Respondiendo a @" + ConversationState.reply_to_alias,
                        "Respondiendo",
                    ),
                    class_name="chatly-chat__reply-chip-author",
                ),
                rx.text(
                    ConversationState.reply_to_preview,
                    class_name="chatly-chat__reply-chip-preview",
                ),
                align="start",
                spacing="0",
                min_width="0",
            ),
            rx.spacer(),
            rx.button(
                rx.icon("x", size=15),
                on_click=ConversationState.cancel_reply,
                class_name="chatly-chat__reply-chip-cancel",
                variant="ghost",
                type="button",
                aria_label="Cancelar respuesta",
            ),
            class_name="chatly-chat__reply-chip",
            width="100%",
            align="center",
            spacing="3",
        ),
        rx.fragment(),
    )


def _edit_chip() -> rx.Component:
    """Chip del modo edición sobre el compositor (§8.3, Q11)."""
    return rx.cond(
        ConversationState.editing_message_id != "",
        rx.hstack(
            rx.icon("square_pen", size=15, class_name="chatly-chat__reply-chip-icon"),
            rx.text("Editando mensaje", class_name="chatly-chat__reply-chip-author"),
            rx.spacer(),
            rx.button(
                rx.icon("x", size=15),
                on_click=ConversationState.cancel_edit,
                class_name="chatly-chat__reply-chip-cancel",
                variant="ghost",
                type="button",
                aria_label="Cancelar edición",
            ),
            class_name="chatly-chat__reply-chip",
            width="100%",
            align="center",
            spacing="3",
        ),
        rx.fragment(),
    )


def _new_messages_pill() -> rx.Component:
    """Píldora «N mensajes nuevos» cuando el usuario no está al final."""
    return rx.cond(
        ConversationState.new_messages_count > 0,
        rx.box(
            rx.button(
                rx.icon("arrow_down", size=14),
                rx.cond(
                    ConversationState.new_messages_count == 1,
                    "1 mensaje nuevo",
                    ConversationState.new_messages_count.to_string() + " mensajes nuevos",
                ),
                on_click=ConversationState.scroll_to_new_messages,
                class_name="chatly-chat__new-pill",
                type="button",
                aria_label="Ir a los mensajes nuevos",
            ),
            class_name="chatly-chat__new-pill-wrap",
        ),
        rx.fragment(),
    )


def _empty_conversation() -> rx.Component:
    return rx.center(
        rx.vstack(
            rx.box(
                rx.icon("messages_square", size=30),
                class_name="chatly-chat__welcome-icon",
            ),
            rx.heading("Tu espacio para conversar", size="5"),
            rx.text(
                "Selecciona una conversación para ver los mensajes.",
                class_name="chatly-chat__welcome-copy",
                text_align="center",
            ),
            align="center",
            spacing="3",
        ),
        class_name="chatly-chat__welcome",
    )


def _active_conversation() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.button(
                rx.icon("chevron_left", size=20),
                on_click=ConversationState.close_conversation,
                class_name="chatly-chat__back",
                variant="ghost",
                type="button",
                aria_label="Volver a conversaciones",
            ),
            _avatar(
                rx.cond(
                    ConversationState.selected_conversation_id != "",
                    ConversationState.selected_conversation_initials,
                    ConversationState.selected_recipient_initials,
                ),
                rx.cond(
                    ConversationState.selected_conversation_id != "",
                    ConversationState.selected_conversation_avatar_url,
                    ConversationState.selected_recipient_avatar_url,
                ),
            ),
            rx.vstack(
                # Perfil público desde el encabezado (§A): el peer se resuelve
                # del detalle del chat directo (Iteración 11), así que el botón
                # funciona en cualquier conversación de la bandeja; en grupos
                # el nombre abre la información del grupo.
                rx.cond(
                    ConversationState.has_peer | (ConversationState.selected_recipient_id != ""),
                    rx.button(
                        rx.cond(
                            ConversationState.selected_conversation_id != "",
                            ConversationState.selected_conversation_name,
                            ConversationState.selected_recipient_name,
                        ),
                        class_name="chatly-chat__active-name",
                        variant="ghost",
                        type="button",
                        aria_label="Ver perfil público",
                        on_click=ConversationState.open_current_profile,
                    ),
                    rx.cond(
                        ConversationState.is_group_chat,
                        rx.button(
                            ConversationState.selected_conversation_name,
                            class_name="chatly-chat__active-name",
                            variant="ghost",
                            type="button",
                            aria_label="Ver información del grupo",
                            on_click=ConversationState.toggle_info_panel,
                        ),
                        rx.text(
                            rx.cond(
                                ConversationState.selected_conversation_id != "",
                                ConversationState.selected_conversation_name,
                                ConversationState.selected_recipient_name,
                            ),
                            class_name="chatly-chat__active-name",
                        ),
                    ),
                ),
                rx.text(
                    rx.cond(
                        ConversationState.typing_names.length() > 0,
                        ConversationState.typing_names[0] + " está escribiendo…",
                        rx.cond(
                            ConversationState.is_group_chat,
                            ConversationState.selected_conversation_members_count.to_string()
                            + " integrantes",
                            rx.cond(
                                ConversationState.selected_conversation_id != "",
                                "Conversación de Chatly",
                                "Chat nuevo: el primer mensaje inicia la conversación",
                            ),
                        ),
                    ),
                    class_name=rx.cond(
                        ConversationState.typing_names.length() > 0,
                        "chatly-chat__active-caption chatly-chat__typing",
                        "chatly-chat__active-caption",
                    ),
                ),
                align="start",
                spacing="0",
            ),
            class_name="chatly-chat__conversation-header",
            align="center",
            width="100%",
        ),
        rx.box(
            rx.cond(
                ConversationState.is_loading_messages,
                rx.center(rx.spinner(size="3"), class_name="chatly-chat__messages-status"),
                rx.cond(
                    ConversationState.messages_error != "",
                    rx.center(
                        rx.vstack(
                            rx.callout(
                                ConversationState.messages_error,
                                icon="triangle_alert",
                                color_scheme="red",
                                size="2",
                            ),
                            rx.button(
                                "Volver a intentar",
                                on_click=ConversationState.load_messages,
                                variant="soft",
                                size="2",
                            ),
                            align="center",
                        ),
                        class_name="chatly-chat__messages-status",
                    ),
                    rx.cond(
                        ConversationState.messages.length() > 0,
                        rx.vstack(
                            _load_older_button(),
                            rx.foreach(ConversationState.messages, _message),
                            _pending_bubble(),
                            class_name="chatly-chat__messages",
                            spacing="3",
                            width="100%",
                        ),
                        rx.center(
                            rx.vstack(
                                rx.icon("message_circle", size=24),
                                rx.text("Todavía no hay mensajes"),
                                rx.text(
                                    "Envía el primero para iniciar la conversación.",
                                    class_name="chatly-chat__welcome-copy",
                                    text_align="center",
                                ),
                                align="center",
                                spacing="2",
                            ),
                            class_name="chatly-chat__messages-status",
                        ),
                    ),
                ),
            ),
            _new_messages_pill(),
            class_name="chatly-chat__messages-wrap",
        ),
        rx.form(
            poll_composer(),
            _reply_chip(),
            _edit_chip(),
            rx.hstack(
                rx.cond(
                    (ConversationState.selected_conversation_id != "")
                    & (ConversationState.editing_message_id == ""),
                    rx.tooltip(
                        rx.button(
                            rx.icon("bar_chart_2", size=18),
                            on_click=ConversationState.open_poll_composer,
                            class_name="chatly-poll__trigger",
                            variant="ghost",
                            type="button",
                            aria_label="Crear encuesta",
                        ),
                        content="Crear encuesta",
                    ),
                    rx.fragment(),
                ),
                rx.text_area(
                    value=ConversationState.message_draft,
                    on_change=ConversationState.set_message_draft,
                    placeholder=rx.cond(
                        ConversationState.editing_message_id != "",
                        "Edita tu mensaje…",
                        "Escribe un mensaje…",
                    ),
                    max_length=4000,
                    class_name="chatly-chat__composer-input",
                    resize="none",
                    name="content",
                ),
                rx.button(
                    rx.cond(
                        ConversationState.editing_message_id != "",
                        rx.icon("check", size=18),
                        rx.icon("send", size=18),
                    ),
                    type="submit",
                    loading=ConversationState.is_sending,
                    disabled=~ConversationState.can_send_message,
                    class_name="chatly-chat__send",
                    aria_label=rx.cond(
                        ConversationState.editing_message_id != "",
                        "Guardar cambios",
                        "Enviar mensaje",
                    ),
                ),
                class_name="chatly-chat__composer",
                align="end",
                spacing="3",
            ),
            rx.hstack(
                rx.text("Los mensajes se guardan en la conversación."),
                rx.spacer(),
                rx.text(
                    ConversationState.draft_length,
                    "/4000",
                ),
                class_name="chatly-chat__composer-hint",
                width="100%",
            ),
            on_submit=ConversationState.send_message,
            no_validate=True,
            class_name="chatly-chat__composer-form",
            width="100%",
        ),
        class_name="chatly-chat__conversation-panel",
        spacing="0",
        width="100%",
    )


def _member_row(member: GroupMemberItem) -> rx.Component:
    """Integrante del grupo con acción de expulsión para el admin (Iter. 11)."""
    is_me = member.user_id == SessionState.actor_id
    confirming = (GroupAdminState.confirm_kind == "kick") & (
        GroupAdminState.confirm_target == member.user_id
    )
    return rx.vstack(
        rx.hstack(
            _avatar(member.initials, member.avatar_url, "2.25rem"),
            rx.vstack(
                rx.hstack(
                    rx.text(member.display_name, class_name="chatly-chat__info-name"),
                    rx.cond(
                        member.role == "admin",
                        rx.badge("Admin", variant="soft", size="1"),
                        rx.fragment(),
                    ),
                    rx.cond(
                        is_me,
                        rx.text("tú", class_name="chatly-chat__info-copy"),
                        rx.fragment(),
                    ),
                    spacing="2",
                    align="center",
                    wrap="wrap",
                ),
                rx.text("@" + member.alias, class_name="chatly-chat__info-copy"),
                spacing="0",
                align="start",
            ),
            rx.spacer(),
            rx.cond(
                GroupAdminState.is_admin & ~is_me,
                rx.tooltip(
                    rx.button(
                        rx.icon("user_minus", size=14),
                        on_click=GroupAdminState.ask_kick(member.user_id, member.display_name),
                        variant="ghost",
                        size="1",
                        type="button",
                        aria_label="Expulsar a " + member.display_name,
                    ),
                    content="Expulsar",
                ),
                rx.fragment(),
            ),
            width="100%",
            align="center",
            spacing="2",
        ),
        rx.cond(
            confirming,
            rx.hstack(
                rx.text(
                    "¿Expulsar a " + member.display_name + "?",
                    class_name="chatly-chat__info-copy",
                ),
                rx.button(
                    "Expulsar",
                    on_click=GroupAdminState.confirm_kick,
                    color_scheme="red",
                    variant="solid",
                    size="1",
                    type="button",
                ),
                rx.button(
                    "Cancelar",
                    on_click=GroupAdminState.cancel_confirm,
                    variant="ghost",
                    size="1",
                    type="button",
                ),
                spacing="2",
                align="center",
                wrap="wrap",
            ),
            rx.fragment(),
        ),
        width="100%",
        align="start",
        spacing="1",
    )


def _add_candidate_row(candidate: AddMemberCandidate) -> rx.Component:
    """Resultado de búsqueda con botón para añadirlo al grupo."""
    return rx.hstack(
        _avatar(candidate.initials, "", "2rem"),
        rx.vstack(
            rx.text(candidate.display_name, class_name="chatly-chat__info-name"),
            rx.text("@" + candidate.alias, class_name="chatly-chat__info-copy"),
            spacing="0",
            align="start",
        ),
        rx.spacer(),
        rx.button(
            "Añadir",
            on_click=GroupAdminState.submit_add_member(candidate.id),
            disabled=GroupAdminState.is_working,
            variant="soft",
            size="1",
            type="button",
        ),
        width="100%",
        align="center",
        spacing="2",
    )


def _add_member_panel() -> rx.Component:
    """Buscador inline para incorporar integrantes (§7.6, Iteración 11)."""
    return rx.vstack(
        rx.hstack(
            rx.input(
                placeholder="Buscar por alias (2+ caracteres)",
                value=GroupAdminState.add_query,
                on_change=GroupAdminState.set_add_query,
                class_name="chatly-chat__report-input",
                aria_label="Buscar persona para añadir al grupo",
            ),
            rx.button(
                "Buscar",
                on_click=GroupAdminState.search_add_candidates,
                disabled=GroupAdminState.is_searching_add,
                variant="soft",
                size="1",
                type="button",
            ),
            spacing="2",
            width="100%",
        ),
        rx.cond(
            GroupAdminState.is_searching_add,
            rx.spinner(size="2"),
            rx.fragment(),
        ),
        rx.cond(
            GroupAdminState.add_results.length() > 0,
            rx.vstack(
                rx.foreach(GroupAdminState.add_results, _add_candidate_row),
                spacing="2",
                width="100%",
            ),
            rx.fragment(),
        ),
        rx.button(
            "Cerrar búsqueda",
            on_click=GroupAdminState.close_add_member,
            variant="ghost",
            size="1",
            type="button",
        ),
        align="start",
        spacing="2",
        width="100%",
    )


def _members_section() -> rx.Component:
    """Lista de integrantes + añadir/expulsar/salir (Iteración 11)."""
    return rx.vstack(
        rx.hstack(
            rx.text("Integrantes", class_name="chatly-chat__info-section-title"),
            rx.spacer(),
            rx.cond(
                GroupAdminState.is_admin,
                rx.button(
                    rx.icon("user_plus", size=14),
                    "Añadir",
                    on_click=GroupAdminState.open_add_member,
                    variant="soft",
                    size="1",
                    type="button",
                ),
                rx.fragment(),
            ),
            width="100%",
            align="center",
        ),
        rx.cond(
            GroupAdminState.is_add_open,
            _add_member_panel(),
            rx.fragment(),
        ),
        rx.cond(
            ConversationState.has_group_members,
            rx.vstack(
                rx.foreach(ConversationState.group_members, _member_row),
                spacing="3",
                width="100%",
            ),
            rx.text("Cargando integrantes…", class_name="chatly-chat__info-copy"),
        ),
        rx.cond(
            GroupAdminState.confirm_kind == "leave",
            rx.vstack(
                rx.text(
                    "¿Salir del grupo? Conservarás el historial visible.",
                    class_name="chatly-chat__info-copy",
                ),
                rx.hstack(
                    rx.button(
                        "Salir del grupo",
                        on_click=GroupAdminState.confirm_leave,
                        color_scheme="red",
                        variant="solid",
                        size="1",
                        type="button",
                    ),
                    rx.button(
                        "Cancelar",
                        on_click=GroupAdminState.cancel_confirm,
                        variant="ghost",
                        size="1",
                        type="button",
                    ),
                    spacing="2",
                    align="center",
                ),
                align="start",
                spacing="1",
                width="100%",
            ),
            rx.button(
                "Salir del grupo",
                on_click=GroupAdminState.ask_leave,
                variant="ghost",
                color_scheme="red",
                size="1",
                type="button",
            ),
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def _group_summary() -> rx.Component:
    """Descripción e intereses del grupo para cualquier integrante."""
    return rx.vstack(
        rx.text("Detalles", class_name="chatly-chat__info-section-title"),
        rx.cond(
            GroupAdminState.description != "",
            rx.text(GroupAdminState.description, class_name="chatly-chat__info-copy"),
            rx.text("Sin descripción todavía.", class_name="chatly-chat__info-copy"),
        ),
        rx.cond(
            GroupAdminState.selected_interest_names.length() > 0,
            rx.hstack(
                rx.foreach(
                    GroupAdminState.selected_interest_names,
                    lambda name: rx.badge(name, variant="soft", size="1"),
                ),
                wrap="wrap",
                spacing="2",
            ),
            rx.text("Sin intereses asignados.", class_name="chatly-chat__info-copy"),
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def _direct_chat_info() -> rx.Component:
    """Info de un chat directo: peer con acceso a su perfil público."""
    return rx.vstack(
        rx.text("Perfil", class_name="chatly-chat__info-section-title"),
        rx.cond(
            ConversationState.has_peer,
            rx.vstack(
                rx.text(
                    "Conversa con " + ConversationState.peer_name,
                    class_name="chatly-chat__info-copy",
                ),
                rx.text("@" + ConversationState.peer_alias, class_name="chatly-chat__info-copy"),
                rx.button(
                    "Ver perfil completo",
                    on_click=ConversationState.open_current_profile,
                    variant="soft",
                    size="1",
                    type="button",
                ),
                align="start",
                spacing="2",
            ),
            rx.cond(
                ConversationState.selected_recipient_id != "",
                rx.vstack(
                    rx.button(
                        "Ver perfil de " + ConversationState.selected_recipient_name,
                        on_click=ConversationState.open_current_profile,
                        variant="soft",
                        size="1",
                        type="button",
                    ),
                    align="start",
                    spacing="2",
                ),
                rx.text(
                    "El perfil del contacto aparecerá cuando el chat tenga historial.",
                    class_name="chatly-chat__info-copy",
                ),
            ),
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def _conversation_info() -> rx.Component:
    return rx.box(
        rx.hstack(
            rx.text("Información", class_name="chatly-chat__info-title"),
            rx.spacer(),
            # En pantallas estrechas la info vive en un drawer: este botón la cierra.
            rx.button(
                rx.icon("x", size=16),
                on_click=ConversationState.close_info_panel,
                class_name="chatly-chat__info-close",
                variant="ghost",
                type="button",
                aria_label="Cerrar información",
            ),
            width="100%",
            align="center",
        ),
        rx.cond(
            ConversationState.has_selected_chat,
            rx.vstack(
                _avatar(
                    rx.cond(
                        ConversationState.selected_conversation_id != "",
                        ConversationState.selected_conversation_initials,
                        ConversationState.selected_recipient_initials,
                    ),
                    rx.cond(
                        ConversationState.selected_conversation_id != "",
                        ConversationState.selected_conversation_avatar_url,
                        ConversationState.selected_recipient_avatar_url,
                    ),
                    "5.5rem",
                ),
                rx.text(
                    rx.cond(
                        ConversationState.selected_conversation_id != "",
                        ConversationState.selected_conversation_name,
                        ConversationState.selected_recipient_name,
                    ),
                    class_name="chatly-chat__info-name",
                ),
                rx.cond(
                    ConversationState.selected_conversation_members_count > 0,
                    rx.text(
                        ConversationState.selected_conversation_members_count,
                        " integrantes",
                        class_name="chatly-chat__info-count",
                    ),
                    rx.fragment(),
                ),
                rx.cond(
                    ConversationState.is_group_chat,
                    rx.vstack(
                        _group_summary(),
                        _members_section(),
                        group_admin_panel(),
                        spacing="3",
                        width="100%",
                    ),
                    _direct_chat_info(),
                ),
                class_name="chatly-chat__info-content",
                align="center",
                spacing="3",
                width="100%",
            ),
            rx.text(
                "Selecciona un chat para ver su información.",
                class_name="chatly-chat__info-copy",
            ),
        ),
        class_name=rx.cond(
            ConversationState.is_info_open,
            "chatly-chat__info chatly-chat__info--open",
            "chatly-chat__info",
        ),
    )


def _realtime_notice() -> rx.Component:
    """Banner de avisos internos (Realtime): solicitudes y revocaciones.

    Los avisos son efímeros y no son la fuente de verdad (realtime-events.md
    §5): muestran el resumen y el estado definitivo se consulta por la API.
    """
    return rx.cond(
        RealtimeState.has_notice,
        rx.hstack(
            rx.icon(
                rx.cond(
                    RealtimeState.notice_kind == "conversation.access_revoked",
                    "shield_off",
                    "bell_ring",
                ),
                size=15,
            ),
            rx.text(RealtimeState.notice, class_name="chatly-chat__notice-text"),
            rx.button(
                rx.icon("x", size=13),
                on_click=RealtimeState.dismiss_notice,
                class_name="chatly-chat__notice-close",
                variant="ghost",
                type="button",
                aria_label="Cerrar aviso",
            ),
            class_name=rx.cond(
                RealtimeState.notice_kind == "conversation.access_revoked",
                "chatly-chat__notice chatly-chat__notice--alert",
                "chatly-chat__notice",
            ),
            role="status",
            align="center",
            spacing="2",
        ),
        rx.fragment(),
    )


def _group_member_row(user: UserItem) -> rx.Component:
    """Resultado de búsqueda dentro del modal; clic para invitar o quitar."""
    is_selected = ConversationState.group_selected_ids.contains(user.id)
    return rx.button(
        rx.hstack(
            _avatar(user.initials, user.avatar_url, "2.25rem"),
            rx.vstack(
                rx.text(user.display_name, class_name="chatly-chat__conversation-name"),
                rx.text(
                    rx.cond(user.alias != "", "@" + user.alias, "Sin alias visible"),
                    class_name="chatly-chat__conversation-preview",
                ),
                spacing="0",
                align="start",
                min_width="0",
                flex="1",
            ),
            rx.cond(
                is_selected,
                rx.icon("circle_check", size=17, class_name="chatly-group-composer__check"),
                rx.icon("circle", size=17, class_name="chatly-group-composer__circle"),
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        on_click=ConversationState.toggle_group_member(
            user.id, user.alias, user.display_name, user.avatar_url
        ),
        class_name=rx.cond(
            is_selected,
            "chatly-group-composer__result chatly-group-composer__result--selected",
            "chatly-group-composer__result",
        ),
        variant="ghost",
        width="100%",
        type="button",
    )


def _group_member_chip(member: UserItem) -> rx.Component:
    return rx.hstack(
        rx.text(
            rx.cond(member.alias != "", "@" + member.alias, member.display_name),
            class_name="chatly-group-composer__chip-text",
        ),
        rx.button(
            rx.icon("x", size=12),
            on_click=ConversationState.remove_group_member(member.id),
            class_name="chatly-group-composer__chip-remove",
            variant="ghost",
            type="button",
            aria_label="Quitar integrante",
        ),
        class_name="chatly-group-composer__chip",
        spacing="1",
        align="center",
    )


def _group_member_results() -> rx.Component:
    return rx.vstack(
        rx.cond(
            ConversationState.is_searching_group_members,
            rx.text("Buscando personas…", class_name="chatly-chat__searching-users"),
            rx.cond(
                ConversationState.group_member_results.length() > 0,
                rx.vstack(
                    rx.foreach(ConversationState.group_member_results, _group_member_row),
                    spacing="1",
                    width="100%",
                ),
                rx.cond(
                    ConversationState.group_member_query.strip().length() >= 2,
                    rx.text("Sin resultados", class_name="chatly-chat__searching-users"),
                    rx.text(
                        "Escribe al menos 2 caracteres para buscar por alias.",
                        class_name="chatly-chat__searching-users",
                    ),
                ),
            ),
        ),
        spacing="1",
        width="100%",
        class_name="chatly-group-composer__results",
    )


def _group_interest_chip(interest: GroupInterestOption) -> rx.Component:
    """Interés seleccionable del compositor de grupos (máx. 5, Iteración 11)."""
    return rx.button(
        interest.name,
        on_click=ConversationState.toggle_group_interest(interest.id),
        class_name=rx.cond(
            ConversationState.group_selected_interest_ids.contains(interest.id),
            "chatly-discover__tag chatly-discover__tag--selected",
            "chatly-discover__tag",
        ),
        variant="ghost",
        type="button",
        size="1",
    )


def group_composer() -> rx.Component:
    """Modal de creación de grupo (§7.3): nombre + integrantes (3–10 contándote)."""
    return rx.cond(
        ConversationState.is_group_composer_open,
        rx.box(
            rx.box(
                on_click=ConversationState.close_group_composer,
                class_name="chatly-group-composer__backdrop",
            ),
            rx.vstack(
                rx.hstack(
                    rx.icon("users_round", size=16, class_name="chatly-group-composer__icon"),
                    rx.text("Nuevo grupo", class_name="chatly-group-composer__title"),
                    rx.spacer(),
                    rx.button(
                        rx.icon("x", size=15),
                        on_click=ConversationState.close_group_composer,
                        class_name="chatly-chat__reply-chip-cancel",
                        variant="ghost",
                        type="button",
                        aria_label="Cerrar creación de grupo",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.input(
                    value=ConversationState.group_name_draft,
                    on_change=ConversationState.set_group_name,
                    placeholder="Nombre del grupo (3–40 caracteres)",
                    max_length=40,
                    class_name="chatly-group-composer__input",
                    width="100%",
                ),
                rx.box(
                    rx.icon("search", size=15),
                    rx.input(
                        value=ConversationState.group_member_query,
                        on_change=ConversationState.set_group_member_query,
                        placeholder="Buscar personas por alias…",
                        aria_label="Buscar integrantes",
                        class_name="chatly-chat__search-input",
                    ),
                    class_name="chatly-chat__search chatly-group-composer__search",
                ),
                _group_member_results(),
                rx.cond(
                    ConversationState.group_selected_members.length() > 0,
                    rx.hstack(
                        rx.foreach(ConversationState.group_selected_members, _group_member_chip),
                        class_name="chatly-group-composer__chips",
                        wrap="wrap",
                        spacing="1",
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.text("Intereses", class_name="chatly-group-composer__hint"),
                    rx.spacer(),
                    rx.text(
                        ConversationState.group_interests_count_text,
                        class_name="chatly-group-composer__count",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.cond(
                    ConversationState.group_interest_catalog.length() > 0,
                    rx.hstack(
                        rx.foreach(
                            ConversationState.group_interest_catalog,
                            _group_interest_chip,
                        ),
                        wrap="wrap",
                        spacing="1",
                        width="100%",
                    ),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.text(
                        ConversationState.group_members_count.to_string()
                        + "/10 integrantes contándote",
                        class_name="chatly-group-composer__count",
                    ),
                    rx.spacer(),
                    rx.text("Mínimo 3 contándote", class_name="chatly-group-composer__hint"),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.cond(
                    ConversationState.group_form_error != "",
                    rx.text(ConversationState.group_form_error, class_name="chatly-poll__error"),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.spacer(),
                    rx.button(
                        "Cancelar",
                        on_click=ConversationState.close_group_composer,
                        class_name="chatly-poll__secondary-btn",
                        variant="ghost",
                        type="button",
                        size="1",
                    ),
                    rx.button(
                        "Crear grupo",
                        on_click=ConversationState.create_group,
                        loading=ConversationState.is_creating_group,
                        disabled=~ConversationState.can_submit_group,
                        class_name="chatly-poll__primary-btn",
                        type="button",
                        size="1",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                class_name="chatly-group-composer__card",
                spacing="3",
                width="100%",
            ),
            class_name="chatly-group-composer",
        ),
        rx.fragment(),
    )


def chat_interface() -> rx.Component:
    """Interfaz principal; no incluye contenido simulado."""
    return rx.box(
        realtime_bridge(),
        _navigation_rail(),
        _conversation_list(),
        rx.box(
            _network_backdrop(),
            _realtime_notice(),
            rx.cond(
                ConversationState.has_selected_chat,
                _active_conversation(),
                _empty_conversation(),
            ),
            public_profile_panel(),
            class_name="chatly-chat__main",
        ),
        _conversation_info(),
        group_composer(),
        class_name=rx.cond(
            ConversationState.is_info_open,
            rx.cond(
                ConversationState.has_selected_chat,
                "chatly-chat chatly-chat--conversation-open chatly-chat--info-open",
                "chatly-chat chatly-chat--info-open",
            ),
            rx.cond(
                ConversationState.has_selected_chat,
                "chatly-chat chatly-chat--conversation-open",
                "chatly-chat",
            ),
        ),
    )
