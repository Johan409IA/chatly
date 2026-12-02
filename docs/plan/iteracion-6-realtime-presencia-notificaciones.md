# Plan — Iteración 6 (Supabase Realtime, presencia y notificaciones sociales)

> **Estado (2026-12-01):** implementada y verificada (192 unitarias + ruff + export en verde). El código de Johan (migración, ingest, estados) se revisó y se completaron las piezas que faltaban: bridge JS (`assets/js/realtime-bridge.js` + `components/realtime_bridge.py`), montaje del router y `bind_app` en `Chatly.py`, reflejo de typing (`POST /api/realtime/typing`), banner de avisos y tests. Migración creada SIN aplicar; E2E multi-sesión diferido por decisión de Johan. Rama de trabajo por definir al arrancar: `feature/realtime-presencia` desde `develop`. Migración nueva: `0011_realtime` (encadena desde `0015_lecturas_membresia`; nombre reservado en `docs/database-schema.md:859`).
> **Objetivo (roadmap):** actualizar las interfaces sin polling y distribuir los eventos sociales privados necesarios.

## Contexto

- Estado actual: Iteración 5 UI en `feature/iteracion-5-ui` (E2E pendiente por bloqueo del dev server local, decisión de Johan: pospuesto). La Iteración 6 **solo implementa funcionalidades; las pruebas E2E se omiten por ahora** (decisión expresa).
- Existe un puente REST temporal que Realtime sustituye: `typing_registry.py` + `POST/GET /api/conversations/{id}/typing` y el sondeo `poll_conversation` (typing 2 s / mensajes 4 s / bandeja 10 s) en `Chatly/state/conversation_state.py:949`.
- `@supabase/supabase-js` ya está declarado en `rxconfig.py:10` (`frontend_packages`) y lockeado, pero nadie lo importa todavía.
- Contratos ya cerrados: `docs/realtime-events.md` (topics, eventos, ingest §9, Presence §6, typing §7, reconexión §10), `docs/authorization-matrix.md` §7.2 (6 políticas sobre `realtime.messages` con SQL listo) y `docs/architecture.md` §4–5 (`assets/js/realtime-bridge.js`, ingest → `app.modify_state`, token en memoria).
- `SessionResponse` de login/refresh ya devuelve `access_token` (`schemas/auth.py:237`); el frontend hoy lo ignora. JWT ≈10 min (`expires_in` 600 s) — coincide con Q61.

### Decisiones acordadas con Johan (2026-12-01)

1. **Cambio de administrador:** seguir `realtime-events.md` §5.1 — SIN evento dedicado; el nuevo admin consulta `GET /api/conversations/{id}/join-requests` y el cambio se propaga por Postgres Changes del grupo. Corregir el roadmap para alinearlo (anotar por qué queda superado).
2. **Eventos sociales:** implementar `app.publish_social_event` (whitelist de 5 eventos) + emisión por **triggers** sobre `solicitudes_union`, `conversaciones` y `perfiles` ahora. Queda listo y testeable con SQL aunque los endpoints §16.7/16.6 lleguen en la Iteración 8.
3. **Bandeja sin polling:** suscribir `conversation:<uuid>` por cada conversación visible en la bandeja; los INSERT en `mensajes` actualizan preview/no leídos en vivo vía ingest.
4. **Verificación:** sin E2E por ahora (el criterio de «pruebas 3–5 sesiones» del roadmap queda pendiente y documentado como tal).
5. **Typing:** Broadcast puro — se retira el puente REST (`typing_registry`, endpoints `/typing`, `record_typing`/`list_typing` de `message_repository.py:864-906` y sus tests). El contrato solo define Broadcast (`realtime-events.md` §7).
6. **Migración:** crear archivos pero NO aplicarlos a Supabase hasta que Johan lo autorice (preferencia conocida).

## Fases

### Fase 1 — Migración `0011_realtime` (DB)

