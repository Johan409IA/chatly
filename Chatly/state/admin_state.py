"""Estado del centro de administración (Iteración 10).

Carga la bandeja de reportes (`GET /api/admin/reports`) y el listado de
usuarios (`GET /api/admin/users`) vía `fetch` desde el navegador; toda regla
de negocio vive en el backend (`ModerationRepository`). El admin de
plataforma es el único que llega a esta página: la guardia de la ruta y el
endpoint (403 `admin_required`) lo garantizan.
"""

from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import quote

import reflex as rx

from Chatly.state.api_client import fetch_script, parse_response


@dataclass(frozen=True)
class AdminReportItem:
    """Un reporte del centro de administración (§18.2)."""

    id: str
    message_content: str
    message_type: str
    reason: str
    detail: str
    status: str
    action_taken: str
    reporter_name: str
    reporter_alias: str
    offender_name: str
    offender_alias: str
    created_at: str
    resolved_at: str = ""


@dataclass(frozen=True)
class AdminUserRow:
    """Una cuenta del listado de usuarios (§18.4)."""

    id: str
    alias: str
    display_name: str
    role: str
    deleted: bool
    created_at: str = ""


@dataclass(frozen=True)
class ConfirmAction:
    """Acción de administración pendiente de confirmación dura."""

    kind: str = ""  # "resolve" | "status" | "role"
    target_id: str = ""
    value: str = ""  # action de resolución, estado o rol destino


