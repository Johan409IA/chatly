# Plan — Iteración 7: Encuestas y votaciones

> **Objetivo (roadmap §Iteración 7):** completar la función diferenciadora de Chatly: encuestas como mensajes `poll`, votación con un voto vigente por usuario, resultados en vivo, cierre y reglas de edición.
> **Alcance aprobado (2026-12-01):** API + UI completa; el agente implementa todo en `feature/encuestas-votaciones`; migraciones creadas y **aplicadas al final** de la iteración (`alembic upgrade head`); backend `PollRepository` sin capa de servicio (patrón repo-enforces).

## Contexto

- El contrato está cerrado: `docs/api-contracts.md` §3.5 y §8.7–8.12 (endpoints), `docs/database-schema.md` §11 (tablas), `docs/authorization-matrix.md` §5.9–5.11 (RLS/grants), `docs/realtime-events.md` §4 (publicación y `poll*`), `docs/chatly.md` Q9/Q10/Q23/Q24/Q49/Q63/Q65/Q69/Q88/Q92/Q93/Q108.
- El backend ya anticipa huecos: `Message.poll: dict | None` (`schemas/chat.py:59`), `ErrorCode.POLL_LOCKED/POLL_CLOSED/POLL_HAS_VOTES` (`core/errors.py`), `_POLL_PREVIEW`, `delete_message`/`set_reaction` aceptan `tipo='poll'`, `_ENTITY_SQL` resuelve `poll|poll_option|poll_vote`, `IngestKind` incluye los tres (`schemas/realtime.py`), `_MESSAGE_KINDS` en `routes/realtime.py:40`.
- `mensajes` ya admite `tipo='poll'` (check `ck_mensajes_contenido` en `0004_mensajes`: `autor_id` no nulo, `contenido`/`evento_sistema` nulos).
- `registros_auditoria` ya existe (`0006_auditoria`, insert-only para la app) → la auditoría de cambio de voto (Q23/Q69) es viable ya.
- Pendiente de Iteración 6: migración `0011_realtime` sin aplicar; se aplicará junto a la nueva al final de esta iteración.

### Decisiones acordadas con Johan (2026-12-01)

1. **API + UI completa** — card de encuesta con barras, votantes, voto/cambio, edición, cierre/borrado y creación desde el compositor.
2. **El agente implementa todo** — sin reparto de relevos esta iteración.
3. **Migraciones creadas y aplicadas al final** — `alembic upgrade head` al cierre (aplica `0011_realtime` + `0009_encuestas`), para poder verificar Realtime en vivo.
4. **`PollRepository` sin servicio** — patrón repo-enforces como `MessageRepository`; se corrige `architecture.md` (que preveía `poll_service.py`) para no dejar contradicciones vivas.

## Fases

### Fase 0 — Rama y plan en el repo

1. Crear `feature/encuestas-votaciones` desde `develop`.
2. Copiar este plan a `docs/plan/iteracion-7-encuestas-votaciones.md` (convención de `docs/plan/`).

### Fase 1 — Migración `0009_encuestas` (DB)

Nuevo `migrations/versions/0009_encuestas.py`, `down_revision = "0011_realtime"` (head actual; el prefijo numérico es decorativo, como hizo `0011_realtime`). SQL crudo idempotente al estilo `0013_descubrimiento_social` (helper `_add_check`, guardias `if not exists`).

1. Tablas de `database-schema.md` §11.1–11.3:
   - `encuestas`: `mensaje_id unique`, `conversacion_id`, `creada_por`, `pregunta`, `estado 'open'|'closed'`, `cerrada_en/cerrada_por`, `eliminado_en`, FK compuesta `fk_encuestas_mensaje (conversacion_id, mensaje_id) → mensajes(conversacion_id, id) on delete cascade`, checks `ck_encuestas_pregunta` (btrim 5–200), `ck_encuestas_estado`, `ck_encuestas_cerrada`.
   - `opciones_encuesta`: `texto`, `posicion 1–5`, `uq_opciones_encuesta_posicion`, `uq_opciones_encuesta_id_encuesta (id, encuesta_id)`, `uq_opciones_encuesta_texto (encuesta_id, lower(btrim(texto)))`.
   - `votos_encuesta`: `uq_votos_encuesta_usuario (encuesta_id, usuario_id)`, `fk_votos_encuesta_opcion (opcion_id, encuesta_id) → opciones_encuesta(id, encuesta_id)`.
