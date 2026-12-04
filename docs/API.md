# NexoVolt API — Referencia para el frontend

## Información general

| Campo | Valor |
|---|---|
| URL base | `/api/` |
| Formato | JSON |
| Autenticación | Sesión por cookie de Django (`sessionid`) y token CSRF (RF25, RF26) |
| Roles disponibles | `ANALISTA_CARTERA`, `ADMINISTRADOR` |

## Autenticación

La sesión viaja en la cookie `sessionid` (HttpOnly, `SameSite=Lax`, `Secure` fuera de desarrollo). No hay tokens ni cabeceras de autorización.

- **CSRF.** Todo `POST`, `PATCH`, `PUT` o `DELETE` debe enviar la cabecera `X-CSRFToken` con el valor de la cookie `csrftoken`, que entrega `GET /api/auth/csrf/`. Si falta o no coincide: `403` con `code: "csrf_failed"`.
- **Inactividad (RF26).** La sesión vence a los 10 minutos sin peticiones (`DJANGO_SESSION_MINUTES`). Cada petición la renueva. Al vencer, cualquier endpoint responde `401`.
- **Sin sesión.** `401` con `{"detail": "Tu sesión venció. Inicia sesión de nuevo.", "code": "not_authenticated"}`.
- **Roles (RF27).** Un rol sin permiso recibe `403` con `{"detail": "No tienes permiso para realizar esta acción.", "code": "permission_denied"}`.
- **Contraseña temporal.** Mientras `must_change_password` sea `true`, todo `/api/` fuera de `/api/auth/` y `/api/salud/` responde `403` con `code: "password_change_required"`.
- **Usuario desactivado.** Pierde la sesión abierta en la siguiente petición (`401`).
- **Contraseñas.** Se guardan con hash Argon2. Reglas: mínimo 8 caracteres, al menos una mayúscula y al menos un número; no puede ser una contraseña común ni parecerse al correo o al nombre.

El primer Administrador se crea con `python manage.py createsuperuser` (pide correo, nombre y contraseña).

## Formato de errores

Error simple (`code` es opcional e identifica el error de forma estable):

```json
{"detail": "Mensaje de error.", "code": "permission_denied"}
```

Error con lista (solo `/validar/`):

```json
{"detail": "El corte tiene errores correctivos que deben resolverse.", "errores": [{"regla": "SIN_IDENTIFICACION", "mensaje": "Falta el tipo o el número de identificación"}]}
```

Error de validación de campo (DRF estándar):

```json
{"campo": ["Este campo es requerido."]}
```

Una ruta que no existe responde `404` en JSON, también con `DJANGO_DEBUG=False`:

```json
{"detail": "Recurso no encontrado."}
```

## Pendiente / Provisional

- Las reglas de negocio sobre reemplazo de BORRADOR y conflictos de estado (`409`) están marcadas como **pendiente de decisión del equipo** en todos los endpoints de extracción.
- `ejecutada_por` (fila 42): el corte guarda en `NV_CORTE.USUARIO_ID` el usuario de la sesión y la API devuelve su nombre, tomado de `USUARIOS_USUARIO`. **Requiere aplicar antes `config/sql/09_fila42_nv_corte_usuario.sql`**, que quita la llave de `NV_CORTE` hacia la tabla anterior `NV_USUARIO` (como el 08 hizo con `NV_BITACORA`); sin él, generar un corte con sesión falla.
- No hay paginación automática en el listado de cortes (sin límite). El endpoint de deudores acepta `limite` y `desplazamiento` (defecto 20/0, máximo 100).

---

## Endpoints

### Utilidades

#### GET /api/salud/

Verifica disponibilidad del servidor. No requiere autenticación.

**Respuesta 200**

```json
{"estado": "ok"}
```

### Panel (RF38, RF39)

#### GET /api/panel/resumen/

Conserva las tarjetas del panel y agrega `avisos_pendientes`, `proximo_corte`,
`deudores_alto_riesgo` y `revision_juridica_pendiente`. Los avisos pendientes se cuentan con la
misma situación de `ciclo/cumplimiento.py` usada por la consulta y el archivo; un aviso enviado
fuera de plazo no se considera cumplido. `deudores_alto_riesgo` se calcula con el score vigente
sobre el último corte enviado; si faltan parámetros válidos, el endpoint responde `503`.
**Rol requerido**: `ANALISTA_CARTERA`.

#### GET /api/dashboard/

Calcula con SQL directo sobre Oracle los indicadores, cortes disponibles, distribución por estado y
edad de mora, evolución por corte y ranking de hasta ocho deudores. Acepta `desde` y `hasta`
(`AAAA-MM-DD`), `rango_mora` (`todas`, `al_dia`, `1-29`, `30-89`, `90-179`, `180-359`, `360+`) y
`orden` (`monto` o `dias`). Por defecto usa los últimos seis meses, todas las edades y orden por
monto. Los valores monetarios se entregan como enteros y las identificaciones del ranking van
enmascaradas.

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `400` con errores por campo si alguna fecha,
rango u orden no es válido, o si `desde` es posterior a `hasta`.

---

### Autenticación (RF25, RF26, RF29)

El objeto `user` es `{"id", "nombre", "email", "rol", "is_active", "last_login", "must_change_password"}`. `last_login` es fecha y hora ISO 8601 con zona, o `null`. `must_change_password` indica si el usuario debe cambiar su contraseña temporal antes de usar la API; el login siempre lo devuelve para que el frontend pueda redirigir al formulario de cambio.

#### GET /api/auth/csrf/

Entrega la cookie `csrftoken`. No requiere autenticación.

**Respuesta 204**: sin cuerpo.

#### POST /api/auth/login/

Abre la sesión. No requiere autenticación, pero sí la cabecera `X-CSRFToken`. El correo no distingue mayúsculas.

**Cuerpo**

```json
{"email": "jperez@example.com", "password": "..."}
```

**Respuesta 200**

```json
{
  "user": {
    "id": 2,
    "nombre": "Juan Pérez",
    "email": "jperez@example.com",
    "rol": "ANALISTA_CARTERA",
    "is_active": true,
    "last_login": "2026-10-12T21:00:00-05:00",
    "must_change_password": false
  }
}
```