1. `migrations/versions/0011_realtime.py` (`down_revision = "0015_lecturas_membresia"`), con el SQL exacto de `docs/authorization-matrix.md:1389-1501` y `realtime-events.md` §4:
   - `alter publication supabase_realtime add table` las 7 tablas: `conversaciones`, `miembros_conversacion`, `mensajes`, `reacciones_mensaje`, `encuestas`, `opciones_encuesta`, `votos_encuesta` (downgrade: `drop ... from publication`). No tocar `perfiles`, `solicitudes_union`, etc.
   - Funciones: `app.topic_conversation_id()`, `app.topic_user_id()`, `app.can_view_presence(uuid)` (authorization-matrix §3.5).
   - 6 políticas sobre `realtime.messages` (§7.2): `realtime_read_typing_conversation`, `realtime_write_typing_conversation`, `realtime_read_user_presence`, `realtime_write_own_presence`, `realtime_read_own_notifications`, `realtime_read_discover_invalidations`. **NO** re-ejecutar `ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY` (ya activo). Sin políticas INSERT de `authenticated` en `notifications:user:*` ni `discover:global`.
   - `app.publish_social_event(event text, target_user_id uuid, payload jsonb)` `SECURITY DEFINER`, inserta en `realtime.messages` (topic `notifications:user:<id>` o `discover:global` si `target_user_id IS NULL`), whitelist de 5 eventos (`join_request.created`, `join_request.resolved`, `conversation.access_revoked`, `discover.person_hidden`, `discover.group_unpublished`), `EXECUTE` solo a `chatly_app`.
   - Triggers `SECURITY DEFINER` que llaman a `publish_social_event`:
     - `solicitudes_union` INSERT (`estado='pendiente'`) → `join_request.created` al admin actual del grupo.
     - `solicitudes_union` UPDATE `pendiente`→`aceptada`/`rechazada`/`expirada` → `join_request.resolved` al solicitante (`status` + `reason_code` desde `motivo_resolucion`). Cubre también la expiración futura de `0014_social_cron` (Iteración 8).
     - `conversaciones` UPDATE `es_descubrible true→false` → `discover.group_unpublished`.
     - `perfiles` UPDATE `visibilidad_publica true→false` → `discover.person_hidden`.
     - `miembros_conversacion` UPDATE `salido_en null→set` con actor ≠ usuario (expulsión) → `conversation.access_revoked` al expulsado.
   - `downgrade` completo (drops de funciones, triggers, políticas y publicación).
2. Tests de integración `tests/integration/test_realtime_schema.py` (marker `db`, salta si la migración no está aplicada): whitelist rechaza eventos ajenos, triggers publican al destinatario correcto, `EXECUTE` revocado a otros roles, `app.topic_*` extraen UUIDs válidos.

### Fase 2 — Backend: ingest y registro de sesiones

1. `Chatly/backend/services/realtime_registry.py`: registro en memoria `user_id → set[state_token]` (una instancia, sin Redis — `architecture.md` §4.5).
2. `Chatly/backend/api/routes/realtime.py`:
   - `POST /api/realtime/register` — asocia el state token Reflex de la pestaña al `actor_id` del JWT de la cookie `chatly_at`. **Tarea técnica:** verificar cómo llega el client token de Reflex al endpoint (cookie `reflex-client-token` con `credentials:"include"` u otro); ajustar si hace falta.
   - `POST /api/realtime/ingest` (contrato §9 de `realtime-events.md`): body `{conversation_id, kind, event, entity_id, sent_at}`; valida sesión, actor desde JWT (nunca del payload), relee la fila por `entity_id` bajo RLS (`app_transaction`), descarta no visible/duplicado/versión antigua (`actualizado_en`), construye DTO con los servicios REST existentes y actualiza el estado Reflex vía `app.modify_state` + `app.set_contexts()` (API confirmada en Reflex 0.11) sobre cada token del registro. Respuestas `202/204/401/403/422`.
   - `POST /api/realtime/notifications` — ingest ligero de eventos Broadcast sociales (`join_request.*`, `conversation.access_revoked`, `discover.*`) para reflejarlos en el estado (banner interno, desuscripción, invalidación). Los payloads se tratan como aviso, no como fuente de verdad.
3. Retirar el puente REST de typing: `chat.py:214-233`, `TypingBody` (`schemas/chat.py:192`), `record_typing`/`list_typing` (`message_repository.py:864-906`), `services/typing_registry.py` y sus tests.
4. Montar el router nuevo en `Chatly/Chatly.py` (`api_app.include_router(...)`) — **lección MEMORY: verificar el montaje**.
5. Tests unitarios del ingest con el patrón existente (`TestClient` + dobles + `_StubVerifier`): `tests/unit/test_realtime_api.py` (202/204/401/403/422, idempotencia, orden).

### Fase 3 — Bridge JS (`supabase-js`)

