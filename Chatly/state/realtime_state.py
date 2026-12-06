"""Estado de notificaciones internas e invalidaciones de Realtime.

Los avisos sociales llegan por Broadcast privado (`docs/realtime-events.md`
§5). No son la fuente de verdad: el banner resume el aviso y, cuando hace
falta, la interfaz vuelve a consultar la API. En la Iteración 8 la pantalla
de Descubrir consumirá `discover_people_pending`/`discover_groups_pending`.
"""

import reflex as rx

_RESOLVED_TEXT = {
    "accepted": "Tu solicitud de unión fue aceptada.",
    "rejected": "Tu solicitud de unión fue rechazada.",
    "expired": "Tu solicitud de unión expiró.",
}

_MAX_PENDING = 200


class RealtimeState(rx.State):
    """Banner de avisos y cola de invalidaciones de Descubrir."""

    notice: str = ""
    notice_kind: str = ""
    notice_conversation_id: str = ""
    discover_people_pending: list[str] = []
    discover_groups_pending: list[str] = []

    @rx.var
    def has_notice(self) -> bool:
        """Si hay un aviso que mostrar en el banner."""
        return self.notice != ""

    @rx.event
    def dismiss_notice(self) -> None:
        """Cierra el banner hasta el siguiente aviso."""
        self.notice = ""
        self.notice_kind = ""
        self.notice_conversation_id = ""

    def _show(self, kind: str, text: str, conversation_id: str = "") -> None:
        self.notice = text
        self.notice_kind = kind
        self.notice_conversation_id = conversation_id

    def apply_notification(self, event: str, payload: dict) -> None:
        """Aplica un aviso social ya validado por el backend.

        Se ejecuta dentro de `App.modify_state`, así que las asignaciones
        marcan los deltas que Reflex envía al navegador.
        """
        if event == "join_request.created":
            conversation_id = str(payload.get("conversation_id") or "")
            self._show(
                "join_request.created",
                "Nueva solicitud para unirse a tu grupo.",
                conversation_id,
            )
        elif event == "join_request.resolved":
            status = str(payload.get("status") or "")
            self._show(
                "join_request.resolved",
                _RESOLVED_TEXT.get(status, "Tu solicitud de unión cambió de estado."),
                str(payload.get("conversation_id") or ""),
            )
        elif event == "conversation.access_revoked":
            self._show(
                "conversation.access_revoked",
                "Se te ha retirado del grupo.",
                str(payload.get("conversation_id") or ""),
            )
        elif event == "moderation.report_created":
            # Aviso del admin (Iteración 10): el banner apunta al centro y la
            # bandeja se rellena por empuje del servidor (`push_admin_reports`).
            self._show(
                "moderation.report_created",
                "Nuevo mensaje reportado. Revísalo en Administración.",
            )
        elif event == "discover.person_hidden":
            user_id = str(payload.get("user_id") or "")
            if user_id and user_id not in self.discover_people_pending:
                self.discover_people_pending = [
                    *self.discover_people_pending,
                    user_id,
                ][-_MAX_PENDING:]
        elif event == "discover.group_unpublished":
            conversation_id = str(payload.get("conversation_id") or "")
            if conversation_id and conversation_id not in self.discover_groups_pending:
                self.discover_groups_pending = [
                    *self.discover_groups_pending,
                    conversation_id,
                ][-_MAX_PENDING:]
