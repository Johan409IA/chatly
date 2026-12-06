# Iteración 10 — Moderación: rol admin, reportes de mensajes y gestión de cuentas

> Plan aprobado por Johan el 2026-12-05 (dictamen completo en la sesión; la Iteración 11 —grupos, perfil e UX responsive— tiene plan propio al arrancar). Rama: `feature/iteracion-10-moderacion-admin` desde `develop`.

**Decisiones confirmadas por Johan:**
- Rol admin: columna `rol` en `perfiles` + panel de administración (promover/degradar admins).
- "Borrar la cuenta" = baja lógica (`perfiles.eliminado_en`), reversible; los mensajes del sancionado permanecen.
- Panel admin: reportes + gestión de usuarios (baja/reactivar) + promover/degradar admins.
- **Ejecución de la migración aprobada** (revisión 2026-12-05): la migración se aplica contra Supabase durante la implementación, sin esperar nueva autorización.
- **Cuenta admin dedicada**: `g27420716@gmail.com`, contraseña `Admin1234@`, creada **ya verificada** (sin flujo de confirmación por correo) y **sin capacidad de chatear**: el rol admin es exclusivamente de moderación.

**Contradicción a corregir en docs:** `docs/roadmap.md` §1 excluía "reportes ni moderación avanzada en V1". Se corrige a: moderación **básica** en V1 (reporte de mensajes + decisión del admin + baja lógica de cuentas), sin bloqueos, sanciones automáticas ni moderación avanzada. Superación anotada con fecha y motivo (decisión de Johan, 2026-12-05).

---

## 1. Migración `0020_rol_admin_reportes` (crear y aplicar en Supabase — ejecución aprobada)
- `alter table perfiles add column rol text not null default 'user' check (rol in ('user','admin'))` (valores coherentes con `miembros_conversacion.rol`).
- **Cuenta admin inicial (dedicada, verificada)**: se crea desde `scripts/seed_demo.py` reutilizando `SupabaseAdminClient.create_confirmed_user(email, password)` (envía `email_confirm: true`, cuenta verificada sin recibir correo) + `_ensure_profiles`; su perfil lleva alias `chatly_admin`, `nombre_visible='Administración'` y `rol='admin'` (el trigger `trg_auth_users_correo_verificado` fija `correo_verificado_en`). La contraseña se pasa por variable de entorno `ADMIN_ACCOUNT_PASSWORD` (nombre documentado en `.env.example`; valor real solo en `.env` local y Render) para no commitear credenciales — valor a usar: `Admin1234@`.
- Tabla nueva **`reportes_mensaje`** (patrón de `solicitudes_union`):
  - `id`, `mensaje_id` FK→mensajes (cascade), `reportado_por` FK→perfiles, `motivo` check `('insulto','amenaza','acoso','otro')`, `detalle` text ≤500 opcional,
  - `estado` check `('pending','resolved')` default `pending`, `resuelto_por` FK→perfiles null, `resuelto_en`, `accion_tomada` check `('none','account_deleted')` null,
  - `creado_en`/`actualizado_en` + trigger de actualizado.
  - Índice único parcial `(mensaje_id, reportado_por)` activos → un reporte por usuario por mensaje; índice `(estado, creado_en)`.
- Función **`app.is_platform_admin()`** estilo `app.is_active_admin`: `perfiles.id = app.current_actor_id() AND rol='admin' AND eliminado_en IS NULL`. Grants: `EXECUTE` a `chatly_app`, revocar `PUBLIC`.
- RLS `reportes_mensaje`:
  - INSERT: `reportado_por = app.current_actor_id()` + `app.is_verified_actor()` (con `WITH CHECK` igual).
  - SELECT: propio OR `app.is_platform_admin()`.
  - UPDATE: **solo platform admin, con USING + WITH CHECK** (lección: política UPDATE sin USING matchea 0 filas).
  - Sin DELETE (historial permanece). Grants a `chatly_app`.
