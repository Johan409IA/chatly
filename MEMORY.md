# MEMORY.md — Chatly

Memoria del proyecto entre sesiones de agente. Máximo ~50 líneas.

## Estado actual
- **Desplegada en Render (2026-11-26)**: https://chatly-3lh3.onrender.com (Docker, Free, auto-deploy desde `main`). `/api/health`, `/api/interests`, `/login`, `/register` verificados. `.css` de `assets/` NO admite encabezado `#` (lightningcss): usar `/* */`.
- **Iteración 7 (2026-12-01, rama `feature/encuestas-votaciones`)**: Encuestas y votaciones completas — migración `0009_encuestas` aplicada en Supabase (`encuestas`, `opciones_encuesta`, `votos_encuesta`, RLS/grants con `DELETE` en opciones antes de votos y `mensajes_soft_delete_poll`, publicación `supabase_realtime` y trigger `trg_conversaciones_cerrar_encuestas`). Backend: `schemas/polls.py`, `PollRepository` (sin servicio; patrón repo-enforces, `SELECT` bajo RLS separado de `FOR UPDATE` porque `FOR UPDATE` exige pasar la política `UPDATE`), `routes/polls.py` montado en `Chatly.py`, `MessageRepository` poblando `Message.poll` y `ConversationRepository.leave()` archivando antes de cerrar la última membresía. Realtime: `realtime-bridge.js` suscribe `encuestas`/`opciones_encuesta`/`votos_encuesta`. UI: `components/polls/poll_card.py` + `ConversationState` (creación inline, voto optimista, votantes desplegables, edición/cierre/borrado). Verificado: 216 unitarias, 8 integración (`test_encuestas_iteracion7.py`), `ruff check .` y `reflex compile --dry`. E2E UI/multi-sesión diferido por Johan.
- **El router puede existir y no estar montado (repescado)**: `routes/realtime.py` existía sin `include_router` ni `bind_app`; montado en este PR. Verificar ambos al añadir rutas/push de estado.
- **Iteración 5 UI (PRs #39/#40, ya fusionada y desplegada)**: editar/eliminar/reaccionar, píldora de mensajes nuevos, ✓✓. Su E2E de UI sigue diferido junto al de la Iteración 6.
- **Fix dev server `jsxDEV is not a function`**: el shell padre heredaba `NODE_ENV=production`; `rxconfig.py` fuerza `NODE_ENV=development` en modo dev (sin afectar export/prod). Verificado 200 OK. `reflex export` en Windows exige `PYTHONIOENCODING=utf-8` (si no, rich crashea con UnicodeEncodeError y mata el proceso con exit 9).
- Iteraciones 1–7 completadas (`alembic_version = 0009_encuestas`); pendiente commit/PR/deploy de Iteración 7.
- Pendientes globales: E2E multi-sesión/UI (Iteraciones 5–7), 0014_social_cron y endpoints §16.6/16.7 + Descubrir (Iteración 8), middleware de rate limit (§14), probar recuperación con correo real.
- **Hotfix crítico (2026-11-26, PRs #20/#21)**: `self._parse_response` nunca existió en `ConversationState` → «An error occurred» en inglés. Fix: `parse_response` de `api_client`; guarda de regresión en `test_conversation_state.py`. **Lección: aviso genérico de Reflex en inglés = excepción en un event handler; buscar `[Reflex Backend Exception]` en los logs de Render.**
- **Iteración 4 (PRs #18, #35, #36)**: API de mensajes §7.2.1/§8 (cursor 50/30, orden `(creado_en,id)`, idempotencia `(autor_id, id_mensaje_cliente)`), `POST /api/messages/direct` transaccional y frontend (paginación explícita, respuestas, envío optimista, buscador de personas con `POST /api/conversations/direct`). Bugfix de paginación en el sondeo (el cursor debía seguir la página más reciente). Verificado E2E con cuentas reales; despliegues verificados en Render.
- **Fix RLS chat directo (PRs #24/#25, migración `0014_rls_chat_directo`)**: primer mensaje con 42501 — política corrupta recreada, `RETURNING` exige pasar la política SELECT (el repo genera el id y sin RETURNING) y `app.can_seed_direct_membership` para la membresía del destinatario. **Lecciones: diagnosticar RLS con psycopg directo al pooler y `set_config('app.current_user_id', uid, true)`; si una política "imposible" falla, recrearla; nunca dejar políticas `check(true)` de diagnóstico.**
- **Diseño unificado (skill design-taste-frontend)**: acento `#3d8bff`; gradiente auth `#4a93ff→#1f6beb`. Interfaz de chat oscura (PRs #26/#27): cuatro paneles de cristal, red de nodos SVG decorativa; los inputs de Radix exponen su clase en el wrapper.
- **Lecturas ✓✓, typing y scroll (PR #28)**: `POST /api/conversations/{id}/read` (§7.10) + migración `0015_lecturas_membresia`; typing REST temporal (retirado en la Iteración 6); sondeo `poll_conversation` (retirado en la Iteración 6); lectura solo con pestaña visible (`only_if_visible`); scroll con `margin-top: auto`. **Lección: un callback de `rx.call_script` que devuelve una LISTA de eventos solo despacha bien si cada evento va encadenado de a uno; los handlers directos sí aceptan listas.**
- **Iteración 5 API (PRs #30/#31, desplegada)**: `PATCH/DELETE /api/messages/{id}` (versiones + soft delete) y `PUT/DELETE .../reaction` con los 7 emojis; contrato en `api-contracts.md` §8.3–§8.6.
- **Iteración 5 UI (PRs #39/#40, fusionada y desplegada)**: fila de acciones hover, confirmación de borrado inline, picker de 7 emojis, chip «Editando mensaje», píldora «N mensajes nuevos» + scroll `scrolled/kept`, `_SYSTEM_EVENT_TEXTS`, `parse_response` acepta listas. Su E2E de UI sigue diferido.

## Decisiones (y por qué)
- Tres conexiones: `DATABASE_URL` (DDL), `APP_DATABASE_URL` y `TEST_DATABASE_URL` (ambas `chatly_app` sin BYPASSRLS).
- Nombres en español para tablas/columnas; inglés para clases/funciones/variables.
- Límite de 4.000 lo aplica el repositorio → `message_too_long` (no `validation_error` genérico de Pydantic).
- Paginación hacia atrás: botón explícito (IntersectionObserver/JS custom se puede añadir después sin romper nada).
- El token `__GENERATE_UUID__` se sustituye por `crypto.randomUUID()` en el script de `fetch` (idempotencia generada en el navegador).
- Login/logout/refresh vía fetch HTTP (cookies HttpOnly); `rx.call_script` con expresión async; errores por campo como vars sueltas, no dict.
- El registro valida `interest_ids` antes de `sign_up`; el filtro `activo` vive en el SQL.
- No crear perfiles/datos de prueba sin permiso: `perfiles.id` tiene FK a `auth.users`.

## Aprendizajes y errores a evitar
- **RLS + `SELECT ... FOR UPDATE`**: en PostgreSQL `FOR UPDATE` exige pasar tanto la política `SELECT` como la `UPDATE`; hacer `SELECT` simple para validar visibilidad/permisos antes de `FOR UPDATE` (y en `leave()`, archivar la conversación antes de cerrar la última membresía).
- Violación de RLS → `ProgrammingError` 42501; con RLS y sin GRANT la app recibe 42501, con GRANT y sin políticas 0 filas: van juntos por tabla.
- Un trigger que actualiza una tabla con RLS debe ser `SECURITY DEFINER` (si no, falla en silencio).
- I/O síncrono (JWKS, engine) bloquea granian: warm-up en lifespan + `asyncio.to_thread`.
- Windows: `winloop` en grupo dev (marker win32); no usar uvicorn; granian muere al recargar → reiniciar `uv run reflex run`.
- `reflex db migrate` exige `db_url` en rxconfig; la app usa Alembic (`alembic upgrade head` en el CMD de Docker).
- Los tests con dobles no ejercitan RLS ni constraints: verificar en vivo contra Supabase como `chatly_app`.
- **Los fixtures de integración que reutilizan datos reales deben borrar SOLO lo que crearon**: la limpieza incondicional de `test_mensajes_iteracion5.py` borró la conversación directa real y sus 11 mensajes (INSERT con ON CONFLICT DO NOTHING RETURNING: fila vacía = ya existía, no borrar). Mensajes demo recreados a mano.
- **Paginación en sondeo**: `handle_refresh_result` debe seguir el cursor de la página más reciente para que el botón de paginación persista al crecer el chat.
- **`jsxDEV is not a function` en `reflex run` dev**: ocurre cuando el shell/runner padre hereda `NODE_ENV=production`; Vite dev compila `entry.server.node.tsx` con `jsxDEV`, React carga `react-jsx-dev-runtime.production.js` (sin `jsxDEV`), falla en SSR (500) y 6 s después cae con `Cannot access 'abort' before initialization`. `rxconfig.py` fuerza `NODE_ENV=development` en modo `dev` (sin afectar `export`/`prod`). Node debe ser `>=22.22.0` (`@react-router/dev`).
- En Windows `alembic upgrade --sql` necesita `PYTHONIOENCODING=utf-8`; Ruff B008 → `Annotated[T, Depends…]`; `pytest tests/unit` (integración se cuelga sin red).
- `rx.cond` no acepta `== False` (E712): usar `~var`.
- Plan Free de Render: cold start ~1 min tras 15 min sin tráfico.

## Próximos pasos
- Commit/PR/deploy de `feature/encuestas-votaciones` y verificar voto en vivo entre dos navegadores cuando Johan autorice el E2E.
- Iteración 8: `0014_social_cron` (pg_cron), endpoints §16.6/16.7, Descubrir (consume `discover_*` de `RealtimeState` y Presence en tarjetas).
