# Plan de pruebas — Iteración 3 (HU-E)

**NexoVolt · HU-E: consulta, analítica y cumplimiento normativo (RF32–RF34, RF36–RF42, RF56) · Responsable: Santiago (Líder de QA) · Versión 3, 04/12/2026**

Extiende el plan maestro de la Iteración 2 (`docs/pruebas/plan-maestro-iteracion2.md`): se mantienen los niveles de prueba, la regla de independencia, el manejo de defectos (DF, MJ, UX) y los criterios de entrada y salida. Aquí van solo los casos de HU-E, los responsables independientes y lo que falta confirmar.

**Fuente de los casos.** La versión 1 (30/11/2026) seguía la *Distribución de RF de la Iteración 3*. Esta versión sigue el **contrato 0.11** del frontend (`docs/contrato/openapi.yaml`, decisiones 29 a 31 de su README), que toma los mockups de las pantallas 16 a 23 y el FP-15 y reemplaza a la 0.10. Lo que el contrato no precisa queda **por confirmar** y no se inventa.

**Versión 3 (04/12/2026).** El contrato 0.12 (decisión 32 de su README) adopta las formas que implementó el backend: los avisos previos, la revisión jurídica y el score ya no traen resumen, último aviso ni las obligaciones de cada deudor; la pantalla los calcula o no los muestra. Cambian por eso CP-E-56, CP-E-79, CP-E-80, CP-E-90, CP-E-106, CP-E-108 y CP-E-111. Además: CP-E-85 sigue la guía C-41 («8 años o más»), los datos E19 a E31 ya están en `extraccion/sql/04_datos_prueba_hu_e.sql` (con E31, nuevo) y se registra DF-07.

## 0. Qué cambió frente a la versión 1

| Tema | Versión 1 | Versión 2 (contrato 0.11) |
|---|---|---|
| RF32 | Filtros sobre la lista de obligaciones | Consulta de una obligación: datos, archivos en que se incluyó y cumplimiento (pantalla 16) |
| RF33 | Exportar la tabla en Excel o CSV | Seis reportes complementarios y el histórico de una obligación, en Excel o PDF (pantalla 17) |
| RF34 | Respaldo del archivo | Respaldo del archivo y de la información fuente, con verificación y descarga; sin respaldo no se registra el envío (pantalla 18) |
| RF36, RF37 | Notificación con 20 días hábiles que bloqueaba la validación; RF37 era la caducidad | Aviso previo con **20 días calendario** por correo, SMS o carta; lo que no cumple se **retiene** del archivo. RF37 es la fecha, el medio y el contacto del aviso (pantalla 19) |
| RF56 | Parámetros de notificación y caducidad | Revisión jurídica a los 18 meses y 8 años (guía C-41, pantalla 23) |
| RF38, RF39 | KPI y drill-down | Dashboard filtrable por fechas y rango de mora, con ranking (pantalla 20) |
| RF40, RF41, RF42 | Score por obligación (40/30/30) y semáforo 33/66 | Score **por deudor** con cuatro variables (35/25/25/15), umbral 60 y niveles. RF41 es ver el score (pantalla 21) y RF42, sus parámetros (pantalla 22) |

**Numeración.** Un caso que sigue vigente conserva su ID, aunque cambie su resultado esperado o el RF al que pertenece. Los que ya no aplican están en la sección 4 y su ID no se reutiliza. Los nuevos empiezan en CP-E-58.

## 1. Responsables independientes

Nadie prueba lo que implementó.

| RF | Implementan | Backend y SQL | Frontend | Aceptación |
|---|---|---|---|---|
| RF32, RF33 | Dilan, Johan y Clara (backend) · Johan (frontend) | Santiago | Omar | Santiago |
| RF34 | Clara y Dilan (backend) · Johan (frontend) | Santiago | Omar | Santiago |
| RF36, RF37, RF56 | Clara (backend) · Johan, Omar y Angel (frontend) | Santiago | Santiago | Santiago |
| RF38, RF39 | Clara (backend) · Johan y Angel (frontend) | Santiago | Omar | Omar |
| RF40, RF41, RF42 | Clara (backend) · Johan, Omar y Angel (frontend) | Santiago | Santiago | Santiago |

Las tablas (script 28) son de Angel; las verifica quien prueba el backend de cada RF. Angel también hizo los componentes `SituacionAvisoBadge` (RF36), `BarrasHorizontales` (RF38) y `ScoreBar` (RF42), por lo que en esos RF prueba otra persona (OBS-E-10).