- RLS `perfiles`: política `perfiles_update_moderacion` (`using/with check (app.is_platform_admin())`) para que el admin pueda escribir `eliminado_en`/`rol` de otros perfiles (el repo solo hace SET de esas columnas; cada acción se audita).
- Trigger `trg_reportes_notificar_creacion` → `app.notificar_reporte_creada()` estilo `app.notificar_solicitud_creada` (0011): publica evento **`moderation.report_created`** a todos los admins activos vía `app.publish_social_event`. Ampliar la lista blanca de `app.publish_social_event` y el literal `SocialEvent` en `Chatly/backend/schemas/realtime.py`. Payload: `{report_id, message_preview, reporter_alias, offender_alias, conversation_id}`.
- Verificación: `upgrade → downgrade → upgrade`. Actualizar `docs/database-schema.md` §15 con 0020.

## 2. Backend (patrón repo-enforces dentro de `actor_transaction`, RLS activa)
- `Chatly/backend/api/deps.py`: dependencia `require_admin_actor` (403 `admin_required` si `perfiles.rol != 'admin'` o `eliminado_en` no null).
- `Chatly/backend/repositories/moderation_repository.py` (nuevo):
  - `create_report(actor, message_id, motivo, detalle)` — valida mensaje `text|poll` no eliminado, no propio (patrón `_load_message_state`/`_require_active_membership` de `message_repository.py`), no duplicado; inserta + `insert_audit("message.reported")`.
  - `list_reports(actor, estado, cursor)` — solo admin; incluye contenido del mensaje, conversación, denunciante, autor del mensaje y fechas (los tres datos que el admin debe ver).
  - `resolve_report(actor, report_id, accion, notas)` — `accion in ('dismiss','delete_account')`; `delete_account` → `UPDATE perfiles SET eliminado_en=now()` del autor del mensaje. Reglas: no actuar sobre otros admins ni sobre uno mismo; auditoría de la decisión.
  - `list_users(actor, query, cursor)` — alias, nombre_visible, rol, creado_en, `eliminado_en` (estado).
  - `set_account_status(actor, user_id, activa)` — baja/reactivar (no self; baja solo a `rol='user'`).
  - `set_user_role(actor, user_id, rol)` — promover/degradar (no self; no degradar al último admin).
- `Chatly/backend/api/routes/moderation.py` (nuevo) + **montar en `Chatly/Chatly.py` con `include_router`** (lección: verificar el montaje):
  - `POST /api/messages/{message_id}/report` (VerifiedActor)
  - `GET /api/admin/reports`, `POST /api/admin/reports/{report_id}/resolve`
  - `GET /api/admin/users`, `POST /api/admin/users/{user_id}/status`, `POST /api/admin/users/{user_id}/role`
- `Chatly/backend/schemas/moderation.py` (nuevo). `GET /api/me` añade campo `role` (ampliación de contrato, sin renombrar nada).
- Endurecer el bloqueo de cuentas dadas de baja: `ProfileRepository.is_verified` / login rechazan con `account_deleted` (403) para que un usuario baneado no entre con sesión vigente.

## 3. Regla nueva: el admin de plataforma no chatea
El rol `admin` es exclusivamente de moderación; la cuenta admin dedicada no participa en conversaciones:
- Backend — **helper único compartido** (estilo `require_admin_actor`, una sola fuente de verdad): el actor con `rol='admin'` no puede enviar mensajes (directos ni de grupo), crear conversaciones/grupos, añadir miembros, reaccionar, votar encuestas ni solicitar unirse a grupos (403 `admin_cannot_chat`).
- Exclusión social: las cuentas `admin` no aparecen en `/api/users/search` ni en Descubrir (personas/grupos/recomendaciones); no se les puede iniciar un chat.
- UI: con `role == 'admin'`, el nav rail oculta Chats y Descubrir y muestra "Administración" como vista principal (el perfil propio sigue accesible).

