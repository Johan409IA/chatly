"""Componente que arranca el puente de Supabase Realtime en el navegador.

El script `assets/js/realtime-bridge.js` (cargado en el `<head>` desde
`Chatly.py`) expone `window.ChatlyRealtime`; este componente crea el cliente
de `@supabase/supabase-js` — el import lo resuelve Vite desde
`frontend_packages` (rxconfig.py) — y lo entrega al puente junto con la URL
pública del API. La publishable key y la URL de Supabase son datos públicos
por diseño; el token de acceso nunca pasa por aquí: el puente lo renueva por
`POST /api/auth/refresh` y lo conserva solo en memoria (Q61).
"""

import json

import reflex as rx
from reflex.vars.base import Var, VarData

from Chatly.backend.core.settings import get_settings


class _RealtimeBridge(rx.el.Div):
    """Div invisible cuyo hook inicializa el puente una vez por página."""

    def add_hooks(self) -> list[str | Var]:
        settings = get_settings()
        init_js = (
            "useEffect(() => {"
            "try {"
            f"const cliente = createClient({json.dumps(settings.supabase_url)}, "
            f"{json.dumps(settings.supabase_publishable_key)}, "
            "{accessToken: () => window.ChatlyRealtime.getAccessToken()});"
            "if (window.ChatlyRealtime) {"
            "window.ChatlyRealtime.init(cliente, "
            f"{{ apiBase: {json.dumps(settings.api_public_url)} }});"
            "}"
            "} catch (error) {"
            "console.error('Realtime: no se pudo iniciar el puente', error);"
            "}"
            "}, []);"
        )
        return [
            Var(
                init_js,
                _var_data=VarData(
                    imports={
                        "react": ["useEffect"],
                        "@supabase/supabase-js": ["createClient"],
                    },
                ),
            )
        ]


def realtime_bridge() -> rx.Component:
    """Instancia única del puente; se renderiza en la página de chats."""
    return _RealtimeBridge.create(style={"display": "none"}, aria_hidden="true")
