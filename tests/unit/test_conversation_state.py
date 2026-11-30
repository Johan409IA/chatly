"""Pruebas de regresión del estado de conversaciones.

El frontend de conversaciones se trajo en `7fff538` con una llamada a
`self._parse_response`, un método que nunca existió en la clase: cada
`GET /api/conversations` y `GET /api/me` reventaba en el event handler y
Reflex mostraba el aviso genérico «An error occurred». Los tests de API no
cubren el estado de Reflex, así que esta guarda de fuente evita que vuelva
a colarse una llamada a un método inexistente.
"""

from pathlib import Path

from Chatly.state import conversation_state
from Chatly.state.conversation_state import (
    ConversationState,
    MessageItem,
    ReactionItem,
)

_RUTA_ESTADO = Path(conversation_state.__file__)


def test_los_handlers_no_llaman_a_metodos_inexistentes() -> None:
    fuente = _RUTA_ESTADO.read_text(encoding="utf-8")
    assert "self._parse_response" not in fuente, (
        "ConversationState llama a _parse_response, que no existe; "
        "usa la función parse_response de Chatly.state.api_client."
    )


def test_la_funcion_parse_response_esta_importada() -> None:
    fuente = _RUTA_ESTADO.read_text(encoding="utf-8")
    assert "from Chatly.state.api_client import fetch_script, parse_response" in fuente


def test_los_metodos_de_clase_definidos_son_los_usados() -> None:
    """Todo `self._x(` del estado debe estar definido en la clase."""
    import re

    fuente = _RUTA_ESTADO.read_text(encoding="utf-8")
    usados = set(re.findall(r"self\.(_\w+)\(", fuente))
    definidos = set(re.findall(r"def (_\w+)\(", fuente))
    indefinidos = usados - definidos
    assert indefinidos == set(), f"Métodos usados pero no definidos: {indefinidos}"


def test_parse_message_page_lee_la_confirmacion_de_lectura() -> None:
    """`read.all_read` (§3.4) llega como `read` del item para pintar ✓✓."""
    cuerpo = {
        "items": [
            {
                "id": "m1",
                "type": "text",
                "content": "Hola",
                "created_at": "2026-11-26T18:00:00Z",
                "author": {"id": "u1", "alias": "keller"},
                "read": {"all_read": True, "read_count": 1, "expected_count": 1},
            },
            {
                "id": "m2",
                "type": "text",
                "content": "Sin marca",
                "created_at": "2026-11-26T18:01:00Z",
                "author": {"id": "u1", "alias": "keller"},
            },
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    assert items[0].read is True
    assert items[1].read is False


def test_parse_message_page_conserva_edicion_reacciones_y_respuesta_eliminada() -> None:
    cuerpo = {
        "items": [
            {
                "id": "m2",
                "type": "text",
                "content": "Respuesta",
                "created_at": "2026-11-26T18:00:00Z",
                "edited_at": "2026-11-26T18:01:00Z",
                "author": {"id": "u1", "alias": "keller"},
                "reply_to": {
                    "id": "m1",
                    "author_alias": "ana",
                    "preview": "Se eliminó un mensaje",
                },
                "reactions": [
                    {"emoji": "👍", "count": 2, "reacted_by_me": True},
                    {"emoji": "❤️", "count": 1, "reacted_by_me": False},
                ],
            },
            {
                "id": "m3",
                "type": "text",
                "content": None,
                "deleted": True,
                "created_at": "2026-11-26T18:02:00Z",
                "author": {"id": "u1", "alias": "keller"},
                "reply_to": {
                    "id": "m2",
                    "author_alias": "ana",
                    "preview": "Mensaje original vigente",
                },
                "reactions": [],
            },
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    assert items[0].edited is True
    assert items[0].reply_to_id == "m1"
    assert items[0].reply_deleted is True
    assert items[0].reactions == [
        ReactionItem(emoji="👍", count=2, reacted_by_me=True),
        ReactionItem(emoji="❤️", count=1, reacted_by_me=False),
    ]
    assert items[1].deleted is True
    assert items[1].reply_deleted is False
    assert items[1].reply_preview == "Mensaje original vigente"


def test_eliminar_mensaje_actualiza_sus_respuestas_y_quita_reacciones() -> None:
    messages = [
        MessageItem(
            id="m1",
            author_id="u1",
            author_alias="ana",
            content="Original",
            created_at="18:00",
            message_type="text",
            deleted=False,
            reactions=[ReactionItem(emoji="👍", count=1, reacted_by_me=True)],
        ),
        MessageItem(
            id="m2",
            author_id="u2",
            author_alias="luz",
            content="Respuesta",
            created_at="18:01",
            message_type="text",
            deleted=False,
            reply_to_id="m1",
            reply_preview="Original",
        ),
    ]

    updated = ConversationState._mark_message_deleted(messages, "m1")

    assert updated[0].deleted is True
    assert updated[0].content == "Se eliminó un mensaje"
    assert updated[0].reactions == []
    assert updated[1].reply_deleted is True
    assert updated[1].reply_preview == "Se eliminó un mensaje"


def test_quitar_reaccion_propia_actualiza_el_contador_sin_eliminar_reacciones_ajenas() -> None:
    updated = ConversationState._remove_own_reaction(
        [
            ReactionItem(emoji="👍", count=2, reacted_by_me=True),
            ReactionItem(emoji="❤️", count=1, reacted_by_me=False),
            ReactionItem(emoji="😂", count=1, reacted_by_me=True),
        ],
        "👍",
    )

    assert updated == [
        ReactionItem(emoji="👍", count=1, reacted_by_me=False),
        ReactionItem(emoji="❤️", count=1, reacted_by_me=False),
        ReactionItem(emoji="😂", count=1, reacted_by_me=True),
    ]