**Errores**

- `400 Bad Request` — falta un campo o el correo no tiene formato válido (error por campo)
- `401 Unauthorized` — `{"detail": "Correo o contraseña incorrectos.", "code": "authentication_failed"}`; la respuesta es la misma si el correo no existe
- `403 Forbidden` — `{"detail": "Tu usuario está desactivado. Contacta al administrador.", "code": "user_inactive"}`, solo si la contraseña es correcta
- `403 Forbidden` — `code: "csrf_failed"`
- `429 Too Many Requests` — `{"detail": "Demasiados intentos. Intenta de nuevo en unos minutos.", "code": "throttled"}`; el límite es de 10 intentos por minuto por dirección IP y también por correo (`DJANGO_LOGIN_RATE`). Detrás de un proxy hay que definir `DJANGO_NUM_PROXIES` con el número de proxies delante del backend; con `0` se usa la IP de la conexión y se ignora `X-Forwarded-For`

#### POST /api/auth/logout/

Cierra la sesión y la elimina del servidor.

**Rol requerido**: cualquier usuario con sesión

**Cuerpo** (opcional)

```json
{"motivo": "inactividad"}
```

`motivo` puede ser `"inactividad"` o `"manual"`. Solo cambia el detalle de la auditoría: `"Cierre por inactividad"` o `"Cierre manual"`. Sin cuerpo, o con otro valor, queda como `"Cierre manual"`.

**Respuesta 204**: sin cuerpo.

**Errores**

- `401 Unauthorized` — sin sesión

#### GET /api/auth/me/

Devuelve el usuario de la sesión. También renueva la sesión.

**Rol requerido**: cualquier usuario con sesión

**Respuesta 200**: `{"user": {...}}`, igual que el login.

**Errores**

- `401 Unauthorized` — sin sesión o sesión vencida

#### POST /api/auth/password-reset/

Solicita un enlace de recuperación de contraseña. Responde **siempre 202 con el mismo cuerpo** (existe o no el correo) para no revelar qué correos están registrados. Si el correo existe y el usuario está activo, se genera un token de un solo uso (`uidb64.token`) y se envía por correo un enlace `{FRONTEND_URL}/restablecer?token=XXXX`. El token vence en 30 minutos (`PASSWORD_RESET_TIMEOUT = 1800`).

**Rol requerido**: ninguno (público)

**Límite de intentos**: 5 por hora por IP (`DJANGO_PASSWORD_RESET_RATE`)

**Cuerpo**

```json
{"email": "jperez@example.com"}
```

**Respuesta 202**

```json
{"detail": "Si el correo está registrado, recibirás un enlace."}
```

**Errores**

- `400 Bad Request` — `{"email": [...]}` — campo ausente o formato inválido
- `429 Too Many Requests` — límite de intentos superado

#### POST /api/auth/password-reset/confirm/

Restablece la contraseña usando el token del enlace. Al completarse pone `must_change_password = false`.

**Rol requerido**: ninguno (público)

**Límite de intentos**: 5 por hora por IP (`DJANGO_PASSWORD_RESET_RATE`)

**Cuerpo**

```json
{"token": "uidb64abc.tok-xyz", "new_password": "NuevaClaveSegura1"}
```

`new_password` debe cumplir las mismas reglas que `change-password`: mínimo 8 caracteres, al menos una mayúscula y al menos un número.

**Respuesta 204**: sin cuerpo.

**Errores**

- `400 Bad Request` — `{"token": ["El enlace no es válido o ya venció."]}` — token vencido, ya usado o malformado
- `400 Bad Request` — `{"new_password": [...]}` — contraseña inválida (un mensaje por regla incumplida)
- `429 Too Many Requests` — límite de intentos superado

#### POST /api/auth/change-password/

Cambia la contraseña propia y pone `must_change_password` en `false`. La sesión actual sigue abierta; las demás sesiones del usuario se cierran.

**Rol requerido**: cualquier usuario con sesión

**Cuerpo**

```json
{"current_password": "...", "new_password": "..."}
```

**Respuesta 204**: sin cuerpo.

**Errores**

- `400 Bad Request` — `{"current_password": ["La contraseña actual no es correcta."]}`
- `400 Bad Request` — `{"new_password": ["La contraseña debe tener al menos una mayúscula."]}` (un mensaje por cada regla incumplida; también si es igual a la actual)
- `401 Unauthorized` — sin sesión

---

### Gestión de usuarios (RF28)

Solo accesible para `ADMINISTRADOR`. Un `ANALISTA_CARTERA` recibe `403`. Un usuario con `must_change_password = true` recibe `403` con `code: "password_change_required"` antes de llegar a cualquier endpoint de esta sección.

El objeto `user` tiene los mismos campos que en autenticación: `{id, nombre, email, rol, is_active, last_login, must_change_password}`.

#### GET /api/users/

Lista todos los usuarios (activos e inactivos).

**Rol requerido**: `ADMINISTRADOR`

**Respuesta 200** — arreglo plano:

```json
[
  {
    "id": 1,
    "nombre": "Admin NexoVolt",
    "email": "admin@nexovolt.co",
    "rol": "ADMINISTRADOR",
    "is_active": true,
    "last_login": "2026-10-13T10:00:00-05:00",
    "must_change_password": false
  }
]
```

#### POST /api/users/

Crea un usuario. Genera una contraseña temporal aleatoria (12 caracteres, con mayúscula, minúscula, número y símbolo), la guarda con hash Argon2, marca `must_change_password = true` y la **envía por correo** al nuevo usuario. La contraseña nunca aparece en la respuesta ni en los logs.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo**

```json
{"nombre": "Carlos Ruiz", "email": "cruiz@nexovolt.co", "rol": "ANALISTA_CARTERA"}
```

`rol` debe ser `ANALISTA_CARTERA` o `ADMINISTRADOR`.

**Respuesta 201**

```json
{
  "user": {
    "id": 3,
    "nombre": "Carlos Ruiz",
    "email": "cruiz@nexovolt.co",
    "rol": "ANALISTA_CARTERA",
    "is_active": true,
    "last_login": null,
    "must_change_password": true
  },
  "temporary_password": null
}
```

