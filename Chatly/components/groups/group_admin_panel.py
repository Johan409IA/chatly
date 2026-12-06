"""Panel del administrador en la información del grupo (Iteración 8, §B–§C).

Publicar/retirar «Grupo descubrible», editar descripción e intereses (1–5) y
gestionar las solicitudes pendientes (foto, nombre, alias, intereses
compartidos y fecha; nunca el correo, Q157). Sin «Mis solicitudes» ni
cancelación (Q122, Q177).
"""

import reflex as rx

from Chatly.state.group_admin_state import AdminRequestItem, CatalogInterest, GroupAdminState


def _catalog_option(interest: CatalogInterest) -> rx.Component:
    seleccionado = GroupAdminState.selected_interest_ids.contains(interest.id)
    return rx.button(
        interest.name,
        on_click=GroupAdminState.toggle_interest(interest.id),
        class_name=rx.cond(
            seleccionado,
            "chatly-discover__tag chatly-discover__tag--selected",
            "chatly-discover__tag",
        ),
        variant="ghost",
        type="button",
        size="1",
    )


def _request_row(item: AdminRequestItem) -> rx.Component:
    return rx.hstack(
        rx.box(
            rx.text(item.requester_initials, class_name="chatly-discover__avatar-initials"),
            class_name="chatly-discover__avatar chatly-discover__avatar--group",
        ),
        rx.vstack(
            rx.text(item.requester_name, class_name="chatly-discover__name"),
            rx.text("@" + item.requester_alias, class_name="chatly-discover__count"),
            rx.cond(
                item.shared_interests != "",
                rx.text(
                    "Comparten: " + item.shared_interests,
                    class_name="chatly-discover__tags-text",
                ),
                rx.fragment(),
            ),
            align="start",
            spacing="1",
            width="100%",
        ),
        rx.hstack(
            rx.button(
                "Aceptar",
                on_click=GroupAdminState.accept_request(item.id),
                class_name="chatly-discover__cta",
                size="1",
                variant="soft",
            ),
            rx.button(
                "Rechazar",
                on_click=GroupAdminState.reject_request(item.id),
                size="1",
                variant="ghost",
                color_scheme="red",
            ),
            spacing="2",
        ),
        align="center",
        spacing="3",
        width="100%",
        class_name="chatly-discover__request-row",
    )


def _edit_form() -> rx.Component:
    """Edita nombre, descripción e intereses sin publicar (Iteración 11)."""
    return rx.vstack(
        rx.text("Editar grupo", class_name="chatly-chat__info-section-title"),
        rx.text(
            "Cambia el nombre, la descripción y los intereses del grupo.",
            class_name="chatly-chat__info-copy",
        ),
        rx.input(
            value=GroupAdminState.group_name_draft,
            on_change=GroupAdminState.set_group_name_draft,
            placeholder="Nombre del grupo (3–40 caracteres)",
            class_name="chatly-chat__report-input",
            aria_label="Nombre del grupo",
        ),
        rx.text_area(
            value=GroupAdminState.description,
            on_change=GroupAdminState.set_description,
            placeholder="Descripción (10–300 caracteres)",
            class_name="chatly-chat__report-input",
            aria_label="Descripción del grupo",
        ),
        rx.hstack(
            rx.text("Intereses", class_name="chatly-chat__info-section-title"),
            rx.text(GroupAdminState.selection_count_text, class_name="chatly-discover__count"),
            align="center",
            spacing="2",
        ),
        rx.hstack(
            rx.foreach(GroupAdminState.catalog, _catalog_option),
            wrap="wrap",
            spacing="2",
        ),
        rx.button(
            "Guardar cambios",
            on_click=GroupAdminState.save_group_changes,
            disabled=GroupAdminState.is_saving,
            class_name="chatly-discover__cta",
            size="1",
            type="button",
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def _publish_section() -> rx.Component:
    return rx.vstack(
        rx.text("Grupo descubrible", class_name="chatly-chat__info-section-title"),
        rx.text(
            "Publícalo para que aparezca en Descubrir por intereses compartidos. "
            "La descripción e intereses se editan arriba.",
            class_name="chatly-chat__info-copy",
        ),
        rx.cond(
            GroupAdminState.is_discoverable,
            rx.text(
                "Este grupo es descubrible ahora mismo.",
                class_name="chatly-discover__ok",
            ),
            rx.fragment(),
        ),
        rx.hstack(
            rx.button(
                "Publicar grupo",
                on_click=GroupAdminState.publish_group,
                disabled=GroupAdminState.is_saving,
                class_name="chatly-discover__cta",
                size="1",
                type="button",
            ),
            rx.button(
                "Dejar de publicar",
                on_click=GroupAdminState.unpublish_group,
                disabled=GroupAdminState.is_saving,
                size="1",
                variant="ghost",
                color_scheme="red",
                type="button",
            ),
            spacing="2",
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def _requests_inbox() -> rx.Component:
    return rx.vstack(
        rx.text("Solicitudes de unión", class_name="chatly-chat__info-section-title"),
        rx.cond(
            GroupAdminState.has_requests,
            rx.vstack(
                rx.foreach(GroupAdminState.requests, _request_row),
                spacing="2",
                width="100%",
            ),
            rx.text(
                "No hay solicitudes pendientes.",
                class_name="chatly-chat__info-copy",
            ),
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-chat__info-card",
    )


def group_admin_panel() -> rx.Component:
    """Sección del administrador; se oculta para miembros sin permisos."""
    return rx.cond(
        GroupAdminState.is_admin,
        rx.vstack(
            _edit_form(),
            _publish_section(),
            _requests_inbox(),
            rx.cond(
                GroupAdminState.admin_error != "",
                rx.text(GroupAdminState.admin_error, class_name="chatly-discover__badge-full"),
                rx.fragment(),
            ),
            rx.cond(
                GroupAdminState.admin_message != "",
                rx.text(GroupAdminState.admin_message, class_name="chatly-discover__ok"),
                rx.fragment(),
            ),
            spacing="3",
            width="100%",
        ),
        rx.fragment(),
    )
