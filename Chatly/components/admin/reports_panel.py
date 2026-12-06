"""Bandeja de reportes del centro de administración (Iteración 10)."""

import reflex as rx

from Chatly.state.admin_state import AdminReportItem, AdminState


def _format_date(value: str) -> str:
    """Fecha corta local «DD de mes, HH:MM»; vacío si no hay valor."""
    return value[:16].replace("T", " ")


def _reason_label(reason: rx.Var[str]) -> rx.Component:
    """Etiqueta legible del motivo (§18.1); «Otro» como valor de reserva."""
    return rx.cond(
        reason == "insulto",
        "Insulto",
        rx.cond(
            reason == "amenaza",
            "Amenaza",
            rx.cond(reason == "acoso", "Acoso", "Otro"),
        ),
    )


def _report_card(report: AdminReportItem) -> rx.Component:
    """Un reporte pendiente: mensaje, actores y decisión del admin."""
    return rx.vstack(
        rx.hstack(
            rx.badge(
                _reason_label(report.reason),
                class_name="chatly-admin__reason-badge",
            ),
            rx.spacer(),
            rx.text(
                _format_date(report.created_at),
                class_name="chatly-admin__date",
            ),
            width="100%",
            align="center",
        ),
        rx.box(
            rx.text(
                report.message_content,
                class_name="chatly-admin__message-content",
            ),
            class_name="chatly-admin__message-box",
        ),
        rx.vstack(
            rx.hstack(
                rx.icon("user_round", size=15, class_name="chatly-admin__actor-icon"),
                rx.vstack(
                    rx.text("Reportado por", class_name="chatly-admin__actor-label"),
                    rx.text(
                        report.reporter_name + " · @" + report.reporter_alias,
                        class_name="chatly-admin__actor-name",
                    ),
                    spacing="0",
                    align="start",
                ),
                spacing="2",
                align="center",
            ),
            rx.hstack(
                rx.icon("message_square_warning", size=15, class_name="chatly-admin__actor-icon"),
                rx.vstack(
                    rx.text("Autor del mensaje", class_name="chatly-admin__actor-label"),
                    rx.text(
                        report.offender_name + " · @" + report.offender_alias,
                        class_name="chatly-admin__actor-name",
                    ),
                    spacing="0",
                    align="start",
                ),
                spacing="2",
                align="center",
            ),
            align="start",
            spacing="2",
            width="100%",
        ),
        rx.cond(
            report.detail != "",
            rx.text(
                "Detalle del reporte: " + report.detail,
                class_name="chatly-admin__detail",
            ),
            rx.fragment(),
        ),
        rx.cond(
            (AdminState.confirm.kind == "resolve") & (AdminState.confirm.target_id == report.id),
            rx.hstack(
                rx.text(
                    rx.cond(
                        AdminState.confirm.value == "delete_account",
                        "¿Dar de baja la cuenta de @"
                        + report.offender_alias
                        + "? Podrás reactivarla después.",
                        "¿Descartar este reporte sin sanción?",
                    ),
                    class_name="chatly-admin__confirm-label",
                ),
                rx.button(
                    rx.cond(
                        AdminState.is_working,
                        rx.spinner(size="2"),
                        rx.cond(
                            AdminState.confirm.value == "delete_account",
                            "Dar de baja",
                            "Descartar",
                        ),
                    ),
                    on_click=AdminState.confirm_pending_action,
                    disabled=AdminState.is_working,
                    class_name=rx.cond(
                        AdminState.confirm.value == "delete_account",
                        "chatly-admin__confirm-danger",
                        "chatly-admin__confirm-accept",
                    ),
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
                rx.button(
                    "Dar de baja la cuenta",
                    on_click=AdminState.ask_resolve(report.id, "delete_account"),
                    class_name="chatly-admin__action-danger",
                    variant="soft",
                    size="1",
                    type="button",
                ),
                rx.button(
                    "Descartar",
                    on_click=AdminState.ask_resolve(report.id, "dismiss"),
                    variant="ghost",
                    size="1",
                    type="button",
                ),
                spacing="2",
                align="center",
            ),
        ),
        class_name="chatly-admin__report-card",
        align="start",
        spacing="3",
        width="100%",
    )


def _resolved_card(report: AdminReportItem) -> rx.Component:
    """Historial: reporte resuelto con su decisión."""
    return rx.vstack(
        rx.hstack(
            rx.badge(
                rx.cond(
                    report.action_taken == "account_deleted",
                    "Cuenta dada de baja",
                    "Descartado",
                ),
                class_name=rx.cond(
                    report.action_taken == "account_deleted",
                    "chatly-admin__reason-badge chatly-admin__reason-badge--danger",
                    "chatly-admin__reason-badge chatly-admin__reason-badge--soft",
                ),
            ),
            rx.spacer(),
            rx.text(
                _format_date(report.resolved_at),
                class_name="chatly-admin__date",
            ),
            width="100%",
            align="center",
        ),
        rx.text(
            report.message_content,
            class_name="chatly-admin__message-content chatly-admin__message-content--muted",
        ),
        rx.text(
            "Autor: @" + report.offender_alias + " · Reportado por: @" + report.reporter_alias,
            class_name="chatly-admin__detail",
        ),
        align="start",
        spacing="2",
        width="100%",
        class_name="chatly-admin__report-card chatly-admin__report-card--resolved",
    )


def reports_panel() -> rx.Component:
    """Pestaña de reportes: pendientes e historial."""
    return rx.vstack(
        rx.heading("Reportes de mensajes", size="4"),
        rx.text(
            "Decide si el mensaje reportado infringe las normas: descártalo o "
            "da de baja la cuenta de su autor.",
            class_name="chatly-admin__section-caption",
        ),
        rx.cond(
            AdminState.has_pending_reports,
            rx.vstack(
                rx.foreach(AdminState.pending_reports, _report_card),
                spacing="3",
                width="100%",
            ),
            rx.center(
                rx.text(
                    "No hay reportes pendientes. Todo en orden.",
                    class_name="chatly-admin__empty",
                ),
                class_name="chatly-admin__empty-wrap",
            ),
        ),
        rx.heading("Historial", size="3", class_name="chatly-admin__history-title"),
        rx.cond(
            AdminState.has_resolved_reports,
            rx.vstack(
                rx.foreach(AdminState.resolved_reports, _resolved_card),
                spacing="3",
                width="100%",
            ),
            rx.text(
                "Todavía no hay reportes resueltos.",
                class_name="chatly-admin__empty",
            ),
        ),
        align="start",
        spacing="4",
        width="100%",
    )