2. Índices §11: `ix_encuestas_conversacion (conversacion_id, estado)`, `ix_encuestas_creada_por`, `ix_votos_encuesta_opcion`, `ix_votos_encuesta_encuesta (encuesta_id, creado_en)`.
3. RLS `enable` + políticas según `authorization-matrix.md` §5.9–5.11 (`*_select_por_periodo` con `app.has_period`, `*_insert_backend`, `encuestas_update_backend`, `opciones_update_antes_de_votos`, `votos_insert_propio`/`votos_update_propio` con `estado='open'` + `app.is_active_member()`).
   - **Extensión mínima a documentar**: `grant delete` de `opciones_encuesta` a `chatly_app` + política `opciones_delete_antes_de_votos` (creador, miembro activo, sin votos). Sin esto, `PATCH /api/polls/{id}` no puede reemplazar el set de opciones antes del primer voto, que Q88/Q92 sí permite. Se reflejará en `authorization-matrix.md`.
4. Grants condicionados a `pg_roles` (`select, insert`; `update` por columnas: `encuestas (pregunta, estado, cerrada_en, cerrada_por, eliminado_en, actualizado_en)`, `opciones_encuesta (texto, posicion, actualizado_en)`, `votos_encuesta (opcion_id, actualizado_en)`); `revoke all ... from anon, authenticated`.
5. Añadir las 3 tablas a la publicación `supabase_realtime` con el patrón idempotente de `0011_realtime` (ll. 84–112) — era el pendiente explícito de esa migración.
6. Trigger `trg_conversaciones_cerrar_encuestas` al pasar `conversaciones.estado` a `archived` → cierra encuestas abiertas (`estado='closed'`, `cerrada_en=now()`), Q63. Función trigger `public.proteger_*` **SECURITY DEFINER** (una tabla con RLS).
7. `downgrade()` espejo (`drop ... if exists ... cascade`, retirar tablas de la publicación).
8. **No se ejecuta contra Supabase hasta el cierre** (decisión 3).

### Fase 2 — Backend: repositorio y API

1. `Chatly/backend/schemas/polls.py` (nuevo): `CreatePollRequest`, `UpdatePollRequest`, `VoteRequest` y DTO `Poll` exacto a `api-contracts.md` §3.5 (`options[].votes/voter_ids`, `my_option_id`, `can_edit/can_close/can_delete`; campos JSON en inglés según contrato). Validadores únicos: pregunta 5–200, 2–5 opciones, texto 1–80, sin duplicados `lower(btrim())` (reutilizados en create y update — una sola fuente de verdad).
2. `Chatly/backend/repositories/poll_repository.py` (nuevo, patrón `MessageRepository` + `actor_transaction`):
   - `create_poll`: mensaje `tipo='poll'` + `encuestas` + `opciones_encuesta` en una transacción (Q65); miembro activo.
   - `get_poll`: DTO con conteos, votantes y `my_option_id`.
   - `update_poll`: solo creador y solo sin votos (`poll_locked` 422); reemplaza pregunta/opciones en la misma transacción.
   - `close_poll`: creador, o administrador activo si el creador ya no pertenece al grupo (Q24/Q108); `poll_closed` si ya está cerrada.
   - `delete_poll`: lógico (`eliminado_en`) solo sin votos → `poll_has_votes` 422 (Q93).
   - `vote_poll`: upsert (`on conflict (encuesta_id, usuario_id) do update set opcion_id`) — un voto vigente (Q69); requiere miembro activo y encuesta abierta (`poll_closed`/`not_member`); el cambio conserva opción anterior/nueva en `registros_auditoria` (Q23).
   - Auditoría en la misma transacción (`registros_auditoria`, insert-only): creación/edición/cierre/borrado de encuesta y alta/cambio de voto (`valores_anteriores`/`valores_nuevos`). La auditoría amplia del §D queda para Iteración 8.
   - `_translate_integrity` para `uq_votos_encuesta_usuario`, `uq_opciones_encuesta_texto`, `ck_encuestas_pregunta`.
3. `Chatly/backend/api/routes/polls.py` (nuevo, `APIRouter(tags=["polls"])`) con los 6 endpoints de §8.7–8.12: `POST /api/conversations/{id}/polls` (201), `GET /api/polls/{id}`, `PATCH /api/polls/{id}`, `POST /api/polls/{id}/close`, `DELETE /api/polls/{id}` (204), `PUT /api/polls/{id}/vote`. **Registrar con `api_app.include_router(polls_router)` en `Chatly.py`** (lección MEMORY: el router puede existir sin montar).
4. Poblar `Message.poll` en `MessageRepository._build_message`/`_LIST_MESSAGES_SQL`/`_load_message` (join lateral a `encuestas`+`opciones_encuesta`+`votos_encuesta`), para que el historial lleve la encuesta completa en el DTO de mensaje.

