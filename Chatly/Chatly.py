"""Aplicación Chatly: rutas, API y guardas de sesión."""

import asyncio
import logging
from contextlib import asynccontextmanager

import reflex as rx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from Chatly.backend.api.routes.auth import router as auth_router
from Chatly.backend.api.routes.chat import router as chat_router
from Chatly.backend.api.routes.discovery import router as discovery_router
from Chatly.backend.api.routes.health import router as health_router
from Chatly.backend.api.routes.interests import router as interests_router
from Chatly.backend.api.routes.join_requests import router as join_requests_router
from Chatly.backend.api.routes.moderation import router as moderation_router
from Chatly.backend.api.routes.polls import router as polls_router
from Chatly.backend.api.routes.profile import router as profile_router
from Chatly.backend.api.routes.realtime import router as realtime_router
from Chatly.backend.core.errors import (
    DomainError,
    domain_error_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from Chatly.backend.core.jwt import get_jwt_verifier
from Chatly.backend.core.logging import configure_logging
from Chatly.backend.core.settings import get_settings
from Chatly.backend.database.session import get_app_engine
from Chatly.backend.services.realtime_registry import get_realtime_registry
from Chatly.pages.admin.page import admin_page
from Chatly.pages.auth.confirm import confirm_page
from Chatly.pages.auth.forgot_password import forgot_password_page
from Chatly.pages.auth.login import login_page
from Chatly.pages.auth.register import register_page
from Chatly.pages.auth.reset_password import reset_password_page
from Chatly.pages.auth.verify_pending import verify_pending_page
from Chatly.pages.conversations.page import conversations_page
from Chatly.pages.discover.page import discover_page_route
from Chatly.pages.profile.page import profile_page
from Chatly.state.admin_state import AdminState
from Chatly.state.auth_state import AuthState
from Chatly.state.conversation_state import ConversationState
from Chatly.state.discover_state import DiscoverState
from Chatly.state.profile_state import ProfileState
from Chatly.state.session_state import SessionState

# El logging JSON se configura antes de crear la app;
# así ningún evento posterior queda sin redacción.
configure_logging(get_settings().log_level)

logger = logging.getLogger(__name__)

APP_ICON = "/icons/chatly_mark.png"


@asynccontextmanager
async def _warm_up(_: FastAPI):
    """Precarga el JWKS y el engine de BD al arrancar, fuera del event loop.

    La descarga del JWKS (`urllib`) y la creación del engine (importa el
    dialecto de PostgreSQL) son síncronas: sin este warm-up, la primera
    petición que las necesite bloquea el event loop ~1 s y granian avisa.
    Si el JWKS falla (sin red), la primera verificación real lo reintentará.
    """
    try:
        await asyncio.to_thread(get_jwt_verifier().prime)
    except Exception:
        logger.warning("No se pudo precargar el JWKS; se descargará al primer uso")
    try:
        await asyncio.to_thread(get_app_engine)
        logger.info("Warm-up completado: JWKS y engine de base de datos listos")
    except Exception:
        logger.warning("No se pudo precargar el engine de base de datos", exc_info=True)
    yield


class State(rx.State):
    """The app state."""


def index() -> rx.Component:
    """Bandeja de conversaciones protegida."""
    return conversations_page()


api_app = FastAPI(
    title="Chatly API",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_warm_up,
)
# El navegador llama al API en otro puerto (:8000 desde :3000): sin CORS con
# credenciales el `fetch` se rechaza y las cookies HttpOnly se descartan.
api_app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)
api_app.include_router(health_router)
api_app.include_router(auth_router)
api_app.include_router(interests_router)
api_app.include_router(profile_router)
api_app.include_router(chat_router)
api_app.include_router(polls_router)
api_app.include_router(realtime_router)
api_app.include_router(discovery_router)
api_app.include_router(join_requests_router)
api_app.include_router(moderation_router)
api_app.add_exception_handler(DomainError, domain_error_handler)
api_app.add_exception_handler(RequestValidationError, validation_exception_handler)
api_app.add_exception_handler(Exception, unhandled_exception_handler)

app = rx.App(
    api_transformer=api_app,
    stylesheets=["auth.css", "chat.css", "profile.css", "descubrir.css", "admin.css"],
    # El puente de Realtime se define antes del bundle: los hooks del
    # componente encuentran `window.ChatlyRealtime` al montar.
    head_components=[rx.script(src="/js/realtime-bridge.js")],
)
# El ingest empuja deltas al estado de las pestañas registradas: la API
# necesita la app para `modify_state` (architecture.md §4.4).
get_realtime_registry().bind_app(app)
# Página protegida: sin sesión válida, la guarda redirige a /login.
app.add_page(
    index,
    title="Conversaciones | Chatly",
    image=APP_ICON,
    on_load=[
        SessionState.guard_page,
        ConversationState.load_profile,
        ConversationState.load_conversations,
    ],
)
app.add_page(
    conversations_page,
    route="/conversations",
    title="Conversaciones | Chatly",
    image=APP_ICON,
    on_load=[
        SessionState.guard_page,
        ConversationState.load_profile,
        ConversationState.load_conversations,
    ],
)
app.add_page(
    profile_page,
    route="/profile",
    title="Tu perfil | Chatly",
    image=APP_ICON,
    on_load=[
        SessionState.guard_page,
        ProfileState.load_profile,
        ProfileState.load_catalog,
    ],
)
app.add_page(
    discover_page_route,
    route="/discover",
    title="Descubrir | Chatly",
    image=APP_ICON,
    on_load=[
        SessionState.guard_page,
        DiscoverState.apply_initial_tab,
        DiscoverState.load_people,
        DiscoverState.load_groups,
        DiscoverState.load_my_request,
    ],
)
# Centro de administración (solo rol `admin` de plataforma; el backend
# responde 403 admin_required a cualquier otra cuenta).
app.add_page(
    admin_page,
    route="/admin",
    title="Administración | Chatly",
    image=APP_ICON,
    on_load=[SessionState.guard_page, AdminState.load_admin_data],
)
# Pantallas de autenticación (públicas; login redirige si ya hay sesión).
app.add_page(
    login_page,
    route="/login",
    image=APP_ICON,
    on_load=[SessionState.redirect_if_authenticated, AuthState.clear_messages],
)
app.add_page(
    register_page,
    route="/register",
    image=APP_ICON,
    on_load=[
        SessionState.redirect_if_authenticated,
        AuthState.reset_register,
        AuthState.load_interests,
    ],
)
app.add_page(
    verify_pending_page,
    route="/verify-pending",
    image=APP_ICON,
    on_load=[SessionState.redirect_if_authenticated],
)
app.add_page(
    forgot_password_page,
    route="/forgot-password",
    image=APP_ICON,
    on_load=[SessionState.redirect_if_authenticated],
)
app.add_page(reset_password_page, route="/reset-password", image=APP_ICON)
app.add_page(
    confirm_page,
    route="/auth/confirm",
    image=APP_ICON,
    on_load=[AuthState.handle_confirm],
)
