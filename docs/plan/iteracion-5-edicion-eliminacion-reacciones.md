# Plan — Iteración 5 (UI): edición, eliminación, reacciones y lectura

> **Estado (2026-12-01):** implementado en la rama `feature/iteracion-5-ui`
> (commits `d8cda89` y `79e87e9`), 179 pruebas unitarias y `ruff` en verde,
> export de producción OK. Ajustes respecto a este plan durante la
> implementación: el texto de sistema se resuelve directamente en el campo
> `content` del item (no hace falta un campo `system_text` aparte); el picker
> de reacciones quedó **en línea** (ocupa el lugar de la fila de acciones en
> vez de flotar, más robusto con el scroll del historial y móvil);
> `parse_response` ahora acepta cuerpos de tipo lista (el `PUT` de reacciones
> §8.5 devuelve un array). Pendiente: E2E de UI, bloqueado por un fallo del
> entorno local (`reflex run` responde 500 en cualquier rama; diagnóstico en
> `MEMORY.md`) y el PR a `develop` → `main`.

## Contexto

El backend de la Iteración 5 está **completo y desplegado** (PR #30/#31): `PATCH/DELETE /api/messages/{id}`, `PUT/DELETE /api/messages/{id}/reaction` (7 emojis), `POST /api/conversations/{id}/read`, DTO `Message` con `edited_at/deleted/reactions/read`. Sin migraciones nuevas (0004/0007/0015 cubren todo).

Lo que falta es **toda la UI** (MEMORY.md: "falta E2E de UI para editar/eliminar/reaccionar"):

| Tarea roadmap (§ Iteración 5) | Estado |
|---|---|
| Etiqueta «editado» / solo versión vigente | ❌ UI |
| Eliminación lógica → «Se eliminó un mensaje» | ⚠️ El parser ya sustituye el texto; falta acción + confirmación |
| Respuestas a mensaje eliminado con marcador | ✅ `ReplyPreview` ya trae «Se eliminó un mensaje» (verificar E2E) |
| Contador no leídos + ✓✓ por elegibles al enviar | ✅ Backend + badge bandeja + `check_check` |
| Marcar leído con pestaña visible | ✅ `only_if_visible` |
| Mensajes de sistema en historial | ⚠️ Se muestran como «Actualización de la conversación» genérico |
| Ordenar bandeja por actividad reciente | ✅ `order by ultimo_mensaje_en desc` |
| Notificación visual interna de mensajes nuevos | ❌ |
| Pruebas de edición/eliminación/versiones/reacciones/lectura | ⚠️ Backend ✅ (172 unit + 11 integración); E2E UI ❌ |

**Decisiones acordadas con el usuario:** alcance completo del roadmap; fila de iconos en hover (patrón existente) con acceso táctil; edición inline en el compositor; píldora «mensajes nuevos» + resaltado breve.

## Fases

### Fase 1 — Estado y parseo (`Chatly/state/conversation_state.py`)

1. Nuevo dataclass `ReactionItem` (frozen): `emoji, count, reacted_by_me`. `MessageItem` gana `edited: bool`, `reactions: list[ReactionItem]`, `system_text: str` (texto ya resuelto para eventos de sistema).
2. `_parse_message_page` (~línea 375): parsear `edited_at` → `edited`; `reactions` (array `ReactionSummary`) → `list[ReactionItem]`; `system_event`+`system_data` → `system_text` con diccionario español:
   - `conversation_created` → «Se creó el grupo "nombre"» (usa `datos_evento.nombre`)
   - `name_changed` → «nombre_anterior → nombre_nuevo»
   - `member_added`/`member_removed`/`member_left` → texto genérico («Se añadió un miembro», «Un miembro salió del grupo») — `datos_evento` solo trae ids; **no se toca backend**. Queda como punto abierto opcional enriquecer con alias.
3. Vars nuevas: `editing_message_id`, `deleting_message_id`, `reacting_message_id`, `new_message_ids: list[str]`, `new_messages_count: int`.
4. Handlers (patrón `fetch_script`/`parse_response`/`request_id` de `api_client.py`, un solo evento encadenado por callback):
   - `start_edit` / `cancel_edit` / `submit_edit` → `PATCH /api/messages/{id}` con `{"content": ...}` (reutilizar `message_draft` precargado; validar 4000 → `message_too_long`). `handle_edit_result`: 200 → reemplazar el item en `self.messages` con el `Message` devuelto (contenido + `edited`), limpiar modo edición.
   - `ask_delete` / `cancel_delete` / `confirm_delete` → `DELETE /api/messages/{id}`. `handle_delete_result`: 204 → marcar item local como `deleted` («Se eliminó un mensaje»); el sondeo reconcilia.
   - `open_reactions` / `close_reactions` / `toggle_reaction(message_id, emoji)` → `PUT .../reaction` (200 devuelve el resumen completo → sustituir `reactions` del item) o `DELETE .../reaction` si era la propia (204 → actualizar localmente: quitar `reacted_by_me`, decrementar/eliminar chip; el sondeo reconcilia). Una sola reacción vigente: cambiar emoji reemplaza (PUT).
   - Píldora: en `handle_refresh_result`, ids añadidos al final → `new_message_ids`; encadenar script JS (reutilizar lógica de proximidad de `_scroll_script`, ~línea 781) que devuelve `{at_bottom}` vía callback `handle_scroll_result`: al final → auto-scroll + limpiar `new_message_ids/new_messages_count`; sin al final → `new_messages_count = N` (píldora) y las burbujas de `new_message_ids` se resaltan con clase CSS. `scroll_to_new_messages`: scroll forzado + limpiar vars.
   - 401 → `poll_generation += 1` + redirect `/login` (patrón actual). `request_id` para descartar respuestas obsoletas.
5. `send_message` delega a `submit_edit` (evento encadenado) cuando `editing_message_id` está fijado; `start_edit` cancela cualquier respuesta en curso y viceversa.

### Fase 2 — UI (`Chatly/components/chat/chat_interface.py`)

1. `_message` (~línea 474):
   - Etiqueta «editado» junto a la hora si `edited` y no `deleted`.
   - Burbuja con clase `--deleted` para mensajes eliminados (texto ya sustituido por el parser).
   - Chips de reacciones bajo la hora: `rx.foreach(message.reactions, ...)` → botón `emoji + count`, clase `--mine` si `reacted_by_me` (resaltado fuerte, taste de selección visible), `on_click=toggle_reaction(message.id, emoji)`.
   - Fila de acciones (ampliar la fila hover actual, `chat.css:685-706`): Responder (existente, `text` no eliminado), Reaccionar (abre picker), Editar y Eliminar (solo `author_id == SessionState.actor_id`, `text`, no eliminado). Confirmación de borrado inline (patrón `rx.cond` como `_reply_chip`, ~línea 634): «¿Eliminar este mensaje? [Eliminar] [Cancelar]» reemplaza la fila.
   - Picker de reacciones: panel flotante con los 7 emojis fijos `👍 ❤️ 😂 😮 😢 🙏 ✅` (❤️ con selector de variación U+2764 U+FE0F — enviar exactamente ese valor), abierto sobre `reacting_message_id`.
   - Mensajes de sistema: renderizar `system_text` (clase `__system-message` existente).
2. Compositor: modo edición con chip «Editando mensaje ✕» (mismo patrón visual que el chip de responder) + botones Guardar/Cancelar; el form reparte a `submit_edit`/`send_message`.
3. Píldora «N mensajes nuevos ↓» sobre el borde inferior del historial (`rx.cond(new_messages_count > 0)`).

### Fase 3 — Estilos (`assets/chat.css`)

- **Diseño con la skill `design-taste-frontend` (obligatoria al implementar):** todos los componentes nuevos (picker, chips, confirmación, píldora, chip de edición) se diseñan siguiendo su guía anti-slop, reutilizando los tokens y el lenguaje visual ya existente de la interfaz principal — paneles de cristal oscuro del chat, acento `#3d8bff`, gradiente de botones `#4a93ff→#1f6beb` de auth — sin introducir paletas, gradientes ni estilos ajenos por pantalla. El resultado debe ser indistinguible del estilo de la app actual.
- **Recordar: sin encabezados `#` en CSS (lightningcss); comentarios `/* */`.**
- Nuevos: `__message-edited`, `__message-bubble--deleted`, `__reaction-chip` + `--mine` (selección visible y llamativa), `__reaction-picker`, `__message-confirm`, `__new-messages-pill`, clase de burbuja nueva con animación fade única, fila de acciones siempre visible en `(hover: none)` (móvil); respetar `prefers-reduced-motion`.
- Validar la coherencia visual con capturas Playwright comparadas con las pantallas existentes (login/chat) antes de dar la fase por cerrada.

### Fase 4 — Pruebas

- Unitarias (`tests/unit/test_conversation_state.py`): parseo de `edited/reactions/system_text`; handlers edit/delete/reaction (dobles); toggle reacción (PUT vs DELETE); píldora/`new_messages_count`; mantener la guarda de regresión (ningún `self._*` sin definir). Verificar que `test_message_api.py` y `test_mensajes_iteracion5.py` siguen en verde (no se toca backend).
- Comprobar cobertura de "usuarios que salen/entran" (Q104) en `tests/integration/`; añadir caso si falta (roadmap tarea de pruebas).
- E2E con `playwright-cli`, dos cuentas reales (Keller/Johan, como Iter 4), en local **antes** de desplegar (taste #42):
  1. Editar mensaje propio → «editado» visible en ambos lados tras el sondeo; contenido actualizado.
  2. Eliminar con confirmación → «Se eliminó un mensaje» en ambos; respuesta existente conserva el marcador.
  3. Reaccionar 👍 → chip con count en ambos; cambiar a ❤️ reemplaza; quitar reacción quita el chip.
  4. Regresión: ✓→✓✓, typing, badge de no leídos a 0.
  5. Mensajes de sistema renderizados; píldora «mensajes nuevos» con la ventana no al final.
  6. Capturas a 1280/1024/768/390/320, sin overflow ni errores de consola.
- `uv run pytest tests/unit` · `uv run ruff check .` · `uv run ruff format .` · `uv run reflex run` abre · `/api/health` ok.

### Fase 5 — Git y entrega (flujo canónico)

1. Rama `feature/iteracion-5-ui` desde `develop`; Conventional Commits (`feat:`, `test:`, `docs:`); al cerrar `git add -A` (incluye pendientes locales).
2. Verificación completa (Fase 4) **antes** de integrar.
3. PR a `develop` con `gh`; tras merge, PR `release:` a `main` (dispara deploy Render); **no borrar ramas**.
4. Fast-forward de `develop`: `git push origin origin/main:develop` (ambas al mismo commit).
5. Verificar deploy con la CLI de Render: `/api/health` 200 + smoke de `PATCH/DELETE/PUT` (401 sin sesión, no 404).
6. Docs incrementales: marcar tareas `[x]` en `docs/roadmap.md`; actualizar `MEMORY.md` (estado, decisiones, errores a evitar); declarar explícitamente límites de alcance y pasos manuales pendientes.
7. **No** tocar migraciones ni ejecutarlas; **no** commit/push a `main` directo.

## Archivos

| Archivo | Cambio |
|---|---|
| `Chatly/state/conversation_state.py` | `ReactionItem`, campos `MessageItem`, parseo, ~8 handlers nuevos, vars de modo |
| `Chatly/components/chat/chat_interface.py` | `_message` (acciones/chips/editado/eliminado/sistema), compositor modo edición, píldora |
| `assets/chat.css` | Estilos nuevos (comentarios `/* */`) |
| `tests/unit/test_conversation_state.py` | Tests nuevos de estado/parseo/handlers |
| `docs/roadmap.md`, `MEMORY.md` | Marcado de tareas y cierre |

Reutilizar: `fetch_script`/`parse_response` (`Chatly/state/api_client.py`), patrón de chip `_reply_chip` (`chat_interface.py:634`), fila hover `chatly-chat__message-action`, `_scroll_script` (`conversation_state.py:781`), `_error_message` (`:882`).

## Punto abierto (decidir antes o durante)

- `DirectMessageResponse.idempotent_replay` existe en `schemas/chat.py:179` pero **no en el contrato** `api-contracts.md` §7.2.1 (divergencia encontrada). Propuesta: documentarlo en el contrato (ya está desplegado e informa del replay); alternativa: quitarlo del DTO. No bloquea la UI.

## Verificación final

- `uv run pytest tests/unit` y `uv run ruff check .` en verde; E2E Playwright de los 6 escenarios; capturas multi-viewport sin errores de consola; deploy Render verificado; `MEMORY.md` actualizado.