### Fase 3 — Realtime

1. `assets/js/realtime-bridge.js`: en `attachConversationHandlers` (marcador L304) añadir a `changes`: `encuestas` (INSERT/UPDATE, filter `conversacion_id=eq.<id>`), `opciones_encuesta` y `votos_encuesta` (INSERT/UPDATE sin filtro; RLS limita filas). En `handlePostgresChange`, mapear tablas → `kind: "poll" | "poll_option" | "poll_vote"` con `message_id` como pista.
2. El ingest backend ya está listo (`_MESSAGE_KINDS`, `_ENTITY_SQL`): relee el mensaje bajo RLS y empuja `message` + `summary` → `_upsert_live_message` reemplaza la card con resultados frescos. **No se toca `realtime.py`.**
3. Verificar en vivo el flujo «voto → resultados actualizados en otros clientes» tras aplicar migraciones (la publicación de las 3 tablas entra en la Fase 1).

### Fase 4 — UI Reflex

1. `Chatly/components/polls/poll_card.py` (nuevo; paquete `components/polls/` ya existe vacío):
   - Pregunta (patrón `.chatly-chat__reply-quote`), opciones con barra + conteo + %, resaltado de la opción propia (patrón chip `--mine` con gradiente del acento), votantes por opción en desplegable (Q9), pie con estado («Abierta»/«Cerrada») y acciones según `can_edit/can_close/can_delete`.
   - Voto/cambio de voto con actualización optimista (patrón de reacciones) reconciliada por el ingest.
   - Edición inline de pregunta/opciones antes del primer voto (reutilizar patrón de chips inline; sin modal nuevo — preferencia de UI de Iteración 5).
   - Estilos en `assets/chat.css` con los tokens `--chatly-chat-*` (cristal `rgba(24,35,58,.82)` + `blur(10px)`, acento `#3d8bff`). CSS con comentarios `/* */` (no `#`).
2. `Chatly/state/conversation_state.py`: `MessageItem.poll: PollItem | None` + parseo en `_message_from_dto`; handlers `create_poll`, `vote_poll`, `edit_poll`, `close_poll`, `delete_poll` vía `fetch_script`/`parse_response` (mismo patrón que mensajes/reacciones).
3. `Chatly/components/chat/chat_interface.py`: renderizar `poll_card` en `_message` cuando `message_type == "poll"` (hoy muestra solo la pregunta como texto); botón «Crear encuesta» en el compositor que abre el formulario inline (pregunta + 2–5 opciones con contador) — patrón del chip de responder.
4. Estados de carga/vacío/error en español (DoD).

### Fase 5 — Pruebas

1. Unitarias `tests/unit/test_poll_api.py` (patrón `test_message_api.py`: `_StubVerifier`, `_FakePollRepository`, `dependency_overrides`): validaciones 422, `poll_locked`, `poll_closed`, `poll_has_votes`, `forbidden`/`not_member`, cierre por admin con creador ausente, respuesta 201 con `{message, poll}`.
2. Integración `tests/integration/test_encuestas_iteracion7.py` (patrón `test_mensajes_iteracion4.py`; `pytest -m db` con `require_app_role`/`app_transaction`/`run_admin_sql`): constraints reales (voto duplicado → `uq_votos_encuesta_usuario`, opciones duplicadas → `uq_opciones_encuesta_texto`, FK compuesta de voto a opción ajena), RLS sin actor → 0 filas, votos conservados tras salida (Q49), cierre automático al archivar grupo (Q63), borrado lógico solo sin votos, trigger de cierre. **Limpieza en `finally` solo de lo creado** (lección MEMORY).
3. Pruebas E2E (multi-sesión y de UI): **pendientes por decisión de Johan** — no se usarán `playwright-cli` ni pruebas E2E por el momento; se ejecutarán cuando él lo autorice. La iteración se cubre con las unitarias y de integración anteriores.

### Fase 6 — Aplicar migraciones, documentación y entrega

