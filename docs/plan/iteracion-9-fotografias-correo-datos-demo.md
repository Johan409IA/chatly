# Plan — Iteración 9: Fotografías, correo y datos de demostración

Rama: `feature/iteracion-9-storage-demo` desde `origin/develop`. Convenciones del proyecto: nombres en español para tablas/columnas, inglés para clases/funciones; mensajes de error en español; Conventional Commits; sin commit/push automático.

## Estado al 2026-12-02

- Implementados: migración, cliente Storage, rutas, validación, actualización auditada del perfil, mappers de URLs firmadas, uploader de `/profile`, seed idempotente, pruebas y documentación.
- `0012_storage` **aplicada y probada en Supabase el 2026-12-02** (upgrade → downgrade → upgrade), con autorización de Johan. Bucket privado y 4 políticas verificados; es el head actual de Alembic.
- Las lecturas de avatares degradan a `None` (iniciales) si Storage falla o está mal configurado; `POST /api/me/avatar` sigue fallando de forma dura.
- `.env.example` ya documenta `SUPABASE_SERVICE_ROLE_KEY=` (solo backend/seed, nunca navegador).
- Seed ejecutado dos veces contra Supabase sin duplicar: 10 cuentas verificadas, 3 grupos demo (10/4/3 integrantes), 4 solicitudes en estados distintos, 2 encuestas, mensajes y reacciones. Desplegada en Render el 2026-12-02 (`/api/health` 200; `/api/interests` 200; `/api/me/avatar` 401 sin sesión). SMTP y comprobación manual de UI siguen pendientes.

## Decisiones acordadas con Johan

1. **Storage auth:** nueva credencial `SUPABASE_SERVICE_ROLE_KEY` solo en backend/seed (nunca en el navegador) para firmar URLs de avatares de terceros. Bucket privado y políticas `avatars_*_own` tal como están en `docs/authorization-matrix.md` §8.
2. **Cuentas demo:** 10 cuentas (5 demo «principales» + 5 de relleno) para poder llenar el grupo completo de 10 integrantes. Contraseñas generadas en el primer run, fuera del repo.

---

## Bloque A — Avatares (Supabase Storage)

### A1. Migración `migrations/versions/0012_storage.py` (nueva)

- `revision = "0012_storage"`, `down_revision = "0016_social_cron"` (head actual). Patrón idempotente `op.execute` estilo `0002_perfiles.py`.
- Crear bucket privado: `insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types) values ('avatars','avatars',false, 2097152, '{image/jpeg,image/png,image/webp}') on conflict (id) do nothing`.
- Crear las 4 políticas SQL exactas de `docs/authorization-matrix.md` §8 (`avatars_read_own`, `avatars_insert_own`, `avatars_update_own`, `avatars_delete_own` sobre `storage.objects` para `authenticated`, carpeta `(storage.foldername(name))[1] = auth.uid()`), con guardias `if not exists`.
- `downgrade()`: eliminar políticas y bucket. NOTA: `storage.objects.owner_id` es `text` (comparar con `auth.uid()::text`) y el trigger `storage.protect_delete` bloquea el borrado directo; el downgrade activa `storage.allow_delete_query='true'` dentro de la transacción y falla si el bucket contiene objetos.

### A2. Cliente Storage — `Chatly/backend/integrations/supabase/storage.py` (nuevo)

- Clase `SupabaseStorageClient` copiando el patrón de `integrations/supabase/auth_client.py` (httpx + `_translate_status_error` → `DomainError`).
- `head_object(object_path) -> (content_type, size)` vía `HEAD /storage/v1/object/{bucket}/{path}` con service role key.
- `create_signed_url(object_path, expires=600) -> str` vía `POST /storage/v1/object/sign/...` (firmado 10 min, decisión §15 de api-contracts).
- `resolve_avatar_url(ruta) -> str | None` y `resolve_avatar_urls(rutas) -> dict` (batch, llamadas concurrentes) con **caché en memoria TTL ~9 min** por ruta (no firmar repetidamente en cada listado). Si Storage falla (5xx, 401/403) devuelve `None` sin cachear el fallo; la subida usa `create_signed_url` y falla de forma dura.
- Singleton `@lru_cache get_storage_client()`. Error `ErrorCode.INVALID_AVATAR` (ya existe en `core/errors.py:42`).

