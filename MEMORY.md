# MEMORY.md — Chatly

Memoria del proyecto entre sesiones de agente. Máximo ~50 líneas.

## Estado actual

- **Iteración 11 desplegada (2026-12-06)**: gestión de grupos y UX. Ramas `feature/iteracion-11-...` → PRs #49, #51, #59 a `develop` → releases #50, #52, #54, #56, #58, #60 a `main`; `main` y `develop` en `dcc3386`. Verificada con E2E playwright-cli contra producción.
- **Sucesión de admin (0021)**: la promoción al salir el admin NO se puede hacer desde la app bajo RLS (antes choca con `uq_miembros_un_admin`; después el trigger `proteger_periodo_membresia` rechaza porque `is_active_admin` ya es falso). Solución: `app.transfer_group_admin` `SECURITY DEFINER` + rama acotada en el trigger. El repositorio cierra la membresía y luego llama a la función. Probado en producción: admin pasa a Keller y `administrador_id` actualizado.
- **Gestión de grupos en la UI** (backend ya existía): lista de integrantes con avatar y badge Admin en `_conversation_info`; expulsar (DELETE members, confirmación inline), añadir por alias (buscador en `GroupAdminState`), salir del grupo (POST leave `keep_history`), todo refrescando `ConversationState.load_conversation_detail`.
- **Editar grupo sin publicar**: `PATCH /api/conversations/{id}` con `UpdateGroupBody` (name/description/interest_ids, ≥1 campo) → `ConversationRepository.update_group`, que reutiliza `_validate_group_interests`/`_replace_group_interests` (helpers compartidos con `set_discoverability`) y audita `grupo_actualizado`; el nombre sigue emitiendo `name_changed`. `CreateGroupBody.interest_ids` opcional (0–5). Formulario «Editar grupo» en `group_admin_panel` + intereses en el compositor.
- **Perfil de terceros**: `handle_conversation_detail_result` resuelve `peer_*` para directos (necesita `current_user_id` de `/api/me`) y `group_members` para grupos; el nombre del encabezado abre el perfil público en directos (`open_current_profile`) o la info del grupo (`toggle_info_panel`). El panel público ya pinta avatar e iniciales; edad/género no dependen de `age>0`.
- **Intereses con selección fuerte**: `.chatly-profile__chip--on` y `.chatly-discover__tag--selected` con gradiente+anillo+glow+escala (patrón de auth.css).
- **Responsive estilo WhatsApp**: `chatly-chat__info` es drawer fijo en ≤1180px (clase `chatly-chat--info-open`, botón de cierre `chatly-chat__info-close`); modal de perfil público full-screen ≤480px; breakpoints nuevos en `descubrir.css` (720/480) y `profile.css` (640/480).
- **Iteración 10** (2026-12-06): rol admin de plataforma (`perfiles.rol`), `reportes_mensaje` con instantánea + RLS, centro `/admin` (reportes, descartar/baja lógica, usuarios, promover/degradar), aviso `moderation.report_created`, admin sin chats (`admin_cannot_chat`). Migración `0020` aplicada y probada. Cuenta admin `g27420716@gmail.com`; `ADMIN_ACCOUNT_PASSWORD` **ya está en Render** (se añadió por la API v1: `PUT /v1/services/{id}/env-vars` **reemplaza todo el conjunto**).
- **E2E de la tanda 10 hecha** contra producción: reporte con instantánea → admin ve denunciante/autor → descartar → baja lógica + reactivación desde «Usuarios» → `/admin` con 403 para no-admin → `403 admin_cannot_chat` al escribir. Hallazgos corregidos: descarte 500 (`RETURNING`), redirect del admin con barra final, reporte de encuesta 500 (contenido NULL).
- **E2E de la tanda 11 hecha**: perfil de terceros desde un chat de la bandeja, compositor con intereses, editar grupo, expulsar (204), añadir, salir con cesión de admin, drawer de info en 768 y móvil 390. Grupos de prueba dados de baja lógica.
- **Bandeja del admin en vivo (PR #71)**: `POST /api/realtime/notifications` con `moderation.report_created` relee las pendientes bajo RLS (`push_admin_reports`) y las aplica a `AdminState.apply_pending_reports` vía `App.modify_state`; verificado en producción (de «Sin pendientes» a «1 pendientes» sin recargar).
- Desplegada en Render: https://chatly-3lh3.onrender.com (Docker, Free, auto-deploy desde `main`). `.css` de `assets/` NO admite encabezado `#`: usar `/* */`.

## Decisiones (y por qué)

- Nombres en español para tablas/columnas; inglés para clases/funciones/variables; campos del contrato de API en inglés.
- Repo-enforces: reglas en repositorios dentro de `actor_transaction` con RLS; deps (`require_admin_actor`, `require_chatting_actor`) solo gate de entrada; `get_actor_status` fuente única del rol/estado del actor.
- Roadmap §1 «sin reportes ni moderación en V1» superado (2026-12-05): moderación básica en V1 (chatly.md Parte III, api-contracts §18, authorization-matrix §1/§5.1b).
- Una sola fuente para reglas de grupo: `_validate_group_interests`/`_replace_group_interests` las usan publicar, editar y crear.
- Var de estado Reflex: **no usar `field(default_factory=...)`** ni propiedades de dataclass en render; funciones Python no iteran Vars (slicing/`.upper()`); `rx.cond` dentro de `on_click` no: usar un evento que decida.
- Fix WebSocket/Render: un solo worker de granian, sin Redis. Realtime navegador: `onHeartbeat` y config por `GET /api/config` (nada serializado en el bundle).

## Aprendizajes y errores a evitar

- Política UPDATE sin USING matchea 0 filas (silencioso): siempre USING + WITH CHECK y probar el flujo bajo RLS.
- `INSERT/UPDATE ... RETURNING` bajo RLS exige pasar también la política SELECT.
- `_GROUP_STATE_SQL` ahora devuelve `descripcion` e `intereses` (array de ids): el detalle de edición no necesita consultas extra.
- `DELETE .../members/{uid}` responde **204**: al manejar respuestas, aceptar 200/201/204 (costó un bug que dejaba la lista sin refrescar).
- Los triggers `proteger_*` revalidan `is_active_admin` en CADA UPDATE: un cambio de rol interno (sucesión) debe ir por función `SECURITY DEFINER` con una rama explícita; si no, 42501.
- El MCP de Supabase corre como `postgres` (BYPASSRLS): no sirve para probar caminos con RLS; validar en producción o con `set role` (no permitido).
- La API v1 de Render (`PUT /v1/services/{id}/env-vars`) **reemplaza todas** las variables: siempre enviar el conjunto completo. La CLI `render` v2.20 no tiene subcomando `env`; la clave está en `~/.render/cli.yaml`.
- Los mensajes `poll` no tienen `mensajes.contenido` (la pregunta vive en `encuestas`) y `ck_reportes_mensaje_contenido` exige 1–4000 caracteres: cualquier instantánea debe componer texto.
- `router.page.raw_path` puede llegar con barra final (`/conversations/`): normalizar con `rstrip("/") or "/"` antes de comparar rutas.
- SQLAlchemy text() + cast: `:param::int` no es bindparam; usar `cast(:param as int)`.
- Dockerfile de Render: toda variable obligatoria de `Settings` necesita marcador ficticio en `RUN ... reflex export`.
- Tests con dobles no ejercitan RLS/Storage: validar en vivo como `chatly_app`; `SUPABASE_SERVICE_ROLE_KEY` solo en backend/seed.
- Windows: `PYTHONIOENCODING=utf-8` para alembic/reflex; `pytest tests/unit`; `PYTHONPATH=.` para el seed.
- `rx.cond` no acepta `== False` (E712): usar `~var`. Plan Free de Render: cold start ~1 min; build del deploy ~10 min.
- Violación de RLS → 42501; con GRANT y sin políticas → 0 filas. Trigger que actualiza tabla con RLS → SECURITY DEFINER.
- El seed reejecutado no duplica (claves naturales); `_actor_rows` exige RETURNING.
