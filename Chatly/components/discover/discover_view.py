"""Tarjetas y paneles de Descubrir (Iteración 8, `chatly-discover__*`).

Convenciones de `poll_card.py`: helpers privados por parte y una fábrica
pública por componente; datos vía dataclasses congeladas del estado y
condicionales con `rx.cond`. Todos los textos en español.
"""

import reflex as rx

from Chatly.components.realtime_bridge import realtime_bridge
from Chatly.state.discover_state import DiscoverState, GroupCard, PersonCard


def _interest_tags(texto: str) -> rx.Component:
    """Chip único con los intereses compartidos separados por «·»."""
    return rx.cond(
        texto != "",
        rx.box(
            rx.text(texto, class_name="chatly-discover__tags-text"),
            class_name="chatly-discover__tags",
        ),
        rx.fragment(),
    )


def _presence_dot(user_id: str) -> rx.Component:
    """Punto verde si el perfil está online por Presence (Q173)."""
    return rx.cond(
        DiscoverState.online_ids.contains(user_id),
        rx.box(class_name="chatly-discover__dot chatly-discover__dot--online", title="En línea"),
        rx.box(class_name="chatly-discover__dot", title="Sin conexión"),
    )


def _card_avatar(card: PersonCard) -> rx.Component:
    return rx.box(
        rx.cond(
            card.avatar_url != "",
            rx.image(
                src=card.avatar_url,
                alt="",
                width="3.4rem",
                height="3.4rem",
                object_fit="cover",
                border_radius="50%",
            ),
            rx.text(card.initials, class_name="chatly-discover__avatar-initials"),
        ),
        _presence_dot(card.id),
        class_name="chatly-discover__avatar",
    )


def person_card(card: PersonCard) -> rx.Component:
    """Tarjeta de persona: fotografía, nombre, intereses compartidos y online.

    Sin alias ni contador de coincidencias (Q119). Al pulsarla se abre el
    chat privado; la conversación se crea al enviar el primer mensaje (Q146).
    """
    return rx.button(
        rx.hstack(
            _card_avatar(card),
            rx.vstack(
                rx.text(card.display_name, class_name="chatly-discover__name"),
                _interest_tags(card.shared_interests),
                align="start",
                spacing="1",
                width="100%",
            ),
            align="center",
            spacing="3",
            width="100%",
        ),
        on_click=DiscoverState.open_person_chat(card.id, card.display_name, card.avatar_url),
        class_name="chatly-discover__card",
        variant="ghost",
        type="button",
        aria_label=f"Abrir chat con {card.display_name}",
    )


def group_card(card: GroupCard) -> rx.Component:
    """Tarjeta de grupo: nombre, descripción, intereses, integrantes y plazas."""
    return rx.button(
        rx.vstack(
            rx.hstack(
                rx.box(
                    rx.text(card.name[:2].upper(), class_name="chatly-discover__avatar-initials"),
                    class_name="chatly-discover__avatar chatly-discover__avatar--group",
                ),
                rx.vstack(
                    rx.text(card.name, class_name="chatly-discover__name"),
                    rx.cond(
                        card.is_full,
                        rx.text("Grupo completo", class_name="chatly-discover__badge-full"),
                        rx.text(
                            card.members_count.to_string()
                            + " integrantes · "
                            + card.available_places.to_string()
                            + " plazas",
                            class_name="chatly-discover__count",
                        ),
                    ),
                    align="start",
                    spacing="1",
                ),
                align="center",
                spacing="3",
                width="100%",
            ),
            rx.cond(
                card.description != "",
                rx.text(card.description, class_name="chatly-discover__description"),
                rx.fragment(),
            ),
            _interest_tags(card.interests),
            align="start",
            spacing="2",
            width="100%",
        ),
        on_click=DiscoverState.open_group_detail(card.id),
        class_name="chatly-discover__card",
        variant="ghost",
        type="button",
        aria_label=f"Ver información de {card.name}",
    )


