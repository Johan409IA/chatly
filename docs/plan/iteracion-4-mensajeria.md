# Plan — Iteración 4: Mensajería esencial (cerrar huecos + E2E)

## Estado de ejecución (actualizado)

- [x] Dependencias `playwright` y `pytest-playwright` retiradas del proyecto
      (se usan con `playwright-cli`, sin dependencia Python).
- [x] `tests/integration/test_mensajes_iteracion4.py` creado y en verde:
      9 pruebas de orden estable, paginación 50/30, periodo de membresía,
      autoría/sistema, límite 4.000, respuesta, chat directo e idempotencia.
- [x] `uv run ruff check .` y `uv run pytest tests/unit -q` en verde.
- [x] Guía E2E segura en `tests/e2e/README.md` (sin credenciales en el repo).
- [x] Ejecución E2E con dos cuentas reales (Keller y Johan) completada con `playwright-cli`, verificando intercambio básico, respuesta, estado, paginación 50/30, sondeo continuo y límite de 4.000 chars.

> **Estado base (según MEMORY.md):** Iteración 4 ya implementada en backend
> (`MessageRepository`, endpoints §7.2.1/§8, cursor 50/30, idempotencia, respuestas)
> y en frontend (burbujas, compositor, envío optimista, ✓/✓✓, paginación con botón,
> respuesta con chip). Lo que falta para **cerrarla** es verificación formal de sus
> criterios de salida y cubrir los huecos que hoy no tienen prueba.

## 0. Huecos detectados (auditoría rápida)

| #  | Hueco | Evidencia | Acción |
|----|-------|-----------|--------|
| H1 | `MessageService` del roadmap no existe | `backend/services/` solo tiene `auth_service`, `security`, `typing_registry` | **Decisión propuesta:** mantener `repo-enforces` (ya documentado en MEMORY). No crear service; actualizar docs si lo referencian. |
| H2 | No hay prueba de **orden estable con timestamps iguales** (Q94) | `test_message_api.py` cubre cursor/longitud, no empates | Añadir test de integración con mensajes con `creado_en` idéntico. |
| H3 | No hay prueba de **paginación 50/30 real** contra PostgreSQL | Solo unit con doble | Añadir test de integración que inserte >50 y verifique cursor. |
| H4 | No hay prueba negativa de **periodo de membresía** (lectura/envío) en Iter 4 | `test_mensajes_iteracion5.py` cubre ediciones; no periodos | Añadir casos: expulsado no envía/lee nuevos; antiguo miembro solo su periodo. |
| H5 | No hay **E2E con dos usuarios reales** intercambiando mensajes | MEMORY: "Pruebas E2E del chat (Playwright) cuando haya credenciales verificadas" | Implementar escenarios Playwright (sección 3). |
| H6 | No hay credenciales de prueba verificadas para E2E | Sin seed (Iter 9 pendiente) | Registrar/confirmar 2 cuentas reales y guardarlas en `.env.test` (no versionar). |

## 1. Fase de preparación

1. **Verificar entorno base**
   - `uv sync`, `uv run ruff check .`, `uv run pytest` (unit + integration) en verde.
   - Confirmar `alembic_version = 0015_lecturas_membresia` en Supabase.
2. **Obtener credenciales de prueba (H6)**
   - Registrar 2 usuarios reales, confirmar correo, anotar email/password en `.env.test` (gitignored).
   - (Opcional, requiere aprobación) instalar Playwright: `npx playwright install chromium` o dependencia Python `pytest-playwright`.
3. **Definir alcance de Iteración 4 (no tocar Iter 5+)**
   Solo texto: envío, consulta, paginación, respuesta, autorización por periodo.
   Edición/borrado/reacciones quedan fuera (Iter 5).

## 2. Cerrar huecos backend (tareas concretas)

