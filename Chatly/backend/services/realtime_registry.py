"""Registro en memoria de sesiones Reflex por usuario (Iteración 6).

`docs/architecture.md` §4.5 y `docs/realtime-events.md` §9.4: la V1 corre en
una sola instancia y no usa Redis, así que el mapa `user_id → {client_token}`
vive en el proceso. El ingest actualiza el estado de todas las pestañas
conectadas del actor con `App.modify_state`.

Límites conocidos:

- Si el proceso se reinicia, las pestañas vuelven a registrarse al reconectar
  (el bridge reenvía `POST /api/realtime/register`).
- Una pestaña cerrada sin logout deja su token hasta que el proceso reinicia.
  Para acotar la fuga se conservan como máximo `_MAX_TOKENS_PER_USER` tokens
  por usuario, descartando el más antiguo.
"""

import asyncio
import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

_MAX_TOKENS_PER_USER = 10


class RealtimeRegistry:
    """Asocia sesiones Reflex a usuarios y expone la app para el push."""

    def __init__(self) -> None:
        # user_id -> {client_token: último registro monotónico}
        self._tokens: dict[str, dict[str, float]] = {}
        self._lock = asyncio.Lock()
        self._app: Any = None

    def bind_app(self, app: Any) -> None:
        """Guarda la app de Reflex para emitir deltas desde la API."""
        self._app = app

    @property
    def app(self) -> Any:
        """App de Reflex enlazada, o `None` si aún no se inicializó."""
        return self._app

    async def register(self, user_id: str, client_token: str) -> None:
        """Registra (o renueva) una pestaña del usuario."""
        if not user_id or not client_token:
            return
        async with self._lock:
            tokens = self._tokens.setdefault(user_id, {})
            tokens[client_token] = time.monotonic()
            while len(tokens) > _MAX_TOKENS_PER_USER:
                oldest = min(tokens, key=tokens.__getitem__)
                tokens.pop(oldest, None)

    async def forget_token(self, client_token: str) -> None:
        """Quita un token de todas las cuentas (logout o cierre de sesión)."""
        if not client_token:
            return
        async with self._lock:
            for user_id, tokens in list(self._tokens.items()):
                tokens.pop(client_token, None)
                if not tokens:
                    self._tokens.pop(user_id, None)

    async def forget_user(self, user_id: str) -> None:
        """Olvida todas las pestañas de un usuario."""
        async with self._lock:
            self._tokens.pop(user_id, None)

    async def tokens_for(self, user_id: str) -> list[str]:
        """Copia de los tokens registrados para el usuario."""
        async with self._lock:
            return list(self._tokens.get(user_id, {}))


_registry = RealtimeRegistry()


def get_realtime_registry() -> RealtimeRegistry:
    """Instancia única del registro por proceso (sustituible en tests)."""
    return _registry


def set_realtime_registry(registry: RealtimeRegistry) -> None:
    """Reemplaza la instancia global (solo pruebas)."""
    global _registry
    _registry = registry
