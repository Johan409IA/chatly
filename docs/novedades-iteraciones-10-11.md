# Chatly: novedades de las iteraciones 10 y 11

> **Para quién es este documento:** personas que usan o evalúan Chatly y quieren saber qué se puede hacer ahora y con qué reglas.
> **Sin tecnicismos:** aquí no se describen archivos, bases de datos ni detalles internos.

---

## 1. Resumen en una mirada

Estas dos iteraciones añadieron dos bloques de trabajo:

1. **Moderación y administración.** Ahora cualquier persona puede denunciar un mensaje que le parezca ofensivo, y existe una cuenta de administración que revisa esas denuncias y decide qué hacer.
2. **Convivencia en grupos y comodidad de uso.** Ahora los grupos se gestionan desde la propia aplicación (expulsar, añadir, salir, editar su información), se puede consultar el perfil completo de la persona con la que se conversa, se distingue claramente qué intereses están elegidos y la aplicación se usa cómodamente en celular, tablet y computadora.

---

## 2. Moderación: denunciar un mensaje

### Qué puede hacer cualquier usuario

- **Denunciar un mensaje ajeno** desde el propio chat, con el botón de denuncia del mensaje.
- **Elegir el motivo:** insulto, amenaza, acoso u otro.
- **Añadir un detalle opcional** (hasta 500 caracteres) para explicar la denuncia.
- **Recibir confirmación** de que la denuncia fue enviada.

### Reglas

- Solo se pueden denunciar **mensajes de otra persona**; los propios no.
- Se pueden denunciar **mensajes de texto y encuestas**. Al denunciar una encuesta, la administración ve la pregunta concreta.
- **Una persona puede denunciar un mismo mensaje una sola vez.** Si vuelve a intentarlo, la aplicación se lo indica.
- Se puede denunciar **aunque el autor edite o borre el mensaje después**: la administración conserva una copia del mensaje tal como estaba al momento de la denuncia.
- Los mensajes de sistema y los que ya no están disponibles no se pueden denunciar.
- Hay un límite de denuncias por persona y minuto para evitar abusos.

---

## 3. Administración de la plataforma

### Qué es

Es una cuenta especial, separada de las cuentas normales. Su función es **moderar y gestionar**, no conversar.

### Qué puede hacer el administrador

- **Ver la bandeja de denuncias** con todo lo necesario para decidir:
  - el mensaje denunciado (copia del momento de la denuncia),
  - el motivo y el detalle escrito por quien denunció,
  - quién denunció,
  - quién escribió el mensaje.
- **Descartar una denuncia** cuando considera que el mensaje no infringe las normas. La denuncia queda en el historial como «descartada».
- **Dar de baja la cuenta del autor** cuando considera que sí infringe. La denuncia queda resuelta como «cuenta dada de baja».
- **Consultar el historial** de denuncias ya resueltas, con la decisión tomada y la fecha.
- **Gestionar cuentas** desde la pestaña de usuarios:
  - buscar y filtrar cuentas,
  - **desactivar** una cuenta,
  - **reactivar** una cuenta desactivada,
  - **promover** una cuenta a administrador,
  - **retirar** el rol de administrador.
- **Ver las denuncias nuevas sin refrescar la página**: cuando llega una denuncia, la bandeja se actualiza sola y aparece un aviso.

### Reglas

- **La cuenta de administración no chatea.** No envía mensajes, no crea grupos ni conversaciones, no reacciona, no vota en encuestas y no solicita unirse a grupos. Cuando intenta entrar en las pantallas de chat, la aplicación la lleva a su centro de administración.
- **La baja de una cuenta es reversible.** Sirve para sancionar, no para borrar información:
  - la persona sancionada no puede iniciar sesión ni participar mientras esté de baja,
  - sus mensajes anteriores siguen visibles en las conversaciones,
  - el administrador puede reactivarla cuando lo considere.