def _detail_interest(interest) -> rx.Component:
    return rx.box(
        rx.text(interest.name, class_name="chatly-discover__tag-text"),
        class_name="chatly-discover__tag",
    )


def group_info() -> rx.Component:
    """Vista de información del grupo antes de `Solicitar unirse` (§B)."""
    return rx.cond(
        DiscoverState.has_detail,
        rx.box(
            rx.hstack(
                rx.text(DiscoverState.detail_name, class_name="chatly-discover__detail-title"),
                rx.button(
                    rx.icon("x", size=14),
                    on_click=DiscoverState.close_group_detail,
                    variant="ghost",
                    type="button",
                    class_name="chatly-discover__close",
                    aria_label="Cerrar información del grupo",
                ),
                align="center",
                justify="between",
                width="100%",
            ),
            rx.text(DiscoverState.detail_description, class_name="chatly-discover__description"),
            rx.hstack(
                rx.foreach(DiscoverState.detail_interests, _detail_interest),
                wrap="wrap",
                spacing="2",
            ),
            rx.cond(
                DiscoverState.detail_is_full,
                rx.text("Grupo completo", class_name="chatly-discover__badge-full"),
                rx.text(
                    DiscoverState.detail_members_count.to_string()
                    + " integrantes · "
                    + DiscoverState.detail_available_places.to_string()
                    + " plazas disponibles",
                    class_name="chatly-discover__count",
                ),
            ),
            rx.cond(
                DiscoverState.detail_my_status == "pending",
                rx.callout(
                    "Tu solicitud está pendiente de revisión.",
                    icon="hourglass",
                    color_scheme="blue",
                    size="1",
                ),
                rx.cond(
                    DiscoverState.detail_can_request,
                    rx.button(
                        "Solicitar unirse",
                        on_click=DiscoverState.create_join_request,
                        disabled=DiscoverState.is_sending_request,
                        class_name="chatly-discover__cta",
                        size="2",
                    ),
                    rx.button(
                        "Solicitar unirse",
                        disabled=True,
                        class_name="chatly-discover__cta chatly-discover__cta--disabled",
                        size="2",
                        title="No puedes solicitar entrar a este grupo ahora.",
                    ),
                ),
            ),
            rx.cond(
                DiscoverState.discover_message != "",
                rx.text(DiscoverState.discover_message, class_name="chatly-discover__ok"),
                rx.fragment(),
            ),
            class_name="chatly-discover__detail",
        ),
        rx.fragment(),
    )


def _empty_people() -> rx.Component:
    return rx.box(
        rx.text(
            "Todavía no hay personas para recomendar.",
            class_name="chatly-discover__empty-title",
        ),
        rx.text(
            "Cuando elijas intereses en tu perfil y otros usuarios compartan "
            "alguno, aparecerán aquí.",
            class_name="chatly-discover__empty-copy",
        ),
        rx.link(
            "Configurar mis intereses",
            href="/profile",
            class_name="chatly-discover__empty-link",
        ),
        class_name="chatly-discover__empty",
    )


def _empty_groups() -> rx.Component:
    return rx.box(
        rx.text(
            "No encontramos grupos con esos criterios.",
            class_name="chatly-discover__empty-title",
        ),
        rx.text(
            "Prueba otra búsqueda: los grupos descubribles aparecen aunque no compartas intereses.",
            class_name="chatly-discover__empty-copy",
        ),
        class_name="chatly-discover__empty",
    )


def _tab_button(tab_value: str, label: str, icon: str) -> rx.Component:
    return rx.button(
        rx.hstack(
            rx.icon(icon, size=15),
            rx.text(label),
            align="center",
            spacing="2",
        ),
        on_click=DiscoverState.set_tab(tab_value),
        class_name=rx.cond(
            DiscoverState.tab == tab_value,
            "chatly-discover__tab chatly-discover__tab--active",
            "chatly-discover__tab",
        ),
        variant="ghost",
        type="button",
        aria_label=f"Ver {label}",
    )