**Errores**

- `400 Bad Request` — campos faltantes, formato de correo inválido, rol inválido (error por campo)
- `400 Bad Request` — `{"email": ["Ya existe un usuario con ese correo."]}` — correo duplicado
- `401 Unauthorized` — sin sesión
- `403 Forbidden` — rol insuficiente o contraseña temporal pendiente
- `502 Bad Gateway` — `{"detail": "No se pudo enviar el correo con la contraseña temporal. El usuario no fue creado."}` — el servidor de correo no respondió; la creación se revierte

#### GET /api/users/{id}/

Detalle de un usuario.

**Rol requerido**: `ADMINISTRADOR`

**Respuesta 200**: mismo objeto que un elemento del listado.

**Errores**

- `404 Not Found` — usuario no encontrado

#### PATCH /api/users/{id}/

Edita `nombre`, `email`, `rol` y/o `is_active`. Todos los campos son opcionales. Sirve para editar datos y para activar o desactivar; no hay DELETE.

Un administrador no puede desactivarse a sí mismo ni cambiar su propio rol a `ANALISTA_CARTERA`.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo** (todos los campos son opcionales)

```json
{"nombre": "Nuevo nombre", "email": "nuevo@nexovolt.co", "rol": "ADMINISTRADOR", "is_active": false}
```

**Respuesta 200**: objeto `user` directo (sin envoltura).

**Errores**

- `400 Bad Request` — `{"is_active": ["No puedes desactivar tu propio usuario."]}` — autodesactivación
- `400 Bad Request` — `{"rol": ["No puedes cambiar tu propio rol."]}` — cambio de rol propio
- `400 Bad Request` — `{"email": ["Ya existe un usuario con ese correo."]}` — correo duplicado
- `404 Not Found` — usuario no encontrado
- `401 Unauthorized` — sin sesión
- `403 Forbidden` — rol insuficiente o contraseña temporal pendiente

---

### Conceptos de energía

#### GET /api/conceptos/

Lista conceptos de energía. Filtro opcional: `?activo=true|false`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
[{"codigo": 1, "descripcion": "Energía activa", "activo": true, "observacion": null}]
```

`descripcion` devuelve `""` cuando el valor en la base de datos es `NULL`.

#### POST /api/conceptos/

Crea un concepto.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo**

```json
{"codigo": 1, "descripcion": "Energía activa", "activo": true, "observacion": "Opcional"}
```

`activo` es opcional (defecto `true`). `observacion` es opcional.

**Respuesta 201**

```json
{"codigo": 1, "descripcion": "Energía activa", "activo": true, "observacion": null}
```

**Errores**

- `400 Bad Request` — `descripcion` vacía o de solo espacios
- `409 Conflict` — el código ya existe

#### PATCH /api/conceptos/{codigo}/

Actualiza `descripcion`, `observacion` y/o `activo`. Todos los campos son opcionales.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo**

```json
{"descripcion": "Nuevo nombre", "activo": false, "observacion": "Nueva obs"}
```

**Respuesta 200**

```json
{"codigo": 1, "descripcion": "Nuevo nombre", "activo": false, "observacion": "Nueva obs"}
```

**Errores**

- `400 Bad Request` — `descripcion` vacía o de solo espacios (si se envía)
- `404 Not Found` — código no encontrado

---

### Grupos de conceptos de energía

#### GET /api/grupos-conceptos/

Lista todos los grupos con sus conceptos.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
[
  {
    "id": 1,
    "nombre": "Grupo A",
    "activo": true,
    "conceptos": [{"codigo": 30, "descripcion": "Energía activa"}],
    "creado": "2026-10-10"
  }
]
```

#### GET /api/grupos-conceptos/{id}/

Detalle de un grupo.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**: igual que un elemento del listado.

**Errores**

- `404 Not Found` — grupo no encontrado

#### POST /api/grupos-conceptos/

Crea un grupo.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo**

```json
{"nombre": "Grupo A", "conceptos": [30, 61]}
```

**Respuesta 201**: igual que GET detalle.

**Errores**

- `400 Bad Request` — concepto inexistente o sin `REPORTABLE='S'`
- `409 Conflict` — nombre de grupo duplicado

#### PATCH /api/grupos-conceptos/{id}/

Actualiza nombre, activo y/o lista de conceptos. `conceptos` reemplaza la lista completa.

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo** (todos los campos son opcionales)

```json
{"nombre": "Nuevo nombre", "activo": false, "conceptos": [30]}
```

**Respuesta 200**: igual que GET detalle.

**Errores**

- `400 Bad Request` — concepto inexistente o sin `REPORTABLE='S'`
- `404 Not Found` — grupo no encontrado
- `409 Conflict` — nombre de grupo duplicado

#### DELETE /api/grupos-conceptos/{id}/

Elimina el grupo.

**Rol requerido**: `ADMINISTRADOR`

**Respuesta 204**: sin cuerpo.

**Errores**

- `404 Not Found` — grupo no encontrado
- `409 Conflict` — hay un corte en BORRADOR que usa este grupo

---

### Datos de la entidad ante TransUnion (RF57)

Tipo de entidad (Tabla 29), código de entidad (Tabla 30) y código de sucursal. Se guardan en `NV_PARAMETRO` (`TIPO_ENTIDAD`, `CODIGO_ENTIDAD`, `CODIGO_SUCURSAL`). Mientras TransUnion no los asigne llevan el **marcador** del mismo largo del campo (`XXX`, `XXX`, `XXXXXX`) y los archivos salen no aptos para envío. Un valor guardado que no cumple el formato (por ejemplo `PENDIENTE` o `PEND`, de antes del script 10) se devuelve como marcador. El generador del archivo plano (RF20) lee estos datos con `parametros.servicios.datos_entidad()`.