- **El administrador no puede actuar sobre su propia cuenta** ni quitarse a sí mismo el rol.
- **Se puede actuar sobre cuentas de administración:** dar de baja a otro administrador no está permitido; promover y degradar sí, salvo que quede **un único administrador** en la plataforma (el sistema impide dejar la plataforma sin administración).
- **La baja de una cuenta desde una denuncia y la baja manual** producen el mismo resultado.
- **Todas las decisiones quedan registradas** con quién las tomó y cuándo.
- **El administrador es visible para las cuentas normales** únicamente como autor o denunciante en una denuncia; no aparece en Descubrir, en recomendaciones ni en las búsquedas de personas.
- **Los administradores no reciben las denuncias por correo:** las ven en su centro de administración y reciben un aviso en la aplicación.

---

## 4. Grupos: gestión completa desde la aplicación

### Qué puede hacer cualquier integrante

- **Ver la lista de integrantes** del grupo desde la información del grupo, con la foto o las iniciales de cada persona y la insignia de quién es administrador.
- **Ver la descripción del grupo** y sus intereses.
- **Salir del grupo**, con una confirmación previa. Al salir, **conserva el historial visible** de la conversación.

### Qué puede hacer el administrador del grupo

- **Editar la información del grupo** sin necesidad de publicarlo:
  - el nombre,
  - la descripción,
  - los intereses (hasta 5).
- **Añadir integrantes** buscándolos por su alias, siempre que el grupo tenga espacio.
- **Expulsar a cualquier integrante**, con una confirmación previa.
- **Publicar el grupo en Descubrir** o **dejar de publicarlo**, de forma independiente de la edición de su información.

### Reglas

- **Al crear un grupo se eligen los integrantes y, si se quiere, sus intereses.**
- **Tamaño del grupo:** mínimo 3 integrantes contando a quien lo crea; máximo 10.
- **Un grupo no puede quedarse sin administrador mientras tenga integrantes.** Si el administrador sale, la administración pasa automáticamente al integrante activo con más antigüedad.
- **Si sale el último integrante**, el grupo se archiva y sus encuestas abiertas se cierran.
- **Al expulsar a alguien**, la persona deja de ver los mensajes posteriores, conserva lo que ya había visto y recibe un aviso de que fue retirada del grupo.
- **El historial se conserva:** ni al salir ni al ser expulsado se borra lo ya conversado.
- **Un mensaje del sistema avisa en el chat** cuando alguien entra, sale, es expulsado o el grupo cambia de nombre.
- **No se puede añadir dos veces a la misma persona** ni superar el máximo de integrantes.
- **Solo el administrador del grupo** puede editar la información, añadir, expulsar y publicar. Cualquier integrante puede ver la información y salir.

---

## 5. Perfil de la persona con la que conversas

### Qué cambió

Antes, al abrir un chat solo se veía el nombre. Ahora, desde **cualquier conversación privada**, se puede abrir el perfil completo de la otra persona.

### Qué se puede ver

- Nombre visible y alias.
- Foto de perfil, o sus iniciales si no tiene foto.
- Edad y género, si la persona los comparte.
- Sus intereses, siempre que tenga el perfil público.

### Reglas

- **Si la persona mantiene su perfil privado**, se ve su nombre y su alias, pero no su edad, su género ni sus intereses.
- **El perfil es de solo lectura:** desde ahí no se puede editar ni enviar mensajes.
- **La administración de la plataforma nunca aparece** en estos perfiles.
- **En grupos**, el nombre del grupo abre la información del grupo (integrantes, descripción e intereses), no un perfil de persona.

---

## 6. Intereses: ahora se ve cuál está elegido

### Qué cambió

Antes era difícil saber qué intereses estaban seleccionados. Ahora **un interés elegido se ve claramente distinto**: relleno de color, borde resaltado, un halo alrededor y un tamaño ligeramente mayor. Un interés no elegido se ve discreto.

### Dónde aplica

- Al **elegir intereses al registrarse**.
- En el **perfil propio**.
- En **Descubrir**.
- Al **crear o editar un grupo**.

### Reglas

