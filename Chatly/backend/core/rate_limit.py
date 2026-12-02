"""Límite de frecuencia en memoria por usuario y operación (§14).

Una sola instancia del backend y sin Redis: los contadores viven en este
proceso y se reinician al reiniciar el servicio. Se aplican como dependencia
FastAPI sobre endpoints ya autenticados; la clave es el `user_id` del actor
verificado, no la IP, para no castigar a usuarios que comparten red.

Ventana deslizante aproximada por minuto fijo: cada balde cuenta los aciertos
del minuto en curso (reloj monotónico). Al exceder se lanza `RateLimitedError`
con `Retry-After` en segundos.
"""

import threading
import time
from collections import deque
from dataclasses import dataclass, field

from Chatly.backend.core.errors import RateLimitedError

_WINDOW_SECONDS = 60.0


@dataclass
class _Bucket:
    hits: deque[float] = field(default_factory=deque)


class RateLimiter:
    """Contador de ventana deslizante por clave, seguro entre hilos."""

    def __init__(self, *, clock=time.monotonic) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def check(self, key: str, *, limit: int, window_seconds: float = _WINDOW_SECONDS) -> None:
        """Registra un acierto; lanza `RateLimitedError` si supera `limit`."""
        now = self._clock()
        with self._lock:
            bucket = self._buckets.setdefault(key, _Bucket())
            horizon = now - window_seconds
            while bucket.hits and bucket.hits[0] <= horizon:
                bucket.hits.popleft()
            if len(bucket.hits) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket.hits[0])) + 1)
                raise RateLimitedError(retry_after=retry_after)
            bucket.hits.append(now)

    def reset(self) -> None:
        """Vacía los contadores (pruebas y cambios de configuración)."""
        with self._lock:
            self._buckets.clear()


_limiter = RateLimiter()


def get_rate_limiter() -> RateLimiter:
    """Instancia única del limitador por proceso."""
    return _limiter