#### GET /api/entidad/

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
{
  "tipo_entidad": "XXX",
  "codigo_entidad": "XXX",
  "codigo_sucursal": "XXXXXX",
  "con_marcador": true,
  "prefijo_archivo": "SSRXXXXXX",
  "actualizado_por": null,
  "fecha_actualizacion": null
}
```

`actualizado_por` y `fecha_actualizacion` salen del último evento `ENTIDAD_ACTUALIZADA` de la bitácora (`NV_PARAMETRO` no guarda el usuario); son `null` si nunca se ha guardado.

#### PUT /api/entidad/

Reemplaza los tres datos. Para «volver al relleno» se envían los tres marcadores. Cada valor con marcador queda con `CONFIRMADO = 'N'`; los asignados, con `'S'`. Queda en la bitácora («Datos de la entidad actualizados», módulo Parametrización).

**Rol requerido**: `ADMINISTRADOR`

**Cuerpo**

```json
{"tipo_entidad": "001", "codigo_entidad": "123", "codigo_sucursal": "A1B2C3"}
```

`tipo_entidad` y `codigo_entidad`: 3 dígitos o `XXX`. `codigo_sucursal`: 6 letras o dígitos (se pasa a mayúsculas) o `XXXXXX`.

**Respuesta 200**: igual que GET, con `con_marcador: false` y `prefijo_archivo: "SSR001123"` en el ejemplo.

**Errores**

- `400 Bad Request` — por campo, por ejemplo `{"tipo_entidad": ["El tipo de entidad debe tener 3 dígitos (o XXX mientras TransUnion no los asigne)."]}`
- `403 Forbidden` — el usuario no es Administrador

---

### Catálogo y homologación de estados (RF48)

Los 10 estados de la Tabla 4b para servicios (`NV_ESTADO_TU`, tipo de cartera de `NV_PARAMETRO.TIPO_CARTERA`) y la homologación de cada estado del crédito en el SAC (`NV_HOMOLOGA_ESTADO`). Requieren el script `parametros/sql/12a_rf48_homologacion_estados.sql` (columnas `USADO`, `ACCION`, `USUARIO_ID`, `FECHA_ACTUALIZACION` y, si faltan, `CONFIRMADO`). Los tres son solo del Administrador; el Analista recibe 403.

#### GET /api/estados/

**Respuesta 200**: `[{"codigo": "01", "nombre": "Vigente", "usado": true, "es_cierre": false, "confirmado": true}, …]`, por código.

#### GET /api/homologacion-estados/

**Respuesta 200**, por `prioridad`:

```json
[
  {"estado_sac": "A", "prioridad": 1, "descripcion": "Activo (propuesto)", "accion": "ESTADO", "estado_tu": "01", "confirmado": false, "actualizado_por": null, "fecha_actualizacion": null},
  {"estado_sac": "F", "prioridad": 5, "descripcion": "Finalizado (propuesto)", "accion": "CIERRE", "estado_tu": null, "confirmado": false, "actualizado_por": null, "fecha_actualizacion": null}
]
```

`accion` `null` = sin homologar: las obligaciones de ese estado se bloquean en la validación del corte (RF53). `prioridad` es de solo lectura.

#### PUT /api/homologacion-estados/{estado_sac}/

**Cuerpo**: `{"accion": "ESTADO", "estado_tu": "01", "confirmado": true}`. Con `CIERRE`, `estado_tu` va `null` (al cerrar, el estado sale de `CIERRE_AL_PAGAR`: 01 da 02; 03 y 06 dan 07). Guarda quién y cuándo y registra «Homologación de estados actualizada» en la bitácora.

**Respuesta 200**: la homologación actualizada.

**Errores** (por campo, mismos textos que la pantalla 16)

- `400` — `accion` falta o no es `ESTADO`/`CIERRE`; `ESTADO` sin estado, con un estado que no existe, con 02 o 07 («se asignan con «Cierre»…») o con un estado que CENS no usa (04, 08); `CIERRE` con estado
- `403` — el usuario no es Administrador
- `404` — `{"detail": "Estado del SAC no encontrado."}`

---

### Extracción de cartera (RF44)

#### POST /api/extracciones/

Genera un corte de cartera.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Cuerpo**

```json
{"fecha_corte": "2026-09-30", "grupo_id": 1}
```

`grupo_id` es opcional. Sin él se usan todos los conceptos con `REPORTABLE='S'`.

**Respuesta 201**

```json
{
  "id": 1,
  "fecha_corte": "2026-09-30",
  "fecha_ejecucion": "2026-10-10T12:00:00-05:00",
  "grupo": {"id": 1, "nombre": "Grupo A"},
  "obligaciones": 150,
  "saldo_consolidado": 45000000,
  "estado": "BORRADOR",
  "ejecutada_por": "Juan Pérez"
}
```

`grupo` es `null` cuando no se usó grupo. `ejecutada_por` es el nombre del usuario que generó (o regeneró) el corte; es `null` si lo generó el proceso mensual (RF9) o si el corte es anterior a la fila 42.

**Errores**

- `400 Bad Request` — `fecha_corte` ausente o futura
- `404 Not Found` — grupo no encontrado
- `409 Conflict` — grupo inactivo; corte con esa fecha en estado distinto de BORRADOR; ya existe un BORRADOR con distinta fecha (`"Ya existe un corte en BORRADOR con fecha 2026-08-31. Elimínelo o complételo antes de generar otro."`); `fecha_corte` no es posterior a la del último corte enviado

#### GET /api/extracciones/

Lista todos los cortes (excluye ANULADO), del más reciente al más antiguo.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**: lista de objetos con la misma estructura que POST 201.

#### GET /api/extracciones/ultima/

Devuelve el corte más reciente (excluye ANULADO).

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**: objeto con la misma estructura que POST 201.

**Respuesta 204**: sin cuerpo si no hay ningún corte.

#### GET /api/extracciones/{id}/

Detalle de un corte.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**: objeto con la misma estructura que POST 201.

**Errores**

- `404 Not Found` — corte no encontrado

#### DELETE /api/extracciones/{id}/

Elimina un corte en estado BORRADOR. Borra en cascada sus obligaciones e inconsistencias y registra la eliminación en `NV_BITACORA`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 204**: sin cuerpo.

**Errores**

- `404 Not Found` — corte no encontrado
- `409 Conflict` — `{"detail": "Solo se puede eliminar un corte en estado BORRADOR."}`

#### GET /api/extracciones/{id}/obligaciones/

Obligaciones del corte con paginación.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Parámetros query**

| Parámetro | Tipo | Defecto | Descripción |
|---|---|---|---|
| `limite` | entero | 20 | Máximo de filas a devolver |
| `desplazamiento` | entero | 0 | Cuántas filas saltarse |

**Respuesta 200**

```json
{
  "total": 150,
  "resultados": [
    {
      "numero_obligacion": "OBL0001",
      "nombre_titular": "JUAN PÉREZ",
      "numero_identificacion": "******5678",
      "estado_tu": "01",
      "edad_mora": "00",
      "dias_mora": 0,
      "cuotas_mora": 0,
      "valor_mora": 0,
      "valor_saldo": 500000,
      "n_creditos": 1
    }
  ]
}
```

Nota: `numero_identificacion` se devuelve enmascarado (últimos 4 dígitos visibles, prefijados con `******`). Identificaciones con menos de 4 dígitos se muestran como asteriscos completos.

**Errores**

- `400 Bad Request` — `limite` o `desplazamiento` no son enteros
- `404 Not Found` — corte no encontrado

---

### Ciclo de corte

#### GET /api/extracciones/{id}/validaciones/

Validaciones del corte contra el Manual (RF19, RF21, RF22, RF49, RF51, RF52, RF53, RF57), sin cambiar el corte. Devuelve `{corte_id, fecha_corte, estado_corte, puede_generar, resultados}`; cada resultado es una regla con `regla`, `titulo`, `nivel` (`correctiva`, `advertencia`, `informativa` u `ok`), `detalle`, `rf`, `por_confirmar` y `obligaciones` (`obligacion_id`, `numero_obligacion`, `campo`, `mensaje`). `puede_generar` es `true` solo si el corte está `VALIDADO` y no hay correctivas.

Reglas: las de `V_VALIDACION_CORTE`, los cambios de estado que la Matriz rechazó en el ciclo (`CAMBIO_ESTADO_INVALIDO` de `NV_INCONSISTENCIA`) y `ACTUALIZACION_MENSUAL`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Errores**: `404` si el corte no existe.

#### POST /api/extracciones/{id}/validar/

Valida el corte en BORRADOR y lo pasa a VALIDADO. No requiere cuerpo.

Aplica las mismas reglas que `GET /validaciones/`. Si alguna es correctiva, responde `409` sin cambiar el estado. Si no hay errores correctivos, cambia el estado a `VALIDADO`, copia las informativas a `NV_INCONSISTENCIA` y devuelve el corte con `advertencias`. Cada elemento de `errores` y `advertencias` trae además `obligacion_id`, `numero_obligacion` y `campo` (pueden ser `null`).

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
{
  "id": 1,
  "fecha_corte": "2026-09-30",
  "fecha_ejecucion": "2026-10-10T12:00:00-05:00",
  "grupo": null,
  "obligaciones": 150,
  "saldo_consolidado": 45000000,
  "estado": "VALIDADO",
  "ejecutada_por": null,
  "advertencias": [
    {"regla": "SIN_FECHA_LIMITE_PAGO", "mensaje": "No se encontró una factura con fecha de vencimiento."}
  ]
}
```