- Se pueden elegir **hasta 5 intereses** en el perfil de una persona y en un grupo.
- El contador muestra cuántos van elegidos (por ejemplo, «3/5»).
- Un interés se quita volviendo a tocarlo.

---

## 7. Uso en celular, tablet y computadora

### Qué cambió

La aplicación ahora se adapta a pantallas pequeñas con un comportamiento parecido al de las aplicaciones de mensajería más conocidas.

### En celular y tablet

- Se ve **una sola cosa a la vez**: la lista de conversaciones o la conversación abierta.
- Un botón de volver regresa a la lista.
- La **información del chat se abre como un panel deslizante** que se cierra con una equis.
- El **perfil público ocupa toda la pantalla** y se cierra con su botón.
- Los botones son más grandes y cómodos de tocar.

### En computadora

- Se mantiene la vista de tres zonas: navegación, lista de conversaciones y chat.
- La información del chat se ve siempre a un lado.

### Reglas

- No hay funciones exclusivas de un tamaño de pantalla: **todo se puede hacer desde el celular**.
- La aplicación sigue siendo instalable como aplicación web en el celular.

---

## 8. Qué se puede hacer ahora (lista rápida)

### Personas usuarias

- Registrarse, iniciar sesión, recuperar la contraseña.
- Completar el perfil con foto, datos e intereses.
- Buscar personas y conversar en privado.
- Crear grupos, añadir integrantes y elegir intereses.
- Conversar en grupo, reaccionar, responder, editar y borrar mensajes.
- Crear encuestas y votar.
- Descubrir personas y grupos por intereses compartidos.
- Solicitar unirse a un grupo y ver el estado de la solicitud.
- Salir de un grupo conservando el historial.
- **Denunciar un mensaje inapropiado.**
- **Ver el perfil completo de la persona con la que se conversa.**

### Administradores de grupo

- Editar nombre, descripción e intereses del grupo.
- Añadir integrantes por alias.
- Expulsar integrantes.
- Publicar el grupo en Descubrir o dejar de publicarlo.
- Resolver solicitudes de unión.
- **Todo desde la propia aplicación**, sin necesidad de ayuda externa.

### Administración de la plataforma

- Revisar denuncias y decidir sobre cada una.
- Dar de baja y reactivar cuentas.
- Promover y degradar administradores.
- Consultar el historial de decisiones.
- Recibir denuncias y verlas en vivo en su bandeja.

---

## 9. Límites conocidos

Estas son las cosas que **todavía no** hacen parte de la aplicación, para evitar expectativas equivocadas:

- **No hay bloqueo entre personas.** Una persona no puede impedir que otra le escriba; para eso existe la denuncia.
- **No hay sanciones automáticas.** Cada denuncia la decide una persona con rol de administración.
- **No hay borrado definitivo de cuentas desde la administración.** La baja es reversible y conserva los mensajes.
- **El aviso de una nueva denuncia llega a la aplicación**, no por correo.
- **No hay notificaciones fuera de la aplicación** (por ejemplo, en el celular cuando está cerrada).
- **La administración de la plataforma no puede conversar**; si se necesita una cuenta para chatear, debe ser una cuenta normal.
- **Los grupos no tienen sub-administradores:** hay un administrador y el resto son integrantes.

---

## 10. Glosario breve

| Término | Significado |
|---|---|
| **Denuncia** | Aviso que una persona envía a la administración sobre un mensaje que le parece ofensivo. |
| **Descubrir** | Sección donde se encuentran personas y grupos con intereses en común. |
| **Interés** | Tema que describe a una persona o a un grupo (por ejemplo, música, programación, deporte). |
| **Grupo descubrible** | Grupo publicado para que otras personas lo encuentren en Descubrir. |
| **Administrador de grupo** | Integrante que gestiona el grupo: información, integrantes y publicación. |
| **Administración de la plataforma** | Cuenta especial que modera denuncias y gestiona cuentas; no conversa. |
| **Baja de cuenta** | Sanción reversible que impide usar la aplicación sin borrar lo ya escrito. |
| **Perfil público** | Perfil que muestra edad, género e intereses a otras personas. |