### A3. Settings y env

- `core/settings.py`: añadir `supabase_service_role_key: SecretStr` (obligatoria en runtime) junto a `supabase_avatars_bucket` (ya existe).
- `.env.example`: documentado `SUPABASE_SERVICE_ROLE_KEY=` (solo backend/seed; nunca en el navegador).

### A4. Esquemas — `Chatly/backend/schemas/profile.py`

- `AvatarUploadRequest(object_path: str)` y `AvatarUrlResponse(avatar_url: str)`. Validar `object_path` con `^{actor_id}/{uuid}\.(jpg|jpeg|png|webp)$` (Q18: JPEG/PNG/WebP, máx. 2 MB).

### A5. Repositorio — `Chatly/backend/repositories/profile_repository.py`

- `update_avatar(user_id, object_path)`: `actor_transaction`, `select … for update` de `perfiles`, guardar versión anterior en auditoría (`perfil_actualizado`, antes/despues de `ruta_avatar` — patrón `_registrar_auditoria` existente) y actualizar solo la referencia (Q80: el archivo anterior se conserva).
- `clear_avatar(user_id)`: `ruta_avatar = null` + auditoría (DELETE /api/me/avatar → avatar predeterminado).
- **Resolver URLs firmadas** en los mapeos `avatar_url` de los DTOs: helper `resolve_avatar_urls` aplicado en `profile_repository`, `message_repository`, `conversation_repository`, `discovery_repository`, `join_request_repository` (hoy devuelven `ruta_avatar` crudo). Mínimo invasivo: una llamada batch al final de cada método que arma DTOs con `avatar_url`.

### A6. Rutas — `Chatly/backend/api/routes/profile.py`

- `POST /api/me/avatar` (contrato §5.3): body `AvatarUploadRequest`; valida que `object_path` empieza por `{actor.id}/`; `HEAD` del objeto verifica content-type/size → errores `invalid_avatar`/`not_found`; llama `update_avatar`; responde `200 AvatarUrlResponse` (URL firmada 10 min).
- `DELETE /api/me/avatar` (§5.4): `clear_avatar` → `204`.
- Rate limit estilo `api/rate_limits.py` (p. ej. 10/min por usuario) para subidas.

### A7. Frontend

- Subida directa del navegador a Storage con supabase-js + JWT del usuario (flujo §5.3): nueva función `uploadAvatar(file)` en `assets/js/realtime-bridge.js` (o `assets/js/storage-bridge.js`), invocada con `rx.call_script` desde el estado; al confirmar, evento con `object_path` → `POST /api/me/avatar`.
- `Chatly/pages/profile/page.py` + `state/profile_state.py`: sección «Fotografía de perfil» (preview con `_avatar`/iniciales, botones «Cambiar foto» y «Quitar foto», estados loading/error en español).
- Los avatares de terceros ya se muestran en chat/Descubrir (`_avatar` en `components/chat/chat_interface.py:200`, `_card_avatar` en `components/discover/discover_view.py:34`); con A5 pasarán a recibir URLs firmadas sin cambios de UI.
- **Avatar predeterminado y de grupos:** ya implementados como iniciales (`_initials`); verificar consistencia y dejarlo documentado como cumplido (Q18/Q74).

## Bloque B — Correo SMTP (operativo + documentación)

Brevo ya está configurado en Supabase Auth (Iteración 2). Sin código nuevo:

1. Probar con cuentas externas al equipo: registro+confirmación, reenvío (`POST /api/auth/resend-verification`, límite 3/15 min por IP+correo) y recuperación de contraseña. **Pendiente**, no se usaron cuentas ni correos reales en esta implementación.
2. Revisar los límites vigentes del plan gratuito de Brevo; la cuota de 300 envíos/día sigue siendo una referencia no verificada. Registrar una alternativa solo después de comprobar compatibilidad con Supabase Auth y acordarla; no se eligió proveedor.
3. Documentar resultados y checklist en el plan de la iteración.

### Checklist SMTP (2026-12-02)