`advertencias` puede ser lista vacía `[]`.

**Respuesta 409 con errores correctivos**

```json
{
  "detail": "El corte tiene errores correctivos que deben resolverse.",
  "errores": [{"regla": "SIN_IDENTIFICACION", "mensaje": "Falta el tipo o el número de identificación"}]
}
```

**Errores**

- `404 Not Found` — corte no encontrado
- `409 Conflict` — corte no está en BORRADOR; o tiene errores correctivos

#### POST /api/extracciones/{id}/registrar-envio/

Registra el envío a TransUnion y pasa el corte a ENVIADO. El archivo se carga manualmente en el portal de TransUnion.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Cuerpo** (opcional)

```json
{"fecha_envio": "2026-10-01"}
```

`fecha_envio` no puede ser futura ni anterior a `fecha_corte`. Si no se envía, se usa la fecha de hoy. La existencia del corte se verifica antes de aplicar cualquier validación de fecha.

**Respuesta 200**: objeto con la misma estructura que POST /extracciones/ con `"estado": "ENVIADO"`. No incluye lista `errores`.

**Errores**

- `400 Bad Request` — `fecha_envio` futura; o `fecha_envio` anterior a `fecha_corte`
- `404 Not Found` — corte no encontrado
- `409 Conflict` — corte no está en VALIDADO; o no tiene archivo generado (`code: sin_archivo`); o su último archivo no es apto para envío (`code: archivo_no_apto`). Al registrar, ese archivo queda con `enviado: true` y su `fecha_envio`.

---

### Archivo plano del reporte total (RF20, RF51)

#### POST /api/extracciones/{id}/archivo/

Genera el archivo del corte `VALIDADO` con la estructura del Manual v34 (págs. 44-52): registro tipo 1 (29), un tipo 2 por obligación (longitud del parámetro `LONGITUD_REGISTRO_TIPO2`, 930 por defecto) y tipo 9 (33). Windows-1252 y CRLF. Valores en miles con `a_miles` (al millar más cercano; un valor mayor a cero nunca da 0). Excluye las obligaciones eliminadas y las retenidas por `AVISO_PREVIO` o `REVISION_JURIDICA` (`n_excluidas`). Si la entidad lleva marcador (RF57) se genera con `apto_envio: false`. Cada llamada crea una versión nueva.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 201**: objeto `Archivo` del contrato (`id`, `corte_id`, `fecha_corte`, `nombre`, `tipo_reporte`, `fecha_generacion`, `generado_por`, `n_registros`, `total_registros`, `n_excluidas`, `saldo_total`, `longitud_registro_tipo2`, `apto_envio`, `motivo_no_apto`, `enviado`, `fecha_envio`, `estado_corte`, `tiene_resultados`).

**Errores**

- `404 Not Found` — corte no encontrado
- `409 Conflict` — corte no está en VALIDADO; o un campo no cabe en su posición o no es de su tipo (`errores: [{regla, mensaje, obligacion_id, numero_obligacion, campo}]`, regla `CAMPO_EXCEDE_LONGITUD` o `CAMPO_TIPO_INVALIDO`)