1. `Chatly/components/realtime_bridge.py`: componente Reflex (`rx.NoSSRComponent`) con `add_hooks`/`add_custom_code` y `VarData(imports={"@supabase/supabase-js": ["createClient"]})` (mecanismo confirmado en docs de Reflex: los hooks con `VarData` sí resuelven imports del bundle de Vite; un `.js` plano en `assets/` NO puede importar de `node_modules`). Expone `window.ChatlyRealtime` para controlarlo desde `rx.call_script`.
2. `assets/js/realtime-bridge.js`: lógica del bridge (sin imports; recibe el cliente o se invoca desde el componente):
   - `init(url, key)`: `createClient` con la URL y la **publishable key** de Supabase (pública por diseño; exponer desde `core/settings.py`).
   - `setAuth(token)`: el token vive **solo en memoria** (nunca `localStorage`); login/refresh lo entregan en el cuerpo y `SessionState`/`AuthState` lo pasan con `rx.call_script`. Bucle de refresh `POST /api/auth/refresh` ~cada 9 min → `setAuth(newToken)` → re-suscribir canales caídos.
   - Ciclo de vida de canales (`realtime-events.md` §3.2): login → `notifications:user:<actor>`, `presence:user:<actor>` (track con `user_id:session_key` por pestaña), `discover:global`; abrir chat → `conversation:<id>` (reutilizar si activo); bandeja → suscribir `conversation:<id>` de cada conversación lista (decisión 3); cambiar/cerrar chat/logout → desuscribir y `removeAllChannels()` al cerrar sesión.
   - Postgres Changes (7 tablas, filtros de §4) → `enqueueIngest` a `POST /api/realtime/ingest` (solo identificadores; nunca el payload como fuente de verdad; cola con reintentos acotados y dedupe).
   - Broadcast `typing`: throttle máx. 1/seg, expiración de **5 s** en receptor (Q77), `is_typing:false` al enviar/vaciar/cambiar chat/perder foco; resolución `user_id→nombre` con mapa de miembros obtenido por REST al abrir la conversación (el payload no lleva nombre — contrato cerrado).
   - Broadcast sociales → `POST /api/realtime/notifications`; `conversation.access_revoked` → desuscribir `conversation:<id>` de inmediato y limpiar estado.
   - Reconexión: backoff 1, 2, 4, 8, 16, 30 s; al reconectar re-suscribir y pedir por REST los últimos 50 mensajes.
3. Configuración manual en Supabase (avisar a Johan): habilitar Realtime Authorization / desactivar acceso público a canales en el proyecto.

### Fase 4 — Estados Reflex: sin polling

1. `Chatly/state/realtime_state.py`: estado de notificaciones internas (banner «Nueva solicitud de unión…», «Se te ha retirado del grupo…») e invalidaciones de Descubrir pendientes de consumir en Iteración 8.
2. `Chatly/state/conversation_state.py`:
   - Retirar `poll_conversation`, `poll_generation`, `_typing_pings`, `_typing_call`, `handle_typing_result` y el refresco por sondeo de bandeja; conservar `handle_refresh_result` (reconexión/resincronización) y el flujo de lectura.
   - Los updates llegan por ingest → `modify_state`: mensajes nuevos/edición/borrado/reacciones (reutilizar el parser de la Iteración 5 con `_SYSTEM_EVENT_TEXTS`), píldora «N mensajes nuevos», ✓✓ y no leídos vía `kind="membership"`, orden de bandeja por `ultimo_mensaje_en`.
   - Marcar leído (`POST /api/conversations/{id}/read` con `only_if_visible=True`) al recibir evento de mensaje en la conversación abierta con pestaña visible (Q60); en segundo plano: presencia sí, lecturas y typing no.
3. `Chatly/state/session_state.py` / `auth_state.py`: entregar `access_token` al bridge en login, refresh y recarga (`on_load` → `POST /api/auth/refresh` → `setAuth`).
4. Tipos de sistema y estados vacíos/carga en español; UI sin cambios visuales más allá del banner de notificaciones (skill `design-taste-frontend` para el banner).

### Fase 5 — Pruebas (sin E2E)

1. Unitarias (`uv run pytest tests/unit`): ingest, handlers de estado, retirada del typing REST, guardas de `self._*` (regresión existente), ciclo de suscripción simulado.
2. Integración (`pytest -m db`, rol real `chatly_app`): Fase 1 + `publish_social_event` + triggers + registro/ingest contra BD real con rollback; fixtures que borren solo lo creado (lección MEMORY).
3. Pruebas negativas posibles sin E2E: whitelist de eventos, `EXECUTE` limitado, destinatarios de triggers, descarte de versiones antiguas en ingest. Los casos 39–52 de `authorization-matrix.md` §10 (topics privados en vivo) quedan **pendientes de E2E** por decisión expresa.

### Fase 6 — Documentación y entrega

