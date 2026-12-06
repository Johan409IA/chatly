# Manual de Chatly

> **Aplicación:** Chatly  
> **Tipo:** aplicación web responsive de mensajería, instalable como PWA  
> **Idioma de la V1:** español  
> **Estado del documento:** manual funcional y técnico de referencia para exposición, usuarios y equipo técnico  
> **Fuentes base:** decisiones funcionales Q1–Q179, contratos de API, esquema de base de datos, matriz de autorización y eventos en tiempo real.

Este manual describe **qué hace Chatly**, **qué reglas aplica** y **cómo está organizada su base de datos**. No describe la estructura interna del código fuente ni la organización de archivos del proyecto.

---

## Tabla de contenido

1. [Visión general](#1-visión-general)
2. [Usuarios y acceso](#2-usuarios-y-acceso)
3. [Funcionalidades para usuarios](#3-funcionalidades-para-usuarios)
4. [Reglas de negocio](#4-reglas-de-negocio)
5. [Base de datos](#5-base-de-datos)
6. [Relaciones entre tablas](#6-relaciones-entre-tablas)
7. [Seguridad, autorización y privacidad en datos](#7-seguridad-autorización-y-privacidad-en-datos)
8. [Tiempo real y notificaciones](#8-tiempo-real-y-notificaciones)
9. [Alcance actual y limitaciones](#9-alcance-actual-y-limitaciones)

---

## 1. Visión general

Chatly es una aplicación de mensajería colaborativa. Permite a personas registradas comunicarse por chats privados y grupales, reaccionar y responder mensajes, crear encuestas para tomar decisiones y descubrir personas o grupos con intereses en común.

### Objetivo de la aplicación

- Facilitar la comunicación entre usuarios mediante conversaciones privadas y grupales.
- Permitir tomar decisiones dentro de un chat mediante encuestas.
- Ayudar a encontrar personas y grupos afines a partir de intereses compartidos.
- Mantener trazabilidad, privacidad y control de acceso sobre la información.

### Tipo de usuario

- **Usuario normal:** usa la aplicación para registrarse, completar su perfil, elegir intereses, descubrir personas/grupos, chatear, votar encuestas y recibir actualizaciones.
- **Administrador de grupo:** es el integrante con rol de administración dentro de un grupo. Puede gestionar integrantes, configuración del grupo, descubribilidad y solicitudes de unión.
- **Administrador de plataforma:** cuenta dedicada (solo se crea desde el seed) que **no chatea**. Recibe los reportes de mensajes, decide si el mensaje infringe las normas (los descarta o da de baja la cuenta del autor) y gestiona las cuentas de la plataforma desde el centro de administración (`/admin`): listar usuarios, desactivar/reactivar cuentas y promover/degradar administradores.
- **Persona técnica / evaluador:** necesita entender el modelo de datos, reglas, restricciones, relaciones, permisos y comportamiento del sistema.

---

## 2. Usuarios y acceso

### 2.1 Registro

Para crear una cuenta, el usuario proporciona:

| Dato | Regla |
|---|---|
| Correo electrónico | Obligatorio, formato válido, normalizado a minúsculas, único. |
| Contraseña | Mínimo 8 caracteres, con al menos una mayúscula, una minúscula y un carácter especial. El número es opcional. |
| Alias | Obligatorio, único, 3–20 caracteres, empieza por letra; solo letras minúsculas, números y `_` después de normalizar. |
| Nombre visible | Obligatorio, 2–60 caracteres, no único. |
| Fecha de nacimiento | Obligatoria. La edad se calcula a partir de la fecha; se permiten edades entre 18 y 120 años. |
| Género | Obligatorio. Valores permitidos: `femenino` o `masculino`. |
| Intereses | Opcional. Se pueden seleccionar entre 0 y 10 intereses del catálogo. |

El registro **no inicia sesión en el chat**. Después de registrarse, el usuario debe confirmar su correo.

### 2.2 Confirmación de correo

- La cuenta debe confirmar el correo antes de usar las funciones de chat y descubrimiento.
- Si el usuario intenta iniciar sesión sin confirmar, la aplicación responde con un error de verificación pendiente.
- Se puede reenviar el correo de verificación.
- La recuperación de contraseña también usa correo.

### 2.3 Inicio y cierre de sesión

- El inicio de sesión usa correo y contraseña.
- La sesión se maneja con cookies HttpOnly para la API y un token de acceso en memoria para funcionalidades de tiempo real.
- El cierre de sesión revoca la sesión y limpia las cookies.
- Al cerrar sesión, la aplicación debe limpiar la caché local de la cuenta.

### 2.4 Estados de acceso

| Estado | Qué puede hacer |
|---|---|
| Visitante | Ver pantallas públicas de acceso, registrarse, iniciar sesión, confirmar correo, recuperar contraseña. |
| Autenticado pero no verificado | Completar pasos de cuenta/perfil permitidos; no usar chats ni Descubrir. |
| Autenticado y verificado | Usar perfil, búsqueda, chats, grupos, encuestas, Descubrir y solicitudes. |
| Cuenta desactivada por moderación | Ninguno: el inicio de sesión y cualquier operación responden un error de cuenta desactivada. La baja es reversible por decisión del administrador de plataforma. |
| Administrador de plataforma | Solo moderación y gestión de cuentas (centro de administración). No envía mensajes ni participa en chats. |

---

## 3. Funcionalidades para usuarios

### 3.1 Perfil

Cada usuario tiene un perfil propio con:

- Nombre visible.
- Alias único.
- Correo electrónico.
- Fotografía de perfil o avatar por defecto.
- Fecha de nacimiento.
- Edad calculada.
- Género.
- Visibilidad pública.
- Intereses seleccionados.

#### Qué puede editar el usuario

- Nombre visible.
- Alias.
- Fecha de nacimiento.
- Género.
- Visibilidad pública.
- Intereses.
- Fotografía de perfil.

#### Reglas visibles del perfil

- El correo no se puede editar desde la pantalla de perfil.
- El alias solo puede cambiarse una vez cada 30 días.
- La edad se muestra en el perfil; la fecha de nacimiento exacta solo la ve el propio usuario.
- El usuario puede activar o desactivar la visibilidad pública de su perfil.

### 3.2 Fotografía de perfil

- Formatos permitidos: JPEG, PNG y WebP.
- Tamaño máximo: 2 MB.
- La foto se guarda en almacenamiento privado; la aplicación entrega acceso controlado.
- El usuario puede cambiar o quitar su foto.
- Al cambiar la foto, la referencia vigente del perfil apunta a la nueva imagen.

### 3.3 Intereses

Chatly usa un **catálogo predefinido** de intereses organizado por categorías.

- El usuario selecciona intereses concretos, no categorías completas.
- Puede elegir de 0 a 10 intereses.
- La selección es opcional en el registro y se puede modificar después desde el perfil.
- Los intereses sirven para recomendaciones de personas y grupos.

Ejemplos de categorías del catálogo: Tecnología, Negocios, Diseño, Entretenimiento y Deportes.

### 3.4 Búsqueda de usuarios

La búsqueda permite encontrar personas de dos formas:

| Tipo | Regla |
|---|---|
| Por alias | Búsqueda parcial, mínimo 2 caracteres, sin distinguir mayúsculas/minúsculas. |
| Por correo | Búsqueda exacta por correo normalizado. |

Reglas importantes:

- El correo nunca se muestra en resultados.
- El propio usuario no aparece en su búsqueda.
- La búsqueda directa puede encontrar usuarios aunque tengan visibilidad pública desactivada; en ese caso se mantienen datos básicos permitidos, pero no se exponen sus intereses.

### 3.5 Descubrir personas

La sección Descubrir muestra recomendaciones de personas con intereses en común.

#### Qué ve el usuario en una tarjeta

- Fotografía.
- Nombre visible.
- Intereses compartidos.
- Estado online cuando está disponible por presencia.

No se muestra el alias ni un contador tipo “comparten N intereses”.

#### Cómo funciona

- Solo aparecen usuarios autenticados/verificados con visibilidad pública activa.
- Debe existir al menos un interés compartido.
- Se excluyen personas con las que ya existe un chat privado.
- Compartir un grupo no impide que aparezcan como recomendación.
- El orden prioriza más intereses compartidos; los empates se ordenan de forma aleatoria estable durante la misma consulta/paginación.
- Se muestran 20 resultados por página y se puede cargar más.

#### Al tocar una persona

- Se abre o prepara un chat privado.
- Si no existía conversación persistida, esta se crea al enviar el primer mensaje.

### 3.6 Descubrir grupos

Los grupos pueden ser privados o descubribles.

#### Grupos privados

- Son el estado por defecto.
- No aparecen en Descubrir ni en búsqueda pública de grupos.

#### Grupos descubribles

Para que un grupo sea descubrible, el administrador debe configurar:

- Descripción: 10 a 300 caracteres.
- Intereses del grupo: 1 a 5 intereses del catálogo.
- Visibilidad descubrible activada.

#### Qué ve un usuario externo

- Nombre del grupo.
- Descripción.
- Intereses.
- Cantidad de integrantes.
- Plazas disponibles.
- Estado: completo o con cupo.
- Estado de su solicitud, si aplica.

No se muestra la lista de integrantes ni los mensajes.

#### Reglas de recomendación y búsqueda

- Recomendaciones automáticas: requieren al menos un interés compartido.
- Búsqueda manual por nombre: parcial, no exige intereses compartidos.
- No se recomiendan grupos donde el usuario ya es miembro o administrador.
- Un grupo completo puede aparecer, pero no acepta solicitudes.
- Si el grupo deja de ser descubrible, desaparece de Descubrir y sus solicitudes pendientes se rechazan automáticamente.

### 3.7 Solicitudes para unirse a un grupo

Un usuario verificado puede solicitar unirse a un grupo descubrible.

#### Reglas principales

- Solo puede existir **una solicitud pendiente global** por usuario en toda la aplicación.
- El usuario no puede cancelar una solicitud pendiente.
- La solicitud vence automáticamente a los 14 días si no se resuelve.
- Si el administrador rechaza manualmente, el usuario debe esperar 7 días para volver a solicitar ese mismo grupo.
- Los rechazos automáticos por grupo completo, grupo privado o incorporación a otro grupo no generan esa espera de 7 días.
- Aceptar una solicitud incorpora al usuario inmediatamente, si hay cupo.

#### Qué ve el administrador

Para cada solicitud pendiente:

- Fotografía.
- Nombre visible.
- Alias.
- Intereses compartidos con el grupo.
- Fecha de solicitud.

No ve el correo del solicitante.

#### Posibles resultados

| Estado | Significado |
|---|---|
| `pending` | La solicitud está pendiente. |
| `accepted` | Fue aceptada por el administrador o resuelta por incorporación directa al mismo grupo. |
| `rejected` | Fue rechazada manualmente o automáticamente por reglas del sistema. |
| `expired` | Venció tras 14 días sin resolución. |

### 3.8 Conversaciones

Chatly maneja dos tipos de conversación:

| Tipo | Descripción |
|---|---|
| `direct` | Chat privado entre dos usuarios. |
| `group` | Chat grupal con administración y reglas de membresía. |

#### Conversación privada

- Existe una sola conversación privada por pareja.
- Abrir una tarjeta en Descubrir puede preparar un chat temporal.
- La conversación privada persistente se crea al enviar el primer mensaje.
- Si ya existe, se reutiliza.

#### Conversación grupal

- Se crea con nombre y participantes; opcionalmente, intereses (0–5) que describen la temática del grupo.
- El creador es el administrador inicial.
- Mínimo al crear: 3 integrantes incluyendo al creador.
- Máximo: 10 integrantes incluyendo al creador.

#### Gestión del grupo (Iteración 11)

La información del grupo se abre desde el encabezado del chat (nombre del grupo) o desde el panel lateral de información:

- **Lista de integrantes** visible para todos, con foto o iniciales y la insignia «Admin».
- **Administrador del grupo:** puede editar nombre, descripción e intereses sin publicar el grupo, añadir integrantes por alias, expulsar a cualquier miembro (con confirmación) y publicar o dejar de publicar el grupo en Descubrir.
- **Cualquier integrante:** puede salir del grupo (con confirmación); conserva el historial visible.
- Al expulsar a alguien, la persona recibe el aviso de acceso revocado y deja de ver los mensajes posteriores.
- En móvil, el panel de información se abre como panel deslizante desde el encabezado del grupo.

### 3.9 Mensajes

#### Tipos de mensaje

| Tipo | Uso |
|---|---|
| `text` | Mensaje escrito por un usuario. |
| `system` | Evento automático del sistema, como creación, incorporación, salida, expulsión, cambio de administrador o cambio de nombre. |
| `poll` | Mensaje asociado a una encuesta. |

#### Capacidades

- Enviar mensajes de texto.
- Responder a un mensaje.
- Editar mensajes propios.
- Eliminar mensajes propios.
- Reaccionar con emojis permitidos.
- Ver historial con paginación.
- Ver confirmaciones de lectura.

#### Reglas de mensajes

- Longitud: 1 a 4.000 caracteres.
- Se permiten saltos de línea.
- La edición guarda historial en versiones de mensaje.
- El borrado es lógico: el contenido deja de mostrarse como mensaje normal.
- Los mensajes eliminados se muestran como eliminados, sin exponer el contenido anterior en la vista normal.
- Los mensajes se ordenan por fecha de creación e identificador.

### 3.10 Reacciones

- Un usuario puede tener una reacción vigente por mensaje.
- Cambiar la reacción reemplaza la anterior.
- Quitar la reacción elimina lógicamente la reacción vigente.
- Emojis permitidos:

```text
👍 ❤️ 😂 😮 😢 🙏 ✅
```

### 3.11 Lecturas y estado de mensajes

- La lectura se registra cuando la conversación está abierta y visible.
- Se guarda el último mensaje leído por periodo de membresía.
- Los contadores de no leídos consideran mensajes posteriores al último leído.
- Las confirmaciones de lectura consideran a los participantes elegibles según el periodo en que el mensaje fue enviado.
- Los mensajes de sistema también cuentan para lectura/no leídos.

### 3.12 Reportar un mensaje

Un usuario puede reportar el mensaje de **otra persona** cuando infringe las normas (insultos, amenazas, acoso u otro motivo).

#### Cómo funciona

1. En el chat, al pasar por un mensaje ajeno aparecen sus acciones; una de ellas es **Reportar** (banderita).
2. El usuario elige el motivo (Insulto, Amenaza, Acoso u Otro) y opcionalmente añade un detalle de hasta 500 caracteres.
3. La aplicación guarda una copia del mensaje tal como estaba al reportarse; el administrador juzga lo que se reportó aunque el autor lo edite o borre después.
4. Cada usuario puede reportar un mismo mensaje una sola vez.

#### Qué ocurre después

- El **administrador de plataforma** recibe un aviso en tiempo real con el reporte nuevo: el mensaje reportado, quién lo reportó y quién lo envió.
- El admin puede **descartar** el reporte (si el mensaje no infringe nada) o **dar de baja la cuenta** del autor.
- La baja de cuenta es lógica y reversible: la cuenta no puede iniciar sesión ni usar la aplicación, pero sus mensajes permanecen en los chats.
- El usuario no recibe respuesta directa del resultado: la decisión es interna de moderación.

### 3.13 Encuestas

Las encuestas se crean dentro de una conversación como mensajes de tipo encuesta.

#### Reglas

| Regla | Valor |
|---|---|
| Pregunta | 5 a 200 caracteres. |
| Opciones | 2 a 5. |
| Texto por opción | 1 a 80 caracteres. |
| Duplicados | No se permiten opciones duplicadas ignorando mayúsculas y espacios. |
| Voto | Un voto vigente por usuario y encuesta. |
| Cambio de voto | Permitido mientras la encuesta esté abierta. |
| Cierre | Definitivo. |

#### Permisos

- Creador: puede editar pregunta/opciones antes del primer voto; puede cerrar; puede eliminar solo si no tiene votos.
- Administrador activo: puede cerrar la encuesta si el creador ya no pertenece al grupo.
- Integrantes activos: pueden votar mientras la encuesta esté abierta.

#### Resultados

- Se muestran opciones, conteos y votantes.
- Los resultados se actualizan en tiempo real.

### 3.14 Notificaciones visuales

Chatly usa avisos visuales internos en la interfaz. No usa notificaciones push en esta V1.

Se notifican visualmente, entre otros casos:

- Nuevos mensajes y actividad de conversación.
- Nueva solicitud de unión para el administrador.
- Resolución o expiración de una solicitud para el solicitante.
- Reporte de mensaje nuevo para el administrador de plataforma.
- Cambios relevantes que la interfaz recibe por tiempo real.

### 3.15 Centro de administración

La cuenta de **administrador de plataforma** tiene una vista propia (`/admin`, entrada «Administración» en el carril de navegación) con dos pestañas:

- **Reportes:** bandeja de reportes pendientes con el mensaje reportado (con su contexto), el denunciante y el autor; botones «Descartar» y «Dar de baja la cuenta» con confirmación; historial de reportes resueltos.
- **Usuarios:** listado de cuentas con filtro por alias o nombre; acciones «Hacer admin» / «Quitar admin», «Dar de baja» y «Reactivar cuenta», todas con confirmación previa.

Reglas del administrador de plataforma:

- No puede chatear: su navegación no muestra Chats ni Descubrir y la API rechaza cualquier operación conversacional.
- No puede actuar sobre su propia cuenta ni sobre otras cuentas de administración (ni darlas de baja ni cambiarles el rol), salvo degradar a otro admin siempre que quede al menos uno.
- Toda acción de administración queda registrada en la auditoría.

### 3.16 Modo offline / PWA

La aplicación es instalable como PWA y tiene soporte offline limitado.

#### Disponible offline

- Consultar datos cacheados localmente.
- Ver conversaciones/mensajes cacheados según el alcance implementado.
- Encolar mensajes de texto para envío posterior.

#### No disponible offline

- Votar o cambiar voto.
- Reaccionar.
- Editar o eliminar mensajes.
- Crear grupos.
- Cambiar perfil, intereses o visibilidad.
- Buscar en Descubrir.
- Publicar/despublicar grupos.
- Enviar o resolver solicitudes de unión.

---

## 4. Reglas de negocio

### 4.1 Identidad y privacidad

- La identidad del actor siempre se obtiene de la sesión/JWT.
- El cliente no puede enviar un `user_id` para hacerse pasar por otro usuario.
- El correo no se expone en búsquedas ni perfiles públicos.
- Los recursos no visibles o inexistentes suelen responder como no encontrado para no revelar existencia.
- Los errores se devuelven en español, sin trazas internas.

### 4.2 Perfiles y visibilidad

- El nombre visible no es único; el alias sí.
- La edad se calcula desde la fecha de nacimiento.
- Fecha de nacimiento y género se muestran en el perfil, no en búsqueda ni en listados públicos.
- `is_public` controla recomendaciones de personas y visibilidad de intereses del perfil.
- Un perfil no público no aparece en recomendaciones, pero puede encontrarse por búsqueda directa.
- La visibilidad pública del perfil no cambia la visibilidad de los grupos que administra.

### 4.3 Intereses

- Catálogo administrado por la aplicación; los usuarios no crean intereses personalizados.
- Máximo 10 intereses por usuario.
- Máximo 5 intereses por grupo descubrible.
- Un usuario sin intereses no recibe recomendaciones automáticas, pero puede usar búsqueda manual de grupos.

### 4.4 Grupos y membresías

- Grupo: mínimo 3 integrantes al crear, máximo 10.
- Solo el administrador activo puede cambiar nombre, descubrir/despublicar grupo, administrar solicitudes y gestionar miembros.
- La membresía se maneja por periodos históricos.
- Un usuario que sale puede conservar historial en modo solo lectura.
- Un antiguo integrante solo ve mensajes de los periodos en los que perteneció.
- Si un usuario vuelve a un grupo, recupera sus periodos anteriores y el nuevo, pero no los mensajes del intervalo en que estuvo fuera.
- Si sale el último integrante, el grupo se archiva y se cierran encuestas abiertas.

### 4.5 Descubrimiento y solicitudes

- Solo usuarios autenticados y verificados acceden a Descubrir.
- Los grupos descubiertos siguen siendo conversaciones de tipo grupo; no existe una entidad separada de comunidad.
- Una sola solicitud pendiente global por usuario.
- Solicitud pendiente: vence en 14 días.
- Rechazo manual del mismo grupo: espera de 7 días.
- Rechazo automático: sin espera de 7 días.
- Aceptar solicitud con grupo completo: no se incorpora; la solicitud se rechaza por `group_full`.
- No existe historial de “Mis solicitudes”.
- No hay amistades, seguidores, bloqueo, reportes ni moderación avanzada en V1.

### 4.6 Mensajes y encuestas

- Solo miembros activos pueden enviar mensajes, reaccionar o votar.
- Solo el autor activo puede editar/eliminar su mensaje.
- Los borrados son lógicos.
- La edición conserva versiones anteriores.
- Encuesta cerrada no acepta votos.
- Encuesta con votos no se elimina.
- Encuesta bloqueada: no se editan opciones después del primer voto.

### 4.7 Auditoría

Se registran acciones importantes para trazabilidad. Entre ellas:

- Cambios de perfil y visibilidad.
- Cambios de intereses.
- Publicación/despublicación y cambios de grupos descubribles.
- Creación y resolución de solicitudes de unión.
- Operaciones relevantes de mensajes y encuestas, según el modelo definido.

No se auditan eventos efímeros como presencia o “escribiendo...”.

---

## 5. Base de datos

La base de datos está en **PostgreSQL (Supabase)**. El esquema de negocio usa tablas en español y columnas en español. La aplicación aplica reglas en servicios y también usa Row Level Security (RLS), restricciones, índices y funciones de apoyo en PostgreSQL.

### 5.1 Convenciones generales

| Convención | Detalle |
|---|---|
| Identificadores | UUID en tablas de negocio; `bigint identity` en auditoría. |
| Fechas | `timestamptz`, siempre en UTC. |
| Texto | `text` con restricciones de longitud cuando aplica. |
| Estados/catálogos | `text` + `CHECK`, en lugar de enums rígidos. |
| Borrado lógico | Campos como `eliminado_en` o estados de resolución/cierre. |
| Normalización | Alias y correos se normalizan a minúsculas. |
| Acceso | La app usa un rol de base de datos sin `BYPASSRLS`. |

### 5.2 Diagrama ER

```mermaid
erDiagram
    AUTH_USERS ||--|| PERFILES : "id"
    PERFILES ||--|| CONTACTOS_USUARIO : "usuario_id"
    PERFILES ||--o{ CONVERSACIONES : "creado_por"
    PERFILES ||--o{ MIEMBROS_CONVERSACION : "usuario_id"
    CONVERSACIONES ||--o{ MIEMBROS_CONVERSACION : "conversacion_id"
    CONVERSACIONES ||--o{ PREFERENCIAS_CONVERSACION : "conversacion_id"
    PERFILES ||--o{ PREFERENCIAS_CONVERSACION : "usuario_id"
    CONVERSACIONES ||--o{ MENSAJES : "conversacion_id"
    PERFILES ||--o{ MENSAJES : "autor_id"
    MENSAJES ||--o{ MENSAJES : "respuesta_a"
    MENSAJES ||--o{ VERSIONES_MENSAJE : "mensaje_id"
    MENSAJES ||--o{ REACCIONES_MENSAJE : "mensaje_id"
    MENSAJES ||--|| ENCUESTAS : "mensaje_id"
    ENCUESTAS ||--o{ OPCIONES_ENCUESTA : "encuesta_id"
    ENCUESTAS ||--o{ VOTOS_ENCUESTA : "encuesta_id"
    OPCIONES_ENCUESTA ||--o{ VOTOS_ENCUESTA : "opcion_id"
    PERFILES ||--o{ VOTOS_ENCUESTA : "usuario_id"
    PERFILES ||--o{ REGISTROS_AUDITORIA : "actor_id"
    CATEGORIAS_INTERES ||--o{ INTERESES : "categoria_id"
    PERFILES ||--o{ INTERESES_USUARIO : "usuario_id"
    INTERESES ||--o{ INTERESES_USUARIO : "interes_id"
    CONVERSACIONES ||--o{ INTERESES_CONVERSACION : "conversacion_id"
    INTERESES ||--o{ INTERESES_CONVERSACION : "interes_id"
    PERFILES ||--o{ SOLICITUDES_UNION : "solicitante_id"
    CONVERSACIONES ||--o{ SOLICITUDES_UNION : "conversacion_id"
```

> Nota: `AUTH_USERS` es la tabla de autenticación gestionada por Supabase Auth. Chatly no la redefine; la usa como referencia de identidad.

### 5.3 Tablas principales

#### 5.3.1 `perfiles`

Perfil de usuario visible/gestionado por la aplicación.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK, FK a `auth.users(id)` | Identidad del usuario. |
| `alias` | `text` | Alias único, normalizado en minúsculas. |
| `nombre_visible` | `text` | Nombre mostrado. |
| `ruta_avatar` | `text` | Ruta del avatar vigente en Storage. |
| `fecha_nacimiento` | `date` | Fecha de nacimiento. |
| `genero` | `text` | `femenino` o `masculino`. |
| `rol` | `text` | Rol de plataforma: `user` (por defecto) o `admin` (administrador de plataforma, solo moderación). Distinto del rol de grupo de `miembros_conversacion.rol`. |
| `visibilidad_publica` | `boolean` | Controla recomendaciones y visibilidad de intereses. |
| `alias_cambiado_en` | `timestamptz` | Último cambio de alias. |
| `correo_verificado_en` | `timestamptz` | Espejo de verificación de correo. |
| `eliminado_en` | `timestamptz` | Borrado lógico. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Última actualización. |

Reglas relevantes:
- Alias: 3–20, formato válido, único.
- Nombre visible: 2–60.
- Edad: 18–120, validada por regla de negocio/trigger.
- `visibilidad_publica` por defecto `true`.

#### 5.3.2 `contactos_usuario`

Almacena el correo normalizado separado del perfil público.

| Campo | Tipo | Descripción |
|---|---|---|
| `usuario_id` | `uuid` PK, FK a `perfiles(id)` | Usuario dueño del contacto. |
| `correo_normalizado` | `text` único | Correo en minúsculas. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Reglas relevantes:
- No es legible directamente por el cliente.
- Permite búsqueda exacta por correo sin exponer el correo en resultados.

#### 5.3.3 `conversaciones`

Representa chats privados y grupales.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `tipo` | `text` | `direct` o `group`. |
| `nombre` | `text` | Nombre del grupo; nulo en directas. |
| `creado_por` | `uuid` FK | Usuario creador. |
| `administrador_id` | `uuid` FK | Administrador actual del grupo. |
| `usuario_directo_menor` | `uuid` FK | Usuario menor de la pareja directa. |
| `usuario_directo_mayor` | `uuid` FK | Usuario mayor de la pareja directa. |
| `archivada` | `boolean` | Archivo definitivo. |
| `archivada_en` | `timestamptz` | Fecha de archivo. |
| `ultimo_mensaje_en` | `timestamptz` | Actividad reciente. |
| `descripcion` | `text` | Descripción pública del grupo descubrible. |
| `es_descubrible` | `boolean` | Si el grupo aparece en Descubrir. |
| `eliminado_en` | `timestamptz` | Borrado lógico administrativo. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Reglas relevantes:
- Directa: pareja única ordenada, sin nombre.
- Grupo: nombre 3–40.
- Grupo descubrible: solo si es `group`, con descripción 10–300 e intereses 1–5.
- `ultimo_mensaje_en` se usa para ordenar conversaciones por actividad.

#### 5.3.4 `miembros_conversacion`

Guarda los periodos de pertenencia a una conversación.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador del periodo. |
| `conversacion_id` | `uuid` FK | Conversación. |
| `usuario_id` | `uuid` FK | Usuario miembro. |
| `rol` | `text` | `admin` o `member`. |
| `estado` | `text` | `active`, `left`, `removed`. |
| `unido_en` | `timestamptz` | Inicio del periodo. |
| `salido_en` | `timestamptz` | Fin del periodo. |
| `agregado_por` | `uuid` FK | Quién agregó. |
| `retirado_por` | `uuid` FK | Quién retiró. |
| `ultimo_mensaje_leido_id` | `uuid` FK | Último mensaje leído. |
| `ultimo_leido_en` | `timestamptz` | Fecha del último leído. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Reglas relevantes:
- Una sola membresía activa por usuario y conversación.
- Un solo administrador activo por grupo.
- Reincorporarse crea un nuevo periodo.
- El historial visible depende de los periodos del usuario.

#### 5.3.5 `preferencias_conversacion`

Preferencias individuales por conversación.

| Campo | Tipo | Descripción |
|---|---|---|
| `conversacion_id` | `uuid` PK/FK | Conversación. |
| `usuario_id` | `uuid` PK/FK | Usuario. |
| `oculta` | `boolean` | Si la conversación está oculta para ese usuario. |
| `ocultada_en` | `timestamptz` | Fecha de ocultación. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

#### 5.3.6 `mensajes`

Mensajes de las conversaciones.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `conversacion_id` | `uuid` FK | Conversación. |
| `autor_id` | `uuid` FK | Autor; nulo en sistema. |
| `tipo` | `text` | `text`, `system`, `poll`. |
| `contenido` | `text` | Contenido del mensaje de texto. |
| `evento_sistema` | `text` | Tipo de evento de sistema. |
| `datos_evento` | `jsonb` | Datos del evento. |
| `mensaje_respuesta_id` | `uuid` FK | Mensaje respondido. |
| `id_mensaje_cliente` | `uuid` | Idempotencia offline. |
| `editado_en` | `timestamptz` | Fecha de edición. |
| `conteo_ediciones` | `integer` | Número de ediciones. |
| `eliminado_en` | `timestamptz` | Borrado lógico. |
| `eliminado_por` | `uuid` FK | Quién eliminó. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Reglas relevantes:
- Texto: 1–4000 caracteres.
- Respuesta solo a mensajes de la misma conversación.
- `id_mensaje_cliente` evita duplicados por reintento.
- Borrado lógico preserva la existencia del mensaje.

#### 5.3.7 `versiones_mensaje`

Historial de ediciones.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `mensaje_id` | `uuid` FK | Mensaje editado. |
| `contenido` | `text` | Contenido anterior. |
| `editado_por` | `uuid` FK | Autor de la edición. |
| `creado_en` | `timestamptz` | Fecha de registro. |

#### 5.3.8 `reacciones_mensaje`

Reacciones de usuarios a mensajes.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `mensaje_id` | `uuid` FK | Mensaje. |
| `usuario_id` | `uuid` FK | Usuario que reacciona. |
| `emoji` | `text` | Emoji permitido. |
| `eliminado_en` | `timestamptz` | Borrado lógico de reacción. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Regla clave:
- Solo una reacción vigente por usuario y mensaje.

#### 5.3.9 `encuestas`

Encuesta asociada a un mensaje tipo `poll`.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `mensaje_id` | `uuid` único FK | Mensaje de encuesta. |
| `conversacion_id` | `uuid` FK | Conversación. |
| `creada_por` | `uuid` FK | Creador. |
| `pregunta` | `text` | Pregunta. |
| `estado` | `text` | `open` o `closed`. |
| `cerrada_en` | `timestamptz` | Cierre. |
| `cerrada_por` | `uuid` FK | Quién cerró. |
| `eliminado_en` | `timestamptz` | Borrado lógico. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

#### 5.3.10 `opciones_encuesta`

Opciones de una encuesta.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `encuesta_id` | `uuid` FK | Encuesta. |
| `texto` | `text` | Texto de opción. |
| `posicion` | `smallint` | Orden 1–5. |
| `creado_en` | `timestamptz` | Creación. |

Reglas:
- Entre 2 y 5 opciones.
- Sin duplicados por texto normalizado.
- Posición única por encuesta.

#### 5.3.11 `votos_encuesta`

Votos emitidos.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `encuesta_id` | `uuid` FK | Encuesta. |
| `opcion_id` | `uuid` FK | Opción elegida. |
| `usuario_id` | `uuid` FK | Usuario votante. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

Reglas:
- Un voto vigente por usuario y encuesta.
- La opción debe pertenecer a la misma encuesta.
- Cambiar voto actualiza la fila.

#### 5.3.12 `registros_auditoria`

Registro de acciones relevantes.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `bigint identity` PK | Identificador. |
| `actor_id` | `uuid` | Quién realizó la acción. |
| `accion` | `text` | Acción realizada. |
| `tipo_entidad` | `text` | Tipo de entidad afectada. |
| `entidad_id` | `uuid` | ID de entidad. |
| `conversacion_id` | `uuid` | Conversación relacionada, si aplica. |
| `valores_anteriores` | `jsonb` | Estado anterior. |
| `valores_nuevos` | `jsonb` | Estado nuevo. |
| `creado_en` | `timestamptz` | Fecha del registro. |

Reglas:
- Solo inserción para la aplicación.
- No tiene claves foráneas para no bloquear la trazabilidad.
- No expone datos a usuarios finales.

### 5.4 Tablas sociales

#### 5.4.1 `categorias_interes`

Categorías del catálogo.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `nombre` | `text` | Nombre de categoría. |
| `orden` | `integer` | Orden visual. |
| `activa` | `boolean` | Si está disponible. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

#### 5.4.2 `intereses`

Intereses concretos dentro de una categoría.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `categoria_id` | `uuid` FK | Categoría. |
| `nombre` | `text` | Nombre del interés. |
| `activo` | `boolean` | Si está disponible. |
| `creado_en` | `timestamptz` | Creación. |
| `actualizado_en` | `timestamptz` | Actualización. |

#### 5.4.3 `intereses_usuario`

Relación usuario-interés.

| Campo | Tipo | Descripción |
|---|---|---|
| `usuario_id` | `uuid` PK/FK | Usuario. |
| `interes_id` | `uuid` PK/FK | Interés. |
| `creado_en` | `timestamptz` | Fecha de asociación. |

Reglas:
- Máximo 10 intereses por usuario, validado por servicio/transacción.
- Solo intereses activos del catálogo.

#### 5.4.4 `intereses_conversacion`

Relación grupo-interés para descubrimiento.

| Campo | Tipo | Descripción |
|---|---|---|
| `conversacion_id` | `uuid` PK/FK | Grupo. |
| `interes_id` | `uuid` PK/FK | Interés. |
| `creado_en` | `timestamptz` | Fecha de asociación. |

Reglas:
- Solo aplica a grupos.
- Entre 1 y 5 intereses cuando el grupo es descubrible.

#### 5.4.5 `solicitudes_union`

Solicitudes para unirse a un grupo descubrible.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador. |
| `conversacion_id` | `uuid` FK | Grupo destino. |
| `tipo` | `text` | Constante `group`. |
| `solicitante_id` | `uuid` FK | Usuario solicitante. |
| `estado` | `text` | `pending`, `accepted`, `rejected`, `expired`. |
| `motivo_resolucion` | `text` | Motivo de resolución. |
| `creada_en` | `timestamptz` | Creación. |
| `vence_en` | `timestamptz` | Vencimiento; por defecto 14 días. |
| `resuelta_en` | `timestamptz` | Resolución. |
| `resuelta_por` | `uuid` FK | Actor que resolvió, si aplica. |
| `actualizado_en` | `timestamptz` | Actualización. |

Motivos de resolución:

| Motivo | Uso |
|---|---|
| `accepted_by_admin` | Aceptada por administrador. |
| `direct_add_same_group` | El administrador agregó al solicitante al mismo grupo. |
| `rejected_by_admin` | Rechazo manual. |
| `group_private` | El grupo dejó de ser descubrible. |
| `group_full` | No había cupo. |
| `joined_other_group` | El usuario se unió a otro grupo y tenía pendiente global. |
| `expired` | Venció por tiempo. |

Restricciones clave:
- Máximo una solicitud pendiente global por usuario.
- Solo solicitudes a grupos.
- El estado y el motivo deben ser coherentes.
- Las solicitudes pendientes vencen a los 14 días.

#### 5.4.6 `reportes_mensaje`

Reportes de mensajes para moderación (Iteración 10). El reporte guarda una instantánea del mensaje reportado.

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `uuid` PK | Identificador del reporte. |
| `mensaje_id` | `uuid` FK a `mensajes(id)`, on delete cascade | Mensaje reportado. |
| `conversacion_id` | `uuid` FK a `conversaciones(id)` | Chat donde ocurrió. |
| `reportado_por` | `uuid` FK a `perfiles(id)` | Denunciante. |
| `autor_mensaje_id` | `uuid` FK a `perfiles(id)` | Autor del mensaje (posible sancionado). |
| `tipo_mensaje` | `text` | `text` o `poll` (instantánea). |
| `contenido_mensaje` | `text` | Contenido del mensaje al momento del reporte (1–4.000). |
| `motivo` | `text` | `insulto`, `amenaza`, `acoso` u `otro`. |
| `detalle` | `text` | Detalle opcional del denunciante (≤ 500). |
| `estado` | `text` | `pending` o `resolved`. |
| `resuelto_por` | `uuid` FK | Admin que resolvió. |
| `resuelto_en` | `timestamptz` | Fecha de resolución. |
| `accion_tomada` | `text` | `none` (descartado) o `account_deleted` (baja del autor). |
| `notas_admin` | `text` | Notas internas del admin (≤ 500). |
| `creado_en` / `actualizado_en` | `timestamptz` | Timestamps. |

Restricciones clave:
- Un reporte por usuario y mensaje (índice único).
- Sin `DELETE`: el historial de moderación permanece.
- RLS: insertar solo el propio reporte; leer el propio o todo si es admin de plataforma; actualizar solo el admin (USING + WITH CHECK).
- El trigger `trg_reportes_notificar_creacion` avisa a todos los admins activos por Realtime (`moderation.report_created`).

---

## 6. Relaciones entre tablas

### 6.1 Relaciones principales

| Relación | Cardinalidad | Explicación |
|---|---|---|
| `auth.users` → `perfiles` | 1 a 1 | Cada usuario autenticado tiene un perfil. |
| `perfiles` → `contactos_usuario` | 1 a 1 | Correo normalizado separado del perfil público. |
| `perfiles` → `conversaciones` | 1 a N | Un usuario puede crear varias conversaciones. |
| `conversaciones` → `miembros_conversacion` | 1 a N | Una conversación tiene varios periodos de membresía. |
| `perfiles` → `miembros_conversacion` | 1 a N | Un usuario puede tener varios periodos en conversaciones. |
| `conversaciones` → `mensajes` | 1 a N | Una conversación contiene mensajes. |
| `perfiles` → `mensajes` | 1 a N | Un usuario puede ser autor de mensajes. |
| `mensajes` → `mensajes` | 1 a N | Un mensaje puede ser respondido por otros. |
| `mensajes` → `versiones_mensaje` | 1 a N | Un mensaje editado conserva versiones anteriores. |
| `mensajes` → `reacciones_mensaje` | 1 a N | Un mensaje puede recibir reacciones. |
| `mensajes` → `encuestas` | 1 a 0..1 | Un mensaje tipo poll puede tener una encuesta. |
| `encuestas` → `opciones_encuesta` | 1 a N | Una encuesta tiene 2 a 5 opciones. |
| `encuestas` → `votos_encuesta` | 1 a N | Una encuesta recibe votos. |
| `opciones_encuesta` → `votos_encuesta` | 1 a N | Cada voto apunta a una opción. |
| `perfiles` → `votos_encuesta` | 1 a N | Un usuario puede votar en distintas encuestas. |
| `categorias_interes` → `intereses` | 1 a N | Una categoría agrupa intereses. |
| `perfiles` ↔ `intereses` | N a N | Resuelta por `intereses_usuario`. |
| `conversaciones` ↔ `intereses` | N a N | Resuelta por `intereses_conversacion`, solo grupos. |
| `perfiles` → `solicitudes_union` | 1 a N | Un usuario puede generar solicitudes a lo largo del tiempo. |
| `conversaciones` → `solicitudes_union` | 1 a N | Un grupo puede recibir solicitudes. |
| `perfiles` → `registros_auditoria` | 1 a N lógica | Un actor puede generar eventos de auditoría; no hay FK rígida. |

### 6.2 Relaciones importantes para reglas de negocio

- **Historial por periodos:** `miembros_conversacion` permite saber cuándo un usuario podía ver mensajes.
- **Unicidad de chat directo:** la pareja directa se guarda ordenada en `conversaciones`.
- **Encuesta atada a mensaje:** `encuestas.mensaje_id` es único y debe pertenecer a la misma conversación.
- **Voto válido:** `votos_encuesta` tiene una FK compuesta a la opción dentro de la misma encuesta.
- **Solicitud solo a grupo:** `solicitudes_union` usa una restricción que impide aplicarla a conversaciones directas.
- **Intereses compartidos:** se calculan cruzando `intereses_usuario` e `intereses_conversacion` o entre usuarios.

---

## 7. Seguridad, autorización y privacidad en datos

### 7.1 Capas de control

Chatly aplica varias capas:

1. **Validación de entrada:** formatos, tamaños, rangos y estados válidos.
2. **Servicios de dominio:** verifican reglas de negocio antes de modificar datos.
3. **RLS en PostgreSQL:** limita filas visibles/modificables según actor.
4. **Grants mínimos:** el rol de aplicación solo recibe permisos necesarios.
5. **Auditoría:** registra cambios relevantes.

### 7.2 Principios

- La identidad del usuario se deriva del token/sesión, no del cuerpo enviado por el cliente.
- Un usuario no verificado no accede a chat ni Descubrir.
- Los datos sensibles no se exponen en perfiles públicos.
- Las tablas sociales y de contacto no se exponen directamente al navegador.
- La auditoría no se puede modificar ni borrar desde la aplicación.

### 7.3 Acceso por tipo de tabla

| Tabla / grupo | Acceso esperado |
|---|---|
| `perfiles` | Backend; el usuario recibe su perfil o vistas públicas filtradas por API. |
| `contactos_usuario` | Solo backend; nunca lectura directa del cliente. |
| `conversaciones`, `miembros_conversacion`, `mensajes` | Acceso controlado por membresía, periodo y RLS. |
| `reacciones_mensaje`, `encuestas`, `opciones_encuesta`, `votos_encuesta` | Acceso controlado por membresía y reglas de encuesta. |
| `categorias_interes`, `intereses` | Lectura por API; catálogo administrado por la aplicación. |
| `intereses_usuario`, `intereses_conversacion` | Backend; expuestos por API según visibilidad/reglas. |
| `solicitudes_union` | Backend; visible solo al solicitante o administrador según el caso. |
| `registros_auditoria` | Solo inserción por backend; sin lectura/edición para usuarios finales. |

### 7.4 Privacidad en Descubrir

- El perfil público no expone correo ni fecha de nacimiento.
- Los intereses de un perfil solo se muestran públicamente si la visibilidad pública está activa.
- La búsqueda directa puede localizar a un usuario con visibilidad desactivada, pero sin exponer sus intereses.
- Los grupos descubribles no exponen integrantes ni mensajes.
- El administrador de un grupo solo ve los intereses compartidos del solicitante que son relevantes para la solicitud.

---

## 8. Tiempo real y notificaciones

Chatly usa Supabase Realtime para distribuir cambios sin recargar la aplicación.

### 8.1 Canales

| Canal | Uso |
|---|---|
| `conversation:<uuid>` | Cambios de conversación/mensajes y evento `typing`. |
| `presence:user:<uuid>` | Presencia online por usuario. |
| `notifications:user:<uuid>` | Notificaciones privadas de solicitudes y revocación de acceso. |
| `discover:global` | Invalidaciones mínimas para Descubrir. |

### 8.2 Reglas de tiempo real

- El cliente no trata el payload recibido como fuente autoritativa para datos sensibles.
- Los cambios persistidos se releen por backend antes de actualizar el estado.
- `typing` y presencia son efímeros.
- Las notificaciones sociales son avisos visuales; el estado definitivo está en base de datos.
- Si se pierde un evento por desconexión, la interfaz debe recuperar el estado consultando la API.

### 8.3 Eventos sociales

| Evento | Destinatario | Efecto |
|---|---|---|
| `join_request.created` | Administrador del grupo | Aviso de nueva solicitud. |
| `join_request.resolved` | Solicitante | Aviso de aceptación, rechazo o expiración. |
| `conversation.access_revoked` | Usuario expulsado | Cerrar suscripción y limpiar acceso no autorizado. |
| `discover.person_hidden` | Usuarios en Descubrir | Retirar tarjeta de persona. |
| `discover.group_unpublished` | Usuarios en Descubrir | Retirar grupo o invalidar detalle público. |

---

## 9. Alcance actual y limitaciones

### 9.1 Incluido en la V1

- Registro, confirmación de correo, login y recuperación.
- Perfil, avatar, alias, intereses y visibilidad.
- Búsqueda de usuarios.
- Descubrir personas y grupos.
- Solicitudes de unión a grupos.
- Chats privados y grupales.
- Mensajes, respuestas, edición, borrado lógico y reacciones.
- Encuestas con votos y resultados.
- Tiempo real para chat y avisos sociales.
- PWA con soporte offline limitado.

### 9.2 Fuera de alcance

- Aplicaciones móviles nativas.
- Llamadas o videollamadas.
- Adjuntos en conversaciones.
- Notificaciones push.
- Encuestas anónimas.
- Bots.
- Invitaciones por enlace.
- Última conexión visible.
- Amistades, seguidores o solicitudes de contacto.
- Bloqueo, reportes o moderación avanzada.
- Panel de auditoría para usuarios finales.
- Eliminación de cuentas.

### 9.3 Observaciones para exposición

- Chatly prioriza reglas claras de negocio, trazabilidad y privacidad sobre funciones sociales complejas.
- El diseño social se apoya en conversaciones y membresías existentes, no en un sistema paralelo de comunidades/amistades.
- La base de datos está pensada para soportar historial, permisos por periodo, solicitudes con estados y auditoría.
- La seguridad no depende solo del frontend: se refuerza en backend, RLS y restricciones de base de datos.
