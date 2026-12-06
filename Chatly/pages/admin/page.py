"""Centro de administración de Chatly (Iteración 10).

Página solo para el rol `admin` de plataforma: la guardia `guard_page`
resuelve la sesión y los endpoints (403 `admin_required`) la autorizan.
Los admins no chatean: su vista principal es esta.
"""

import reflex as rx

from Chatly.components.admin.reports_panel import reports_panel
from Chatly.components.admin.users_panel import users_panel
from Chatly.components.realtime_bridge import realtime_bridge
from Chatly.state.admin_state import AdminState


def admin_page() -> rx.Component:
    """Centro de administración: reportes y usuarios."""
    return rx.box(
        realtime_bridge(),
        rx.box(
            rx.box(
                rx.link(
                    rx.hstack(
                        rx.icon("chevron_left", size=18),
                        rx.text("Perfil"),
                        class_name="chatly-profile__back-inner",
                        align="center",
                        spacing="1",
                    ),
                    href="/profile",
                    class_name="chatly-profile__back",
                ),
                rx.hstack(
                    rx.icon("shield", size=22, class_name="chatly-admin__title-icon"),
                    rx.heading("Administración", size="6", class_name="chatly-admin__title"),
                    rx.badge(
                        rx.cond(
                            AdminState.pending_count > 0,
                            AdminState.pending_count.to_string() + " pendientes",
                            "Sin pendientes",
                        ),
                        class_name=rx.cond(
                            AdminState.pending_count > 0,
                            "chatly-admin__pending-badge chatly-admin__pending-badge--on",
                            "chatly-admin__pending-badge",
                        ),
                    ),
                    spacing="3",
                    align="center",
                ),
                class_name="chatly-admin__topbar",
            ),
            rx.hstack(
                rx.button(
                    "Reportes",
                    on_click=AdminState.set_active_tab("reports"),
                    class_name=rx.cond(
                        AdminState.active_tab == "reports",
                        "chatly-admin__tab chatly-admin__tab--on",
                        "chatly-admin__tab",
                    ),
                    variant="ghost",
                    type="button",
                ),
                rx.button(
                    "Usuarios",
                    on_click=AdminState.set_active_tab("users"),
                    class_name=rx.cond(
                        AdminState.active_tab == "users",
                        "chatly-admin__tab chatly-admin__tab--on",
                        "chatly-admin__tab",
                    ),
                    variant="ghost",
                    type="button",
                ),
                spacing="2",
                align="center",
                class_name="chatly-admin__tabs",
            ),
            rx.cond(
                AdminState.is_loading,
                rx.center(rx.spinner(size="3"), class_name="chatly-admin__status"),
                rx.vstack(
                    rx.cond(
                        AdminState.admin_error != "",
                        rx.callout(
                            AdminState.admin_error,
                            icon="triangle_alert",
                            color_scheme="red",
                            size="1",
                        ),
                        rx.fragment(),
                    ),
                    rx.cond(
                        AdminState.admin_success != "",
                        rx.callout(
                            AdminState.admin_success,
                            icon="circle_check",
                            color_scheme="green",
                            size="1",
                        ),
                        rx.fragment(),
                    ),
                    rx.cond(
                        AdminState.active_tab == "reports",
                        reports_panel(),
                        users_panel(),
                    ),
                    spacing="4",
                    width="100%",
                ),
            ),
            class_name="chatly-admin__inner",
        ),
        class_name="chatly-admin",
    )