*RF40–RF42 pasan a Santiago: Clara reescribió el cálculo (`ciclo/score.py`, PR #130) y del score de la 0.10 que hizo Santiago no queda código (OBS-E-17). Si Dilan tiene horas, puede tomar la prueba de frontend.*

## 2. Datos de prueba

Se reutilizan los **datos de prueba v2** (`extraccion/sql/03_datos_prueba_v2.sql`, escenarios E1–E18) y se agregan estos para HU-E (tarea 155): `extraccion/sql/04_datos_prueba_hu_e.sql`, con lo esperado de cada escenario en `README_datos_prueba_hu_e.md`. Todos ficticios. `C` es la fecha de corte: el 30/09/2026 (corte 901 de los datos v2).

| N.º | Escenario | Para |
|---|---|---|
| E19 | Obligación en mora, con correo del titular y sin aviso; entra en el corte. Sin celular, para no enviar SMS a un número que pueda existir | RF36, RF37, RF38 |
| E20 | Obligación en mora, **sin** celular ni correo del titular, sin aviso | RF36, RF37 |
| E21 | Obligación en mora con un solo aviso, en `C − 19` días | RF36 |
| E22 | Obligación en mora con un solo aviso, en `C − 20` días | RF36 |
| E23 | Nunca reportada en negativo, con exigibilidad a 18 meses exactos de `C` (30/03/2025 para el corte 30/09/2026) | RF56 |
| E24 | Igual que E23, un día más antigua (29/03/2025) | RF56 |
| E25 | Tres deudores con score en cada nivel: CP-E-101 (Medio), CP-E-102 (Bajo) y CP-E-105 (Alto) | RF40, RF41 |
| E26 | Un deudor con dos obligaciones abiertas, y otro deudor con el **mismo nombre** y distinta identificación | RF40 |
| E27 | 12 cortes enviados con mora, saldos y abonos variables | RF38, RF40 |
| E28 | Obligación con un aviso rebotado y ningún otro | RF36 |
| E29 | Obligaciones con exigibilidad a 8 años exactos de `C` (30/09/2018, con aviso a tiempo) y un día menos (01/10/2018) | RF56 |
| E30 | Ya reportada en negativo en un corte enviado, con 24 meses desde la exigibilidad | RF56 |
| E31 | Un deudor con 10 obligaciones con 0, 1, 29, 30, 89, 90, 179, 180, 359 y 360 días de mora | RF38, RF39 |

Para la prueba de rendimiento (tarea 159) se agregan 5.000 obligaciones ficticias con 12 meses de historia (`extraccion/sql/05_datos_rendimiento_hu_e.sql`); el procedimiento está en `docs/pruebas/informe-rendimiento-iteracion3.md`.

## 3. Casos

Formato: ID · caso · resultado esperado. La columna «Cambio» dice si el caso queda igual que en la versión 1, si cambió o si es nuevo. Todas las rutas cuelgan de `/api/`.

### RF32 · Consulta de una obligación (pantalla 16)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-03 | `GET /obligaciones/?q=` con un número de obligación completo o parcial, o con el nombre del titular | Encuentra las que contienen el texto; el nombre, sin distinguir mayúsculas | Cambió |
| CP-E-04 | `q` con los últimos dígitos de la identificación | Encuentra la obligación y la respuesta trae la identificación **enmascarada** (`******0001`) | Cambió |
| CP-E-05 | `q` sin coincidencias | `total: 0`, `resultados: []`; la pantalla muestra el estado vacío | Cambió |
| CP-E-06 | Paginación inválida (`limite=500`) | 400 con `{ detail }` | Cambió |
| CP-E-58 | `GET /obligaciones/{id}/reportes/` | Archivos en que se incluyó la obligación, del más reciente al más antiguo; `[]` si ninguno. Ver OBS-E-14 | Nuevo |
| CP-E-59 | `GET /obligaciones/{id}/cumplimiento/` de una obligación al día o cerrada | `en_mora: false`; `situacion_aviso`, `alerta_juridica` y `retencion` en `null` | Nuevo |
| CP-E-60 | Cumplimiento de E19 | `situacion_aviso: SIN_AVISO`, `retencion: AVISO_PREVIO`, `avisos: []` | Nuevo |
| CP-E-61 | Obligación inexistente en las dos rutas | 404 con `{ detail }` | Nuevo |
| CP-E-62 | El Administrador llama a las dos rutas, o nadie ha iniciado sesión | 403 y 401; la pantalla muestra «Acceso restringido» | Nuevo |

### RF33 · Reportes complementarios en Excel o PDF (pantalla 17)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-08 | `POST /reportes-complementarios/` en `XLSX` y su descarga | 201; la descarga trae el `Content-Type` de Excel, `Content-Disposition` con nombre `.xlsx`, encabezados en español y tantas filas como `filas` | Cambió |
| CP-E-11 | Identificación de los titulares en todos los reportes | Enmascarada | Igual |
| CP-E-12 | `HISTORICO_OBLIGACION` con `obligacion_id`, y otro tipo con un corte que no existe | El histórico sale con `corte_id: null`; el corte inexistente da 404 «Corte no encontrado.» | Cambió |
| CP-E-13 | Formato no soportado (`CSV`) | 400 `{ formato: ["Elige Excel o PDF."] }` | Cambió |
| CP-E-63 | `POST` en `PDF` y su descarga | `application/pdf`; abre con tildes y ñ y con varias páginas | Nuevo |
| CP-E-64 | `GET /reportes-complementarios/tipos/` con `corte_id` y sin él | Los seis tipos; `filas` coincide con las del archivo generado; sin `corte_id`, el último corte | Nuevo |
| CP-E-65 | `HISTORICO_OBLIGACION` sin `obligacion_id`, o un tipo desconocido | 400 en el campo | Nuevo |
| CP-E-66 | `DEUDORES_ALTO_RIESGO` | Los mismos deudores que `GET /score/?nivel=ALTO`. Hoy sale sin filas, hasta que exista el score por deudor | Nuevo |
| CP-E-67 | Descargar dos veces el mismo reporte, y auditoría | Los dos archivos son iguales byte a byte; generar queda en la auditoría como `exportacion` | Nuevo |
| CP-E-68 | Un texto que empieza por `=`, `+`, `-` o `@` en el Excel | No se ejecuta como fórmula | Nuevo |
| CP-E-69 | Rol contrario | 403 al Administrador | Nuevo |

### RF34 · Respaldos (pantalla 18)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-14 | Generar el archivo plano de un corte | `Archivo.respaldo` trae la copia; su SHA-256 coincide con el del archivo descargado | Cambió |
| CP-E-15 | Regenerar el archivo del mismo corte | `GET /respaldos/` lista del más reciente al más antiguo. **Por confirmar:** si se conservan varias copias del mismo archivo (la tabla no tiene `UNIQUE (ARCHIVO_ID)`) | Cambió |
| CP-E-16 | Falla el guardado del respaldo | No queda un archivo sin respaldo (misma transacción) | Igual |
| CP-E-17 | Contenido de `GET /respaldos/{id}/descarga/` | Igual byte a byte al archivo generado, en Windows-1252, con `X-Hash-SHA256` | Cambió |
| CP-E-70 | `POST /respaldos/{id}/verificar/` sobre una copia sana | `integro: true`, `verificado_en` con la fecha, y queda en la auditoría | Nuevo |
| CP-E-71 | Verificar una copia alterada en la base de desarrollo | `integro: false` | Nuevo |
| CP-E-72 | `registrar-envio` de un archivo sin respaldo | 409 con `code: sin_respaldo`; el corte no cambia | Nuevo |
| CP-E-73 | Conteos de la información fuente | `obligaciones_fuente` cuenta incluidas **y retenidas**; `pagos`, los pagos del corte | Nuevo |
| CP-E-74 | Respaldo inexistente y rol contrario | 404; 403 al Administrador | Nuevo |

### RF36 y RF37 · Aviso previo al deudor (pantalla 19)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-18 | E19: `POST /avisos-previos/` con `CORREO` | 201; `ENVIADO`, con fecha, medio, contacto **enmascarado** y quién lo envió (RF37); queda en la auditoría | Cambió |
| CP-E-19 | E20: `SMS` sin celular registrado | 422 con `code: sin_contacto`; no se registra el aviso | Cambió |
| CP-E-20 | E21: aviso 19 días antes del corte | `FUERA_DE_PLAZO`; se **retiene** del archivo, sale como `advertencia` en `RETENCION_AVISO_PREVIO` y **no bloquea** la validación de las demás | Cambió |
| CP-E-21 | E22: aviso exactamente 20 días antes | `A_TIEMPO`; se reporta | Cambió |
| CP-E-22 | Enviar un recordatorio después de un aviso a tiempo | Sigue `A_TIEMPO`: cuenta cualquier aviso válido dentro del plazo, no solo el último | Cambió |
| CP-E-23 | Falla el servicio de notificaciones | 502 con `code: servicio_notificaciones`; no se registra el aviso y se puede reintentar | Cambió |
| CP-E-24 | Obligación al día o cerrada | No aparece en el panel de avisos ni se retiene | Cambió |
| CP-E-25 | Plazo que cruza fines de semana y festivos | Se cuentan **días calendario**: el resultado es el mismo que en CP-E-20 y CP-E-21 | Cambió |
| CP-E-75 | `CARTA` con `fecha_entrega` de hoy o anterior | 201, `ENTREGADO` | Nuevo |
| CP-E-76 | `CARTA` sin fecha o con fecha futura | 400 en `fecha_entrega` | Nuevo |
| CP-E-77 | E28: solo un aviso rebotado | `REBOTADO`; se retiene; `puede_reportar_desde: null` | Nuevo |
| CP-E-78 | `POST /avisos-previos/masivo/` | Envía por correo a las `SIN_AVISO` que tienen correo; las rebotadas y las que no tienen correo se saltan y se informan. `enviados` coincide con `numeros_obligacion`. **No cumple hoy: DF-07** | Nuevo |
| CP-E-79 | `GET /avisos-previos/?fecha_corte=` | Lista de las obligaciones en mora del corte con `situacion_aviso`, `puede_reportar_desde` y `retencion`. Sin `fecha_corte`, 400 (0.12). El resumen y la fecha límite los calcula la pantalla | Cambió |
| CP-E-80 | Obligaciones que entran en el corte (E19) | `ingresa_en_corte: true`, con su `obligacion_id`; las que ya venían, `false` | Cambió |
| CP-E-81 | Cambiar `PLAZO_AVISO_PREVIO` en `NV_PARAMETRO` | CP-E-20 y CP-E-21 cambian de resultado sin tocar código | Nuevo |
| CP-E-82 | `fecha_corte` mal escrita y rol contrario | 400 en el campo; 403 al Administrador | Nuevo |

### RF56 · Revisión jurídica (pantalla 23)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-83 | E23: 18 meses exactos, nunca reportada en negativo | Sin alerta (la regla es **más de** 18 meses) | Nuevo |
| CP-E-84 | E24: 18 meses y un día | `PRIMER_REPORTE_TARDIO`. Cumple desde la corrección de DF-06 | Nuevo |
| CP-E-85 | E29: 8 años exactos y un día menos | El primero da `DATO_CADUCADO` (guía C-41: «8 años o más»); el segundo, `PRIMER_REPORTE_TARDIO`. El contrato dice «más de 8 años»: OBS-E-18 | Nuevo |
| CP-E-86 | E30: ya reportada en negativo, con 24 meses | Sin `PRIMER_REPORTE_TARDIO` | Nuevo |
| CP-E-87 | Alerta sin concepto | Retenida con `REVISION_JURIDICA` y listada en `RETENCION_REVISION_JURIDICA`, sin bloquear el corte | Nuevo |
| CP-E-88 | `PUT /revision-juridica/{numero}/` con `REPORTAR`, y sin aviso a tiempo | Deja de retenerse por jurídica, pero sigue retenida por `AVISO_PREVIO` | Nuevo |
| CP-E-89 | `REPORTAR` con aviso a tiempo | `retencion: null`; se reporta | Nuevo |
| CP-E-90 | `NO_REPORTAR` | Sigue retenida por `REVISION_JURIDICA` | Nuevo |
| CP-E-91 | Dos conceptos sucesivos | Vale el más reciente y el anterior se conserva | Nuevo |
| CP-E-92 | `PUT` sin referencia, o de una obligación sin alerta | 400 en `referencia`; 404 «Esta obligación no tiene alerta jurídica.» | Nuevo |
| CP-E-93 | Auditoría y rol contrario | El concepto queda en la auditoría; 403 al Administrador | Nuevo |

### RF38 y RF39 · Dashboard de cartera (pantalla 20)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-34 | `GET /dashboard/` con los datos de prueba | La suma de `por_estado` y la de `por_edad_mora` son iguales a `indicadores.obligaciones` | Cambió |
| CP-E-35 | Sin cortes ni obligaciones | Todo en cero, `fecha_corte: null`, sin error 500; la pantalla muestra el estado vacío | Cambió |
| CP-E-36 | Rol contrario | 403 al Administrador (el contrato lo deja solo al Analista) | Cambió |
| CP-E-37 | Rendimiento con 5.000 obligaciones | Responde dentro del umbral. **Por confirmar** el umbral (RNF de rendimiento) | Igual |
| CP-E-94 | Cada `rango_mora`, con días 0, 1, 29, 30, 89, 90, 179, 180, 359 y 360 | Cada obligación cae en un solo rango; cambian indicadores, distribuciones y ranking | Nuevo |
| CP-E-95 | `desde` y `hasta` | Solo recortan `evolucion`; los indicadores siguen siendo los del último corte | Nuevo |
| CP-E-96 | `orden=monto` y `orden=dias` | Ranking ordenado por ese criterio, con máximo 8 deudores | Nuevo |
| CP-E-97 | Filtro inválido | 400 en el campo. **Por confirmar:** `desde` posterior a `hasta` | Nuevo |
| CP-E-98 | Formato de los valores | Montos enteros (no texto) y `porcentaje_mora` con un decimal; sin saldo no divide por cero | Nuevo |

### RF40 · Score de riesgo por deudor

Cada variable va de 0 a 100 y se suma con su peso; el resultado es un entero de 0 a 100:

`score = 35 % × min(veces/12, 1) + 25 % × min(monto/3.000.000, 1) + 25 % × ((tendencia + 3)/6, entre 0 y 1) + 15 % × min(pagos/6, 1)`, por 100.

Nivel: `ALTO` desde el umbral, `MEDIO` desde el umbral − 25, `BAJO` el resto. Los topes, los pesos y el umbral están **por confirmar con CENS**.

| ID | Veces en mora | Monto promedio | Tendencia | Pagos parciales | Score | Nivel (umbral 60) |
|---|---|---|---|---|---|---|
| CP-E-99 | 0 | 0 | −3 | 0 | 0 | Bajo |
| CP-E-100 | 12 | 3.000.000 | +3 | 6 | 100 | Alto |
| CP-E-101 | 6 | 1.500.000 | 0 | 3 | 50 | Medio |
| CP-E-102 | 3 | 600.000 | +1 | 1 | 33 | Bajo |
| CP-E-103 | 12 | 9.000.000 | +5 | 10 | 100 (todo en el tope) | Alto |
| CP-E-104 | 0 | 0 | 0 | 0 | 13 (12,5 redondeado hacia arriba; ver OBS-E-15) | Bajo |
| CP-E-105 | 7 | 3.100.000 | +3 | 2 | 75 | Alto |

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-48 | Obligaciones cerradas (02, 07) o eliminadas | No suman al score; un deudor sin obligaciones abiertas no aparece | Cambió |
| CP-E-49 | Recalcular el mismo corte | El mismo resultado, sin duplicar deudores | Cambió |
| CP-E-106 | E26: deudor con dos obligaciones | Una sola fila, que suma las dos (0.12 no trae la lista de obligaciones del deudor) | Nuevo |
| CP-E-107 | E26: dos deudores con el mismo nombre y distinta identificación | Dos filas: se agrupa por identificación, no por nombre (OBS-E-16) | Nuevo |
| CP-E-108 | `factor_principal` | Lo calcula la pantalla con los topes de `ciclo/score.py` (0.12): la variable que más puntos ponderados aporta. **Por confirmar** el desempate | Nuevo |
| CP-E-109 | Deudor con menos de 12 cortes | **Por confirmar** si se divide entre 12 o entre los cortes que tiene | Nuevo |
| CP-E-110 | El score no decide el reporte | Un deudor en `ALTO` y uno en `BAJO` se reportan igual | Nuevo |

### RF41 · Ver el score (pantalla 21)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-53 | Fronteras con umbral 60: 34, 35, 59 y 60 | 34 bajo, 35 medio, 59 medio, 60 alto | Cambió |
| CP-E-56 | `GET /score/` | `total` = deudores en `resultados`, del score más alto al más bajo. El resumen por nivel lo calcula la pantalla (0.12) | Cambió |
| CP-E-57 | Accesibilidad | El nivel no depende solo del color: lleva el número y el texto (contraste AA) | Cambió |
| CP-E-111 | `?nivel=ALTO` y `?nivel=OTRO` | Solo los de alto riesgo; el inválido da 400 | Nuevo |
| CP-E-112 | `deudores_alto_riesgo`, `avisos_pendientes` y `revision_juridica_pendiente` en `GET /panel/resumen/` | Coinciden con `/score/`, `/avisos-previos/` y `/revision-juridica/` | Nuevo |
| CP-E-113 | Rol contrario | 403 al Administrador en `GET /score/` | Nuevo |

### RF42 · Parámetros del score (pantalla 22)

| ID | Caso | Resultado esperado | Cambio |
|---|---|---|---|
| CP-E-50 | El Administrador cambia los pesos a 40/30/20/10 | Se guardan y quedan en el historial y la auditoría; CP-E-102 pasa de 33 a 31 y CP-E-101 sigue en 50 | Cambió |
| CP-E-51 | Pesos que no suman 100, negativos, mayores que 100 o con decimales | 400: la suma en `non_field_errors`, los demás en su campo; no se guarda nada | Cambió |
| CP-E-52 | El Analista intenta guardar o simular, o ver el historial | 403. Sí puede leer `GET /parametros/score/` | Cambió |
| CP-E-114 | Umbral 0, 1, 100 y 101 | 1 y 100 se guardan; 0 y 101 dan 400 en `umbral` | Nuevo |
| CP-E-115 | `POST /parametros/score/simular/` | `alto_riesgo` y `alto_riesgo_actual`, sin cambiar los parámetros ni el historial | Nuevo |
| CP-E-116 | `GET /parametros/score/historial/` | Del más reciente al más antiguo, con fecha, usuario y detalle | Nuevo |
| CP-E-117 | Umbral de 25 o menos | El nivel medio empieza en 0 o menos y ningún deudor queda en `BAJO`. **Por confirmar** si se permite | Nuevo |

## 4. Casos retirados

Ya no corresponden al contrato 0.11. Sus ID no se reutilizan.

| Casos | Motivo |
|---|---|
| CP-E-01, CP-E-02, CP-E-07 | RF32 ya no es un filtro sobre la lista. El filtro por estado queda en la regresión de la Iteración 2 |
| CP-E-09, CP-E-10 | RF33 ya no exporta en CSV ni la tabla en pantalla |
| CP-E-26 a CP-E-30 | No hay caducidad automática: la permanencia después del pago la calcula TransUnion, y la de las insolutas es `DATO_CADUCADO` (RF56) |
| CP-E-31, CP-E-32, CP-E-33 | No hay pantalla de parámetros de notificación. El plazo se cubre con CP-E-81 |
| CP-E-38, CP-E-39, CP-E-40 | RF39 ya no es el drill-down |
| CP-E-41 a CP-E-47 | Score por obligación. Los reemplazan CP-E-99 a CP-E-105. Los usan `ciclo/score.py` y `tests/test_score_riesgo.py` (OBS-E-17) |
| CP-E-54, CP-E-55 | El score es entero y por deudor: no hay decimales entre rangos ni score en el detalle de la obligación |

## 5. Trazabilidad

| RF | Casos vigentes | N.º |
|---|---|---|
| RF32 | CP-E-03 a CP-E-06, CP-E-58 a CP-E-62 | 9 |
| RF33 | CP-E-08, CP-E-11 a CP-E-13, CP-E-63 a CP-E-69 | 11 |
| RF34 | CP-E-14 a CP-E-17, CP-E-70 a CP-E-74 | 9 |
| RF36, RF37 | CP-E-18 a CP-E-25, CP-E-75 a CP-E-82 | 16 |
| RF56 | CP-E-83 a CP-E-93 | 11 |
| RF38, RF39 | CP-E-34 a CP-E-37, CP-E-94 a CP-E-98 | 9 |
| RF40 | CP-E-48, CP-E-49, CP-E-99 a CP-E-110 | 14 |
| RF41 | CP-E-53, CP-E-56, CP-E-57, CP-E-111 a CP-E-113 | 6 |
| RF42 | CP-E-50 a CP-E-52, CP-E-114 a CP-E-117 | 7 |
| **Total vigentes** | | **92** |

Retirados: 25. En total, 117 ID usados.

## 6. Estado al 04/12/2026

Revisado contra `dev` del backend (`4ba2f93`). Todo HU-E está fusionado.

| RF | Backend | Pendiente |
|---|---|---|
| RF32, RF33 | En `dev` (PR #116; OBS-E-14 en el #136) | — |
| RF34 | En `dev` (PR #132; fechas en el #137) | — |
| RF36, RF37 | En `dev` | DF-07 |
| RF56 | En `dev` (PR #129); DF-06 corregido | — |
| RF38, RF39 | En `dev` (PR #126) | — |
| RF40–RF42 | En `dev` (PR #130); score entero en el #139 | — |

**Ejecutado el 04/12/2026:** las pruebas independientes de las reglas puras (`tests/aceptacion/test_hu_e_reglas_independientes.py`, PR #140, 41 casos de RF36, RF56, RF40, RF41 y RF42): cumplen todas, con el score de `dev` y con el del #139.

**Listo para ejecutar** (PR #140): los datos E19 a E31, la aceptación contra la API (`scripts/aceptacion_hu_e.py`, 71 comprobaciones) y el rendimiento (tarea 159). Falta correrlos contra Oracle de desarrollo con una cuenta de Analista y una de Administrador.

El informe `docs/pruebas/informe-qa-iteracion3-angel.md` (frontend) reúne las suites de las pantallas 16 a 23 con mocks, que traen las pruebas de quien implementó. Sirve como evidencia de «pruebas del dueño»; la prueba independiente de cada caso la ejecuta el responsable de la sección 1 y cita su CP-E.

## 7. Defectos abiertos

| Código | RF y caso | Descripción | Severidad | Dueño |
|---|---|---|---|---|
| DF-06 | RF56, CP-E-84 | La alerta de 18 meses llega hasta casi un mes tarde. **Entrada:** corte 30/09/2026, obligación en mora nunca reportada en negativo, exigibilidad 29/03/2025 (18 meses y un día). **Esperado:** `PRIMER_REPORTE_TARDIO`. **Obtenido:** sin alerta; solo alerta desde el 28/02/2025. **Causa:** `meses_entre` (`ciclo/cumplimiento.py`) trunca a meses enteros de 30,44 días y luego compara `> 18`. `mesesEntre` del mock (`src/mocks/datos/iteracion3.js`) hace lo mismo. Conviene comparar fechas, no meses truncados. **Corregido:** el backend compara fechas de calendario (`_agregar_meses`, José Luis, `96d8266`) y el mock también (`sumarMeses`); los casos límite tienen pruebas en los dos repos | Alta: se puede reportar sin la revisión jurídica | Clara (o quien integre RF56) · Johan (mock) |
| DF-07 | RF36, CP-E-78 | El envío masivo se detiene en la primera obligación sin correo. **Entrada:** corte con obligaciones `SIN_AVISO`, una de ellas sin correo (con los datos v2 del corte 901: E8, `2241-3302`). **Pasos:** `POST /avisos-previos/masivo/` con `fecha_corte`. **Esperado:** envía a las que tienen correo, salta las demás y dice cuáles se enviaron. **Obtenido:** recorre las obligaciones por número y envía hasta la primera sin correo; ahí la API responde 422 `sin_contacto` y no dice cuáles ya salieron, aunque quedan registradas. Con los datos v2 no envía ninguna. **Causa:** `enviar_avisos_previos_masivos` (`ciclo/cumplimiento.py`) no captura `ContactoNoDisponible` por obligación | Media: no llega nada errado a TransUnion, pero el Analista no sabe qué se envió | Clara |

## 8. Observaciones

| N.º | Observación | Dueño | Estado |
|---|---|---|---|
| OBS-E-01 | Los prompts de la distribución chocan con las convenciones del proyecto (TypeScript, `:nombre`, `page_size`, enmascarado) | Todo el equipo | Abierta |
| OBS-E-02 | Las tablas nuevas estaban al final del cronograma | Angel · Clara | Cerrada: script 28 en `dev` (PR #115) |
| OBS-E-03 | La base ya tendría `NV_NOTIFICACION`, `V_PREAVISO_PENDIENTE` y `DIAS_PREAVISO` (script base 01, no versionado); el script 28 agregó `NV_AVISO_PREVIO` y `PLAZO_AVISO_PREVIO`. Confirmar en Oracle que no queden dos tablas o dos plazos en uso | Angel · Clara | Abierta |
| OBS-E-04 | RF38: ampliar `/panel/resumen/` o crear `/dashboard/` | Clara · Johan | Cerrada: el contrato 0.11 define `/dashboard/` y además amplía el panel |
| OBS-E-05 | Qué hacer al caducar y desde qué fecha se cuenta | Johan · jurídica | Abierta: la eliminación automática se retiró; el tratamiento de `DATO_CADUCADO` sigue pendiente con jurídica |
| OBS-E-06 | Numeración de RF37 y RF56 | Johan · Santiago | Cerrada con el contrato 0.11 (RF37, registro del aviso; RF56 propuesto, revisión jurídica). El encabezado del script 28 todavía llama RF41 a la parametrización |
| OBS-E-07 | Tablas y columnas que no existen (`NV_CORTE_HISTORIAL`, `FECHA_EXTINCION`) | Clara | Cerrada: los casos que las usaban se retiraron |
| OBS-E-08 | Alinear este plan con el contrato 0.11 | Santiago | Cerrada con esta versión |
| OBS-E-09 | Repetir la aceptación contra Oracle de desarrollo cuando estén los endpoints | Santiago · Omar · Dilan | En curso: datos E19 a E31 y `scripts/aceptacion_hu_e.py` listos (PR #140); falta ejecutarlos en Oracle de desarrollo |
| OBS-E-10 | El informe de pantallas con mocks cubre RF36, RF38 y RF42, donde su autor hizo componentes, y no cita casos CP-E. Falta la prueba independiente de la sección 1 | Santiago · Omar · Dilan | Abierta |
| OBS-E-11 | `docs/contrato/openapi.yaml` está en 0.11 en el frontend y en 0.9.7 en el backend; deben ser idénticos | Johan · José Luis | Cerrada: los dos quedan en la 0.12, que adopta las formas que implementó el backend (decisión 32) |
| OBS-E-12 | `docs/CAMBIOS_GUIA_TU.md` (C-39, C-41, C-42) se cita en el contrato y en el código, pero no está en ningún repo | Johan | Cerrada: el extracto con las reglas legales (C-39 a C-44) quedó en `docs/CAMBIOS_GUIA_TU.md` del backend. La guía completa sigue siendo privada |
| OBS-E-13 | El informe llama `DF-01` a un fallo del mock de RF54 en 7 pruebas. `DF-01` de la Iteración 2 es otro defecto (cierre por pago total, RF15). Las suites `contrato.test.js` y `reportePage.test.jsx` pasan el 03/12 con el frontend en `f61490a` y el CI está en verde | Angel | Abierta |
| OBS-E-14 | `GET /obligaciones/{id}/reportes/` busca por corte (`NV_REPORTE_DETALLE`). Cuando el archivo retenga obligaciones, una retenida saldría como incluida | Johan · Clara | Cerrada: con copia de respaldo (RF34) se mira si el número está en los registros tipo 2 del archivo; los archivos anteriores a RF34 se siguen tomando por el corte |
| OBS-E-15 | Redondeo del score: `round()` de Python lleva 12,5 a 12 y el mock a 13. El backend debe redondear hacia arriba. Además, un deudor sin mora obtiene 13 puntos, porque una tendencia estable vale la mitad: confirmar con CENS | Clara · Santiago · CENS | Redondeo cerrado: el score es entero con la mitad hacia arriba en el backend y en el contrato 0.12 (CP-E-104 da 13). Sigue abierto con CENS si un deudor sin mora debe valer 13 |
| OBS-E-16 | El mock agrupa los deudores por nombre, y dos homónimos se sumarían. El backend debe agrupar por identificación | Johan · Clara | Cerrada: el backend agrupa por identificación y el mock también (score y ranking del dashboard); prueba de CP-E-107 en el frontend |
| OBS-E-17 | `ciclo/score.py` y `tests/test_score_riesgo.py` (PR #112) calculan el score de la 0.10. Se rehacen por deudor con CP-E-99 a CP-E-110; el PR #122 los usa, así que hay que acordar quién hace cada parte | Santiago · Clara | Cerrada: Clara reescribió los dos por deudor (PR #130) y el #122 se cerró. Santiago queda como responsable independiente de RF40–RF42 |
| OBS-E-18 | El esquema `AlertaJuridica` del contrato dice «más de 8 años»; la guía (C-41, `docs/CAMBIOS_GUIA_TU.md`) y el código dicen «8 años o más». A los 8 años exactos el backend da `DATO_CADUCADO` (CP-E-85). Alinear el texto del contrato con la guía | Johan | Abierta |
| OBS-E-19 | Tendencia del score: si el deudor no tiene fila en el corte de hace dos meses, se cuenta como 0 cuotas. Una obligación que apareció hace poco con 3 o más cuotas en mora queda con tendencia +3 (en los datos E19 a E31, E26 y E30). Confirmar con CENS si es lo esperado | Clara · CENS | Abierta |
| OBS-E-20 | Riesgo de rendimiento R-1: el cumplimiento del corte (panel, avisos previos, revisión jurídica y validación) hace una subconsulta por obligación sobre `NV_REPORTE_DETALLE` por `OBLIGACION_ID`. Se confirma o descarta con la medición de la tarea 159 | Santiago · Clara | Abierta |