1. `docs/roadmap.md`: marcar tareas `[x]` de la Iteración 6; corregir la tarea del cambio de administrador para alinearla con `realtime-events.md` §5.1 (anotando la decisión); marcar los criterios de salida cumplidos y anotar el diferido de «pruebas 3–5 sesiones».
2. `docs/realtime-events.md` / `docs/authorization-matrix.md`: completar la tarea «Añadir los nuevos eventos y sus permisos» (ya están redactados: verificar y marcar) y documentar los triggers como emisores.
3. `MEMORY.md`: estado, decisiones (con su porqué), errores a evitar; mantener ~50 líneas.
4. Git (flujo canónico): commit en `feature/realtime-presencia` → PR a `develop` → PR `release:` a `main` → fast-forward de `develop` al commit de `main`; **no borrar ramas**; sin push directo a `main`. E2E diferido no bloquea el merge (decisión del usuario).

## Archivos

| Archivo | Cambio |
|---|---|
| `migrations/versions/0011_realtime.py` | Nuevo: publicación, funciones `app.topic_*`/`can_view_presence`, 6 políticas `realtime.messages`, `app.publish_social_event` + 5 triggers, grants |
| `Chatly/backend/api/routes/realtime.py` | Nuevo: `POST /api/realtime/{register,ingest,notifications}` |
| `Chatly/backend/services/realtime_registry.py` | Nuevo: registro `user_id → set[state_token]` |
| `Chatly/components/realtime_bridge.py` | Nuevo: componente Reflex con hooks/imports de `@supabase/supabase-js` |
| `assets/js/realtime-bridge.js` | Nuevo: ciclo de vida de canales, ingest, typing, presencia, reconexión, refresh JWT |
| `Chatly/Chatly.py` | Montar router realtime, registrar componente bridge |
| `Chatly/state/realtime_state.py` | Nuevo: notificaciones internas e invalidaciones |
| `Chatly/state/conversation_state.py` | Retirar polling/typing REST; consumir updates por ingest |
| `Chatly/state/session_state.py`, `auth_state.py` | Entregar `access_token` al bridge (login/refresh/recarga) |
| `Chatly/backend/api/routes/chat.py`, `schemas/chat.py`, `repositories/message_repository.py`, `backend/services/typing_registry.py` | Retirar puente REST de typing |
| `tests/unit/test_realtime_api.py`, `tests/integration/test_realtime_schema.py` | Nuevos |
| `tests/unit/test_message_api.py`, `test_typing_registry.py` | Ajustar/retirar pruebas del typing REST |
| `docs/roadmap.md`, `docs/realtime-events.md`, `docs/authorization-matrix.md`, `MEMORY.md` | Actualización documental |

## Puntos abiertos / límites de alcance

- **E2E diferido** (decisión de Johan): el criterio de salida «pruebas con 3–5 sesiones» y los casos negativos de topics en vivo quedan pendientes hasta liberar el bloqueo del dev server local (`jsxDEV` en SSR dev de react-router).
- **Presence en tarjetas de personas**: el bridge implementa Presence completo (track propio + suscripción a terceros), pero las tarjetas son UI de la Iteración 8; el consumo fino de `discover.*` y `join_request.*` en la UI de Descubrir/solicitudes también.
- **Migración creada sin aplicar**: los tests de integración que dependen de `0011_realtime` se saltarán hasta que Johan autorice `alembic upgrade head`.
- **Configuración manual Supabase**: habilitar Realtime Authorization / canales privados (avisar a Johan con instrucciones exactas al entregar).
- `0014_social_cron` (pg_cron, `expire_pending_join_requests`) sigue siendo Iteración 8; el trigger de `join_request.resolved` ya cubre su evento futuro.

## Verificación final

- [ ] `uv run pytest tests/unit` y `uv run ruff check .` en verde.
- [ ] `uv run pytest tests/integration -m db` (con `0011_realtime` aplicada cuando Johan lo autorice; rol real `chatly_app`).
- [ ] Verificar montaje de routers (`api_app.include_router`) — lección MEMORY.
- [ ] Export de producción compila (`reflex export`).
- [ ] Prueba manual pendiente de migración aplicada: mensaje de un usuario visible en otro navegador sin recargar (queda para cuando se libere el entorno/E2E).
- [ ] `docs/roadmap.md` con tareas/criterios actualizados (incluido el diferido E2E), `MEMORY.md` breve.
- [ ] Rama `feature/realtime-presencia` → PR `develop` → PR `release:` a `main` → fast-forward `develop`; ramas conservadas.