class AdminState(rx.State):
    """Datos visibles del centro de administración."""

    pending_reports: list[AdminReportItem] = []
    resolved_reports: list[AdminReportItem] = []
    users: list[AdminUserRow] = []
    user_query: str = ""
    # Pestaña activa: "reports" | "users".
    active_tab: str = "reports"
    is_loading: bool = False
    is_working: bool = False
    admin_error: str = ""
    admin_success: str = ""
    # Confirmación dura: ninguna acción destructiva va directa.
    confirm: ConfirmAction = ConfirmAction()

    @rx.var
    def pending_count(self) -> int:
        return len(self.pending_reports)

    @rx.var
    def has_pending_reports(self) -> bool:
        return bool(self.pending_reports)

    @rx.var
    def has_resolved_reports(self) -> bool:
        return bool(self.resolved_reports)

    @rx.var
    def has_users(self) -> bool:
        return bool(self.users)

    @rx.event
    def set_active_tab(self, tab: str) -> None:
        """Cambia entre la bandeja de reportes y los usuarios."""
        if tab in ("reports", "users"):
            self.active_tab = tab
            self.admin_success = ""
            self.admin_error = ""

    # ------------------------------------------------------------------
    # Cargas (§18.2 y §18.4)
    # ------------------------------------------------------------------

    @rx.event
    def load_admin_data(self) -> list[rx.event.EventSpec]:
        """Carga de la página: bandeja pendiente, historial y usuarios."""
        self.is_loading = True
        self.admin_error = ""
        return [
            rx.call_script(
                fetch_script("/api/admin/reports?status=pending"),
                callback=AdminState.handle_pending_reports,
            ),
            rx.call_script(
                fetch_script("/api/admin/reports?status=resolved"),
                callback=AdminState.handle_resolved_reports,
            ),
            rx.call_script(
                fetch_script("/api/admin/users"),
                callback=AdminState.handle_users,
            ),
        ]

    @rx.event
    def handle_pending_reports(self, result: Any) -> list:
        status, body, _ = parse_response(result)
        if status != 200:
            return self._handle_load_error(body, status)
        self.pending_reports = self._reports_from(body.get("reports"))
        if not self.is_loading:
            return []
        return self._maybe_clear_loading()

    @rx.event
    def handle_resolved_reports(self, result: Any) -> list:
        status, body, _ = parse_response(result)
        if status != 200:
            return self._handle_load_error(body, status)
        self.resolved_reports = self._reports_from(body.get("reports"))
        if not self.is_loading:
            return []
        return self._maybe_clear_loading()

    @rx.event
    def handle_users(self, result: Any) -> list:
        status, body, _ = parse_response(result)
        if status != 200:
            return self._handle_load_error(body, status)
        users: list[AdminUserRow] = []
        for item in body.get("users") or []:
            if not isinstance(item, dict):
                continue
            users.append(
                AdminUserRow(
                    id=str(item.get("id") or ""),
                    alias=str(item.get("alias") or ""),
                    display_name=str(item.get("display_name") or ""),
                    role=str(item.get("role") or "user"),
                    deleted=bool(item.get("deleted")),
                    created_at=str(item.get("created_at") or ""),
                )
            )
        self.users = [user for user in users if user.id]
        if not self.is_loading:
            return []
        return self._maybe_clear_loading()

    def _handle_load_error(self, body: Any, status: int) -> list:
        self.is_loading = False
        if status == 401:
            self.admin_error = "Tu sesión ha caducado. Inicia sesión de nuevo."
            return [rx.redirect("/login")]
        if status == 403:
            self.admin_error = "Esta área es solo para administración."
            return []
        self.admin_error = self._error_message(body if isinstance(body, dict) else {}, status)
        return []

    def _maybe_clear_loading(self) -> list:
        self.is_loading = False
        return []

    def apply_pending_reports(self, reports: list[dict[str, Any]]) -> None:
        """Reemplaza la bandeja pendiente con lo empujado por el servidor.

        Lo llama `push_admin_reports` dentro de `App.modify_state` cuando llega
        un aviso `moderation.report_created`: así el admin ve el reporte nuevo
        sin refrescar la página. El payload ya viene leído bajo RLS por el
        backend, no del navegador.
        """
        self.pending_reports = self._reports_from(reports)

    @staticmethod
    def _reports_from(items: Any) -> list[AdminReportItem]:
        reports: list[AdminReportItem] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            reports.append(
                AdminReportItem(
                    id=str(item.get("id") or ""),
                    message_content=str(item.get("message_content") or ""),
                    message_type=str(item.get("message_type") or ""),
                    reason=str(item.get("reason") or ""),
                    detail=str(item.get("detail") or ""),
                    status=str(item.get("status") or ""),
                    action_taken=str(item.get("action_taken") or ""),
                    reporter_name=str(item.get("reporter_name") or ""),
                    reporter_alias=str(item.get("reporter_alias") or ""),
                    offender_name=str(item.get("offender_name") or ""),
                    offender_alias=str(item.get("offender_alias") or ""),
                    created_at=str(item.get("created_at") or ""),
                    resolved_at=str(item.get("resolved_at") or ""),
                )
            )
        return [report for report in reports if report.id]

    # ------------------------------------------------------------------
    # Gestión de usuarios (§18.4–§18.6)
    # ------------------------------------------------------------------

    @rx.event
    def set_user_query(self, query: str) -> None:
        """Guarda el filtro local del listado de usuarios."""
        self.user_query = query

    @rx.var
    def filtered_users(self) -> list[AdminUserRow]:
        """Filtra localmente por alias o nombre; el listado ya viene completo."""
        query = self.user_query.strip().casefold()
        if not query:
            return self.users
        return [
            user
            for user in self.users
            if query in user.alias.casefold() or query in user.display_name.casefold()
        ]

    @rx.event
    def ask_status(self, user_id: str, active: str) -> None:
        """Pide confirmación para desactivar (active="false") o reactivar."""
        self.confirm = ConfirmAction(kind="status", target_id=user_id, value=active)
        self.admin_success = ""

    @rx.event
    def ask_role(self, user_id: str, role: str) -> None:
        """Pide confirmación para promover o degradar."""
        self.confirm = ConfirmAction(kind="role", target_id=user_id, value=role)
        self.admin_success = ""

    @rx.event
    def confirm_pending_action(self) -> rx.event.EventSpec | list:
        """Ejecuta la acción confirmada según su tipo."""
        action = self.confirm
        if action.kind == "resolve":
            return self._submit_resolve(action.target_id, action.value)
        if action.kind == "status":
            return self._submit_account_status(action.target_id, action.value == "true")
        if action.kind == "role":
            return self._submit_user_role(action.target_id, action.value)
        return []

    @rx.event
    def ask_resolve(self, report_id: str, action: str) -> None:
        """Pide confirmación para descartar o dar de baja al autor."""
        if action in ("dismiss", "delete_account"):
            self.confirm = ConfirmAction(kind="resolve", target_id=report_id, value=action)
            self.admin_success = ""

    def _submit_resolve(self, report_id: str, action: str) -> rx.event.EventSpec | list:
        self.is_working = True
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/admin/reports/{quote(report_id, safe='')}/resolve",
                method="POST",
                payload={"action": action},
                request_id=report_id,
            ),
            callback=AdminState.handle_resolve_result,
        )

    @rx.event
    def handle_resolve_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_working = False
        if status == 401:
            self.confirm = ConfirmAction()
            self.admin_error = "Tu sesión ha caducado. Inicia sesión de nuevo."
            return [rx.redirect("/login")]
        if status != 200:
            self.confirm = ConfirmAction()
            self.admin_error = self._error_message(body if isinstance(body, dict) else {}, status)
            return []
        self.confirm = ConfirmAction()
        resolved = body.get("report") if isinstance(body, dict) else None
        reports = self._reports_from([resolved] if isinstance(resolved, dict) else [])
        if reports:
            self.pending_reports = [
                report for report in self.pending_reports if report.id != request_id
            ]
            self.resolved_reports = [reports[0], *self.resolved_reports]
        self.admin_success = (
            "Reporte descartado."
            if reports and reports[0].action_taken == "none"
            else "Cuenta dada de baja y reporte resuelto."
        )
        return []

    @rx.event
    def cancel_pending_action(self) -> None:
        """Cierra la confirmación sin ejecutar nada."""
        self.confirm = ConfirmAction()

    def _submit_account_status(self, user_id: str, active: bool) -> rx.event.EventSpec | list:
        self.is_working = True
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/admin/users/{quote(user_id, safe='')}/status",
                method="POST",
                payload={"active": active},
                request_id=user_id,
            ),
            callback=AdminState.handle_account_status,
        )

    @rx.event
    def handle_account_status(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_working = False
        if status == 401:
            self.confirm = ConfirmAction()
            self.admin_error = "Tu sesión ha caducado. Inicia sesión de nuevo."
            return [rx.redirect("/login")]
        if status != 200:
            self.confirm = ConfirmAction()
            self.admin_error = self._error_message(body if isinstance(body, dict) else {}, status)
            return []
        self.confirm = ConfirmAction()
        user = body.get("user") if isinstance(body, dict) else None
        if isinstance(user, dict):
            self.users = [
                replace(
                    row,
                    role=str(user.get("role") or row.role),
                    deleted=bool(user.get("deleted")),
                )
                if row.id == request_id
                else row
                for row in self.users
            ]
        self.admin_success = "Estado de la cuenta actualizado."
        return []

    def _submit_user_role(self, user_id: str, role: str) -> rx.event.EventSpec | list:
        self.is_working = True
        self.admin_error = ""
        return rx.call_script(
            fetch_script(
                f"/api/admin/users/{quote(user_id, safe='')}/role",
                method="POST",
                payload={"role": role},
                request_id=user_id,
            ),
            callback=AdminState.handle_user_role,
        )

    @rx.event
    def handle_user_role(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, request_id = parse_response(result)
        self.is_working = False
        if status == 401:
            self.confirm = ConfirmAction()
            self.admin_error = "Tu sesión ha caducado. Inicia sesión de nuevo."
            return [rx.redirect("/login")]
        if status != 200:
            self.confirm = ConfirmAction()
            self.admin_error = self._error_message(body if isinstance(body, dict) else {}, status)
            return []
        self.confirm = ConfirmAction()
        user = body.get("user") if isinstance(body, dict) else None
        if isinstance(user, dict):
            self.users = [
                replace(
                    row,
                    role=str(user.get("role") or row.role),
                    deleted=bool(user.get("deleted")),
                )
                if row.id == request_id
                else row
                for row in self.users
            ]
        self.admin_success = "Rol de la cuenta actualizado."
        return []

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
        return "No se pudo completar la solicitud. Inténtalo otra vez."
