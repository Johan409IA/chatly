# MEMORY.md — Chatly

Memoria del proyecto entre sesiones de agente. Máximo ~50 líneas.

## Estado actual

- **Iteración 10 desplegada (2026-12-06)**: moderación con rol admin. Rama `feature/iteracion-10-moderacion-admin` → PR #45 a `develop` → PR `release:` #46 a `main` → develop fast-forward (`c16cb79`, iguales). Render en vivo con `/api/health` 200 y `/api/admin/reports` montado (401 sin sesión).
- Migración `0020_rol_admin_reportes` **aplicada y verificada (upgrade→downgrade→upgrade)** en Supabase (Johan la aprobó en la revisión del plan): `perfiles.rol` ('user'/'admin'), tabla `reportes_mensaje` con **instantánea del mensaje** (el admin no es miembro del chat y el autor puede editar/borrar después), `app.is_platform_admin()`, RLS con USING+WITH CHECK, política `perfiles_moderacion_admin`, evento `moderation.report_created` en la lista blanca de `publish_social_event`, y admin excluido de `perfiles_publicos`/`buscar_usuario_por_correo`.
- Cuenta admin dedicada creada por seed: `g27420716@gmail.com` (alias `chatly_admin`), **ya verificada** (`create_confirmed_user`, sin correo), rol 'admin', **no chatea** (`admin_cannot_chat` vía `require_chatting_actor`, helper único aplicado a mensajes/grupos/reacciones/votos/solicitudes). Contraseña solo en env (`ADMIN_ACCOUNT_PASSWORD`, documentada en `.env.example`; **falta añadirla en Render**, no bloquea porque la cuenta ya existe).
- Centro de administración `/admin`: bandeja de reportes (mensaje+denunciante+autor, descartar o dar de baja con confirmación dura), historial, usuarios (baja/reactivar, promover/degradar; no self, no admins, no último admin). El carril oculta Chats/Descubrir para admin; `/` y `/conversations` redirigen a `/admin` tras cargar el rol.
- Baja de cuenta = soft delete (`eliminado_en`): login y `require_verified_actor` responden `account_deleted`; reversible.
- Pendiente: **E2E playwright-cli de la tanda 10** (reportar con Keller → bandeja admin → descartar y baja; 401/admin_required en producción) y prueba manual multi-sesión del aviso Realtime.
- **Iteración 11 planeada** (plan aprobado): gestión de grupos desde la UI (expulsar/añadir/salir/renombrar — backend ya existía, faltaba el 100% de la UI; placeholder de `_conversation_info`), editar descripción/intereses de grupo sin publicar (ampliar `PATCH /api/conversations/{id}`), perfil de terceros con avatar y `peer_id` (cierra limitación MEMORY anterior), chips de intereses con selección fuerte (patrón de auth.css en profile.css y descubrir.css), responsive 360/768/1280 estilo WhatsApp (drawer de info en ≤1180px, modal de perfil full-screen, breakpoints en descubrir.css y profile.css).
- Desplegada en Render: https://chatly-3lh3.onrender.com (Docker, Free, auto-deploy desde `main`). `.css` de `assets/` NO admite encabezado `#` (lightningcss): usar `/* */`.

## Decisiones (y por qué)

- Nombres en español para tablas/columnas; inglés para clases/funciones/variables; campos del contrato de API en inglés.
- Repo-enforces: reglas en repositorios dentro de `actor_transaction` con RLS; deps (`require_admin_actor`, `require_chatting_actor`) solo gate de entrada; `get_actor_status` es la fuente única del rol/estado del actor.
- Roadmap §1 «sin reportes ni moderación en V1» quedó superado (2026-12-05, decisión de Johan): moderación básica en V1, sin bloqueos ni sanciones automáticas (docs chatly.md Parte III, api-contracts §18, authorization-matrix §1/§5.1b).
- Rate limit de reportes 10/min (`rate_limit_report_create_per_minute`); `_check` de rate_limits resuelve límites de forma perezosa (los dobles de Settings en tests solo definen los suyos).
- Fix WebSocket/Render: un solo worker de granian, sin Redis. Fix Realtime navegador: `onHeartbeat`, config vía `GET /api/config` (nada serializado en el bundle).
- Var de estado Reflex: **no usar `field(default_factory=...)`** ni propiedades de dataclass en render (usar default instancia y `rx.cond`); las funciones Python no pueden iterar Vars (usar slicing/`.upper()`).

## Aprendizajes y errores a evitar

- Política UPDATE sin USING matchea 0 filas (silencioso): siempre USING + WITH CHECK y probar el flujo completo bajo RLS.
- `INSERT/UPDATE ... RETURNING` bajo RLS exige pasar también la política SELECT.
- El botón de perfil público solo activo con `selected_recipient_id` (limitación conocida; se corrige en Iteración 11 con `peer_id`).
- SQLAlchemy text() + cast: `:param::int` no es bindparam; usar `cast(:param as int)`.
- Dockerfile de Render: toda variable obligatoria de `Settings` necesita marcador ficticio en `RUN ... reflex export`.
- Tests con dobles no ejercitan RLS/Storage: validar en vivo como `chatly_app`; `SUPABASE_SERVICE_ROLE_KEY` solo en backend/seed.
- Windows: `PYTHONIOENCODING=utf-8` para alembic/reflex export; `pytest tests/unit` (integración se cuelga sin red); al ejecutar `scripts/seed_demo.py` con `uv run` hace falta `PYTHONPATH=.`
- `rx.cond` no acepta `== False` (E712): usar `~var`. Plan Free de Render: cold start ~1 min tras 15 min sin tráfico; build del deploy tarda ~10 min.
- Violación de RLS → 42501; con GRANT y sin políticas → 0 filas. Trigger que actualiza tabla con RLS → SECURITY DEFINER.
- El seed reejecutado no duplica (idempotente por claves naturales); `_actor_rows` exige RETURNING.
