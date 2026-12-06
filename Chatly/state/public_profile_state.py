"""Estado del perfil público visto desde el chat (§5.5, §A).

Panel de solo lectura: la conversación se abre desde Descubrir o la búsqueda y,
desde la fotografía o el nombre del encabezado, se consulta el perfil completo.
Los intereses solo llegan con `is_public` activo (Q120, Q139); sin correo ni
fecha de nacimiento.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import reflex as rx

from Chatly.state.api_client import fetch_script, parse_response

_NETWORK_ERROR = "Sin conexión con el servidor. Inténtalo de nuevo."


@dataclass(frozen=True)
class PublicInterest:
    """Interés del perfil público con su categoría."""

    name: str
    category: str


class PublicProfileState(rx.State):
    """Panel de perfil público del encabezado del chat."""

    panel_open: bool = False
    profile_id: str = ""
    profile_alias: str = ""
    profile_name: str = ""
    profile_avatar_url: str = ""
    profile_age: int = 0
    profile_gender: str = ""
    profile_is_public: bool = False
    profile_interests: list[PublicInterest] = []
    is_loading: bool = False
    profile_error: str = ""

    @rx.var
    def has_interests(self) -> bool:
        return self.profile_is_public and len(self.profile_interests) > 0

    @rx.var
    def profile_initials(self) -> str:
        """Iniciales para el avatar cuando la persona no tiene fotografía."""
        name = self.profile_name.strip() or self.profile_alias.strip()
        parts = [part for part in name.split() if part]
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        return name[:2].upper() or "CH"

    @rx.event
    def close_panel(self) -> None:
        """Cierra el panel y limpia los datos cargados."""
        self.panel_open = False
        self.profile_id = ""
        self.profile_name = ""
        self.profile_alias = ""
        self.profile_interests = []
        self.profile_error = ""

    @rx.event
    def load_profile(self, user_id: str) -> rx.event.EventSpec | None:
        """Consulta `GET /api/profiles/{user_id}` (§5.5)."""
        if not user_id:
            return None
        self.panel_open = True
        self.is_loading = True
        self.profile_error = ""
        self.profile_interests = []
        return rx.call_script(
            fetch_script(f"/api/profiles/{quote(user_id, safe='')}"),
            callback=PublicProfileState.handle_profile_result,
        )

    @rx.event
    def handle_profile_result(self, result: Any) -> list[rx.event.EventSpec]:
        status, body, _ = parse_response(result)
        self.is_loading = False
        if status == 401:
            return rx.redirect("/login")
        if status != 200 or not isinstance(body, dict):
            self.profile_error = _NETWORK_ERROR
            return []
        self.profile_id = str(body.get("id") or "")
        self.profile_alias = str(body.get("alias") or "")
        self.profile_name = str(body.get("display_name") or "")
        self.profile_avatar_url = str(body.get("avatar_url") or "")
        self.profile_age = int(body.get("age") or 0)
        self.profile_gender = str(body.get("gender") or "")
        self.profile_is_public = bool(body.get("is_public"))
        self.profile_interests = [
            PublicInterest(name=str(i.get("name")), category=str(i.get("category") or ""))
            for i in (body.get("interests") or [])
            if isinstance(i, dict) and i.get("name")
        ]
        return []
