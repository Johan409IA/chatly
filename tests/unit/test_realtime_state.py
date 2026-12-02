"""Pruebas de `apply_realtime_update` y del merge en vivo de la bandeja.

Los estados se pueden instanciar bajo pytest (`is_testing_env`): no hace
falta app de Reflex porque los métodos probados solo asignan vars.
"""

from Chatly.state.conversation_state import ConversationState

_CONV = "6f1c1e56-9c8d-4f3e-8f7a-2f6d1a9b0c11"
_CONV_2 = "7f1c1e56-9c8d-4f3e-8f7a-2f6d1a9b0c22"


def _estado() -> ConversationState:
    state = ConversationState()
    state.current_alias = "johan_dev"
    state.selected_conversation_id = _CONV
    state.conversations = []
    return state


def _mensaje_dto(mensaje_id: str, alias: str = "keller") -> dict:
    return {
        "id": mensaje_id,
        "type": "text",
        "content": "Hola en vivo",
        "created_at": "2026-12-01T10:00:00Z",
        "author": {"id": "u2", "alias": alias, "display_name": "Keller"},
    }


def _resumen_dto(conversacion_id: str, no_leidos: int = 2) -> dict:
    return {
        "id": conversacion_id,
        "type": "direct",
        "name": "Keller Ríos",
        "initials": "KR",
        "avatar_url": "",
        "last_message_at": "2026-12-01T10:00:00Z",
        "last_message_preview": "Hola en vivo",
        "unread_count": no_leidos,
        "my_role": "member",
        "members_count": 2,
    }


def test_typing_solo_aplica_a_la_conversacion_abierta() -> None:
    state = _estado()
    state.typing_names = []

    state.apply_realtime_update({"kind": "typing", "conversation_id": _CONV, "names": ["Keller"]})
    assert state.typing_names == ["Keller"]

    state.apply_realtime_update({"kind": "typing", "conversation_id": _CONV_2, "names": ["Otro"]})
    assert state.typing_names == ["Keller"]


def test_mensaje_nuevo_fuera_del_final_dispara_la_pildora() -> None:
    state = _estado()

    state.apply_realtime_update(
        {
            "kind": "message",
            "conversation_id": _CONV,
            "message": _mensaje_dto("m1"),
            "viewport": "away",
        }
    )

    assert len(state.messages) == 1
    assert state.new_messages_count == 1


def test_mensaje_nuevo_al_final_no_dispara_la_pildora() -> None:
    state = _estado()

    state.apply_realtime_update(
        {
            "kind": "message",
            "conversation_id": _CONV,
            "message": _mensaje_dto("m1"),
            "viewport": "bottom",
        }
    )

    assert len(state.messages) == 1
    assert state.new_messages_count == 0


def test_mensaje_de_otra_conversacion_no_toca_el_historial() -> None:
    state = _estado()

    state.apply_realtime_update(
        {
            "kind": "message",
            "conversation_id": _CONV_2,
            "message": _mensaje_dto("m1"),
            "viewport": "away",
        }
    )

    assert state.messages == []


def test_el_resumen_actualiza_la_bandeja_y_reordena() -> None:
    state = _estado()
    state.conversations = [
        state._conversation_from_dto(
            {**_resumen_dto(_CONV_2), "last_message_at": "2026-11-30T09:00:00Z"}
        )
    ]

    state.apply_realtime_update(
        {"kind": "message", "conversation_id": _CONV, "summary": _resumen_dto(_CONV)}
    )

    assert [conversation.id for conversation in state.conversations] == [_CONV, _CONV_2]
    assert state.total_unread == 4


def test_remove_quita_la_conversacion_abierta() -> None:
    state = _estado()
    state.conversations = [state._conversation_from_dto(_resumen_dto(_CONV))]
    state.typing_names = ["Keller"]

    state.apply_realtime_update(
        {"kind": "access_revoked", "conversation_id": _CONV, "remove": True}
    )

    assert state.conversations == []
    assert state.selected_conversation_id == ""
    assert state.typing_names == []


def test_membresia_actualiza_las_marcas_de_lectura() -> None:
    state = _estado()
    state.messages = [state._message_from_dto(_mensaje_dto("m1"))]

    dto = _mensaje_dto("m1")
    dto["read"] = {"all_read": True, "read_count": 1, "expected_count": 1}
    state.apply_realtime_update(
        {
            "kind": "membership",
            "conversation_id": _CONV,
            "messages": [dto],
        }
    )

    assert state.messages[0].read is True
