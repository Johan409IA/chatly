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
from Chatly.state.conversation_state import ConversationState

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


def test_parse_message_page_extrae_cursor_de_paginacion() -> None:
    """`next_cursor` (§8.1) se extrae como (cursor_created_at, cursor_id)."""
    cuerpo = {
        "items": [
            {
                "id": "m1",
                "type": "text",
                "content": "Hola",
                "created_at": "2026-11-26T18:00:00Z",
                "author": {"id": "u1", "alias": "keller"},
            }
        ],
        "next_cursor": {
            "id": "m0",
            "created_at": "2026-11-26T17:59:00Z",
        },
    }

    items, cursor_created_at, cursor_id = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    assert cursor_id == "m0"
    assert cursor_created_at == "2026-11-26T17:59:00Z"


def test_handle_refresh_result_asigna_cursor_al_reemplazar() -> None:
    """handle_refresh_result debe actualizar el cursor para que no desaparezca
    el botón «Cargar mensajes anteriores» cuando el chat crece estando abierto."""
    fuente = _RUTA_ESTADO.read_text(encoding="utf-8")
    assert "self.cursor_id = next_id" in fuente
    assert "self.cursor_created_at = next_created_at" in fuente


def test_parse_message_page_lee_edicion_y_reacciones() -> None:
    """`edited_at` llega como `edited` y las reacciones como chips (§3.4.1)."""
    cuerpo = {
        "items": [
            {
                "id": "m1",
                "type": "text",
                "content": "Texto corregido",
                "created_at": "2026-11-28T18:00:00Z",
                "edited_at": "2026-11-28T18:05:00Z",
                "author": {"id": "u1", "alias": "keller"},
                "reactions": [
                    {"emoji": "👍", "count": 2, "reacted_by_me": True},
                    {"emoji": "❤️", "count": 1, "reacted_by_me": False},
                ],
            },
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    assert items[0].edited is True
    assert [(r.emoji, r.count, r.reacted_by_me) for r in items[0].reactions] == [
        ("👍", 2, True),
        ("❤️", 1, False),
    ]


def test_parse_message_page_reacciones_malformadas_se_ignoran() -> None:
    """Las entradas de reacciones inválidas no invalidan la página entera."""
    cuerpo = {
        "items": [
            {
                "id": "m1",
                "type": "text",
                "content": "Hola",
                "created_at": "2026-11-28T18:00:00Z",
                "author": {"id": "u1", "alias": "keller"},
                "reactions": ["no-soy-dict", {"count": 3}, {"emoji": "✅", "count": 0}],
            },
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    assert [(r.emoji, r.count, r.reacted_by_me) for r in items[0].reactions] == [("✅", 1, False)]


def test_parse_message_page_resuelve_textos_de_sistema() -> None:
    """Los mensajes de sistema muestran su evento en español (Q100)."""
    base = {"type": "system", "created_at": "2026-11-28T18:00:00Z", "author": None}
    cuerpo = {
        "items": [
            {
                **base,
                "id": "m1",
                "system_event": "conversation_created",
                "system_data": {"nombre": "Proyecto", "creado_por": "u1"},
            },
            {
                **base,
                "id": "m2",
                "system_event": "name_changed",
                "system_data": {"nombre_anterior": "A", "nombre_nuevo": "B"},
            },
            {**base, "id": "m3", "system_event": "member_added", "system_data": {}},
            {**base, "id": "m4", "system_event": "admin_changed", "system_data": {}},
            {**base, "id": "m5", "system_event": "desconocido", "system_data": None},
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    contenidos = [item.content for item in items]
    assert contenidos == [
        "Se creó el grupo «Proyecto»",
        "El grupo ahora se llama «B»",
        "Se añadió un miembro al grupo",
        "Hay un administrador nuevo en el grupo",
        "Actualización de la conversación",
    ]


def test_los_emojis_de_reaccion_coinciden_con_el_backend() -> None:
    """Los siete emojis de V1 (Q12) deben ser exactamente los del backend."""
    import typing

    from Chatly.backend.schemas.chat import ReactionBody

    permitidos_backend = set(typing.get_args(ReactionBody.model_fields["emoji"].annotation))
    assert set(conversation_state._REACTION_EMOJIS) == permitidos_backend
    assert len(conversation_state._REACTION_EMOJIS) == 7


def test_estado_mensajeria_it5_definiciones_y_usos() -> None:
    """Guarda de regresión: los handlers nuevos usan métodos que existen."""
    import re

    fuente = _RUTA_ESTADO.read_text(encoding="utf-8")
    usados = set(re.findall(r"self\.(_\w+)\(", fuente))
    definidos = set(re.findall(r"def (_\w+)\(", fuente))
    assert usados - definidos == set()
    for evento in (
        "start_edit",
        "cancel_edit",
        "submit_edit",
        "handle_edit_result",
        "ask_delete",
        "cancel_delete",
        "confirm_delete",
        "handle_delete_result",
        "open_reactions",
        "close_reactions",
        "toggle_reaction",
        "handle_reaction_result",
        "scroll_to_new_messages",
        "open_poll_composer",
        "close_poll_composer",
        "create_poll",
        "handle_create_poll_result",
        "vote_poll",
        "handle_vote_poll_result",
        "start_edit_poll",
        "cancel_edit_poll",
        "submit_edit_poll",
        "handle_edit_poll_result",
        "close_poll",
        "handle_close_poll_result",
        "ask_delete_poll",
        "cancel_delete_poll",
        "confirm_delete_poll",
        "handle_delete_poll_result",
    ):
        assert f"def {evento}(" in fuente, f"Falta el evento {evento}"


def test_parse_message_page_lee_encuesta_y_porcentajes() -> None:
    """Los mensajes `type='poll'` (§3.5) pueblan `PollItem` con porcentajes."""
    cuerpo = {
        "items": [
            {
                "id": "m-poll",
                "type": "poll",
                "content": None,
                "created_at": "2026-12-01T18:00:00Z",
                "author": {"id": "u1", "alias": "johan"},
                "poll": {
                    "id": "p1",
                    "message_id": "m-poll",
                    "question": "¿Dónde nos reunimos?",
                    "status": "open",
                    "created_by": "u1",
                    "created_at": "2026-12-01T18:00:00Z",
                    "closed_at": None,
                    "options": [
                        {
                            "id": "o1",
                            "text": "Biblioteca",
                            "votes": 3,
                            "voter_ids": ["u1", "u2", "u3"],
                        },
                        {"id": "o2", "text": "Cafetería", "votes": 1, "voter_ids": ["u4"]},
                    ],
                    "my_option_id": "o1",
                    "can_edit": False,
                    "can_close": True,
                    "can_delete": False,
                },
            }
        ]
    }

    items, _, _ = ConversationState._parse_message_page(cuerpo)

    assert items is not None
    poll = items[0].poll
    assert poll is not None
    assert poll.question == "¿Dónde nos reunimos?"
    assert poll.total_votes == 4
    assert poll.options[0].percentage == 75
    assert poll.options[0].voted_by_me is True
    assert poll.options[1].percentage == 25
    assert poll.options[1].voted_by_me is False
    assert poll.can_close is True


def test_validacion_borrador_encuesta_repite_reglas_q88() -> None:
    assert "5 y 200" in ConversationState._validate_poll_draft("abc", ["A", "B"])
    assert "repetir" in ConversationState._validate_poll_draft(
        "¿Pregunta válida?", ["Opción", " opción "]
    )
    assert (
        ConversationState._validate_poll_draft("¿Pregunta válida?", ["Opción 1", "Opción 2"]) == ""
    )