#### GET /api/archivos/

Archivos generados, más reciente primero. Filtro opcional `?corte_id=`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Errores**: `400` si `corte_id` no es numérico.

#### GET /api/archivos/{id}/descarga/

El contenido tal cual se carga en STRANSFER (`text/plain; charset=windows-1252`, `Content-Disposition: attachment; filename="SSR….txt"`). Acepta `Accept: text/plain`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Errores**: `404` si el archivo no existe.

---

### Historial de reportes enviados (RF6)

#### GET /api/historial/reportes/

Lista cortes en estado ENVIADO. Filtros opcionales: `?desde=AAAA-MM-DD` y `?hasta=AAAA-MM-DD` (filtran por `fecha_envio`).

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
[
  {
    "id": 1,
    "fecha_corte": "2026-09-30",
    "fecha_envio": "2026-10-01",
    "total_registros": 150,
    "saldo_consolidado": 45000000,
    "grupo": "Grupo A",
    "observacion": null
  }
]
```

`grupo` es el nombre del grupo o `null` si no se usó grupo.

**Errores**

- `400 Bad Request` — `desde` o `hasta` con formato inválido

#### GET /api/historial/reportes/{id}/detalle/

Detalle de obligaciones de un reporte enviado con paginación.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Parámetros query**

| Parámetro | Tipo | Defecto |
|---|---|---|
| `limite` | entero | 20 |
| `desplazamiento` | entero | 0 |

**Respuesta 200**

```json
{
  "total": 150,
  "resultados": [
    {
      "numero_obligacion": "OBL0001",
      "nombre_titular": "JUAN PÉREZ",
      "numero_identificacion": "******5678",
      "tipo_id_tu": "01",
      "tipo_cartera": 2,
      "estado_tu": "01",
      "edad_mora": "00",
      "fecha_inicio": "2025-01-01",
      "cuotas_mora": 0,
      "valor_inicial": 500000,
      "valor_mora": 0,
      "valor_saldo": 500000,
      "valor_cuota": 50000,
      "dias_mora": 0,
      "origen_dias_mora": "SIN_MORA",
      "n_creditos": 1,
      "fecha_ultimo_pago": null
    }
  ]
}
```

Notas de campo: `tipo_id_tu` código de 2 caracteres (Tabla 2, tipo de identificación, e.g. `"01"`). `estado_tu` código de 2 caracteres (Tabla 4b SSR, e.g. `"01"`). `edad_mora` código de 2 caracteres `"00"`–`"14"` (Tabla SSR). `valor_mora` y `valor_saldo` pueden ser `null`. `numero_identificacion` se devuelve enmascarado (últimos 4 dígitos visibles, prefijados con `******`).

**Errores**

- `404 Not Found` — reporte no encontrado o no está en estado ENVIADO

---

### Historial de deudores (RF8)

#### GET /api/historial/deudores/

Busca obligaciones con paginación. Requiere al menos uno de: `?cliente_id=` o `?numero_obligacion=`.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Parámetros query**

| Parámetro | Tipo | Defecto | Descripción |
|---|---|---|---|
| `cliente_id` | entero | | ID del cliente |
| `numero_obligacion` | texto | | Número de obligación TU |
| `limite` | entero | 20 | Máximo de filas (tope 100) |
| `desplazamiento` | entero | 0 | Filas a saltarse |

**Respuesta 200**

```json
{
  "total": 1,
  "resultados": [
    {
      "obligacion_id": 1,
      "numero_obligacion": "OBL0001",
      "cliente_id": 900001,
      "numero_proceso": 1001,
      "fecha_inicio": "2025-01-01",
      "ultimo_estado_tu": "01",
      "ultimo_valor_saldo": 500000
    }
  ]
}
```

`ultimo_estado_tu` y `ultimo_valor_saldo` son `null` si la obligación no tiene reportes aún (excluye cortes ANULADO).

**Errores**

- `400 Bad Request` — ningún parámetro proporcionado; `cliente_id` no es entero; `limite`/`desplazamiento` inválidos

#### GET /api/historial/deudores/{id}/

Línea de tiempo de una obligación: todos los cortes no anulados en los que aparece, ordenados por fecha de corte.

**Rol requerido**: `ANALISTA_CARTERA`, `ADMINISTRADOR`

**Respuesta 200**

```json
[
  {
    "fecha_corte": "2026-09-30",
    "estado_tu": "01",
    "edad_mora": "00",
    "dias_mora": 0,
    "cuotas_mora": 0,
    "valor_mora": 0,
    "valor_saldo": 500000,
    "estado_corte": "ENVIADO"
  }
]
```

**Errores**

- `404 Not Found` — obligación no encontrada

---

### Consulta de obligación (RF32, contrato 0.11, pantalla 16)

`GET /api/obligaciones/?q=` busca por número, por titular y, si `q` trae solo dígitos, por los últimos dígitos de la identificación (se compara con el número real; la respuesta sigue enmascarada). La identificación completa no va en la URL.

#### GET /api/obligaciones/{id}/reportes/

Archivos para TransUnion de los cortes en que está la obligación, del más reciente al más antiguo: `archivo_id`, `fecha_corte`, `nombre`, `fecha_generacion`, `apto_envio`, `enviado` y `estado_corte`. Arreglo vacío si nunca se ha incluido.

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `404` si la obligación no existe.

#### GET /api/obligaciones/{id}/cumplimiento/

Situación de la obligación en el último corte con ciclo: `en_mora`, `situacion_aviso` (`A_TIEMPO`, `FUERA_DE_PLAZO`, `REBOTADO`, `SIN_AVISO` o `null` si no está en mora), `puede_reportar_desde`, `alerta_juridica` (`PRIMER_REPORTE_TARDIO` a más de 18 meses de la exigibilidad sin reporte negativo previo, `DATO_CADUCADO` a 8 años o más), `concepto_juridico`, `retencion` (`AVISO_PREVIO`, `REVISION_JURIDICA` o `null`) y `avisos` con el contacto enmascarado. El plazo sale de `PLAZO_AVISO_PREVIO` (20 días calendario si no existe). Un aviso oportuno previo sigue contando aunque haya recordatorios posteriores. Lee `NV_AVISO_PREVIO` y `NV_CONCEPTO_JURIDICO` (`config/sql/28_hu_e_tablas.sql`).

#### GET /api/avisos-previos/?fecha_corte=AAAA-MM-DD

Lista las obligaciones en mora del corte y su `situacion_aviso`, `puede_reportar_desde`, `retencion` e `ingresa_en_corte` (financiación nueva). No tener aviso oportuno retiene esa obligación del archivo de ese corte, pero no bloquea la validación del corte completo.

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `400` si `fecha_corte` no es una fecha válida.

#### POST /api/avisos-previos/

Registra un aviso para `{ "numero_obligacion": "...", "medio": "CORREO|SMS|CARTA" }`. CORREO y SMS se envían por Apps Script; CARTA se registra manualmente con `fecha_entrega` obligatoria, no futura. Los contactos se leen en modo lectura de `SAC.CLIENTES` por `CLIENTE_ID` y se enmascaran en la respuesta. Devuelve `201` con el aviso (`id`, `numero_obligacion`, `fecha`, `medio`, `contacto`, `estado`).

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `404` si la obligación no existe; `409` si no está en mora o ya tiene un aviso vigente en los últimos 20 días calendario; `422` con `code: sin_contacto` si falta el contacto del medio; `502` con `code: servicio_notificaciones` si Apps Script no está configurado, falla o responde `ok: false`.

#### POST /api/avisos-previos/masivo/

Con `{ "fecha_corte": "AAAA-MM-DD" }`, envía por correo a las obligaciones `SIN_AVISO` de ese corte. Devuelve `{ "enviados": int, "numeros_obligacion": [...] }`.

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `422` si falta correo; `502` con `code: servicio_notificaciones` si Apps Script falla.

#### GET /api/revision-juridica/

Lista las obligaciones con alerta jurídica del último corte con ciclo, junto con la fecha de
exigibilidad, la mora, el concepto más reciente y la retención actual.

#### PUT /api/revision-juridica/{numero_obligacion}/

Registra un concepto nuevo en `NV_CONCEPTO_JURIDICO`. El cuerpo requiere `decision`
(`REPORTAR` o `NO_REPORTAR`), `referencia` y `fecha`; `observacion` es opcional. Se conserva el
historial de conceptos: `REPORTAR` levanta la retención jurídica y `NO_REPORTAR` la conserva. La
retención por aviso previo se evalúa de forma independiente.

**Rol requerido**: `ANALISTA_CARTERA` · **Errores**: `400` por campos inválidos; `404` si la
obligación no tiene una alerta jurídica en el corte actual.

### Score de riesgo por deudor (RF40, RF41, RF42; contrato 0.11)

#### GET /api/score/?nivel=ALTO

Calcula el score de cada deudor a partir de los últimos 12 meses de cortes enviados. Solo lee
`NV_REPORTE_DETALLE`, `NV_OBLIGACION`, `NV_CORTE` y `NV_PARAMETRO_SCORE`; no persiste resultados.
Devuelve `fecha_corte`, el filtro `nivel` (o `null`), `umbral`, `total` y `resultados` ordenados de
mayor a menor score. Cada resultado contiene `nombre_deudor`, `numero_identificacion` enmascarada,
`score` de 0 a 100, `nivel` (`ALTO`, `MEDIO` o `BAJO`) y las cuatro `variables`.

- `veces_en_mora`: meses con mora, limitado a 12 y dividido entre 12.
- `monto_promedio_adeudado`: saldo mensual promedio en pesos entre los cortes enviados disponibles;
  el componente se limita a $3.000.000.
- `tendencia_cuotas`: diferencia de cuotas en mora entre el último corte y el corte de hace dos
  meses, limitada a −3…+3; su componente se escala a 0…1. Si no existen ambos cortes, la tendencia
  es neutral (0).
- `pagos_parciales`: meses con pago registrado y mora restante, limitado a 6 para el componente.

Los pesos se leen de `NV_PARAMETRO_SCORE` (semilla 35/25/25/15); `ALTO` comienza en el umbral
configurado y `MEDIO` en umbral menos 25. `nivel` acepta `ALTO`, `MEDIO` o `BAJO`; cualquier otro
valor responde `400` por campo. Si faltan parámetros o no son válidos, responde `503`. No se
requieren tablas de persistencia del score.

**Rol requerido**: `ANALISTA_CARTERA`.

#### GET /api/parametros/score/

Devuelve los cuatro pesos, el umbral, si la parametrización sigue marcada `por_confirmar`, quién la
actualizó por última vez y cuándo. Disponible para Analista y Administrador.

#### PUT /api/parametros/score/

Solo el Administrador. Cuerpo:
`{ "pesos": { "veces_mora", "monto_promedio", "tendencia", "pagos_parciales" }, "umbral": 60 }`.
Los pesos son enteros entre 0 y 100 y deben sumar 100; el umbral es un entero entre 1 y 100. La
actualización de `NV_PARAMETRO_SCORE` y su fila en `NV_PARAMETRO_SCORE_HIST` se guardan en la misma
transacción. La bitácora se registra después; si falla, queda en el log del servidor y no revierte
el cambio.

#### POST /api/parametros/score/simular/

Acepta el mismo cuerpo que el `PUT` y calcula cuántos deudores quedarían en nivel `ALTO`, sin
guardar los parámetros ni el resultado. Devuelve `{ alto_riesgo, alto_riesgo_actual }`.

#### GET /api/parametros/score/historial/

Devuelve un arreglo del cambio más reciente al más antiguo, con fecha, usuario, pesos, umbral y
detalle. Los dos roles pueden consultarlo.

---

### Reportes complementarios (RF33, contrato 0.11, pantalla 17)

Reportes de consulta en Excel (`XLSX`) o `PDF`. Cada uno se guarda con su contenido en `NV_REPORTE_COMPLEMENTARIO` (`config/sql/29_nv_reporte_complementario.sql`) y queda en la auditoría como «Reporte complementario generado» (`exportacion`). Tipos: `RESUMEN_CARTERA`, `INCONSISTENCIAS` (validaciones del corte, respuestas de TransUnion y retenidas), `OBLIGACIONES_EN_MORA`, `DEUDORES_ALTO_RIESGO` (deudores nivel `ALTO` con las cuatro variables del score RF40), `AVISOS_PREVIOS`, `REVISION_JURIDICA` e `HISTORICO_OBLIGACION`. Identificaciones y contactos enmascarados. **Rol requerido** en todas: `ANALISTA_CARTERA`.

#### GET /api/reportes-complementarios/tipos/?corte_id=

Los seis tipos de consulta con cuántas filas tendrían en el corte pedido (por defecto, el más reciente que no esté anulado) y la lista de `cortes` para elegir. **Errores**: `400` si `corte_id` no es numérico; `404` si el corte no existe.

#### GET /api/reportes-complementarios/

Reportes generados, del más reciente al más antiguo (`id`, `tipo`, `nombre`, `corte_id`, `fecha_corte`, `obligacion_id`, `formato`, `filas`, `generado_por`, `fecha_generacion`).

#### POST /api/reportes-complementarios/

Cuerpo `{ "tipo", "formato", "corte_id"?, "obligacion_id"? }`. `HISTORICO_OBLIGACION` exige `obligacion_id` y no usa el corte; los demás usan `corte_id` (por defecto, el último). Responde `201` con el reporte. **Errores**: `400` por campo; `404` si el corte o la obligación no existen.

#### GET /api/reportes-complementarios/{id}/descarga/

El archivo tal como se generó, con `Content-Disposition: attachment; filename="<tipo>_<AAAAMMDD>.xlsx|pdf"`. **Errores**: `404` si el reporte no existe.

---

### Auditoría (RF30)

Los registros se guardan en `NV_BITACORA`. Se generan solos cuando la acción termina bien (respuesta 2xx); una acción rechazada no deja registro. No se pueden editar ni borrar desde la API. El detalle nunca incluye contraseñas, tokens ni datos personales de deudores.

Acciones que se registran:

| Módulo | Acciones |
|---|---|
| Seguridad | Inicio de sesión, cierre de sesión, contraseña cambiada, contraseña restablecida |
| Usuarios | Usuario creado, editado, activado, desactivado |
| Parametrización | Concepto creado, editado, desactivado · Grupo creado, editado, desactivado, eliminado |
| Extracción | Corte generado, validado, eliminado · Envío registrado · Actualización mensual · Consulta de obligaciones, de reporte enviado y de deudores |

Las acciones sin usuario (por ejemplo, la actualización mensual programada) aparecen con `usuario: "Sistema"`, y `usuario_id` y `rol` en `null`.

Si no se puede escribir en `NV_BITACORA` (por ejemplo, porque falta aplicar `config/sql/08_rf30_nv_bitacora.sql`), la acción principal termina igual y el fallo queda en el log del servidor.

#### GET /api/auditoria/

Lista los registros, del más reciente al más antiguo.

**Rol requerido**: `ADMINISTRADOR`

**Parámetros query** (todos opcionales)

| Parámetro | Tipo | Descripción |
|---|---|---|
| `limite` | entero | Defecto 20, máximo 100 |
| `desplazamiento` | entero | Defecto 0 |
| `desde` | `AAAA-MM-DD` | Fecha inicial, inclusive |
| `hasta` | `AAAA-MM-DD` | Fecha final, inclusive |
| `usuario` | entero | Id del usuario que hizo la acción |
| `tipo_accion` | texto | `inicio_sesion`, `cierre_sesion`, `consulta`, `calculo`, `generacion`, `exportacion`, `modificacion`, `correccion`, `eliminacion`, `creacion`, `edicion`, `desactivacion` |
| `modulo` | texto | `Seguridad`, `Usuarios`, `Parametrización`, `Extracción` |

**Respuesta 200**

```json
{
  "total": 1,
  "resultados": [
    {
      "id": 7,
      "fecha_hora": "2026-10-12T08:30:00-05:00",
      "usuario_id": 3,
      "usuario": "Rosa Martínez",
      "rol": "ADMINISTRADOR",
      "accion": "Usuario desactivado",
      "tipo_accion": "desactivacion",
      "modulo": "Usuarios",
      "detalle": "Usuario jperez@example.com actualizado: ['is_active']"
    }
  ]
}
```

**Errores**

- `400 Bad Request` — filtro inválido, por campo: `{"desde": ["Usa una fecha válida (AAAA-MM-DD)."]}`, `{"hasta": ["La fecha final no puede ser anterior a la inicial."]}`, `{"usuario": ["Indica el id numérico del usuario."]}`, `{"tipo_accion": ["Tipo de acción no válido."]}`, `{"modulo": ["Módulo no válido."]}`
- `400 Bad Request` — `limite` o `desplazamiento` inválidos (`{"detail": ...}`)
- `401 Unauthorized` — sin sesión
- `403 Forbidden` — el usuario no es Administrador

---

### Procesos programados (RF9)

No es un endpoint HTTP; es un comando de gestión de Django.

**Comando**

```
python manage.py actualizar_estados_mensual
```

**Argumentos**

| Argumento | Tipo | Defecto | Descripción |
|---|---|---|---|
| `--fecha-corte` | YYYY-MM-DD | Último día del mes anterior | Fecha del corte a generar |
| `--grupo` | entero | (ninguno) | ID del grupo de conceptos; sin él se usan todos los conceptos reportables |
| `--simular` | flag | false | Ejecuta la lógica dentro de una transacción y la revierte al final |

**Salida stdout**

```
Fecha de corte : 2026-09-30
Grupo          : todos los conceptos reportables
Modo           : REAL
Obligaciones     : 150
Saldo consolidado: 45000000
Estado           : BORRADOR
Corte 7 generado correctamente.
```

En modo `--simular` la línea de modo dice `SIMULACIÓN` y no se registra en `NV_BITACORA`.

**Código de salida**: `0` en éxito; `1` en cualquier error.

**Cron (Render)**

```
Command : python manage.py actualizar_estados_mensual
Schedule: 0 2 1 * *
```
