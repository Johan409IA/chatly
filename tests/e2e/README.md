# Pruebas E2E de Chatly (Iteración 4)

Estas pruebas se ejecutan con `playwright-cli` (herramienta global) para no
añadir dependencias de Python al proyecto. No guardes credenciales en este
archivo ni en el repositorio: usa variables de entorno de tu terminal.

## Requisitos

- App local en marcha: `uv run reflex run` (UI en `http://localhost:3000`).
- `playwright-cli` disponible (`playwright-cli --help`).
- Dos cuentas verificadas de prueba. Exporta sus credenciales en la terminal:

```powershell
$env:CHATLY_E2E_A_EMAIL = "cuenta-a@example.com"
$env:CHATLY_E2E_A_PASSWORD = "..."
$env:CHATLY_E2E_B_EMAIL = "cuenta-b@example.com"
$env:CHATLY_E2E_B_PASSWORD = "..."
$env:CHATLY_E2E_C_EMAIL = "cuenta-c@example.com"
$env:CHATLY_E2E_C_PASSWORD = "..."
```

> No uses cuentas reales de producción para las pruebas destructivas (expulsar,
> salir, etc.). Crea cuentas de prueba o usa el seed de la Iteración 9.

## Escenarios

### E1 — Intercambio básico entre dos usuarios

1. Abre una sesión para A y otra para B:
   `playwright-cli -s=a open http://localhost:3000/login`
   `playwright-cli -s=b open http://localhost:3000/login`
2. Inicia sesión en cada una con sus credenciales.
3. En A, busca a B por nombre/alias, abre el chat y envía un mensaje.
4. En B, abre el chat desde la bandeja y verifica que el mensaje aparece.
5. B responde y A verifica que llega la respuesta.
6. Comprueba el orden cronológico y el ✓✓ en los mensajes propios de A.

### E2 — Respuesta con referencia

1. B responde a un mensaje de A usando el botón «Responder».
2. Verifica en la burbuja de B la cita «Respondiendo a @A» y el preview.

### E3 — Estado de envío

1. A envía un mensaje y comprueba que aparece «Enviando…» con reloj.
2. Tras la confirmación, el mensaje debe mostrar ✓.

### E4 — Paginación 50/30

1. Prepara una conversación con más de 50 mensajes (script de seed o envíos).
2. Abre el chat: deben cargarse los 50 últimos.
3. Pulsa «Cargar mensajes anteriores»: deben anteponerse los 30 anteriores
   (o los restantes) y el botón desaparece al llegar al inicio.

### E5 — Límite de 4.000 caracteres

1. Intenta enviar 4.001 caracteres.
2. Debe mostrarse un error visible y el mensaje no debe enviarse.

### E6 — Acceso cruzado

1. Con la sesión C, abre la URL de una conversación A-B.
2. Debe responder 404/403 o redirigir sin mostrar mensajes.

### E7 — Periodo de membresía

1. En un grupo de 3, expulsa a B (admin A).
2. B debe seguir viendo el historial hasta su salida, pero no los mensajes
   nuevos ni poder enviar.

### E8 — Chat nuevo (Q146)

1. A busca a un usuario sin conversación previa.
2. Debe aparecer «Chat nuevo: el primer mensaje inicia la conversación».
3. Al enviar el primer mensaje se crea la conversación y aparece en la bandeja
   de ambos.

### E9 — Sin errores de consola

1. Tras cada escenario: `playwright-cli -s=a console` y `-s=b console`.
2. No debe haber errores JS ni excepciones `Reflex Backend Exception`.

## Responsive

Repite E1 con `playwright-cli -s=a resize <ancho> <alto>` en 1375×900,
1024×768, 768×1024, 390×844 y 320×568. No debe haber overflow horizontal ni
elementos cortados.

## Capturas

`playwright-cli screenshot --filename=tests/e2e/capturas/e1.png` (la carpeta
`.playwright-cli/` está ignorada por Git; usa `tests/e2e/capturas/` solo si
decides versionar capturas).