- [ ] Registro y confirmación con una cuenta externa al equipo — pendiente.
- [ ] Reenvío de confirmación y límite de 3/15 min — pendiente.
- [ ] Recuperación de contraseña — pendiente.
- [ ] Confirmar cuota vigente de Brevo y dejar evidencia — pendiente; **no afirmar 300/día como dato actual**.
- [ ] Acordar/documentar un proveedor alternativo compatible si la cuota no alcanza — pendiente.

## Bloque C — Seed de datos demo (`scripts/seed_demo.py`, nuevo)

Script idempotente ejecutable con `uv run python scripts/seed_demo.py`:

1. **Cuentas (10):** crear usuarios verificados vía Supabase Admin API (`POST /auth/v1/admin/users` con `email_confirm: true`) usando `SUPABASE_SERVICE_ROLE_KEY`. Emails/alias fijos y deterministas (5 demo + 5 relleno). Contraseñas: `DEMO_ACCOUNTS_PASSWORD` de env o generadas aleatorias en el primer run y guardadas en `scripts/.demo_credentials.txt` (gitignored) — nunca en el repo (Q25).
2. **Perfiles e intereses:** reutilizar `ProfileRepository.create_profile` directamente; el método abre su propio `actor_transaction` y crea perfil + contacto + intereses (no envolverlo en una transacción duplicada). Intereses distribuidos para producir coincidencias distintas y al menos un empate; un usuario sin intereses (Q140) y uno con `visibilidad_publica=false`.
3. **Conversaciones y grupos:** reutilizar `ConversationRepository`/`MessageRepository` (mensajes con `client_message_id` determinista = idempotencia gratis): chats privados, grupos con mensajes de sistema, un grupo descubrible con descripción 10–300 + 1–5 intereses, grupos privados que no deben aparecer y **un grupo completo con los 10 usuarios activos**.
4. **Mensajes/interacciones:** mensajes normales, uno editado (con `versiones_mensaje`), uno eliminado lógicamente, respuestas y reacciones (los 7 emojis).
5. **Encuestas:** una abierta con votos (resultados visibles) y una cerrada, con sus `opciones_encuesta`/`votos_encuesta`.
6. **Solicitudes (4 estados, sin violar la pendiente global única):** una `pending`, una `accepted` (ya miembro), una `rejected` (manual → cooldown 7 días activo visible en UI) y una `expired` (backdate de `vence_en` + ejecutar `app.expire_pending_join_requests()` para demostrar el camino real). La expiración es global: el seed bloquea la tabla, aborta si hay solicitudes ajenas vencidas y exige que la función afecte exactamente los IDs demo.
7. **Idempotencia/reset:** lookup por email/alias antes de crear; reconciliar por claves naturales y UUIDs estables; ejecutar dos veces no debe duplicar. Documentar el procedimiento «reconciliar/recrear sin duplicados» en este plan. El seed no ofrece borrado destructivo ni resetea contraseñas de cuentas existentes.
8. SQL directo con la conexión admin solo donde no exista API (backdates, estados históricos); respetar constraints de BD para que las violaciones fallen ruidosamente.

## Bloque D — Pruebas

- `tests/unit/test_avatar_api.py` (patrón de `tests/unit/test_profile_api.py`: `_StubVerifier` + doble de repositorio/storage + `dependency_overrides` + `TestClient`): subida válida, formato/tamaño inválido (`invalid_avatar`), `object_path` de otra carpeta (422), `not_found`, quitar avatar, rate limit.
- Unitarias del helper de firma/caché (resolución batch, TTL, rutas vacías → `None`).
- Integración ligera estilo `test_social_schema.py`: verificar que el bucket `avatars` existe con `public=false`, `file_size_limit=2097152` y las 4 políticas `avatars_*` en `pg_policies` (las políticas son de rol `authenticated`; el rol `chatly_app` no puede ejercitarlas por REST — dejar constancia).
- Ejecutar el seed **dos veces** contra Supabase real y comprobar que no duplica (verificación manual documentada).

## Bloque E — Documentación

- `docs/database-schema.md` §15: registrar `0012_storage` como revisión creada, aplicada y probada con downgrade/upgrade.
- `docs/authorization-matrix.md` §8: anotar las políticas definidas y el uso backend-only de la credencial; marcar aplicada solo después de validarla en Supabase.
- `docs/architecture.md`: `integrations/supabase/storage.py` real, rol de `SUPABASE_SERVICE_ROLE_KEY`, §13 semilla demo (10 cuentas).
- `docs/plan/iteracion-9-fotografias-correo-datos-demo.md` (convención del repo): checklist SMTP + procedimiento de reset del seed.
- `docs/roadmap.md`: marcar tareas de Iteración 9 con notas `<!-- ... -->`.
- `MEMORY.md` al terminar (estado, decisiones, errores a evitar).

