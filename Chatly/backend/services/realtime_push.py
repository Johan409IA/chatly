"""Empuje de cambios de Realtime al estado Reflex (Iteración 6).

El ingest relee la fila bajo RLS y aplica el resultado al estado de cada
pestaña registrada del actor con `App.modify_state` (`architecture.md` §4.4,
`realtime-events.md` §9.2). Los deltas se emiten al navegador desde ahí: la
API no necesita un WebSocket propio.
"""

import logging
from typing import Any

from reflex import BaseStateToken

from Chatly.backend.services.realtime_registry import get_realtime_registry

logger = logging.getLogger(__name__)


def _conversation_state(root: Any) -> Any:
    """Subestado de conversaciones dentro del estado raíz de Reflex."""
    from Chatly.state.conversation_state import ConversationState

    return root.get_substate(ConversationState._get_substate_path()[1:])


def _realtime_state(root: Any) -> Any:
    """Subestado de notificaciones internas."""
    from Chatly.state.realtime_state import RealtimeState

    return root.get_substate(RealtimeState._get_substate_path()[1:])


async def push_conversation_update(user_id: str, update: dict[str, Any]) -> int:
    """Aplica `update` a cada pestaña del usuario; devuelve cuántas recibieron.

    Sin app enlazada (por ejemplo en pruebas unitarias) no hay nada que
    emitir: el ingest sigue respondiendo 202 porque el cambio ya se validó.
    """
    registry = get_realtime_registry()
    app = registry.app
    if app is None:
        return 0

    from Chatly.state.conversation_state import ConversationState

    delivered = 0
    for token in await registry.tokens_for(user_id):
        try:
            async with app.modify_state(BaseStateToken(ident=token, cls=ConversationState)) as root:
                _conversation_state(root).apply_realtime_update(update)
            delivered += 1
        except RuntimeError:
            # La app aún no inicializó el namespace de eventos (arranque).
            logger.debug("Realtime sin namespace de eventos; se omite el push")
            return delivered
        except Exception:
            logger.warning("No se pudo aplicar el evento Realtime", exc_info=True)
    return delivered


async def push_notification(user_id: str, event: str, payload: dict[str, Any]) -> int:
    """Aplica un aviso social efímero al estado de las pestañas del usuario."""
    registry = get_realtime_registry()
    app = registry.app
    if app is None:
        return 0

    from Chatly.state.realtime_state import RealtimeState

    delivered = 0
    for token in await registry.tokens_for(user_id):
        try:
            async with app.modify_state(BaseStateToken(ident=token, cls=RealtimeState)) as root:
                _realtime_state(root).apply_notification(event, payload)
            delivered += 1
        except RuntimeError:
            logger.debug("Realtime sin namespace de eventos; se omite el push")
            return delivered
        except Exception:
            logger.warning("No se pudo aplicar el aviso Realtime", exc_info=True)
    return delivered


async def push_presence_update(user_id: str, subject_id: str, online: bool) -> int:
    """Empuja el estado online de un tercero a las pestañas del actor (Q173)."""
    registry = get_realtime_registry()
    app = registry.app
    if app is None:
        return 0

    from Chatly.state.discover_state import DiscoverState

    delivered = 0
    for token in await registry.tokens_for(user_id):
        try:
            async with app.modify_state(BaseStateToken(ident=token, cls=DiscoverState)) as root:
                substate = root.get_substate(DiscoverState._get_substate_path()[1:])
                if substate is not None:
                    substate.apply_presence(subject_id, online)
            delivered += 1
        except RuntimeError:
            logger.debug("Realtime sin namespace de eventos; se omite el push")
            return delivered
        except Exception:
            logger.warning("No se pudo aplicar la presencia", exc_info=True)
    return delivered


async def push_admin_reports(user_id: str) -> int:
    """Recarga la bandeja de reportes del admin y la empuja a sus pestañas.

    Se llama al recibir `moderation.report_created` (Iteración 10). El backend
    es quien consulta `reportes_mensaje` bajo RLS —el navegador nunca aporta el
    contenido— y el resultado se aplica a `AdminState` para que el reporte
    aparezca sin refrescar. Si el actor no es admin, la consulta no devuelve
    filas y no hay nada que empujar.
    """
    registry = get_realtime_registry()
    app = registry.app
    if app is None:
        return 0

    from Chatly.state.admin_state import AdminState

    try:
        from Chatly.backend.repositories.moderation_repository import get_moderation_repository

        reports = await get_moderation_repository().list_reports(user_id, status="pending")
        payload = [report.model_dump(mode="json") for report in reports]
    except Exception:
        logger.warning("No se pudo recargar la bandeja de reportes", exc_info=True)
        return 0

    delivered = 0
    for token in await registry.tokens_for(user_id):
        try:
            async with app.modify_state(BaseStateToken(ident=token, cls=AdminState)) as root:
                substate = root.get_substate(AdminState._get_substate_path()[1:])
                if substate is not None:
                    substate.apply_pending_reports(payload)
            delivered += 1
        except RuntimeError:
            logger.debug("Realtime sin namespace de eventos; se omite el push")
            return delivered
        except Exception:
            logger.warning("No se pudo empujar la bandeja de reportes", exc_info=True)
    return delivered


async def push_discover_invalidations(
    user_id: str, people_ids: list[str], group_ids: list[str]
) -> int:
    """Retira tarjetas invalidadas por `discover.*` en la pantalla Descubrir.

    Los avisos `discover.person_hidden`/`discover.group_unpublished` llegan al
    `RealtimeState`; aquí se reflejan también en `DiscoverState` para que la
    tarjeta desaparezca sin esperar a un refresco manual (Q164/Q174).
    """
    if not people_ids and not group_ids:
        return 0
    registry = get_realtime_registry()
    app = registry.app
    if app is None:
        return 0

    from Chatly.state.discover_state import DiscoverState

    delivered = 0
    for token in await registry.tokens_for(user_id):
        try:
            async with app.modify_state(BaseStateToken(ident=token, cls=DiscoverState)) as root:
                substate = root.get_substate(DiscoverState._get_substate_path()[1:])
                if substate is not None:
                    substate.apply_invalidations(people_ids, group_ids)
            delivered += 1
        except RuntimeError:
            logger.debug("Realtime sin namespace de eventos; se omite el push")
            return delivered
        except Exception:
            logger.warning("No se pudieron aplicar las invalidaciones", exc_info=True)
    return delivered