| Tarea | Archivo | Detalle |
|-------|---------|---------|
| T2.1 Decisión `MessageService` | `MEMORY.md`, `docs/api-contracts.md` | Documentar que `MessageRepository` es la única capa (repo-enforces); si algún doc menciona `MessageService`, corregir. |
| T2.2 Test orden estable con empates | `tests/integration/test_mensajes_iteracion4.py` (nuevo) | Insertar ≥3 mensajes con `creado_en` idéntico; verificar orden `(creado_en, id)` ascendente en la respuesta. |
| T2.3 Test paginación 50/30 real | mismo archivo | Insertar 60 mensajes; primera página = 50 + cursor; segunda = 10 restantes + `next_cursor=None`. |
| T2.4 Test periodo de membresía | mismo archivo | Usuario activo envía/lee; expulsado recibe 403 al enviar y al leer nuevos; antiguo miembro solo ve mensajes de su periodo (RLS). |
| T2.5 Test autoría y sistema | mismo archivo | Verificar que mensajes `system` aparecen en historial y cuentan para no leídos; autor `null` solo en system. |
| T2.6 Test longitud 4.000 | ya existe unit; añadir integración | Enviar 4.001 → `message_too_long` (422) y no persiste. |

> Todos los tests de integración deben limpiar **solo lo que crean** (lección de
> `test_mensajes_iteracion5.py`).

## 3. Pruebas E2E con Playwright (escenarios)

Usar `playwright-cli` (skill) contra local (`uv run reflex run`) con dos contextos de
navegador (cuentas A y B).

| #  | Escenario | Pasos | Criterio de éxito |
|----|-----------|-------|-------------------|
| E1 | Intercambio básico | A busca B → chat temporal → envía msg1; B abre chat → ve msg1 → responde msg2; A ve msg2 | Ambos mensajes persistidos, orden cronológico, ✓✓ en A |
| E2 | Respuesta con referencia | A responde a msg2 de B | Burbuja de A muestra cita "Respondiendo a @B" con preview |
| E3 | Estado de envío | A envía mensaje con red lenta/simulada | Burbuja con reloj "Enviando…" → luego ✓ |
| E4 | Paginación | Seed 60 mensajes en una conversación | Botón "Cargar mensajes anteriores" → antepagina; cursor vacío al final |
| E5 | Límite 4.000 | A intenta enviar 4.001 chars | Error visible, no se envía |
| E6 | Acceso cruzado | Usuario C abre URL de conversación A-B | 403/404, sin datos |
| E7 | Periodo de membresía | Grupo de 3; expulsar B; B intenta enviar/leer nuevos | B solo ve historial hasta su salida; envío falla |
| E8 | Chat nuevo (Q146) | A busca B sin conversación existente → envía primer msg | Conversación se crea, aparece en bandeja de ambos tras sondeo |
| E9 | Sin errores de consola | Todos los escenarios | 0 errores JS, sin `AttributeError`/`Reflex Backend Exception` |

**Responsive:** repetir E1 en viewports 1375, 1024, 768, 390, 320 (sin overflow).

## 4. Verificación y cierre

1. `uv run pytest` (unit + integration nuevos) en verde.
2. `uv run ruff check .` y `ruff format --check .` en verde.
3. E2E documentados con capturas en `docs/` o `tests/e2e/` (si se automatiza, requiere aprobación para dependencia).
4. Actualizar `MEMORY.md`: marcar Iteración 4 cerrada con E2E; listar próximos pasos (Iter 6 Realtime o Iter 5 UI E2E).
5. Actualizar checkboxes de Iteración 4 en `docs/roadmap.md` a `[x]`.
6. (Opcional) crear rama `feature/iteracion-4-e2e` y PR a `develop`.

## 5. Criterios de salida (medibles)

- [x] Dos usuarios autorizados intercambian mensajes persistidos en PostgreSQL (E1).
- [x] Mensajes ordenados de forma estable, incluyendo empates por timestamp (T2.2).
- [x] Respuesta a mensaje conserva referencia en backend y UI (E2).
- [x] Usuarios fuera del periodo no consultan ni envían (T2.4, E7).
- [x] Paginación 50 iniciales / 30 anteriores verificada (T2.3, E4) y fix de cursor en sondeo.
- [x] Límite 4.000 chars aplicado y visible (T2.6, E5).
- [x] Sin errores de consola ni excepciones backend en E2E (E9).

## 6. Riesgos y dependencias

- **Credenciales de prueba:** sin seed (Iter 9), usar cuentas registradas manualmente. Si el correo real no llega, bloquea E2E → alternativa: probar contra local con usuarios creados directamente en Supabase (solo dev).
- **Playwright:** si no está instalado, la E2E queda manual con capturas; automatización requiere aprobación de dependencia (⚠️).
- **Cold start Render:** E2E final contra producción debe considerar ~1 min de arranque.
