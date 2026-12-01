"""Componentes de UI para encuestas y votaciones (§3.5, §8.7–§8.12)."""

import reflex as rx

from Chatly.state.conversation_state import (
    ConversationState,
    MessageItem,
    PollItem,
    PollOptionItem,
)


def _poll_option_row(poll: PollItem, option: PollOptionItem) -> rx.Component:
    """Opción votable con barra de progreso, conteo, porcentaje y votantes (Q9)."""
    is_closed = poll.status == "closed"
    is_expanded = ConversationState.expanded_voters_option_id == option.id
    option_class = rx.cond(
        option.voted_by_me,
        "chatly-poll__option chatly-poll__option--mine",
        rx.cond(
            is_closed,
            "chatly-poll__option chatly-poll__option--closed",
            "chatly-poll__option",
        ),
    )
    return rx.vstack(
        rx.button(
            rx.box(
                class_name="chatly-poll__option-fill",
                width=option.percentage.to_string() + "%",
            ),
            rx.hstack(
                rx.hstack(
                    rx.cond(
                        option.voted_by_me,
                        rx.icon("circle_check", size=14, class_name="chatly-poll__option-check"),
                        rx.icon("circle", size=14, class_name="chatly-poll__option-circle"),
                    ),
                    rx.text(option.text, class_name="chatly-poll__option-text"),
                    spacing="2",
                    align="center",
                    min_width="0",
                    flex="1",
                ),
                rx.hstack(
                    rx.text(option.votes.to_string(), class_name="chatly-poll__option-count"),
                    rx.text(
                        option.percentage.to_string() + "%",
                        class_name="chatly-poll__option-pct",
                    ),
                    spacing="2",
                    align="center",
                    flex="0 0 auto",
                ),
                class_name="chatly-poll__option-content",
                width="100%",
                align="center",
                justify="between",
                spacing="2",
            ),
            on_click=ConversationState.vote_poll(poll.id, option.id),
            disabled=is_closed | ConversationState.is_sending,
            class_name=option_class,
            variant="ghost",
            type="button",
            width="100%",
        ),
        rx.cond(
            option.votes > 0,
            rx.vstack(
                rx.button(
                    rx.icon(
                        rx.cond(is_expanded, "chevron_up", "chevron_down"),
                        size=12,
                    ),
                    rx.cond(
                        is_expanded,
                        "Ocultar votantes",
                        rx.cond(
                            option.votes == 1,
                            "Ver 1 votante",
                            "Ver " + option.votes.to_string() + " votantes",
                        ),
                    ),
                    on_click=ConversationState.toggle_poll_voters(option.id),
                    class_name="chatly-poll__voters-toggle",
                    variant="ghost",
                    type="button",
                    size="1",
                ),
                rx.cond(
                    is_expanded,
                    rx.hstack(
                        rx.foreach(
                            option.voter_names,
                            lambda name: rx.text(name, class_name="chatly-poll__voter-chip"),
                        ),
                        class_name="chatly-poll__voters-list",
                        wrap="wrap",
                        spacing="1",
                    ),
                    rx.fragment(),
                ),
                spacing="1",
                align="start",
                width="100%",
            ),
            rx.fragment(),
        ),
        spacing="1",
        width="100%",
        align="stretch",
    )


def _poll_edit_option_row(option_text: rx.Var[str], index: rx.Var[int]) -> rx.Component:
    return rx.hstack(
        rx.input(
            value=option_text,
            on_change=lambda v: ConversationState.set_edit_poll_option(index, v),
            placeholder="Opción " + (index + 1).to_string(),
            max_length=80,
            class_name="chatly-poll__input",
            flex="1",
        ),
        rx.cond(
            ConversationState.can_remove_edit_poll_option,
            rx.button(
                rx.icon("x", size=14),
                on_click=ConversationState.remove_edit_poll_option(index),
                class_name="chatly-poll__icon-btn",
                variant="ghost",
                type="button",
                aria_label="Quitar opción",
            ),
            rx.fragment(),
        ),
        spacing="2",
        align="center",
        width="100%",
    )


