"""Pruebas del registro en memoria de sesiones Realtime (§9.4)."""

from asyncio import run as asyncio_run

from Chatly.backend.services.realtime_push import push_conversation_update
from Chatly.backend.services.realtime_registry import RealtimeRegistry


def test_register_guarda_y_renueva_tokens() -> None:
    registry = RealtimeRegistry()

    asyncio_run(registry.register("u1", "t1"))
    asyncio_run(registry.register("u1", "t2"))
    asyncio_run(registry.register("u2", "t3"))

    assert asyncio_run(registry.tokens_for("u1")) == ["t1", "t2"]
    assert asyncio_run(registry.tokens_for("u2")) == ["t3"]
    assert asyncio_run(registry.tokens_for("u3")) == []


def test_register_acota_los_tokens_por_usuario() -> None:
    """Una pestaña cerrada sin logout no debe filtrar para siempre (§9.4)."""
    registry = RealtimeRegistry()

    for index in range(12):
        asyncio_run(registry.register("u1", f"t{index}"))

    tokens = asyncio_run(registry.tokens_for("u1"))
    assert len(tokens) == 10
    assert "t0" not in tokens and "t1" not in tokens
    assert tokens[-1] == "t11"


def test_forget_token_quita_la_pestana_de_todas_las_cuentas() -> None:
    registry = RealtimeRegistry()

    asyncio_run(registry.register("u1", "t1"))
    asyncio_run(registry.register("u2", "t1"))
    asyncio_run(registry.register("u2", "t2"))
    asyncio_run(registry.forget_token("t1"))

    assert asyncio_run(registry.tokens_for("u1")) == []
    assert asyncio_run(registry.tokens_for("u2")) == ["t2"]


def test_forget_user_olvida_todas_las_pestanas() -> None:
    registry = RealtimeRegistry()

    asyncio_run(registry.register("u1", "t1"))
    asyncio_run(registry.register("u1", "t2"))
    asyncio_run(registry.forget_user("u1"))

    assert asyncio_run(registry.tokens_for("u1")) == []


def test_push_sin_app_no_falla_y_devuelve_cero() -> None:
    """En pruebas unitarias no hay app de Reflex: el ingest sigue siendo válido."""
    assert asyncio_run(push_conversation_update("u1", {"kind": "typing"})) == 0
