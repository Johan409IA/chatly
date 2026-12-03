"""Pruebas de `GET /api/config` y del arranque del puente Realtime.

Cubren dos fallos que solo se manifiestan en el contenedor:

1. `/api/config` debe servir la URL y la publishable key reales en runtime,
   porque el build de Docker exporta el frontend con marcadores ficticios.
2. El hook del componente no puede serializar esos valores en el JS: si lo
   hiciera, `build.invalid` quedaría grabado en el bundle exportado.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from Chatly.backend.api.routes import health as health_module
from Chatly.backend.api.routes.health import router as health_router
from Chatly.backend.core import settings as settings_module
from Chatly.components import realtime_bridge as bridge_module
from Chatly.components.realtime_bridge import realtime_bridge

_BUILD_MARKERS = ("build.invalid", "apikey=build")


def test_config_expone_solo_datos_publicos(monkeypatch) -> None:
    """Devuelve la URL y la publishable key; nunca el service role key."""
    settings = settings_module.Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:s@h:5432/postgres",
        supabase_url="https://proyecto.supabase.co",
        supabase_publishable_key="sb_publishable_publica",
        supabase_service_role_key="sb_secret_no_debe_salir",
        supabase_jwks_url="https://proyecto.supabase.co/auth/v1/.well-known/jwks.json",
    )
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)

    app = FastAPI()
    app.include_router(health_router)

    response = TestClient(app).get("/api/config")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "supabase_url": "https://proyecto.supabase.co",
        "supabase_publishable_key": "sb_publishable_publica",
    }
    assert "sb_secret_no_debe_salir" not in response.text
    assert "service_role" not in response.text


def test_salud_sigue_disponible() -> None:
    """El endpoint de salud no cambia al añadir la configuración pública."""
    app = FastAPI()
    app.include_router(health_router)

    assert TestClient(app).get("/api/health").json() == {"status": "ok"}


def test_el_hook_no_serializa_los_valores_de_supabase(monkeypatch) -> None:
    """El JS del componente no debe contener URL ni key de Supabase.

    `add_hooks` se evalúa durante `reflex export`; con los marcadores de build,
    cualquier valor serializado aquí llega al navegador como `build.invalid`.
    El puente debe leerlos de `/api/config` en runtime. Se simula el build con
    los marcadores ficticios del Dockerfile: con los valores reales de `.env`
    el test no detectaría la regresión.
    """
    build_settings = settings_module.Settings(
        _env_file=None,
        database_url="postgresql+psycopg://build:build@localhost:5432/build",
        supabase_url="https://build.invalid",
        supabase_publishable_key="build",
        supabase_service_role_key="build",
        supabase_jwks_url="https://build.invalid/.well-known/jwks.json",
        api_public_url="",
    )
    monkeypatch.setattr(bridge_module, "get_settings", lambda: build_settings)

    hooks = realtime_bridge().add_hooks()
    rendered = "".join(hook if isinstance(hook, str) else str(hook) for hook in hooks)

    assert "initFromConfig" in rendered
    for marker in _BUILD_MARKERS:
        assert marker not in rendered
    assert "supabase_url" not in rendered
    assert "supabase_publishable_key" not in rendered
