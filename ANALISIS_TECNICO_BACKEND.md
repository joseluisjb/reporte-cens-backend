# Análisis Técnico del Backend NexoVolt

> Documento generado para facilitar la comprensión de la arquitectura y la generación de diagramas técnicos.
> Fecha de análisis: 2026-11-11.

---

## Tabla de contenido

1. [Información general del proyecto](#1-información-general-del-proyecto)
2. [Estructura del proyecto](#2-estructura-del-proyecto)
3. [Arquitectura y capas](#3-arquitectura-y-capas)
4. [Módulos funcionales](#4-módulos-funcionales)
5. [API y endpoints](#5-api-y-endpoints)
6. [Modelos y estructuras de datos](#6-modelos-y-estructuras-de-datos)
7. [Seguridad y autenticación](#7-seguridad-y-autenticación)
8. [Integraciones externas](#8-integraciones-externas)
9. [Flujos de negocio](#9-flujos-de-negocio)
10. [Configuración y despliegue](#10-configuración-y-despliegue)
11. [Pruebas](#11-pruebas)
12. [Relaciones entre componentes](#12-relaciones-entre-componentes)

---

## 1. Información general del proyecto

### Propósito

NexoVolt es el sistema de **reporte de cartera de CENS a TransUnion** desarrollado como Seminario Integrador III. Gestiona el ciclo completo de reporte de obligaciones crediticias: extracción de datos del sistema SAC de CENS, generación y envío de archivos planos a TransUnion (formato Manual Sector Real v34), y la gestión de novedades posteriores al reporte (eliminaciones, rectificaciones, reclamos, refinanciaciones).

### Stack tecnológico

| Componente | Versión |
|---|---|
| Python | 3.13 |
| Django | 5.2.18 |
| Django REST Framework | 3.18.3 |
| oracledb | 26.0.1 |
| Oracle Autonomous Database | Esquema NEXOVOLT |
| Gunicorn | Servidor WSGI en producción |
| Docker | Python 3.13-slim |
| pytest + pytest-django | Framework de pruebas |

### Convenciones de SQL

- Marcadores de parámetros: **`%s`** (nunca `:1` ni `:nombre`). El driver `oracledb` integrado con Django requiere esta sintaxis; el test `test_sql_marcadores.py` la verifica automáticamente.
- Sin ORM de Django para las tablas de cartera; todo acceso a la BD es mediante `connection.cursor()` con SQL explícito.
- Esquema Oracle calificado: `NEXOVOLT.<tabla>`.
- Fechas del esquema SAC en número juliano: `TO_DATE(TO_CHAR(n), 'J')`.

---

## 2. Estructura del proyecto

```
backend/
├── config/                   # Configuración central de Django
│   ├── settings.py           # Variables de entorno, middleware, apps, sesiones
│   ├── urls.py               # Raíz: prefijo "api/", handler 404
│   ├── api_urls.py           # Router DRF + rutas explícitas (todos los endpoints)
│   ├── auditoria.py          # Middleware RegistroAuditoria + vista AuditoriaView
│   ├── bitacora.py           # registrar_bitacora(), consultar_bitacora(), eventos
│   ├── paginacion.py         # parsear_paginacion() – límite máx. 100, default 20
│   ├── formatos.py           # fecha_str(), timestamp_str(), enmascarar_identificacion()
│   ├── errores.py            # Handler HTTP 404 personalizado
│   └── sql/
│       ├── 08_vistas.sql     # Vistas Oracle de cálculo y validación
│       ├── 09_iter1_*.sql    # DDL de tablas de Iteración 1
│       └── 11_iter2_tablas_nuevas.sql  # DDL de tablas de Iteración 2
├── usuarios/                 # Autenticación, autorización, gestión de usuarios
│   ├── models.py             # Usuario (AbstractBaseUser), UsuarioManager
│   ├── views.py              # Login, logout, cambio contraseña, gestión usuarios
│   ├── servicios.py          # crear_usuario(), solicitar_recuperacion_password(), etc.
│   ├── autenticacion.py      # AutenticacionSesion, limitadores de tasa
│   ├── middleware.py         # CambioContrasenaObligatorio
│   └── permisos.py           # EsAdministrador, EsAnalista, EsAnalistaOAdministrador
├── parametros/               # Catálogos configurables: conceptos, grupos, estados TU
│   ├── models.py             # ConceptoReportable, GrupoConcepto, GrupoConceptoDet (managed=False)
│   ├── views.py              # CatalogoView, ConceptoViewSet, EntidadView, etc.
│   └── servicios.py          # listar_conceptos(), datos_entidad(), listar_catalogo(), etc.
├── cartera/                  # Cortes de reporte y archivos planos
│   ├── models.py             # Corte, Obligacion, ReporteDetalle (managed=False)
│   ├── views.py              # ExtraccionViewSet, ArchivoViewSet
│   └── servicios.py          # generar_corte(), validar_corte(), generar_archivo(), etc.
├── ciclo/                    # Ciclo de procesamiento de obligaciones y novedades
│   ├── views.py              # CicloViewSet, ObligacionesViewSet, MatrizEstadosView, PanelView
│   └── servicios.py          # ejecutar_ciclo(), listar_obligaciones(), obtener_panel_resumen()
├── historial/                # Consulta de reportes enviados e historial de deudores
│   ├── models.py             # (referencia, managed=False)
│   ├── views.py              # ReporteViewSet, DeudorViewSet
│   └── servicios.py          # listar_reportes_enviados(), buscar_deudores(), linea_tiempo_deudor()
├── novedades/                # Novedades post-reporte: eliminaciones, rectificaciones, reclamos, refinanciaciones
│   ├── views.py              # NovedadesViewSet, EliminacionesViewSet
│   ├── servicios.py          # crear_novedad(), gestionar_novedad(), rechazar_novedad(), etc.
│   ├── serializers.py        # Serializers de novedades y eliminaciones
│   ├── reclamos_views.py     # ReclamosViewSet
│   ├── reclamos.py           # crear_reclamo(), cerrar_reclamo(), calcular_fecha_limite_respuesta()
│   ├── rectificaciones_views.py  # RectificacionesViewSet
│   ├── rectificaciones.py    # crear_rectificacion(), confirmar_rectificacion()
│   ├── refinanciaciones_views.py # RefinanciacionesViewSet
│   ├── refinanciaciones.py   # crear_refinanciacion(), listar_refinanciaciones()
│   └── refinanciaciones_serializers.py
├── extraccion/               # Acceso de solo lectura al esquema SAC de CENS
│   └── repositorio.py        # deudores_vigentes(), creditos_energia()
├── tests/                    # Suite de pruebas central
│   ├── ayudas.py             # usuario_con_rol()
│   ├── aceptacion/           # Pruebas de aceptación por historia de usuario
│   ├── test_sql_marcadores.py    # Verifica %s vs :1 en todo el código
│   ├── test_autenticacion.py
│   ├── test_flujo_extraccion.py
│   ├── test_auditoria.py
│   └── ...                   # ~18 módulos de prueba adicionales
├── conftest.py               # Fixture global: mock de registrar_bitacora
├── Dockerfile                # Imagen Python 3.13-slim, usuario no-root "app", puerto 8000
├── docker-compose.yml        # Servicio "web", wallet montado como lectura
├── .env.example              # Variables de entorno documentadas
└── .github/workflows/ci.yml  # GitHub Actions CI: pytest -q en push/PR a main/dev
```

---

## 3. Arquitectura y capas

### Diagrama de capas

```
┌─────────────────────────────────────────────────────────────┐
│                      Cliente (Frontend)                     │
└─────────────────────────────┬───────────────────────────────┘
                              │ HTTP/JSON (api/)
┌─────────────────────────────▼───────────────────────────────┐
│                  Capa de Vistas (Views)                     │
│  ViewSet / APIView de DRF — solo maneja HTTP                │
│  Validación de entrada con Serializers de DRF               │
│  Manejo de excepciones de negocio → HTTP 4xx/5xx            │
└─────────────────────────────┬───────────────────────────────┘
                              │ llamadas a funciones Python
┌─────────────────────────────▼───────────────────────────────┐
│                  Capa de Servicios (Servicios)              │
│  Lógica de negocio pura                                     │
│  transaction.atomic() en todas las escrituras               │
│  Excepciones de dominio (ObligacionNoEncontrada, etc.)      │
└─────────────────────────────┬───────────────────────────────┘
                              │ connection.cursor() / SQL explícito
┌─────────────────────────────▼───────────────────────────────┐
│                  Capa de Datos (Oracle)                     │
│  Esquema NEXOVOLT (tablas NV_*, vistas V_*)                 │
│  Esquema SAC (vistas de solo lectura V_DEUDOR_VIGENTE, etc.)│
│  Secuencias para PKs (SEQ_NV_*)                             │
└─────────────────────────────────────────────────────────────┘
```

### Middleware activo (en orden de ejecución)

| Posición | Clase | Propósito |
|---|---|---|
| 1 | `django.middleware.security.SecurityMiddleware` | Cabeceras de seguridad HTTP |
| 2 | `django.contrib.sessions.middleware.SessionMiddleware` | Gestión de sesión |
| 3 | `django.middleware.csrf.CsrfViewMiddleware` | Protección CSRF |
| 4 | `django.contrib.auth.middleware.AuthenticationMiddleware` | `request.user` |
| 5 | `config.auditoria.RegistroAuditoria` | Bitácora: captura usuario y body |
| 6 | `usuarios.middleware.CambioContrasenaObligatorio` | Bloqueo si `must_change_password=True` |

### Flujo de una solicitud típica

1. `RegistroAuditoria.process_request`: lee body y registra en `ContextVar` el usuario actual.
2. `CambioContrasenaObligatorio.process_request`: si el usuario tiene contraseña temporal, rechaza todo endpoint excepto `/api/auth/` y `/api/salud/`.
3. DRF `SessionAuthentication` verifica sesión y CSRF.
4. Permiso (`EsAdministrador`, `EsAnalista` o `EsAnalistaOAdministrador`) verifica `request.user.rol`.
5. ViewSet ejecuta la lógica de la vista, llamando al servicio correspondiente.
6. Servicio ejecuta SQL dentro de `transaction.atomic()`.
7. `RegistroAuditoria.process_response`: si la respuesta es exitosa, inserta en `NV_BITACORA`.

---

## 4. Módulos funcionales

### 4.1 `usuarios` — Autenticación y gestión de usuarios

**Responsabilidad:** Ciclo de vida de cuentas: creación, inicio de sesión, cambio de contraseña, recuperación por correo.

**Clases principales:**

| Clase | Archivo | Descripción |
|---|---|---|
| `Usuario` | `models.py` | `AbstractBaseUser`; campos: `email`, `nombre`, `rol` (`ANALISTA_CARTERA`/`ADMINISTRADOR`), `is_active`, `must_change_password` |
| `UsuarioManager` | `models.py` | Manager personalizado con `create_user()`, `create_superuser()` |
| `AutenticacionSesion` | `autenticacion.py` | Extiende `SessionAuthentication` de DRF |
| `LimiteInicioSesion` | `autenticacion.py` | Throttle global configurable (`DJANGO_LOGIN_RATE`) |
| `LimiteInicioSesionPorCorreo` | `autenticacion.py` | Throttle por correo (SHA-256 como cache key) |
| `LimiteRecuperacion` | `autenticacion.py` | Throttle para recuperación de contraseña |
| `CambioContrasenaObligatorio` | `middleware.py` | Middleware que bloquea acceso si `must_change_password=True` |
| `EsAdministrador` | `permisos.py` | Permiso DRF: `request.user.rol == "ADMINISTRADOR"` |
| `EsAnalista` | `permisos.py` | Permiso DRF: `request.user.rol == "ANALISTA_CARTERA"` |
| `EsAnalistaOAdministrador` | `permisos.py` | Permiso DRF: cualquiera de los dos roles |

**Excepciones de dominio:**

`UsuarioYaExiste`, `UsuarioNoEncontrado`, `AutodesactivacionProhibida`, `CambioRolProhibido`, `TokenInvalido`, `EnvioCorreoFallido`

---

### 4.2 `parametros` — Catálogos y configuración

**Responsabilidad:** Gestión de los catálogos que rigen el reporte: conceptos reportables, grupos de conceptos, datos de entidad, estados TU, homologaciones y catálogos de referencia.

**Modelos ORM (managed=False):**
- `ConceptoReportable` (tabla `NV_CONCEPTO_REPORTABLE`)
- `GrupoConcepto` (tabla `NV_GRUPO_CONCEPTO`)
- `GrupoConceptoDet` (tabla `NV_GRUPO_CONCEPTO_DET`)

**Funciones de servicio principales (`servicios.py`):**

| Función | Descripción |
|---|---|
| `listar_conceptos()` | Lista `NV_CONCEPTO_REPORTABLE` |
| `crear_concepto(data)` | Inserta con `SEQ_NV_CONCEPTO.NEXTVAL` |
| `actualizar_concepto(id, data)` | UPDATE en `NV_CONCEPTO_REPORTABLE` |
| `listar_grupos()` | Lista `NV_GRUPO_CONCEPTO` con sus detalles |
| `crear_grupo(data)` | Inserta grupo y sus detalles en transacción |
| `actualizar_grupo(id, data)` | UPDATE grupo + DELETE/INSERT detalles |
| `eliminar_grupo(id)` | DELETE en cascada |
| `datos_entidad()` | Lee `NV_PARAMETRO` clave=`ENTIDAD` |
| `guardar_entidad(data)` | `MERGE INTO NV_PARAMETRO` |
| `listar_estados_tu()` | Lee `NV_ESTADO_TU` |
| `listar_homologaciones()` | Lee `NV_HOMOLOGA_ESTADO` con join |
| `actualizar_homologacion(estado_sac, data)` | UPDATE en `NV_HOMOLOGA_ESTADO` |
| `listar_catalogo(nombre)` | Despacha a tabla según `nombre`: `naturalezas-reestructuracion`, `motivos-eliminacion`, `tipologias-reclamo`, `modos-extincion`, `tipos-pago` |

---

### 4.3 `cartera` — Cortes de reporte y archivos planos

**Responsabilidad:** Generar el corte de reporte (snapshot de obligaciones), validarlo, producir el archivo plano en formato TransUnion (windows-1252, posiciones fijas) y registrar los resultados del envío.

**Modelos ORM (managed=False):**
- `Corte` (tabla `NV_CORTE`)
- `Obligacion` (tabla `NV_OBLIGACION`)
- `ReporteDetalle` (tabla `NV_REPORTE_DETALLE`)

**Estado del corte (máquina de estados):**

```
BORRADOR → VALIDADO → ENVIADO
                  ↘ ENVIADO_CON_INCONSISTENCIAS
BORRADOR → (eliminar)
```

**Funciones de servicio principales (`servicios.py` ≈ 1 287 líneas):**

| Función | Descripción |
|---|---|
| `generar_corte(data, usuario)` | INSERT en `NV_CORTE` + INSERT masivo en `NV_REPORTE_DETALLE` desde `V_CALCULO_CORTE` |
| `validar_corte(corte_id, usuario)` | Lee `V_VALIDACION_CORTE`, inserta en `NV_INCONSISTENCIA`, cambia estado a VALIDADO |
| `validaciones_corte(corte_id)` | Retorna inconsistencias con descripciones (`_REGLAS`) |
| `registrar_envio(corte_id, data, usuario)` | Cambia estado a ENVIADO/ENVIADO_CON_INCONSISTENCIAS |
| `eliminar_borrador(corte_id, usuario)` | DELETE del corte en estado BORRADOR |
| `generar_archivo(corte_id)` | Produce el contenido del archivo plano (windows-1252) |
| `cargar_resultados(corte_id, archivo, usuario)` | Parsea el archivo de respuesta de TransUnion |
| `obtener_resultados(corte_id)` | Lista `NV_CARGUE_RESULTADO` e inconsistencias |
| `listar_archivos()` | Lista `NV_ARCHIVO` |
| `contenido_archivo(archivo_id)` | Lee BLOB de `NV_ARCHIVO.CONTENIDO` |

**Clase auxiliar `_Blob`:** Encapsula el binding de BLOB para contenidos mayores a 32 KB en Oracle.

**Vistas Oracle usadas:**
- `V_CALCULO_CORTE`: calcula los valores a reportar para cada obligación en el corte actual.
- `V_VALIDACION_CORTE`: comprueba reglas de negocio (TransUnion) sobre cada registro.
- `V_MORA_OBLIGACION`, `V_ULTIMO_REPORTE`, `V_REPORTE_TU`: vistas de apoyo.

---

### 4.4 `ciclo` — Procesamiento de obligaciones y ciclo de negocio

**Responsabilidad:** Ejecutar el ciclo de procesamiento que aplica las reglas del Manual Sector Real v34 sobre cada obligación, actualiza estados en `NV_REPORTE_DETALLE` y registra transiciones en `NV_CICLO_TRANSICION`.

**Funciones de servicio principales (`servicios.py` ≈ 1 554 líneas):**

| Función | Descripción |
|---|---|
| `ejecutar_ciclo(ciclo_id, usuario)` | Orquestador principal; aplica RF10–RF47 |
| `listar_ciclos()` | Lista `NV_CICLO` |
| `obtener_ciclo(ciclo_id)` | Detalle de un ciclo |
| `listar_obligaciones(params)` | Lista paginada con filtros |
| `obtener_obligacion(obligacion_id)` | Detalle + historial de una obligación |
| `obtener_panel_resumen()` | Métricas agregadas para el panel de control |
| `obtener_resumen_obligaciones()` | Conteos por estado TU |
| `obtener_matriz()` | Lee `NV_TRANSICION_ESTADO` |
| `_calcular_edad_mora(dias)` | Lookup en `_TRAMOS_EDAD` para cálculo de edad TU |

**Reglas de negocio aplicadas en `ejecutar_ciclo()`:**

| Regla | Descripción |
|---|---|
| RF10 | Primer reporte; aplica regla 881 de TransUnion |
| RF11 | Evolución de edad mora |
| RF12 | Pago total → estado Saldada (02) |
| RF13 | Movimiento posterior a cierre |
| RF14 | Caducado → Dudoso Recaudo (03) |
| RF15 | Pago total en cartera castigada → Cartera Recuperada (07) |
| RF17 | Pago parcial |
| RF45 | Castigo contable |
| RF46 | Normalización |
| RF47 | Pago mora |

La transición entre estados está restringida por la tabla `NV_TRANSICION_ESTADO` (regla 713 de TransUnion).

---

### 4.5 `historial` — Consulta de reportes e historial de deudores

**Responsabilidad:** Acceso de solo lectura a los reportes enviados, detalle de registros por corte, búsqueda de deudores y línea de tiempo de una obligación.

**Funciones de servicio (`servicios.py`):**

| Función | Descripción |
|---|---|
| `listar_reportes_enviados(desde, hasta)` | Lista `NV_CORTE` con estado ENVIADO, con filtros de fecha |
| `listar_detalle_reporte(corte_id, limite, desplazamiento)` | Paginado de `NV_REPORTE_DETALLE` para un corte |
| `buscar_deudores(cliente_id, numero_obligacion, limite, desplazamiento)` | Búsqueda en `NV_OBLIGACION` con join al último reporte |
| `linea_tiempo_deudor(obligacion_id)` | Historial cronológico de estados de una obligación |

---

### 4.6 `novedades` — Gestión de novedades post-reporte

**Responsabilidad:** Registrar y gestionar los cuatro tipos de novedades que pueden ocurrir después del reporte a TransUnion.

#### Sub-módulo: Novedades generales (`servicios.py`, `views.py`)

**Tipos:** `INCLUSION`, `ACTUALIZACION`, `CORRECCION`, `ELIMINACION`  
**Sujetos:** `OBLIGACION`, `TITULAR`  
**Estados:** `PENDIENTE` → `GESTIONADA` / `RECHAZADA`

**Funciones:**

| Función | Descripción |
|---|---|
| `crear_novedad(data, usuario)` | INSERT en `NV_NOVEDAD` |
| `gestionar_novedad(novedad_id, data, usuario)` | UPDATE estado a GESTIONADA con número TU |
| `rechazar_novedad(novedad_id, data, usuario)` | UPDATE estado a RECHAZADA |
| `crear_novedad_automatica(cursor, ...)` | Crea novedad desde otros procesos (ciclo, rectificaciones) |
| `listar_novedades()` | SELECT de `NV_NOVEDAD` |
| `listar_eliminaciones()` | SELECT de `NV_ELIMINACION` |
| `reactivar_eliminacion(eliminacion_id, data, usuario)` | Reactiva una obligación eliminada |

#### Sub-módulo: Reclamos (`reclamos.py`, `reclamos_views.py`)

**Estados:** `ABIERTO` → `CERRADO`

**Funciones:**

| Función | Descripción |
|---|---|
| `crear_reclamo(data, usuario)` | INSERT en `NV_RECLAMO`; valida tipología y unicidad |
| `cerrar_reclamo(reclamo_id, data, usuario)` | UPDATE estado a CERRADO con resultado |
| `generar_insumo(reclamo_id)` | Genera insumo textual para envío a TransUnion |
| `calcular_fecha_limite_respuesta(fecha_radicacion)` | Calcula 15 días hábiles usando festivos colombianos + Pascua |
| `listar_reclamos()` | SELECT de `NV_RECLAMO` |

**Algoritmo de Pascua** (`_fecha_pascua(anio)`): Implementado con el algoritmo anónimo gregoriano para calcular festivos móviles colombianos (Semana Santa, Ascensión, Corpus Christi, Sagrado Corazón).

#### Sub-módulo: Rectificaciones (`rectificaciones.py`, `rectificaciones_views.py`)

**Estados:** `REGISTRADA` → `CONFIRMADA`

**Campos rectificables (21 campos definidos en `_CAMPOS_RECTIFICABLES`):**
`valor_inicial`, `valor_saldo`, `valor_mora`, `valor_cuota`, `cuotas_totales`, `cuotas_canceladas`, `cuotas_mora`, `estado_tu`, `edad_mora_tu`, `valor_real_pagado`, `obligacion_refinanciada`, `fecha_exigibilidad`, `anios_mora`, `cuotas_pagadas`, `estado_contrato`, `fecha_pago`, `modo_extincion`, `tipo_pago`, `n_reestructuraciones`, `naturaleza_reestr`, `edad_anterior`

**Funciones:**

| Función | Descripción |
|---|---|
| `crear_rectificacion(data, usuario)` | Valida campo y valor, crea novedad CORRECCION, INSERT en `NV_RECTIFICACION`, UPDATE en `NV_REPORTE_DETALLE` |
| `confirmar_rectificacion(id, confirmacion_tu, usuario)` | UPDATE estado a CONFIRMADA |
| `listar_rectificaciones()` | SELECT de `NV_RECTIFICACION` |
| `_validar_valor_corregido(campo, valor)` | Valida según tipo: `numero`, `fecha`, `codigo` |

#### Sub-módulo: Refinanciaciones (`refinanciaciones.py`, `refinanciaciones_views.py`)

**Responsabilidad:** Registrar una refinanciación: cierra la obligación original (`CIERRE_DEFINITIVO='S'`), crea una nueva obligación con número `REFI-{id}`.

**Funciones:**

| Función | Descripción |
|---|---|
| `crear_refinanciacion(data, usuario)` | Transacción atómica: cierra original, crea nueva obligación e inserta `NV_REFINANCIACION` |
| `listar_refinanciaciones()` | SELECT con `CONNECT BY` para profundidad de cadena de reestructuración |
| `obtener_refinanciacion(id)` | Detalle de una refinanciación |

**Estados de cierre según estado TU origen (`_CIERRE_POR_ESTADO`):**

| Estado origen | Estado cierre |
|---|---|
| 01 (Vigente), 08 (Inactivo) | 02 (Saldada) |
| 03 (Dudoso Recaudo), 06 (Castigada) | 07 (Cartera Recuperada) |

**Excepciones de dominio:**
`ObligacionNoEncontrada`, `ObligacionCerrada`, `ObligacionEliminada`, `TransicionNoPermitida`, `NaturalezaNoEncontrada`

---

### 4.7 `extraccion` — Lectura del sistema SAC

**Responsabilidad:** Acceso de solo lectura al esquema SAC de CENS para obtener deudores y créditos vigentes.

**Funciones (`repositorio.py`):**

| Función | Vista SAC |
|---|---|
| `deudores_vigentes()` | `V_DEUDOR_VIGENTE` |
| `creditos_energia()` | `V_CREDITO_REPORTABLE` |

Nota: las fechas en SAC son números julianos (`TO_DATE(TO_CHAR(n), 'J')`).

---

### 4.8 `config` — Configuración y utilidades transversales

**`bitacora.py`** — Auditoría:

| Función / Clase | Descripción |
|---|---|
| `registrar_bitacora(evento, tabla, objeto_id, detalle, usuario)` | INSERT en `NV_BITACORA`; usa `SEQ_NV_BITACORA.NEXTVAL` |
| `consultar_bitacora(desde, hasta, evento, usuario_id)` | SELECT paginado de `NV_BITACORA` |
| `tolerar_fallo_bitacora(evento)` | Context manager: captura excepciones de BD en la bitácora |
| `usuario_actual` | `ContextVar[Optional[Usuario]]` — evita threading de request |
| `EVENTOS` | Dict: clave → `(label, tipo_accion, modulo)` |

**Eventos de bitácora registrados:**

`INICIO_SESION`, `CIERRE_SESION`, `CAMBIO_CONTRASENA`, `RECUPERACION_CONTRASENA`, `RESTABLECIMIENTO_CONTRASENA`, `USUARIO_CREADO`, `USUARIO_ACTUALIZADO`, `CORTE_GENERADO`, `CORTE_VALIDADO`, `ENVIO_REGISTRADO`, `ARCHIVO_GENERADO`, `RESULTADOS_CARGADOS`, `CICLO_EJECUTADO`, `NOVEDAD_REGISTRADA`, `NOVEDAD_GESTIONADA`, `NOVEDAD_RECHAZADA`, `ELIMINACION_REACTIVADA`, `RECLAMO_REGISTRADO`, `RECLAMO_CERRADO`, `RECTIFICACION_REGISTRADA`, `RECTIFICACION_CONFIRMADA`, `REFINANCIACION_REGISTRADA`, y otros.

**`formatos.py`** — Utilidades de formato:

| Función | Descripción |
|---|---|
| `fecha_str(d)` | `date` → `"AAAA-MM-DD"` |
| `timestamp_str(dt)` | `datetime` → `"AAAA-MM-DD HH:MM:SS"` |
| `ahora_bogota()` | `datetime` con zona `America/Bogota` |
| `ahora_para_bd()` | `datetime` naive para INSERT en Oracle |
| `hoy_bogota()` | `date` con zona `America/Bogota` |
| `enmascarar_identificacion(nro)` | Muestra solo los últimos 4 dígitos |

---

## 5. API y endpoints

Todos los endpoints tienen el prefijo `/api/`. La autenticación es por sesión (`AutenticacionSesion`). Los permisos se indican con: **A** = `EsAdministrador`, **AN** = `EsAnalista`, **A/AN** = `EsAnalistaOAdministrador`.

### Autenticación y usuarios

| Método | Ruta | Vista | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/auth/csrf/` | `CsrfView` | Pública | Obtiene cookie CSRF |
| POST | `/api/auth/login/` | `InicioSesionView` | Pública | Inicio de sesión (throttling) |
| POST | `/api/auth/logout/` | `CierreSesionView` | Autenticado | Cierre de sesión |
| GET | `/api/auth/me/` | `UsuarioActualView` | Autenticado | Datos del usuario actual |
| PUT | `/api/auth/change-password/` | `CambioContrasenaView` | Autenticado | Cambio de contraseña |
| POST | `/api/auth/password-reset/` | `RecuperarPasswordView` | Pública | Solicitar recuperación por email |
| POST | `/api/auth/password-reset/confirm/` | `RestablecerPasswordView` | Pública | Confirmar nueva contraseña |
| GET | `/api/users/` | `GestionUsuariosView` | A | Listar usuarios |
| POST | `/api/users/` | `GestionUsuariosView` | A | Crear usuario |
| GET | `/api/users/{id}/` | `GestionUsuarioDetalleView` | A | Detalle de usuario |
| PATCH | `/api/users/{id}/` | `GestionUsuarioDetalleView` | A | Actualizar usuario |

### Parámetros y configuración

| Método | Ruta | ViewSet / Vista | Permiso | Descripción |
|---|---|---|---|---|
| GET/POST | `/api/conceptos/` | `ConceptoViewSet` | A/AN | Listar / crear conceptos |
| GET/PUT/DELETE | `/api/conceptos/{id}/` | `ConceptoViewSet` | A/AN | Detalle, actualizar, eliminar |
| GET/POST | `/api/grupos-conceptos/` | `GrupoConceptoViewSet` | A/AN | Listar / crear grupos |
| GET/PUT/DELETE | `/api/grupos-conceptos/{id}/` | `GrupoConceptoViewSet` | A/AN | Detalle, actualizar, eliminar |
| GET/PUT | `/api/entidad/` | `EntidadView` | A/AN | Datos de entidad |
| GET | `/api/estados/` | `EstadosTUView` | A/AN | Estados TransUnion |
| GET | `/api/homologacion-estados/` | `HomologacionEstadosView` | A/AN | Homologaciones SAC→TU |
| GET/PUT | `/api/homologacion-estados/{estado_sac}/` | `HomologacionEstadoView` | A/AN | Homologación específica |
| GET | `/api/catalogos/{nombre}/` | `CatalogoView` | A/AN | Catálogos de referencia |

### Cartera y extracción

| Método | Ruta | Acción | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/extracciones/` | `list` | A/AN | Listar cortes |
| POST | `/api/extracciones/` | `create` | A/AN | Generar nuevo corte |
| GET | `/api/extracciones/{id}/` | `retrieve` | A/AN | Detalle del corte |
| POST | `/api/extracciones/{id}/validar/` | `validar` | A/AN | Validar corte |
| POST | `/api/extracciones/{id}/registrar_envio/` | `registrar_envio` | A/AN | Marcar como enviado |
| GET | `/api/extracciones/{id}/archivo/` | `archivo` | A/AN | Descargar archivo plano |
| GET | `/api/extracciones/{id}/obligaciones/` | `obligaciones` | A/AN | Obligaciones del corte |
| GET | `/api/extracciones/ultima/` | `ultima` | A/AN | Último corte |
| GET | `/api/extracciones/{id}/validaciones/` | `validaciones` | A/AN | Inconsistencias del corte |
| DELETE | `/api/extracciones/{id}/` | `destroy` | A/AN | Eliminar borrador |
| GET | `/api/archivos/` | `list` | A/AN | Listar archivos cargados |
| GET | `/api/archivos/{id}/descarga/` | `descarga` | A/AN | Descargar archivo de respuesta |
| GET | `/api/archivos/{id}/resultados/` | `resultados` | A/AN | Resultados del cargue |

### Ciclo y obligaciones

| Método | Ruta | Acción | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/ciclos/` | `list` | A/AN | Listar ciclos |
| POST | `/api/ciclos/` | `create` | A/AN | Ejecutar ciclo |
| GET | `/api/ciclos/{id}/` | `retrieve` | A/AN | Detalle del ciclo |
| GET | `/api/obligaciones/` | `list` | A/AN | Listar obligaciones con filtros |
| GET | `/api/obligaciones/{id}/` | `retrieve` | A/AN | Detalle de obligación |
| GET | `/api/obligaciones/{id}/resumen/` | `resumen` | A/AN | Resumen de la obligación |
| GET | `/api/obligaciones/{id}/linea_tiempo/` | `linea_tiempo` | A/AN | Historial de estados |
| GET | `/api/matriz-estados/` | `MatrizEstadosView` | A/AN | Matriz de transiciones |
| GET | `/api/panel/resumen/` | `PanelView` | A/AN | Panel de control |

### Historial

| Método | Ruta | Acción | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/historial/reportes/` | `list` | A/AN | Listar reportes enviados |
| GET | `/api/historial/reportes/{id}/detalle/` | `detalle` | A/AN | Detalle paginado del reporte |
| GET | `/api/historial/deudores/` | `list` | A/AN | Búsqueda de deudores |
| GET | `/api/historial/deudores/{id}/` | `retrieve` | A/AN | Línea de tiempo del deudor |

### Novedades

| Método | Ruta | Acción | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/novedades/` | `list` | A/AN | Listar novedades |
| POST | `/api/novedades/` | `create` | AN | Crear novedad |
| POST | `/api/novedades/{id}/gestionar/` | `gestionar` | AN | Gestionar novedad |
| POST | `/api/novedades/{id}/rechazar/` | `rechazar` | AN | Rechazar novedad |
| GET | `/api/eliminaciones/` | `list` | A/AN | Listar eliminaciones |
| POST | `/api/eliminaciones/{id}/reactivar/` | `reactivar` | AN | Reactivar obligación |
| GET | `/api/reclamos/` | `list` | A/AN | Listar reclamos |
| POST | `/api/reclamos/` | `create` | AN | Crear reclamo |
| POST | `/api/reclamos/{id}/cerrar/` | `cerrar` | AN | Cerrar reclamo |
| GET | `/api/reclamos/{id}/insumo/` | `insumo` | A/AN | Generar insumo TXT |
| GET | `/api/rectificaciones/` | `list` | A/AN | Listar rectificaciones |
| POST | `/api/rectificaciones/` | `create` | AN | Crear rectificación |
| POST | `/api/rectificaciones/{id}/confirmar/` | `confirmar` | AN | Confirmar rectificación |
| GET | `/api/refinanciaciones/` | `list` | A/AN | Listar refinanciaciones |
| POST | `/api/refinanciaciones/` | `create` | AN | Crear refinanciación |

### Administración y auditoría

| Método | Ruta | Vista | Permiso | Descripción |
|---|---|---|---|---|
| GET | `/api/auditoria/` | `AuditoriaView` | A | Consultar bitácora |
| GET | `/api/salud/` | `SaludView` | Pública | Health check |

---

## 6. Modelos y estructuras de datos

### Tablas Oracle (esquema NEXOVOLT)

#### Usuarios y seguridad

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `USUARIOS_USUARIO` | `ID`, `EMAIL`, `NOMBRE`, `ROL`, `IS_ACTIVE`, `MUST_CHANGE_PASSWORD`, `PASSWORD` | Usuarios del sistema; contraseña con Argon2 |

#### Bitácora

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `NV_BITACORA` | `BITACORA_ID` (SEQ), `EVENTO`, `TABLA`, `OBJETO_ID`, `TIPO_ACCION`, `MODULO`, `DETALLE`, `USUARIO_ID`, `FECHA` | Registro de auditoría de todas las operaciones |

#### Parámetros

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `NV_PARAMETRO` | `CLAVE`, `VALOR` | Parámetros clave-valor de configuración |
| `NV_CONCEPTO_REPORTABLE` | `CONCEPTO_ID` (SEQ), `NOMBRE`, `DESCRIPCION` | Conceptos de cartera reportables |
| `NV_GRUPO_CONCEPTO` | `GRUPO_ID` (SEQ), `NOMBRE` | Grupos de conceptos para extracción |
| `NV_GRUPO_CONCEPTO_DET` | `GRUPO_ID`, `CONCEPTO_ID` | Relación N:M grupo-concepto |
| `NV_ESTADO_TU` | `CODIGO`, `DESCRIPCION`, `ACTIVO` | Estados válidos en TransUnion |
| `NV_HOMOLOGA_ESTADO` | `ESTADO_SAC`, `ESTADO_TU` | Mapeo SAC→TU |
| `NV_NATURALEZA_REESTR` | `CODIGO`, `DESCRIPCION`, `CONFIRMADO` | Catálogo naturalezas de reestructuración |
| `NV_TIPOLOGIA_RECLAMO` | `TIPOLOGIA_ID` (SEQ), `CODIGO`, `DESCRIPCION`, `CONFIRMADO` | Tipologías de reclamo |
| `NV_MOTIVO_ELIMINACION` | `MOTIVO_ID`, `CODIGO`, `DESCRIPCION` | Motivos de eliminación (Tabla 28 TU) |

#### Cartera y cortes

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `NV_CORTE` | `CORTE_ID` (SEQ), `FECHA_CORTE`, `FECHA_ENVIO`, `ESTADO` (BORRADOR/VALIDADO/ENVIADO/ENVIADO_CON_INCONSISTENCIAS/ANULADO), `TOTAL_REGISTROS`, `OBSERVACION`, `GRUPO_NOMBRE`, `USUARIO_ID` | Cortes de reporte |
| `NV_INCONSISTENCIA` | `INCONSISTENCIA_ID`, `CORTE_ID`, `OBLIGACION_ID`, `REGLA`, `DESCRIPCION` | Inconsistencias detectadas en validación |
| `NV_ARCHIVO` | `ARCHIVO_ID` (SEQ), `CORTE_ID`, `TIPO` (`ENVIO`/`RESPUESTA`), `NOMBRE`, `CONTENIDO` (BLOB), `FECHA_CARGUE`, `USUARIO_ID` | Archivos planos almacenados |
| `NV_CARGUE_RESULTADO` | `RESULTADO_ID`, `ARCHIVO_ID`, `TOTAL_REGISTROS`, `ACEPTADOS`, `RECHAZADOS`, `FECHA` | Resumen del procesamiento de archivo de respuesta |
| `NV_CARGUE_INCONSISTENCIA` | `INC_ID`, `ARCHIVO_ID`, `LINEA`, `CODIGO_ERROR`, `DESCRIPCION` | Detalle de rechazos en respuesta TU |

#### Obligaciones y ciclo

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `NV_OBLIGACION` | `OBLIGACION_ID` (SEQ), `CLIENTE_ID`, `NUMERO_PROCESO`, `NUMERO_OBLIGACION_TU`, `FECHA_INICIO`, `FECHA_CIERRE`, `CIERRE_DEFINITIVO`, `ELIMINADA` | Obligaciones de crédito |
| `NV_REPORTE_DETALLE` | `DETALLE_ID`, `CORTE_ID`, `OBLIGACION_ID`, `ESTADO_TU`, `EDAD_MORA`, `VALOR_SALDO`, `VALOR_MORA`, `VALOR_CUOTA`, `VALOR_INICIAL`, `DIAS_MORA`, `CUOTAS_MORA`, `NOMBRE_TITULAR`, `NUMERO_IDENTIFICACION`, y ~20 columnas adicionales | Snapshot de cada obligación por corte |
| `NV_CICLO` | `CICLO_ID` (SEQ), `FECHA_INICIO`, `FECHA_FIN`, `ESTADO`, `USUARIO_ID` | Ejecuciones del ciclo de procesamiento |
| `NV_CICLO_TRANSICION` | `TRANSICION_ID`, `CICLO_ID`, `OBLIGACION_ID`, `ESTADO_DESDE`, `ESTADO_HASTA`, `REGLA` | Transiciones aplicadas en cada ciclo |
| `NV_TRANSICION_ESTADO` | `ESTADO_DESDE`, `ESTADO_HASTA`, `PERMITIDA` | Matriz de transiciones permitidas (regla 713) |
| `NV_TITULAR` | `CLIENTE_ID`, `NOMBRES`, `PRIMER_APELLIDO`, `SEGUNDO_APELLIDO`, `NUMERO_IDENTIFICACION`, `TIPO_ID` | Datos del titular de la obligación |
| `NV_MARCA_CASTIGO` | `MARCA_ID` (SEQ), `OBLIGACION_ID`, `FECHA`, `USUARIO_ID` | Marcas de castigo contable |

#### Novedades

| Tabla | Columnas clave | Descripción |
|---|---|---|
| `NV_NOVEDAD` | `NOVEDAD_ID` (SEQ), `TIPO` (INCLUSION/ACTUALIZACION/CORRECCION/ELIMINACION), `SUJETO` (OBLIGACION/TITULAR), `OBLIGACION_ID`, `REFERENCIA`, `MOTIVO`, `MOTIVO_ELIMINACION_ID`, `VALORES_ENVIADOS`, `FECHA_DETECCION`, `ORIGEN`, `ESTADO` (PENDIENTE/GESTIONADA/RECHAZADA), `NUMERO_TRANSACCION_TU`, `FECHA_GESTION`, `MOTIVO_RECHAZO`, `USUARIO_ID`, `USUARIO_NOMBRE` | Registro central de novedades |
| `NV_ELIMINACION` | `ELIMINACION_ID` (SEQ), `OBLIGACION_ID`, `FECHA`, `MOTIVO_ID`, `NUMERO_TRANSACCION_TU`, `BLOQUEADA`, `FECHA_ACTIVACION`, `NUMERO_ACTIVACION_TU` | Eliminaciones de obligaciones |
| `NV_RECLAMO` | `RECLAMO_ID` (SEQ), `OBLIGACION_ID`, `TIPOLOGIA_ID`, `FECHA_RADICACION`, `OBSERVACION`, `ESTADO` (ABIERTO/CERRADO), `MARCACION_GENERADA`, `DESMARCACION_GENERADA`, `FECHA_LIMITE_RESPUESTA`, `RESULTADO`, `FECHA_CIERRE`, `OBSERVACION_CIERRE`, `USUARIO_ID`, `FECHA_REGISTRO` | Reclamos de deudores |
| `NV_RECTIFICACION` | `RECTIFICACION_ID` (SEQ), `NOVEDAD_ID`, `OBLIGACION_ID`, `CORTE_ID`, `CAMPO`, `VALOR_ANTERIOR`, `VALOR_CORREGIDO`, `JUSTIFICACION`, `MEDIO` (ACTUALIZACION_LINEA/PROCESO_ESPECIAL), `ESTADO` (REGISTRADA/CONFIRMADA), `CONFIRMACION_TU`, `USUARIO_ID` | Correcciones de datos en reportes enviados |
| `NV_REFINANCIACION` | `REFINANCIACION_ID` (SEQ), `OBLIGACION_ORIGEN_ID`, `OBLIGACION_NUEVA_ID`, `FECHA`, `NATURALEZA`, `N_CUOTAS`, `SALDO_REFINANCIADO`, `ORIGEN` (SAC/MANUAL), `USUARIO_ID`, `FECHA_REGISTRO` | Refinanciaciones de obligaciones |

### Vistas Oracle

| Vista | Descripción |
|---|---|
| `V_CALCULO_CORTE` | Calcula los valores a incluir en el próximo corte por obligación |
| `V_VALIDACION_CORTE` | Evalúa reglas de negocio sobre los datos del corte en curso |
| `V_MORA_OBLIGACION` | Situación de mora de cada obligación |
| `V_ULTIMO_REPORTE` | Último estado reportado de cada obligación |
| `V_REPORTE_TU` | Vista para generación del archivo plano TU |
| `V_DEUDOR_VIGENTE` | Vista SAC: deudores vigentes de CENS (solo lectura) |
| `V_CREDITO_REPORTABLE` | Vista SAC: créditos de energía reportables (solo lectura) |

### Secuencias Oracle (PKs)

`SEQ_NV_CORTE`, `SEQ_NV_BITACORA`, `SEQ_NV_CICLO`, `SEQ_NV_OBLIGACION`, `SEQ_NV_NOVEDAD`, `SEQ_NV_ELIMINACION`, `SEQ_NV_RECLAMO`, `SEQ_NV_RECTIFICACION`, `SEQ_NV_REFINANCIACION`, `SEQ_NV_ARCHIVO`, `SEQ_NV_CONCEPTO`, `SEQ_NV_GRUPO`

---

## 7. Seguridad y autenticación

### Autenticación basada en sesión

- **Backend:** `AutenticacionSesion(SessionAuthentication)` — extiende la autenticación de sesión de DRF.
- **Almacenamiento:** Sesión en base de datos Oracle (tabla `django_session`).
- **Duración:** Configurable con `DJANGO_SESSION_MINUTES` (default: 10 minutos de inactividad).
- **CSRF:** Obligatorio para todas las peticiones de escritura; cookie CSRF disponible en `GET /api/auth/csrf/`.

### Hashing de contraseñas

Argon2 (configurado como primer `PASSWORD_HASHERS` en `settings.py`).

### Control de acceso basado en roles (RBAC)

| Rol | Valor en BD | Clase de permiso DRF |
|---|---|---|
| Analista de cartera | `ANALISTA_CARTERA` | `EsAnalista` |
| Administrador | `ADMINISTRADOR` | `EsAdministrador` |
| Ambos | — | `EsAnalistaOAdministrador` |

Los permisos verifican `request.user.rol` directamente, sin grupos ni permisos de Django.

### Limitación de tasa (throttling)

| Throttle | Clase | Variable de entorno |
|---|---|---|
| Login global | `LimiteInicioSesion` | `DJANGO_LOGIN_RATE` |
| Login por correo | `LimiteInicioSesionPorCorreo` | (hash SHA-256 del email como clave de caché) |
| Recuperación de contraseña | `LimiteRecuperacion` | `DJANGO_PASSWORD_RESET_RATE` |

### Contraseña obligatoria al primer acceso

El middleware `CambioContrasenaObligatorio` verifica `request.user.must_change_password`. Si es `True`, bloquea todos los endpoints excepto `/api/auth/` y `/api/salud/` con HTTP 403.

### Variables de sesión de auditoría

La función `registrar_bitacora()` usa `ContextVar[Optional[Usuario]]` (`usuario_actual`) para pasar el usuario actual sin depender de threading de petición.

### Enmascaramiento de datos

La función `enmascarar_identificacion()` en `config/formatos.py` muestra solo los últimos 4 dígitos de cualquier número de identificación.

---

## 8. Integraciones externas

### Oracle Autonomous Database

| Parámetro | Variable de entorno |
|---|---|
| Usuario | `ORACLE_USER` |
| Contraseña | `ORACLE_PASSWORD` |
| DSN / servicio | `ORACLE_DSN` |
| Directorio del wallet | `ORACLE_WALLET_DIR` |
| Contraseña del wallet | `ORACLE_WALLET_PASSWORD` |

La conexión usa **Oracle Wallet** (certificados mTLS) montado como volumen de solo lectura en Docker (`./wallet:/app/wallet:ro`).

**Dos esquemas accedidos:**
- `NEXOVOLT`: lectura y escritura (tablas `NV_*`, vistas `V_*`).
- SAC (esquema de CENS): **solo lectura** a través de vistas `V_DEUDOR_VIGENTE` y `V_CREDITO_REPORTABLE`.

### TransUnion (archivo plano)

La integración con TransUnion es **asíncrona mediante archivos planos** (no API en tiempo real):

1. El sistema genera un archivo plano en formato del Manual Sector Real v34 (codificación windows-1252, registros de posición fija).
2. El analista descarga el archivo y lo envía manualmente a TransUnion.
3. TransUnion devuelve un archivo de respuesta que el analista carga al sistema.
4. El sistema parsea la respuesta e inserta en `NV_CARGUE_RESULTADO` y `NV_CARGUE_INCONSISTENCIA`.

### Correo electrónico (recuperación de contraseña)

Dos mecanismos configurables mutuamente excluyentes:

**SMTP directo:**
```
EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, EMAIL_USE_TLS, EMAIL_TIMEOUT
```

**Google Apps Script:**
```
DJANGO_APPS_SCRIPT_URL, DJANGO_APPS_SCRIPT_TOKEN
```

La función `crear_usuario()` en `usuarios/servicios.py` genera una contraseña temporal y la envía por correo usando `django.core.mail.send_mail`.

La URL de restablecimiento incluye `FRONTEND_URL` para construir el enlace que se envía al usuario.

---

## 9. Flujos de negocio

### 9.1 Ciclo de reporte a TransUnion

```
1. Extracción SAC
   extraccion/repositorio.py: deudores_vigentes(), creditos_energia()
   → Lee V_DEUDOR_VIGENTE y V_CREDITO_REPORTABLE del esquema SAC

2. Generación de corte
   POST /api/extracciones/
   cartera/servicios.py: generar_corte()
   → INSERT NV_CORTE (estado=BORRADOR)
   → INSERT masivo NV_REPORTE_DETALLE desde V_CALCULO_CORTE

3. Validación
   POST /api/extracciones/{id}/validar/
   cartera/servicios.py: validar_corte()
   → Lee V_VALIDACION_CORTE
   → INSERT NV_INCONSISTENCIA para cada falla
   → UPDATE NV_CORTE (estado=VALIDADO)

4. Generación de archivo plano
   GET /api/extracciones/{id}/archivo/
   cartera/servicios.py: generar_archivo()
   → Produce bytes windows-1252 con formato TU
   → INSERT NV_ARCHIVO (tipo=ENVIO, BLOB)

5. Registro de envío
   POST /api/extracciones/{id}/registrar_envio/
   cartera/servicios.py: registrar_envio()
   → UPDATE NV_CORTE (estado=ENVIADO o ENVIADO_CON_INCONSISTENCIAS)

6. Cargue de resultados
   POST (via ArchivoViewSet)
   cartera/servicios.py: cargar_resultados()
   → Parsea archivo de respuesta TU
   → INSERT NV_CARGUE_RESULTADO + NV_CARGUE_INCONSISTENCIA
```

### 9.2 Ciclo de procesamiento de obligaciones

```
POST /api/ciclos/
ciclo/servicios.py: ejecutar_ciclo()

Para cada obligación activa:
  1. Consulta estado actual en NV_REPORTE_DETALLE
  2. Aplica reglas RF10–RF47 según condición de la obligación
  3. Verifica transición contra NV_TRANSICION_ESTADO (regla 713)
  4. UPDATE NV_REPORTE_DETALLE con nuevo estado
  5. INSERT NV_CICLO_TRANSICION con la regla aplicada
  6. Si aplica, INSERT NV_NOVEDAD automática
```

**Reglas RF y sus condiciones de activación:**

| Regla | Condición | Acción |
|---|---|---|
| RF10 | Primera vez que se reporta la obligación | Aplica regla 881; fija estado inicial |
| RF11 | Obligación en mora activa | Recalcula `EDAD_MORA` según `_TRAMOS_EDAD` |
| RF12 | Pago total detectado (saldo=0, estado Vigente/Inactivo) | Cambia estado a 02 (Saldada) |
| RF13 | Movimiento posterior a cierre | Ajusta fechas y modo extinción |
| RF14 | Mora ≥ umbral de caducidad | Cambia estado a 03 (Dudoso Recaudo) |
| RF15 | Pago total en cartera castigada | Cambia estado a 07 (Cartera Recuperada) |
| RF17 | Pago parcial detectado | Actualiza valores de saldo y mora |
| RF45 | Criterio de castigo contable | Cambia estado a 06 (Castigada) |
| RF46 | Criterio de normalización | Revierte estado a 01 (Vigente) |
| RF47 | Pago de mora parcial | Actualiza cuotas en mora |

### 9.3 Gestión de novedades

```
Creación manual:
POST /api/novedades/
novedades/servicios.py: crear_novedad()
→ INSERT NV_NOVEDAD (estado=PENDIENTE)

Gestión (confirmación TU):
POST /api/novedades/{id}/gestionar/
novedades/servicios.py: gestionar_novedad()
→ UPDATE NV_NOVEDAD (estado=GESTIONADA, numero_transaccion_tu)

Rechazo:
POST /api/novedades/{id}/rechazar/
novedades/servicios.py: rechazar_novedad()
→ UPDATE NV_NOVEDAD (estado=RECHAZADA, motivo_rechazo)
```

### 9.4 Creación de refinanciación

```
POST /api/refinanciaciones/
novedades/refinanciaciones.py: crear_refinanciacion()

transaction.atomic():
  1. SELECT NV_OBLIGACION ... FOR UPDATE (verifica existencia, eliminada, cierre)
  2. SELECT NV_REPORTE_DETALLE → estado_actual, saldo_refinanciado
  3. Verifica estado_actual no sea cerrado (02,07) ni no permitido (04,10,11,12)
  4. Verifica existencia de NATURALEZA en NV_NATURALEZA_REESTR
  5. SELECT SEQ_NV_REFINANCIACION.NEXTVAL
  6. SELECT SEQ_NV_OBLIGACION.NEXTVAL → nueva_obligacion_id
  7. INSERT NV_OBLIGACION (nueva, con numero = "REFI-{refinanciacion_id}")
  8. INSERT NV_REFINANCIACION
  9. UPDATE NV_OBLIGACION original (CIERRE_DEFINITIVO='S', FECHA_CIERRE)
```

### 9.5 Proceso de reclamo

```
POST /api/reclamos/
novedades/reclamos.py: crear_reclamo()

1. Verifica que la obligación existe y no tiene reclamo ABIERTO
2. Verifica tipología en NV_TIPOLOGIA_RECLAMO
3. Calcula fecha_limite_respuesta = fecha_radicacion + 15 días hábiles
   (excluye domingos, sábados, festivos fijos colombianos y fechas de Pascua)
4. INSERT NV_RECLAMO

POST /api/reclamos/{id}/cerrar/
novedades/reclamos.py: cerrar_reclamo()
1. Verifica estado ABIERTO
2. UPDATE NV_RECLAMO (estado=CERRADO, resultado, fecha_cierre)
```

### 9.6 Rectificación de dato enviado

```
POST /api/rectificaciones/
novedades/rectificaciones.py: crear_rectificacion()

transaction.atomic():
  1. Verifica que el corte existe y está en estado ENVIADO
  2. Verifica que la obligación existe en ese corte
  3. Valida el campo rectificable y el valor corregido (tipo: numero/fecha/codigo)
  4. Si no se pasa novedad_id, crea automáticamente una NV_NOVEDAD tipo CORRECCION
  5. INSERT NV_RECTIFICACION
  6. UPDATE NV_REPORTE_DETALLE con el valor corregido

POST /api/rectificaciones/{id}/confirmar/
novedades/rectificaciones.py: confirmar_rectificacion()
→ UPDATE NV_RECTIFICACION (estado=CONFIRMADA, confirmacion_tu)
```

---

## 10. Configuración y despliegue

### Variables de entorno (`.env.example`)

| Variable | Descripción |
|---|---|
| `ORACLE_USER` | Usuario de la BD Oracle |
| `ORACLE_PASSWORD` | Contraseña de la BD |
| `ORACLE_DSN` | Nombre del servicio Oracle |
| `ORACLE_WALLET_DIR` | Ruta al directorio del wallet |
| `ORACLE_WALLET_PASSWORD` | Contraseña del wallet |
| `DJANGO_SECRET_KEY` | Clave secreta de Django |
| `DJANGO_DEBUG` | `True`/`False` |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos (coma-separados) |
| `DJANGO_SESSION_MINUTES` | Duración de sesión en minutos |
| `DJANGO_LOG_LEVEL` | Nivel de log (`INFO`, `DEBUG`, etc.) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes confiables para CSRF |
| `DJANGO_LOGIN_RATE` | Tasa de throttle en login (ej. `5/min`) |
| `DJANGO_NUM_PROXIES` | Número de proxies inversos |
| `DJANGO_PASSWORD_RESET_RATE` | Tasa de throttle en recuperación |
| `RECLAMO_CONTAR_DIA_RADICACION` | `True`/`False`: incluye el día de radicación en los 15 días hábiles |
| `FRONTEND_URL` | URL del frontend para email de recuperación |
| `DJANGO_APPS_SCRIPT_URL` | URL de Google Apps Script para correo |
| `DJANGO_APPS_SCRIPT_TOKEN` | Token de autenticación del Apps Script |
| `DJANGO_EMAIL_TIMEOUT` | Timeout en segundos para envío de correo |
| `EMAIL_HOST`, `EMAIL_PORT`, etc. | Configuración SMTP alternativa |

### Dockerfile

```dockerfile
FROM python:3.13-slim
# Usuario no-root "app"
# EXPOSE 8000
# Punto de entrada: entrypoint.sh (Gunicorn)
```

### docker-compose.yml

```yaml
services:
  web:
    build: .
    env_file: .env
    volumes:
      - ./wallet:/app/wallet:ro  # Oracle wallet, solo lectura
    ports:
      - "8000:8000"
```

### CI/CD (`.github/workflows/ci.yml`)

- **Trigger:** Todos los pushes y PRs a `main` y `dev`.
- **Runtime:** Python 3.13, Ubuntu latest.
- **Comando:** `pytest -q`.
- **Sin conexión real a Oracle:** Las pruebas usan cursores simulados (`tests/ayudas.py`) y el mock global de `registrar_bitacora` en `conftest.py`.

### Scripts SQL (DDL)

Los scripts son **repetibles** (`CREATE OR REPLACE` en vistas, bloques PL/SQL con `ALL_TABLES` para tablas). Cada script incluye reversa y consulta de verificación.

| Script | Contenido |
|---|---|
| `config/sql/08_vistas.sql` | Vistas `V_CALCULO_CORTE`, `V_VALIDACION_CORTE`, `V_MORA_OBLIGACION`, `V_ULTIMO_REPORTE`, `V_REPORTE_TU` |
| `config/sql/09_iter1_*.sql` | DDL de tablas de Iteración 1 |
| `config/sql/11_iter2_tablas_nuevas.sql` | DDL de 12 tablas nuevas de Iteración 2: `NV_ARCHIVO`, `NV_CARGUE_RESULTADO`, `NV_CARGUE_INCONSISTENCIA`, `NV_NATURALEZA_REESTR`, `NV_REFINANCIACION`, `NV_MARCA_CASTIGO`, `NV_TIPOLOGIA_RECLAMO`, `NV_RECLAMO`, `NV_MOTIVO_ELIMINACION`, `NV_NOVEDAD`, `NV_ELIMINACION`, `NV_RECTIFICACION`; también amplía el constraint `ESTADO` de `NV_CORTE` para incluir `ENVIADO_CON_INCONSISTENCIAS` |

---

## 11. Pruebas

### Organización

```
tests/
├── ayudas.py                           # usuario_con_rol(rol) → MagicMock
├── aceptacion/
│   ├── ayudas.py                       # Utilidades de aceptación
│   ├── test_hu_a_ca_a1_extraccion.py   # HU: extracción de datos SAC
│   ├── test_hu_a_ca_a4_ciclo_de_corte.py  # HU: ciclo de corte completo
│   └── test_hu_a_ca_a6_parametros.py   # HU: parametrización
├── test_autenticacion.py               # Login, logout, throttling, cambio contraseña
├── test_auditoria.py                   # Middleware RegistroAuditoria, AuditoriaView
├── test_bitacora.py                    # registrar_bitacora(), consultar_bitacora()
├── test_catalogos_panel_linea_tiempo.py  # Catálogos, panel, línea de tiempo
├── test_configuracion.py               # Settings y configuración general
├── test_correo_apps_script.py          # Integración con Google Apps Script
├── test_flujo_extraccion.py            # Flujo completo de corte y extracción
├── test_formatos.py                    # fecha_str(), enmascarar_identificacion()
├── test_gestion_usuarios.py            # CRUD de usuarios
├── test_logging_config.py              # Configuración de logging
├── test_matriz_estados.py              # Matriz de transiciones de estado
├── test_paginacion.py                  # parsear_paginacion()
├── test_repositorio.py                 # deudores_vigentes(), creditos_energia()
├── test_salud.py                       # GET /api/salud/
└── test_sql_marcadores.py              # Verificación AST de marcadores SQL
```

Y tests dentro de cada app:
- `usuarios/tests.py`
- `parametros/tests.py`
- `cartera/tests.py`
- `ciclo/tests.py`
- `historial/tests.py`
- `novedades/tests.py`

### Convenciones de pruebas

1. **Sin conexión real a Oracle:** Se usa un cursor simulado (`tests/ayudas.py`). El fixture global `conftest.py` hace mock de `config.auditoria.registrar_bitacora` para todos los tests.
2. **`test_sql_marcadores.py`:** Recorre el AST de todos los archivos `.py` del proyecto (excluyendo `tests/`, `migrations/`, `scripts/`, `.venv/`) y falla si encuentra `:1`, `:nombre` u otro marcador Oracle, o un `%` sin escapar en sentencias SQL.
3. **Pruebas de aceptación:** Cubren historias de usuario completas con flujos de varios pasos.

### Fixture global (`conftest.py`)

```python
# Aplica autouse=True a todos los tests
# patch("config.auditoria.registrar_bitacora")
```

---

## 12. Relaciones entre componentes

### Dependencias entre apps Django

```
config ←────────────── todos los módulos
   │  (bitacora, formatos, paginacion, auditoria)
   │
usuarios ←──────────── todos los módulos (permisos)
   │
parametros ←─────────── cartera, ciclo (conceptos y grupos)
   │
extraccion ←─────────── cartera (datos SAC para generar_corte)
   │
cartera ←────────────── ciclo (NV_REPORTE_DETALLE, NV_CORTE)
   │                └── novedades/rectificaciones (NV_REPORTE_DETALLE)
   │
ciclo ←──────────────── novedades (crear_novedad_automatica)
   │
historial ──────────── (solo lectura, sin dependencias de escritura)
   │
novedades ──────────── (auto-contenido excepto config y usuarios)
```

### Relaciones entre tablas Oracle (clave foránea conceptual)

```
USUARIOS_USUARIO
   └── referenciado por: NV_BITACORA.USUARIO_ID
                         NV_CORTE.USUARIO_ID
                         NV_CICLO.USUARIO_ID
                         NV_NOVEDAD.USUARIO_ID
                         NV_RECLAMO.USUARIO_ID
                         NV_RECTIFICACION.USUARIO_ID
                         NV_REFINANCIACION.USUARIO_ID
                         NV_ARCHIVO.USUARIO_ID

NV_OBLIGACION
   └── referenciado por: NV_REPORTE_DETALLE.OBLIGACION_ID
                         NV_CICLO_TRANSICION.OBLIGACION_ID
                         NV_NOVEDAD.OBLIGACION_ID
                         NV_ELIMINACION.OBLIGACION_ID
                         NV_RECLAMO.OBLIGACION_ID
                         NV_RECTIFICACION.OBLIGACION_ID
                         NV_REFINANCIACION.OBLIGACION_ORIGEN_ID
                         NV_REFINANCIACION.OBLIGACION_NUEVA_ID
                         NV_MARCA_CASTIGO.OBLIGACION_ID

NV_CORTE
   └── referenciado por: NV_REPORTE_DETALLE.CORTE_ID
                         NV_INCONSISTENCIA.CORTE_ID
                         NV_ARCHIVO.CORTE_ID
                         NV_RECTIFICACION.CORTE_ID

NV_ARCHIVO
   └── referenciado por: NV_CARGUE_RESULTADO.ARCHIVO_ID
                         NV_CARGUE_INCONSISTENCIA.ARCHIVO_ID

NV_CICLO
   └── referenciado por: NV_CICLO_TRANSICION.CICLO_ID

NV_NOVEDAD
   └── referenciado por: NV_RECTIFICACION.NOVEDAD_ID

NV_NATURALEZA_REESTR
   └── referenciado por: NV_REFINANCIACION.NATURALEZA

NV_TIPOLOGIA_RECLAMO
   └── referenciado por: NV_RECLAMO.TIPOLOGIA_ID

NV_MOTIVO_ELIMINACION
   └── referenciado por: NV_NOVEDAD.MOTIVO_ELIMINACION_ID
                         NV_ELIMINACION.MOTIVO_ID

NV_TITULAR (esquema SAC o NEXOVOLT)
   └── referenciado por: NV_OBLIGACION.CLIENTE_ID (vía joins)
```

### Serializers DRF por módulo

| Módulo | Serializer | Uso |
|---|---|---|
| `novedades/serializers.py` | `NovedadSerializer`, `NovedadCreateSerializer`, `NovedadGestionarSerializer`, `NovedadRechazarSerializer`, `EliminacionSerializer`, `EliminacionReactivarSerializer` | Novedades y eliminaciones |
| `novedades/refinanciaciones_serializers.py` | `RefinanciacionSerializer`, `RefinanciacionCreateSerializer`, `ObligacionOriginalSerializer`, `ObligacionNuevaSerializer`, `NaturalezaSerializer`, `ModoExtincionSerializer` | Refinanciaciones |
| Por app inline | Serializers definidos dentro de `views.py` para reclamos, rectificaciones y otros | Validación HTTP |

### Excepciones de dominio por módulo

| Módulo | Excepciones |
|---|---|
| `usuarios/servicios.py` | `UsuarioYaExiste`, `UsuarioNoEncontrado`, `AutodesactivacionProhibida`, `CambioRolProhibido`, `TokenInvalido`, `EnvioCorreoFallido` |
| `novedades/rectificaciones.py` | `RectificacionNoEncontrada`, `CorteNoEncontrado`, `ObligacionNoEncontrada`, `CorteNoEnviado`, `NovedadNoValida`, `RectificacionYaConfirmada`, `RectificacionDatoInvalido` |
| `novedades/reclamos.py` | `ReclamoNoEncontrado`, `ReclamoYaCerrado`, `ObligacionNoEncontrada`, `TipologiaNoEncontrada`, `ObligacionConReclamoAbierto`, `InsumoCambiado` |
| `novedades/refinanciaciones.py` | `ObligacionNoEncontrada`, `ObligacionCerrada`, `ObligacionEliminada`, `TransicionNoPermitida`, `NaturalezaNoEncontrada` |
| `historial/servicios.py` | `ReporteNoEncontrado`, `ObligacionNoEncontrada` |

Todas las excepciones de dominio son capturadas en la capa de Vista y convertidas a respuestas HTTP con `{"detail": "..."}` o por campo, en español.

---

*Fin del documento. Generado a partir del análisis directo del código fuente del repositorio `backend` (rama `dev`, commit `17f5583`).*
