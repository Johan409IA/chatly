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
- **Iteración 10** (2026-12-06): rol admin de plataforma (`perfiles.rol`), `reportes_mensaje` con instantánea + RLS, centro `/admin` (reportes, descartar/baja lógica, usuarios, promover/degradar), aviso `moderation.report_created`, admin sin chats (`admin_cannot_chat`). Migración `0020` aplicada y probada. Cuenta admin `g27420716@gmail.com` desde el seed (`ADMIN_ACCOUNT_PASSWORD`; **falta añadirla en Render**, no bloquea: la cuenta ya existe).
- **E2E de la tanda 11 hecha** contra producción (playwright-cli): perfil de terceros desde un chat de la bandeja, compositor con intereses, editar grupo, expulsar (204), añadir, salir con cesión de admin, drawer de info en 768 y móvil 390. Grupos de prueba dados de baja lógica.
- Pendiente: **E2E playwright-cli de la tanda 10** (reporte→bandeja admin→descarta/baja) y la prueba manual multi-sesión del aviso Realtime. Manual: añadir `ADMIN_ACCOUNT_PASSWORD` en Render.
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
- SQLAlchemy text() + cast: `:param::int` no es bindparam; usar `cast(:param as int)`.
- Dockerfile de Render: toda variable obligatoria de `Settings` necesita marcador ficticio en `RUN ... reflex export`.
- Tests con dobles no ejercitan RLS/Storage: validar en vivo como `chatly_app`; `SUPABASE_SERVICE_ROLE_KEY` solo en backend/seed.
- Windows: `PYTHONIOENCODING=utf-8` para alembic/reflex; `pytest tests/unit`; `PYTHONPATH=.` para el seed.
- `rx.cond` no acepta `== False` (E712): usar `~var`. Plan Free de Render: cold start ~1 min; build del deploy ~10 min.
- Violación de RLS → 42501; con GRANT y sin políticas → 0 filas. Trigger que actualiza tabla con RLS → SECURITY DEFINER.
- El seed reejecutado no duplica (claves naturales); `_actor_rows` exige RETURNING.