1. Aplicar migraciones (autorizado): `uv run alembic upgrade head` → `0011_realtime` + `0009_encuestas`; verificar en vivo con `chatly_app` (constraints, RLS, publicación) y flujo Realtime de resultados.
2. Documentación incremental (solo lo que falta/cambia):
   - `docs/roadmap.md`: marcar tareas de la Iteración 7.
   - `docs/architecture.md`: sustituir `poll_service.py` por `PollRepository` (decisión 4).
   - `docs/authorization-matrix.md`: reflejar el `grant delete`/política de `opciones_encuesta` antes de votos.
   - `docs/database-schema.md` §15: registrar `0009_encuestas` (encadenada tras `0011_realtime`).
   - `docs/plan/iteracion-7-encuestas-votaciones.md` (copiado en Fase 0) y `MEMORY.md` (estado, decisiones, errores a evitar).
3. Git (flujo canónico): commits Conventional Commits con `-m`, PR `feature/encuestas-votaciones` → `develop`, verificación previa (pytest + ruff), PR `release:` → `main`, **fast-forward de `develop` al commit de `main`**, **sin borrar ramas**. El merge a `main` dispara el deploy en Render (auto-deploy); verificar con la CLI de Render.
4. Comunicación de cierre: entregar URL desplegada, límites de alcance y pasos manuales pendientes.

## Archivos

| Archivo | Cambio |
|---|---|
| `migrations/versions/0009_encuestas.py` | Nuevo: 3 tablas, checks, índices, RLS/grants, publicación realtime, trigger de cierre al archivar |
| `Chatly/backend/schemas/polls.py` | Nuevo: requests + DTO `Poll` (contrato §3.5) y validadores |
| `Chatly/backend/repositories/poll_repository.py` | Nuevo: crear/leer/editar/cerrar/eliminar/votar + auditoría |
| `Chatly/backend/api/routes/polls.py` | Nuevo: 6 endpoints §8.7–8.12 |
| `Chatly/Chatly.py` | `include_router(polls_router)` |
| `Chatly/backend/repositories/message_repository.py` | Poblar `Message.poll` en `_build_message`/`_LIST_MESSAGES_SQL`/`_load_message` |
| `assets/js/realtime-bridge.js` | Suscripciones `encuestas`/`opciones_encuesta`/`votos_encuesta` + `kind` `poll*` |
| `Chatly/components/polls/poll_card.py` | Nuevo: card de encuesta |
| `Chatly/components/chat/chat_interface.py` | Render de la card y botón «Crear encuesta» en el compositor |
| `Chatly/state/conversation_state.py` | `PollItem`, parseo y handlers de encuesta |
| `assets/chat.css` | Estilos de la card con tokens existentes |
| `tests/unit/test_poll_api.py` | Nuevo: unitarias con dobles |
| `tests/integration/test_encuestas_iteracion7.py` | Nuevo: constraints/RLS/flujo contra Supabase |
| `docs/plan/iteracion-7-encuestas-votaciones.md` | Copia de este plan |
| `docs/roadmap.md`, `docs/architecture.md`, `docs/authorization-matrix.md`, `docs/database-schema.md`, `MEMORY.md` | Actualizaciones incrementales |

## Puntos abiertos / límites de alcance

- **Pruebas E2E y `playwright-cli` pendientes por decisión de Johan**: no se ejecutarán en esta iteración; quedarán pendientes hasta que él lo autorice. La verificación se apoya en unitarias e integración.
- La **auditoría amplia** (roadmap §D) y el **rate limit** (§14) son de Iteración 8; aquí solo la auditoría del ciclo de vida de encuestas/votos exigida por Q23/Q69.
- La **ventana de autorización Realtime** (cliente expulsado) sigue pendiente desde la Iteración 6.
- **Realtime Authorization / canales privados ya habilitados** por Johan en Supabase (2026-12-01); no queda paso manual pendiente en ese sentido.

## Verificación final

- [ ] `uv run pytest tests/unit` y `uv run ruff check .` en verde.
- [ ] `uv run pytest tests/integration -m db` en verde (con red; rol `chatly_app`).
- [ ] `alembic upgrade head` aplicado; verificación en vivo de constraints/RLS/publicación con `chatly_app`.
- [ ] Comprobación manual del flujo Realtime (voto → resultados actualizados en otro navegador): la realiza Johan en la app desplegada; las pruebas E2E quedan pendientes hasta su autorización.
- [ ] `uv run reflex run` abre; `/api/health` responde `{"status":"ok"}`.
- [ ] Documentación y `MEMORY.md` actualizados.
- [ ] PR a `develop` → PR `release:` a `main` → fast-forward de `develop`; ramas conservadas; deploy verificado con la CLI de Render.
