# Iteración 11 — Gestión de grupos, perfil de terceros, intereses y responsive

> Plan aprobado por Johan el 2026-12-05 (junto con la Iteración 10; plan completo en la sesión). Rama: `feature/iteracion-11-ux-grupos-perfil` desde `develop`.

## 1. Expulsar integrantes y gestión de grupo (el backend ya existe; falta el 100% de la UI)
Sustituir el placeholder de `_conversation_info` (`chat_interface.py:1174-1182`) por información real:
- **Lista de integrantes** desde `ConversationDetail.members` (ya se descarga en `ConversationState.load_conversation_detail`, hoy solo se usa para nombres de votantes): avatar, nombre y badge "Admin" (rol de grupo).
- Acciones del admin de grupo (flag `GroupAdminState.is_admin` ya existe): **"Expulsar"** por miembro → `DELETE /api/conversations/{id}/members/{user_id}` (confirmación inline), **"Renombrar"** → `PATCH /api/conversations/{id}`, **"Añadir integrante"** → `POST .../members` (reutilizar buscador `set_group_member_query`), **"Editar grupo"** (§2).
- Acciones de cualquier miembro: **"Salir del grupo"** → `POST /api/conversations/{id}/leave` (confirmación; modo `keep_history` por defecto).
- Handlers en `group_admin_state.py`/`conversation_state.py` con `fetch_script` + refresco del detalle. Reorganizar `group_admin_panel.py` en secciones (editar / integrantes / publicación / solicitudes).

## 2. Editar info del grupo sin publicarlo
- Backend: ampliar `PATCH /api/conversations/{id}` — `RenameGroupBody` pasa a `UpdateGroupBody` con `name?`, `description?`, `interest_ids?` — y nuevo `update_group` en `conversation_repository.py` reutilizando las reglas de `set_discoverability` (descripción 10–300, intereses 1–5, solo admin de grupo). `PUT .../discoverability` queda solo para publicar/despublicar.
- UI: formulario "Editar grupo" (nombre, descripción, chips de intereses con selección fuerte) accesible desde el panel de info del chat, no solo desde el flujo de publicación.
- Coherencia: añadir intereses también en la creación de grupo (`CreateGroupBody` + `group_composer`).

## 3. Perfil de terceros desde el chat (cierra la limitación conocida de MEMORY)
- Resolver el `peer` de la conversación abierta en `load_conversation_detail` (comparar `members[].user.id` con el actor / `my_membership`) y guardar `peer_id`/`peer_name` en `ConversationState`. El botón de perfil del encabezado (`_active_conversation`) pasa a funcionar en cualquier chat directo de la bandeja; en grupos el encabezado abre la info del grupo.
- `public_profile_panel.py`: renderizar el avatar (`profile_avatar_url` ya está en el estado y nunca se pinta), mostrar alias/edad/género cuando estén disponibles sin depender de `age > 0`, intereses si `is_public`. Diagnóstico previo: por qué `age` llega vacío (contrato `PublicProfile` sin cambios salvo necesidad real).

## 4. Intereses seleccionados visibles (regla: selección inconfundible)
- `assets/profile.css` `.chatly-profile__chip--on`: replicar el patrón fuerte de `assets/auth.css` (gradiente `#3d8bff→#2f74e0`, `box-shadow` ring + glow, `scale(1.06)`, icono check).
- Igualar `chatly-discover__tag--selected` en `descubrir.css` (hoy estado intermedio) para unificar los 3 selectores de intereses.

## 5. Responsive estilo WhatsApp (manteniendo el tema nocturno glass unificado)
- Base existente en `chat.css` (breakpoints 1180/900/480 y `chatly-chat--conversation-open` = una columna). Completar:
  - `_conversation_info` en ≤1180px (hoy `display:none` sin alternativa) → drawer/modal accesible desde botón del encabezado (estilo "datos del grupo" de WhatsApp).
  - Modal de perfil público (`.chatly-discover__modal`) a pantalla completa en ≤640px.
  - `descubrir.css` sin ninguna media query → breakpoints 720/480 (tarjetas, buscador, modal).
  - `profile.css`: tarjetas apiladas y paddings en ≤640/480.
- Auditoría visual con playwright-cli en viewports 360×740, 768×1024 y 1280×800 de todas las pantallas (login, registro, chat, discover, profile, admin). Usar skill `design-taste-frontend`; la referencia WhatsApp se adapta al lenguaje visual existente (no se copia el verde de WhatsApp).

## 6. Docs y pruebas
- `docs/api-contracts.md` (PATCH de conversación ampliado), `docs/manual-aplicacion.md` (gestión de grupo), `docs/authorization-matrix.md` (editar grupo sin publicar).
- Tests unitarios de `update_group`; verificar cobertura de `remove_member`/`leave` existente.
- Verificación playwright-cli pre-deploy en local (login con cuenta de prueba, capturas por viewport) y, tras el deploy, smoke en producción.

## Git y despliegue
- `feature/iteracion-11-ux-grupos-perfil` → PR a `develop` → verificación completa → PR `release:` a `main` → fast-forward de `develop`.
- Deploy a Render verificado con la CLI de Render; avisar a Johan de pasos manuales.

## Riesgos
1. `update_group` comparte validaciones con `set_discoverability`: reutilizar helpers, no duplicar reglas ("si la regla se escribe dos veces, se desincronizan").
2. El drawer de info en móvil no debe romper el flujo de una columna ya existente (900px).
3. El perfil de terceros expone solo lo que ya expone `GET /api/profiles/{id}` (sin correo ni fecha exacta).
