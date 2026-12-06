"""Gestión de usuarios del centro de administración (Iteración 10)."""

import reflex as rx

from Chatly.state.admin_state import AdminState, AdminUserRow


def _user_row(user: AdminUserRow) -> rx.Component:
    """Una cuenta con sus acciones de administración."""
    is_admin_role = user.role == "admin"
    return rx.vstack(
        rx.hstack(
            rx.box(
                # Inicial del nombre visible (una letra; el nombre completo
                # va al lado).
                rx.text(user.display_name[:1].upper(), class_name="chatly-admin__avatar-text"),
                class_name="chatly-admin__avatar",
            ),
            rx.vstack(
                rx.hstack(
                    rx.text(user.display_name, class_name="chatly-admin__user-name"),
                    rx.cond(
                        is_admin_role,
                        rx.badge(
                            "Administrador",
                            class_name="chatly-admin__role-badge chatly-admin__role-badge--on",
                        ),
                        rx.fragment(),
                    ),
                    rx.cond(
                        user.deleted,
                        rx.badge(
                            "Desactivada",
                            class_name="chatly-admin__role-badge chatly-admin__role-badge--danger",
                        ),
                        rx.fragment(),
                    ),
                    spacing="2",
                    align="center",
                ),
                rx.text(
                    "@" + user.alias,
                    class_name="chatly-admin__user-alias",
                ),
                spacing="0",
                align="start",
            ),
            rx.spacer(),
            rx.cond(
                (AdminState.confirm.kind == "status") & (AdminState.confirm.target_id == user.id),
                rx.hstack(
                    rx.text(
                        rx.cond(
                            AdminState.confirm.value == "true",
                            "¿Reactivar esta cuenta?",
                            "¿Desactivar esta cuenta? No podrá iniciar sesión ni chatear.",
                        ),
                        class_name="chatly-admin__confirm-label",
                    ),
                    rx.button(
                        "Confirmar",
                        on_click=AdminState.confirm_pending_action,
                        disabled=AdminState.is_working,
                        class_name="chatly-admin__confirm-danger",
                        variant="solid",
                        size="1",
                        type="button",
                    ),
                    rx.button(
                        "Cancelar",
                        on_click=AdminState.cancel_pending_action,
                        variant="ghost",
                        size="1",
                        type="button",
                    ),
                    spacing="2",
                    align="center",
                    wrap="wrap",
                ),
                rx.cond(
                    (AdminState.confirm.kind == "role") & (AdminState.confirm.target_id == user.id),
                    rx.hstack(
                        rx.text(
                            rx.cond(
                                AdminState.confirm.value == "admin",
                                "¿Convertir a esta cuenta en administradora de la plataforma?",
                                "¿Retirarle el rol de administrador a esta cuenta?",
                            ),
                            class_name="chatly-admin__confirm-label",
                        ),
                        rx.button(
                            "Confirmar",
                            on_click=AdminState.confirm_pending_action,
                            disabled=AdminState.is_working,
                            class_name="chatly-admin__confirm-accept",
                            variant="solid",
                            size="1",
                            type="button",
                        ),
                        rx.button(
                            "Cancelar",
                            on_click=AdminState.cancel_pending_action,
                            variant="ghost",
                            size="1",
                            type="button",
                        ),
                        spacing="2",
                        align="center",
                        wrap="wrap",
                    ),
                    rx.hstack(
                        rx.cond(
                            is_admin_role,
                            rx.button(
                                "Quitar admin",
                                on_click=AdminState.ask_role(user.id, "user"),
                                variant="ghost",
                                size="1",
                                type="button",
                            ),
                            rx.button(
                                "Hacer admin",
                                on_click=AdminState.ask_role(user.id, "admin"),
                                variant="soft",
                                size="1",
                                type="button",
                            ),
                        ),
                        rx.cond(
                            user.deleted,
                            rx.button(
                                "Reactivar cuenta",
                                on_click=AdminState.ask_status(user.id, "true"),
                                class_name="chatly-admin__action-danger",
                                variant="soft",
                                size="1",
                                type="button",
                            ),
                            rx.cond(
                                ~is_admin_role,
                                rx.button(
                                    "Dar de baja",
                                    on_click=AdminState.ask_status(user.id, "false"),
                                    class_name="chatly-admin__action-danger",
                                    variant="soft",
                                    size="1",
                                    type="button",
                                ),
                                rx.fragment(),
                            ),
                        ),
                        spacing="2",
                        align="center",
                    ),
                ),
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        class_name="chatly-admin__report-card chatly-admin__user-row",
        align="start",
        spacing="2",
        width="100%",
    )


def users_panel() -> rx.Component:
    """Pestaña de usuarios: listado, búsqueda local y acciones."""
    return rx.vstack(
        rx.heading("Usuarios", size="4"),
        rx.text(
            "Promueve administradores, reactiva cuentas o da de baja a quien incumpla las normas.",
            class_name="chatly-admin__section-caption",
        ),
        rx.input(
            placeholder="Filtrar por alias o nombre",
            value=AdminState.user_query,
            on_change=AdminState.set_user_query,
            class_name="chatly-admin__search",
        ),
        rx.cond(
            AdminState.has_users,
            rx.vstack(
                rx.foreach(AdminState.filtered_users, _user_row),
                spacing="3",
                width="100%",
            ),
            rx.center(
                rx.text(
                    "No hay cuentas que coincidan con el filtro.",
                    class_name="chatly-admin__empty",
                ),
                class_name="chatly-admin__empty-wrap",
            ),
        ),
        align="start",
        spacing="4",
        width="100%",
    )