---

## Orden de ejecución

1. Rama `feature/iteracion-9-storage-demo` desde `origin/develop`.
2. A1 migración + A3 settings → aplicar en Supabase (confirmación previa de Johan, como en iteraciones anteriores) y probar downgrade/upgrade.
3. A2 cliente Storage → A5 repositorio → A6 rutas → A4 esquemas.
4. A7 frontend (uploader en /profile).
5. D pruebas unitarias/integración (en verde con `uv run pytest tests/unit`).
6. C seed + verificación doble ejecución.
7. B checklist SMTP (manual, con cuentas externas; **pendiente de autorización**).
8. E documentación + `MEMORY.md`.

## Verificación

- `uv run ruff check .`, `uv run pytest tests/unit` y `uv run reflex compile --dry` en verde.
- [x] `alembic upgrade head` + downgrade/upgrade de `0012_storage` verificados en Supabase (2026-12-02).
- Manual: subir/cambiar/quitar foto en `/profile`; la foto aparece en chat, búsqueda y Descubrir; la URL firmada caduca (~10 min); `POST /api/me/avatar` con `object_path` de otra carpeta responde `invalid_avatar`; sin login las fotos no son accesibles públicamente (bucket privado).
- [ ] SMTP: registro con correo real + confirmación, reenvío y recuperación probados con cuentas externas; no ejecutado.
- [x] Seed ejecutado dos veces sin duplicados (2026-12-02). Pendiente la verificación visual en la app: coincidencias/empates en Descubrir, usuario sin intereses y perfil privado, grupo completo («Grupo completo» deshabilitado), grupos privados ausentes y solicitudes en los 4 estados.
- Riesgo conocido (MEMORY): los tests con dobles no ejercitan RLS/Storage; validar en vivo contra Supabase antes de cerrar la iteración.

## Reconciliar o recrear los datos demo sin duplicados

1. Ejecutar `uv run python scripts/seed_demo.py`; el script busca usuarios Auth por correo, perfiles por ID/alias y conversaciones/encuestas por claves naturales, y reusa IDs estables para los mensajes. **No borra ni recrea** los datos ya existentes: repara/reconcilia el conjunto y aborta si encuentra conflictos ajenos.
2. Volver a ejecutarlo es el procedimiento idempotente de verificación; no usar SQL de borrado para «resetear» antes de esta segunda pasada.
3. Si `scripts/.demo_credentials.txt` contiene la contraseña generada, conservarla fuera de Git y entregarla por un canal seguro. `DEMO_ACCOUNTS_PASSWORD` solo configura la contraseña de cuentas nuevas; el seed no cambia contraseñas existentes.
4. Si se pierde una contraseña de una cuenta ya creada, recuperarla mediante el flujo aprobado de Supabase Auth; no borrar la cuenta para forzar una recreación con el mismo correo. La eliminación/recreación destructiva requiere un procedimiento separado y confirmación de Johan.
5. No ejecutar contra producción hasta confirmar `SUPABASE_SERVICE_ROLE_KEY`, `APP_DATABASE_URL` como `chatly_app` sin `BYPASSRLS` y el destino deseado.

## Archivos tocados (resumen)

- Nuevos: `migrations/versions/0012_storage.py`, `Chatly/backend/integrations/supabase/storage.py`, `scripts/seed_demo.py`, `tests/unit/test_avatar_api.py`, `docs/plan/iteracion-9-fotografias-correo-datos-demo.md`.
- Modificados: `core/settings.py`, `schemas/profile.py`, `repositories/profile_repository.py` (+ mappers `avatar_url` en `message_repository`, `conversation_repository`, `discovery_repository`, `join_request_repository`), `api/routes/profile.py`, `api/rate_limits.py`, `assets/js/realtime-bridge.js` (o nuevo `storage-bridge.js`), `pages/profile/page.py`, `state/profile_state.py`, `.env.example`, docs y `MEMORY.md`.