def _ver_mas_people() -> rx.Component:
    return rx.cond(
        DiscoverState.has_more_people,
        rx.button(
            "Ver más",
            on_click=DiscoverState.load_more_people,
            disabled=DiscoverState.is_loading_more,
            variant="soft",
            size="2",
            class_name="chatly-discover__more",
        ),
        rx.fragment(),
    )


def _ver_mas_groups() -> rx.Component:
    return rx.cond(
        DiscoverState.has_more_groups,
        rx.button(
            "Ver más",
            on_click=DiscoverState.load_more_groups,
            disabled=DiscoverState.is_loading_more,
            variant="soft",
            size="2",
            class_name="chatly-discover__more",
        ),
        rx.fragment(),
    )


def _search_box() -> rx.Component:
    return rx.hstack(
        rx.icon("search", size=15),
        rx.input(
            value=DiscoverState.group_query,
            on_change=DiscoverState.set_group_query,
            placeholder="Buscar grupos por nombre…",
            class_name="chatly-discover__search-input",
            aria_label="Buscar grupos por nombre",
        ),
        class_name="chatly-discover__search",
        align="center",
        spacing="2",
        width="100%",
    )


def discover_page() -> rx.Component:
    """Pantalla Descubrir con pestañas Personas y Grupos (§A–§B)."""
    return rx.box(
        rx.vstack(
            rx.hstack(
                rx.text("Descubrir", class_name="chatly-discover__title"),
                rx.button(
                    rx.hstack(
                        rx.icon("refresh_cw", size=14),
                        rx.text("Actualizar"),
                        align="center",
                        spacing="2",
                    ),
                    on_click=DiscoverState.refresh,
                    variant="soft",
                    size="1",
                    class_name="chatly-discover__refresh",
                    aria_label="Actualizar recomendaciones",
                ),
                align="center",
                justify="between",
                width="100%",
            ),
            rx.hstack(
                _tab_button("people", "Personas", "users_round"),
                _tab_button("groups", "Grupos", "users"),
                class_name="chatly-discover__tabs",
                spacing="2",
            ),
            rx.cond(
                DiscoverState.is_people_tab,
                rx.vstack(
                    rx.cond(
                        DiscoverState.is_loading,
                        rx.center(rx.spinner(size="3"), class_name="chatly-discover__status"),
                        rx.cond(
                            DiscoverState.has_people,
                            rx.vstack(
                                rx.foreach(DiscoverState.people, person_card),
                                _ver_mas_people(),
                                spacing="2",
                                width="100%",
                            ),
                            _empty_people(),
                        ),
                    ),
                    spacing="2",
                    width="100%",
                ),
                rx.vstack(
                    _search_box(),
                    group_info(),
                    rx.cond(
                        DiscoverState.is_loading,
                        rx.center(rx.spinner(size="3"), class_name="chatly-discover__status"),
                        rx.cond(
                            DiscoverState.has_groups,
                            rx.vstack(
                                rx.foreach(DiscoverState.groups, group_card),
                                _ver_mas_groups(),
                                spacing="2",
                                width="100%",
                            ),
                            _empty_groups(),
                        ),
                    ),
                    spacing="2",
                    width="100%",
                ),
            ),
            rx.cond(
                DiscoverState.discover_error != "",
                rx.callout(
                    DiscoverState.discover_error,
                    icon="triangle_alert",
                    color_scheme="red",
                    size="1",
                ),
                rx.fragment(),
            ),
            rx.cond(
                DiscoverState.has_pending_request,
                rx.callout(
                    "Tienes una solicitud pendiente; puedes seguir explorando, "
                    "pero no solicitar otro grupo hasta que se resuelva.",
                    icon="hourglass",
                    color_scheme="blue",
                    size="1",
                ),
                rx.fragment(),
            ),
            align="start",
            spacing="3",
            class_name="chatly-discover",
        ),
        # Descubrir depende de Presence y de los avisos Realtime: el puente
        # debe montarse aquí también, no solo en chats y perfil.
        realtime_bridge(),
        class_name="chatly-discover__shell",
    )
