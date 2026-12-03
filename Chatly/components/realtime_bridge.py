"""Componente que arranca el puente de Supabase Realtime en el navegador.

El script `assets/js/realtime-bridge.js` (cargado en el `<head>` desde
`Chatly.py`) expone `window.ChatlyRealtime`; este componente crea el cliente
de `@supabase/supabase-js` — el import lo resuelve Vite desde
`frontend_packages` (rxconfig.py) — y lo entrega al puente.

La URL y la publishable key de Supabase NO se serializan aquí: `add_hooks` se
evalúa en Python durante `reflex export`, así que en Docker quedaban grabados
los marcadores de build (`build.invalid`). El puente las pide en runtime a
`GET /api/config`, igual que hace con `apiBase`. Son datos públicos por
diseño; el token de acceso nunca pasa por aquí: el puente lo renueva por
`POST /api/auth/refresh` y lo conserva solo en memoria (Q61).
"""

import json

import reflex as rx
from reflex.vars.base import Var, VarData

from Chatly.backend.core.settings import get_settings


class _RealtimeBridge(rx.el.Div):
    """Div invisible cuyo hook inicializa el puente una vez por página."""

    def add_hooks(self) -> list[str | Var]:
        # Solo se conoce en build la ruta del API que este mismo origen sirve
        # (Caddy hace proxy de `/api/*`), nunca los datos de Supabase.
        api_base = get_settings().api_public_url
        # El script del bridge lo inyecta react-helmet: puede terminar de cargar
        # después de este efecto (visto en /discover). Reintenta hasta 5 s en
        # lugar de rendirse; `initFromConfig` es idempotente.
        init_js = (
            "useEffect(() => {"
            "let attempts = 0;"
            "const start = () => {"
            "if (window.ChatlyRealtime) {"
            "window.ChatlyRealtime.initFromConfig(createClient, "
            f"{json.dumps({'apiBase': api_base})});"
            "return;"
            "}"
            "if (attempts++ < 50) {"
            "window.setTimeout(start, 100);"
            "}"
            "};"
            "start();"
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