def _poll_inline_editor(poll: PollItem) -> rx.Component:
    """Edición inline de pregunta y opciones antes del primer voto (§8.9)."""
    return rx.vstack(
        rx.hstack(
            rx.icon("square_pen", size=14, class_name="chatly-poll__eyebrow-icon"),
            rx.text("EDITAR ENCUESTA", class_name="chatly-poll__eyebrow"),
            spacing="2",
            align="center",
        ),
        rx.input(
            value=ConversationState.edit_poll_question,
            on_change=ConversationState.set_edit_poll_question,
            placeholder="Pregunta (5–200 caracteres)",
            max_length=200,
            class_name="chatly-poll__input",
            width="100%",
        ),
        rx.vstack(
            rx.foreach(ConversationState.edit_poll_options, _poll_edit_option_row),
            spacing="2",
            width="100%",
        ),
        rx.cond(
            ConversationState.can_add_edit_poll_option,
            rx.button(
                rx.icon("plus", size=14),
                "Añadir opción",
                on_click=ConversationState.add_edit_poll_option,
                class_name="chatly-poll__secondary-btn",
                variant="ghost",
                type="button",
                size="1",
            ),
            rx.fragment(),
        ),
        rx.cond(
            ConversationState.edit_poll_error != "",
            rx.text(ConversationState.edit_poll_error, class_name="chatly-poll__error"),
            rx.fragment(),
        ),
        rx.hstack(
            rx.button(
                "Cancelar",
                on_click=ConversationState.cancel_edit_poll,
                class_name="chatly-poll__secondary-btn",
                variant="ghost",
                type="button",
                size="1",
            ),
            rx.button(
                "Guardar cambios",
                on_click=ConversationState.submit_edit_poll,
                loading=ConversationState.is_sending,
                class_name="chatly-poll__primary-btn",
                type="button",
                size="1",
            ),
            justify="end",
            spacing="2",
            width="100%",
        ),
        class_name="chatly-poll__editor",
        spacing="2",
        width="100%",
    )


def _poll_body(poll: PollItem) -> rx.Component:
    """Contenido completo de la tarjeta de encuesta."""
    is_closed = poll.status == "closed"
    return rx.box(
        rx.cond(
            ConversationState.editing_poll_id == poll.id,
            _poll_inline_editor(poll),
            rx.vstack(
                rx.vstack(
                    rx.hstack(
                        rx.hstack(
                            rx.icon(
                                "bar_chart_2",
                                size=14,
                                class_name="chatly-poll__eyebrow-icon",
                            ),
                            rx.text("ENCUESTA", class_name="chatly-poll__eyebrow"),
                            spacing="1",
                            align="center",
                        ),
                        rx.spacer(),
                        rx.text(
                            rx.cond(is_closed, "Cerrada", "Abierta"),
                            class_name=rx.cond(
                                is_closed,
                                "chatly-poll__badge chatly-poll__badge--closed",
                                "chatly-poll__badge chatly-poll__badge--open",
                            ),
                        ),
                        width="100%",
                        align="center",
                    ),
                    rx.text(poll.question, class_name="chatly-poll__question-text"),
                    class_name="chatly-poll__question",
                    align="start",
                    spacing="1",
                    width="100%",
                ),
                rx.vstack(
                    rx.foreach(
                        poll.options,
                        lambda option: _poll_option_row(poll, option),
                    ),
                    spacing="2",
                    width="100%",
                ),
                rx.hstack(
                    rx.text(
                        rx.cond(
                            poll.total_votes == 1,
                            "1 voto",
                            poll.total_votes.to_string() + " votos",
                        ),
                        class_name="chatly-poll__meta",
                    ),
                    rx.spacer(),
                    rx.cond(
                        ConversationState.deleting_poll_id == poll.id,
                        rx.hstack(
                            rx.text("¿Eliminar?", class_name="chatly-poll__meta"),
                            rx.button(
                                "Sí, eliminar",
                                on_click=ConversationState.confirm_delete_poll,
                                class_name="chatly-chat__delete-accept",
                                size="1",
                                type="button",
                            ),
                            rx.button(
                                "No",
                                on_click=ConversationState.cancel_delete_poll,
                                class_name="chatly-chat__delete-cancel",
                                variant="ghost",
                                size="1",
                                type="button",
                            ),
                            spacing="1",
                            align="center",
                        ),
                        rx.hstack(
                            rx.cond(
                                poll.can_edit,
                                rx.button(
                                    "Editar",
                                    on_click=ConversationState.start_edit_poll(poll.id),
                                    class_name="chatly-poll__action-btn",
                                    variant="ghost",
                                    size="1",
                                    type="button",
                                ),
                                rx.fragment(),
                            ),
                            rx.cond(
                                poll.can_close,
                                rx.button(
                                    "Cerrar",
                                    on_click=ConversationState.close_poll(poll.id),
                                    class_name="chatly-poll__action-btn",
                                    variant="ghost",
                                    size="1",
                                    type="button",
                                ),
                                rx.fragment(),
                            ),
                            rx.cond(
                                poll.can_delete,
                                rx.button(
                                    "Eliminar",
                                    on_click=ConversationState.ask_delete_poll(poll.id),
                                    class_name=(
                                        "chatly-poll__action-btn chatly-poll__action-btn--danger"
                                    ),
                                    variant="ghost",
                                    size="1",
                                    type="button",
                                ),
                                rx.fragment(),
                            ),
                            spacing="1",
                            align="center",
                        ),
                    ),
                    width="100%",
                    align="center",
                    class_name="chatly-poll__footer",
                ),
                spacing="2",
                width="100%",
            ),
        ),
        class_name="chatly-poll__card",
        width="100%",
    )