## 4. Frontend
- **Botón "Reportar"** en `_message_actions` (`chat_interface.py`, fila de acciones hover) visible en mensajes ajenos, con confirmación inline estilo `_delete_confirm`: motivo (insulto/amenaza/acoso/otro) + detalle opcional. Handlers `report_message`/`handle_report_result` en `ConversationState` con `fetch_script`.
- **Centro de administración `/admin`** (solo admins): `pages/admin/page.py`, `state/admin_state.py`, `components/admin/{reports_panel,users_panel}.py`.
  - Reportes: pendientes (mensaje reportado con contexto, denunciante, autor, fecha) → "Descartar" / "Dar de baja la cuenta" (confirmación dura) + historial de resueltos.
  - Usuarios: buscador, listado (alias, nombre, rol, estado) → baja/reactivar, promover/degradar admin (con confirmación).
  - Badge de pendientes en el nav rail: ítem "Administración" (icono escudo) con `rx.cond` sobre `role`.
- Realtime: manejar `moderation.report_created` en `RealtimeState.apply_notification` → banner con acceso al centro (el bridge ya reenvía `notifications:user:<uid>` sin cambios).
- Estilos: tokens nocturnos glass (acento `#3d8bff`), skill `design-taste-frontend`; oscurecer controles Radix nuevos.

## 5. Deuda cruzada repescada
- **Desplegar `assets/js/realtime-bridge.js` corregido a Render** (pendiente en MEMORY): sin esto las notificaciones al admin no llegan en producción.
- Verificación del flujo completo de notificaciones sociales (banner + badge) pendiente de la Iter 6.

## 6. Docs
`docs/roadmap.md` §1 (moderación básica V1), `docs/authorization-matrix.md` (sujeto "Administrador de plataforma", `app.is_platform_admin()`, políticas de `reportes_mensaje` y moderación de `perfiles`, regla `admin_cannot_chat`), `docs/api-contracts.md` (endpoints nuevos + `role`), `docs/database-schema.md` §15 (0020), `docs/realtime-events.md` (`moderation.report_created`), `docs/manual-aplicacion.md` y `docs/chatly.md` (funcionalidad, doble audiencia).

## 7. Pruebas
- Unitarias de `moderation_repository`: reporte válido, duplicado, mensaje propio prohibido, resolve dismiss/delete_account, reglas de admin (no self, no admins, último admin), `set_account_status`, `set_user_role`, bloqueo `account_deleted`.
- Unitarias de `admin_cannot_chat` (mensajes, grupos, reacciones, votos, solicitudes) y de la exclusión del admin de `/api/users/search` y Descubrir.
- Integración `tests/integration/test_moderacion_iteracion10.py` con el rol real `chatly_app`.
- `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check`, `reflex compile --dry` en verde.
- E2E con playwright-cli (tanda de esta iteración): reportar un mensaje con cuenta Keller, entrar como admin (`g27420716@gmail.com`), ver reporte con los 3 actores, descartar uno y dar de baja una cuenta; bloque manual aparte (dos lados, Realtime, viewports).

## 8. Git y despliegue
- `feature/iteracion-10-moderacion-admin` → PR a `develop` → verificación completa → PR `release:` a `main` → fast-forward de `develop` al commit de `main`.
- Migración aplicada en Supabase durante la iteración (aprobada), con verificación upgrade→downgrade→upgrade.
- Deploy a Render verificado con la CLI de Render; avisar a Johan de pasos manuales (variables nuevas).

## Riesgos
1. Contradicción con roadmap §1: se corrige el documento; alcance = moderación básica.
2. Política UPDATE de `perfiles` para admins: SET de columnas acotadas en el repo, reglas (no self, no admins, último admin) y auditoría.
3. Notificaciones en producción dependen del despliegue del bridge.
4. Credenciales de la cuenta admin solo en variables de entorno, nunca en Git.
5. Plan Free de Render: todo cabe en una instancia.
