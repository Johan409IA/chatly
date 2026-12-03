# MEMORY.md — Chatly

Memoria del proyecto entre sesiones de agente. Máximo ~50 líneas.

## Estado actual

- **Desplegada en Render (2026-11-26)**: https://chatly-3lh3.onrender.com (Docker, Free, auto-deploy desde `main`). `/api/health`, `/api/interests`, `/login`, `/register` verificados. `.css` de `assets/` NO admite encabezado `#` (lightningcss): usar `/* */`.
- **Iteración 6 — Realtime reparado (2026-12-03)**: E2E con dos cuentas reales destapó tres fallos de autorización de canales privados. Migraciones aplicadas: `0017_realtime_read_probes` (el sondeo de lectura de Realtime inserta una fila con solo `topic`+`extension`; exigir `event='typing'` o solo `extension='presence'` hacía fallar los joins con «Unauthorized»), `0018_realtime_select_grants` (faltaban los `SELECT` de `authenticated` en `conversaciones/mensajes/miembros_conversacion/reacciones_mensaje` prometidos en `0007_rls`; sin ellos Postgres Changes fallaba con «invalid column for filter id»), y `0019_realtime_write_probe` (el sondeo de escritura también inserta fila sin `event`/`payload`; la política estricta de typing descartaba los Broadcast). Bridge: `refreshAuth(done, resubscribe=false)` en reconexiones/ingest/timer y `connect()`/`unsubscribeConversation()` anulan `state.channel` antes de `removeChannel` para que el callback `CLOSED` no dispare un bucle de reconexión. Verificado en local: mensaje aparece en el otro cliente sin recargar, typing aparece y expira ~5 s, sin bucle de refresh/register. **Pendiente: desplegar el JS del bridge a Render** (el bundle actual aún tiene el bucle de reconexión); luego repetir la verificación en producción.
- **Iteración 8 — E2E con 4 cuentas (2026-12-03) y correcciones**: Discover carga recomendaciones correctas (Keller ve 7 personas por intereses, demo_ava primero; excluye chats privados, perfiles privados y sin coincidencias; grupos solo descubribles). Fallos encontrados y corregidos: (1) `realtime-bridge.js` consultaba `presenceState()[user_id]`, pero `presenceState()` se indexa por clave Phoenix; ahora recorre `metas[].user_id` (el punto «En línea» no aparecía nunca). (2) `discover_state.handle_groups_result` acumulaba también las búsquedas (`groups-search`); buscaba sin resultados y seguían visibles las recomendaciones. Ahora la búsqueda reemplaza y no ofrece «Ver más». (3) `/discover` no montaba `realtime_bridge()`, así que una carga directa no tenía Presence ni suscripciones; ya se monta en `discover_view`. `watchPresence` guarda los ids pendientes y los aplica al terminar el init (evita la carrera con `refreshAuth`). Pendiente manual: flujo de solicitudes/aceptación, cooldown, grupo completo, expiración y toggle de descubribilidad.
- **Iteración 8 (2026-12-02, rama `feature/iteracion-8-descubrimiento` desde origin/develop)**: Descubrimiento social completo. Migración `0016_social_cron` aplicada (downgrade/upgrade probado): RLS de grupos descubribles e intereses de terceros, `solicitudes_update_resolucion` (con USING), funciones `discoverable_group_member_count`, `shared_interests_for_join_request`, `resolve_pending_request_after_joining_other_group`, `expire_pending_join_requests`, job pg_cron `expire_join_requests` cada 15 min y endurecimiento de triggers (`revoke` RPC + search_path). Backend: `core/signed_cursor.py` (HMAC), `core/rate_limit.py` (30/10/60/min), `repositories/{discovery,join_request}_repository.py` + `audit_log.py`, `routes/{discovery,join_requests}.py` montados, `GET /api/profiles/{id}` (perfil público) y `set_discoverability` en ConversationRepository. Frontend: `state/discover_state.py`, `/discover` (personas/grupos, búsqueda, `Ver más`, info de grupo, `Solicitar unirse`), panel admin de grupo (`group_admin_state` + `group_admin_panel`), perfil público desde encabezado del chat, Presence de terceros (`watchPresence` en bridge → `POST /api/realtime/presence` → `DiscoverState.apply_presence`). Pruebas: 246 unitarias + 11 integración (`test_descubrir_iteracion8.py`); ruff y `reflex compile --dry` en verde. E2E UI diferido (decisión de Johan).
- **BUG RLS crítico corregido (0016)**: la política `solicitudes_union_update_backend` de 0013 se creó SOLO con `with check` (sin `using`) → cualquier `UPDATE ... WHERE` matcheaba 0 filas bajo RLS (silencioso). Lección: una política UPDATE sin USING usa la política SELECT para las filas existentes; si aún así matchea 0, revisar USING. El rechazo cruzado `joined_other_group` ahora va por `app.resolve_pending_request_after_joining_other_group()` SECURITY DEFINER (el actor no es admin del grupo solicitado).
- **pg_cron en Supabase**: `postgres` NO es superusuario → `cron.schedule_in_database(..., 'chatly_app')` falla («must be superuser to create a job for another role»). El job se programa con `cron.schedule` como rol de migraciones; `create extension pg_cron` funciona vía MCP/execute_sql.
- **SQLAlchemy text() + cast**: `:param::int` NO se reconoce como bindparam (lookahead de `::`); usar `cast(:param as int)`.
- **Limitación conocida**: el botón de perfil público en el encabezado del chat solo está activo cuando hay `selected_recipient_id` (chat abierto desde Descubrir/búsqueda); en conversaciones elegidas de la bandeja el estado no conoce al «peer».
- **El router puede existir y no estar montado (repescado)**: `routes/realtime.py` existía sin `include_router` ni `bind_app`; montado en este PR. Verificar ambos al añadir rutas/push de estado.
- **Iteración 7 (2026-12-01, fusionada en develop)**: Encuestas y votaciones (0009_encuestas, PollRepository, poll_card). E2E UI/multi-sesión diferido por Johan.
- **Fix dev server `jsxDEV is not a function`**: `rxconfig.py` fuerza `NODE_ENV=development` en modo dev. `reflex export` en Windows exige `PYTHONIOENCODING=utf-8`.
- Iteraciones 1–8 completadas (`alembic_version = 0016_social_cron`). Iteración 8 fusionada a `develop` y `main` y **desplegada en Render el 2026-12-02** (`/api/health` 200; `/api/discover/people` y `/api/profiles/{id}` existen y responden 401 sin sesión).
- **Iteración 9 (2026-12-02, rama `feature/iteracion-9-storage-demo`)**: Storage/avatar, migración `0012_storage`, seed de 10 cuentas, UI y pruebas; 262 unit tests, Ruff y Reflex compile en verde. Migración aplicada y probada (upgrade→downgrade→upgrade) en Supabase: bucket privado 2 MB y 4 políticas `avatars_*_own`; head actual. Seed ejecutado dos veces sin duplicar (10 usuarios, 3 grupos demo, 4 solicitudes, 2 encuestas). **Desplegada en Render el 2026-12-02** (`/api/health` 200, `/api/interests` 200, `/api/me/avatar` 401 sin sesión). Pendiente: SMTP y pruebas de UI en vivo.
- **Hotfix crítico (2026-11-26, PRs #20/#21)**: aviso genérico de Reflex en inglés = excepción en un event handler; buscar `[Reflex Backend Exception]` en logs de Render.
- **Iteración 4 (PRs #18, #35, #36)**: API de mensajes §7.2.1/§8, `POST /api/messages/direct` transaccional, buscador de personas.
- **Fix RLS chat directo (PRs #24/#25, `0014_rls_chat_directo`)**: `RETURNING` exige pasar la política SELECT; diagnosticar RLS con psycopg + `set_config('app.current_user_id', uid, true)`.
- **Diseño unificado (skill design-taste-frontend)**: acento `#3d8bff`; gradiente auth `#4a93ff→#1f6beb`; chat oscuro de cristal. `descubrir.css` con clases `chatly-discover__*`.
- Lecturas ✓✓, typing y scroll (PR #28): lectura solo con pestaña visible (`only_if_visible`); callback de `rx.call_script` que devuelve LISTA de eventos: encadenar de a uno.
- Iteración 5 API/UI (PRs #30/#31, #39/#40): PATCH/DELETE mensajes, reacciones, píldora «N nuevos», `_SYSTEM_EVENT_TEXTS`.

## Decisiones (y por qué)

- Tres conexiones: `DATABASE_URL` (DDL), `APP_DATABASE_URL` y `TEST_DATABASE_URL` (ambas `chatly_app` sin BYPASSRLS).
- Nombres en español para tablas/columnas; inglés para clases/funciones/variables.
- Límite de 4.000 lo aplica el repositorio → `message_too_long`; límites de página de Descubrir (20) en la ruta con `Query(le=20)`.
- Cursor de Descubrir firmado con HMAC sobre `cursor_signing_secret` (settings; si falta, se deriva de `supabase_jwks_url`).
- Rate limit en memoria por usuario+operación (`core/rate_limit.py`); sin Redis.
- Registro/intereses: validación antes de `sign_up`; filtro `activo` vive en el SQL.
- No crear perfiles/datos de prueba sin permiso: `perfiles.id` tiene FK a `auth.users`.
- `solicitudes_union`/`intereses_conversacion` son «solo backend» (0013): el servicio filtra; no exponer a authenticated/anon.
- **Fix WebSocket inestable en Render (2026-12-03)**: el Dockerfile exportaba `REFLEX_REDIS_URL`, y Reflex entonces arranca `min(cpu_count*2+1, 8)` workers de granian (visto en logs: el warm-up se repetía 8 veces por arranque). En Free (0.1 CPU/512 MB) esos procesos mueren por falta de memoria y cortan los WebSocket → toast «Cannot connect to server». Corrección: quitar `redis-server`/`REFLEX_REDIS_URL` y fijar `GRANIAN_WORKERS=1` (coherente con arquitectura de una instancia sin Redis).
- **Fix Realtime del navegador (2026-12-03)**: (1) `client.realtime.onOpen` no existe en supabase-js 2.118; se usa `onHeartbeat` (estados `sent|ok|error|timeout|disconnected`) y se renueva el JWT solo al pasar de desconectado a `ok`. (2) `add_hooks` se evalúa en Python durante `reflex export`, así que serializar `get_settings()` grababa `build.invalid`/`apikey=build` en el bundle. Ahora el puente pide `GET /api/config` (URL + publishable key, datos públicos) en runtime. Regla: ningún dato de entorno debe serializarse en un componente; el test `test_public_config.py` lo blinda.

## Aprendizajes y errores a evitar

- **Política UPDATE sin USING matchea 0 filas** (silencioso): definir USING + WITH CHECK y probar el flujo completo bajo RLS.
- **RLS + `SELECT ... FOR UPDATE`**: en PostgreSQL `FOR UPDATE` exige pasar tanto la política `SELECT` como la `UPDATE`.
- **`INSERT ... RETURNING` en la primera membresía de un grupo falla bajo RLS**: `RETURNING` exige la política SELECT (`has_membership`) y el creador aún no es miembro. Insertar la membresía inicial sin `RETURNING`.
- **Dockerfile de Render**: toda variable obligatoria de `Settings` necesita un marcador ficticio en el `RUN ... reflex export` o el build falla (p. ej. `SUPABASE_SERVICE_ROLE_KEY="build"`); el valor real llega en runtime.
- Violación de RLS → `ProgrammingError` 42501; con RLS y sin GRANT la app recibe 42501, con GRANT y sin políticas 0 filas.
- Un trigger que actualiza una tabla con RLS debe ser `SECURITY DEFINER`.
- I/O síncrono (JWKS, engine) bloquea granian: warm-up en lifespan + `asyncio.to_thread`.
- Windows: `winloop` en grupo dev; granian muere al recargar → reiniciar `uv run reflex run`; `pytest tests/unit` (integración se cuelga sin red).
- `reflex db migrate` exige `db_url` en rxconfig; la app usa Alembic (`alembic upgrade head` en el CMD de Docker).
- Tests con dobles no ejercitan RLS/Storage: validar en vivo como `chatly_app`. `SUPABASE_SERVICE_ROLE_KEY` solo en backend/seed, nunca frontend.
- **Storage en Supabase**: `storage.objects.owner_id` es `text` → comparar con `auth.uid()::text`; el trigger `protect_delete` exige `storage.allow_delete_query='true'` para borrar buckets. Las lecturas de avatares degradan a iniciales si Storage falla; la subida falla de forma dura.
- **Fixtures de integración que reutilizan datos reales deben borrar SOLO lo que crearon** (la limpieza incondicional borró el chat directo demo una vez).
- **Paginación en sondeo**: `handle_refresh_result` sigue el cursor de la página más reciente.
- En Windows `alembic upgrade --sql` necesita `PYTHONIOENCODING=utf-8`; Ruff B008 → `Annotated[T, Depends…]`.
- `rx.cond` no acepta `== False` (E712): usar `~var`. Plan Free de Render: cold start ~1 min tras 15 min sin tráfico.

## Próximos pasos

- Configurar `SUPABASE_SERVICE_ROLE_KEY` real en `.env` local y en Render (campo obligatorio: sin él la app no arranca); ya documentado en `.env.example`.
- Ejecutar seed dos veces contra Supabase, probar SMTP con cuentas externas y validar avatares/RLS en vivo desde `/profile`. Después, desplegar en Render.
- **Desplegar el bridge corregido (`assets/js/realtime-bridge.js`) a Render** y repetir el E2E: mensaje sin recargar, typing con expiración ~5 s y sin bucle refresh/register. Después, pendiente manual de Iter 6: 3–5 sesiones, expulsión/revocación y notificaciones sociales.
- Iteración 5 E2E: falta eliminar/reacciones/regresiones/viewports (la edición quedó verificada: “editado” se muestra; el texto no cambió porque `fill` de Playwright no actualizó el estado Reflex, no es bug de la app).
