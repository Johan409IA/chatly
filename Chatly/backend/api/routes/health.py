"""Rutas de salud y configuración pública de la API de Chatly."""

from fastapi import APIRouter

from Chatly.backend.core.settings import get_settings

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health() -> dict[str, str]:
    """Comprobar que la API de Chatly está disponible."""
    return {"status": "ok"}


@router.get("/api/config")
async def public_config() -> dict[str, str]:
    """Datos públicos que el navegador necesita para abrir Supabase Realtime.

    Se sirven en runtime, no durante el export: el build de Docker usa
    marcadores ficticios (`build.invalid`) y los valores quedarían grabados en
    el JS si el componente Reflex los serializara con `add_hooks`.

    Solo expone datos públicos por diseño (la publishable key y la URL del
    proyecto). El service role key y el resto de Settings nunca salen de aquí.
    """
    settings = get_settings()
    return {
        "supabase_url": settings.supabase_url,
        "supabase_publishable_key": settings.supabase_publishable_key,
    }