def poll_card(message: MessageItem) -> rx.Component:
    """Tarjeta de encuesta dentro de una burbuja `type='poll'` (§3.5)."""
    return rx.cond(
        message.poll,
        _poll_body(message.poll),
        rx.text(message.content, class_name="chatly-chat__message-content"),
    )


def _poll_composer_option_row(option_text: rx.Var[str], index: rx.Var[int]) -> rx.Component:
    return rx.hstack(
        rx.input(
            value=option_text,
            on_change=lambda v: ConversationState.set_poll_option_draft(index, v),
            placeholder="Opción " + (index + 1).to_string() + " (1–80 caracteres)",
            max_length=80,
            class_name="chatly-poll__input",
            flex="1",
        ),
        rx.cond(
            ConversationState.can_remove_poll_option,
            rx.button(
                rx.icon("x", size=14),
                on_click=ConversationState.remove_poll_option(index),
                class_name="chatly-poll__icon-btn",
                variant="ghost",
                type="button",
                aria_label="Quitar opción",
            ),
            rx.fragment(),
        ),
        spacing="2",
        align="center",
        width="100%",
    )


def poll_composer() -> rx.Component:
    """Formulario inline sobre el compositor para crear una encuesta (§8.7)."""
    return rx.cond(
        ConversationState.is_poll_composer_open,
        rx.box(
            rx.vstack(
                rx.hstack(
                    rx.icon("bar_chart_2", size=15, class_name="chatly-poll__eyebrow-icon"),
                    rx.text("Nueva encuesta", class_name="chatly-poll__composer-title"),
                    rx.spacer(),
                    rx.text(
                        ConversationState.poll_options_count.to_string() + "/5 opciones",
                        class_name="chatly-poll__meta",
                    ),
                    rx.button(
                        rx.icon("x", size=15),
                        on_click=ConversationState.close_poll_composer,
                        class_name="chatly-chat__reply-chip-cancel",
                        variant="ghost",
                        type="button",
                        aria_label="Cerrar formulario de encuesta",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.hstack(
                    rx.input(
                        value=ConversationState.poll_question_draft,
                        on_change=ConversationState.set_poll_question_draft,
                        placeholder="Escribe la pregunta (5–200 caracteres)…",
                        max_length=200,
                        class_name="chatly-poll__input",
                        flex="1",
                    ),
                    rx.text(
                        ConversationState.poll_question_length.to_string() + "/200",
                        class_name="chatly-poll__meta",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                rx.vstack(
                    rx.foreach(
                        ConversationState.poll_option_drafts,
                        _poll_composer_option_row,
                    ),
                    spacing="2",
                    width="100%",
                ),
                rx.cond(
                    ConversationState.poll_form_error != "",
                    rx.text(
                        ConversationState.poll_form_error,
                        class_name="chatly-poll__error",
                    ),
                    rx.fragment(),
                ),
                rx.hstack(
                    rx.cond(
                        ConversationState.can_add_poll_option,
                        rx.button(
                            rx.icon("plus", size=14),
                            "Añadir opción",
                            on_click=ConversationState.add_poll_option,
                            class_name="chatly-poll__secondary-btn",
                            variant="ghost",
                            type="button",
                            size="1",
                        ),
                        rx.fragment(),
                    ),
                    rx.spacer(),
                    rx.button(
                        "Cancelar",
                        on_click=ConversationState.close_poll_composer,
                        class_name="chatly-poll__secondary-btn",
                        variant="ghost",
                        type="button",
                        size="1",
                    ),
                    rx.button(
                        "Publicar encuesta",
                        on_click=ConversationState.create_poll,
                        loading=ConversationState.is_submitting_poll,
                        disabled=~ConversationState.can_submit_poll,
                        class_name="chatly-poll__primary-btn",
                        type="button",
                        size="1",
                    ),
                    width="100%",
                    align="center",
                    spacing="2",
                ),
                spacing="2",
                width="100%",
            ),
            class_name="chatly-poll__composer",
            width="100%",
        ),
        rx.fragment(),
    )
