# Plan de pruebas — Iteración 3 (HU-E)

**NexoVolt · HU-E: consulta, analítica y cumplimiento normativo (RF32–RF34, RF36–RF42, RF56) · Responsable: Santiago (Líder de QA) · Versión 1, 30/11/2026**

Extiende el plan maestro de la Iteración 2 (`docs/pruebas/plan-maestro-iteracion2.md`): se mantienen los niveles de prueba, la regla de independencia, el manejo de defectos (DF, MJ, UX) y los criterios de entrada y salida. Aquí van solo los casos de HU-E, los responsables independientes y lo que falta confirmar. Los casos salen de la *Distribución de RF de la Iteración 3* (28/11/2026); lo que ese documento no precisa queda marcado **por confirmar** y no se inventa.

Entrega: miércoles 3 de diciembre de 2026, 10:00 a. m.

## 1. Responsables independientes

Nadie prueba lo que implementó. Santiago es codesarrollador del backend de RF40–RF42 y Omar del frontend de RF36 y RF40–RF42, así que esos RF los prueba otra persona.

| RF | Implementan | Backend y SQL | Frontend | Aceptación |
|---|---|---|---|---|
| RF32, RF33, RF34 | Clara y Dilan (backend) · Johan y Angel (frontend) | Santiago | Omar | Santiago |
| RF36, RF37, RF56 | Clara (backend) · Johan y Omar (frontend) | Santiago | Santiago | Santiago |
| RF38, RF39 | Clara (backend) · Johan y Angel (frontend) | Santiago | Omar | Omar |
| RF40, RF41, RF42 | Clara y Santiago (backend) · Johan y Omar (frontend) | Dilan | Dilan | Dilan |

*Propuesta: confirmar en el Project que Dilan tenga horas para la prueba de RF40–RF42 (hoy tiene las tareas 155, 157 y 159).*

## 2. Datos de prueba

Se reutilizan los **datos de prueba v2** (`extraccion/sql/03_datos_prueba_v2.sql`, escenarios E1–E18) y se agregan estos escenarios para HU-E (tarea 155, Santiago y Dilan). Todos ficticios.

| N.º | Escenario | Para |
|---|---|---|
| E19 | Obligación nueva en mora, con correo del titular y sin notificación previa | RF36, RF38 |
| E20 | Obligación nueva en mora, **sin** correo del titular | RF36 |
| E21 | Obligación notificada hace menos del plazo (días hábiles) | RF36 |
| E22 | Obligación notificada hace más del plazo | RF36 |
| E23 | Obligación cuya fecha de caducidad venció ayer | RF37 |
| E24 | Obligación cuya fecha de caducidad vence mañana | RF37 |
| E25 | Tres obligaciones activas con score en cada rango del semáforo (aprox. 10, 50 y 85) | RF40, RF42 |
| E26 | Obligación con saldo mayor que el valor inicial | RF40 |
| E27 | Historial de 6 cortes enviados con mora variable (para la evolución mensual) | RF38, RF40 |

Para la prueba de rendimiento (tarea 159) se generan además 5.000 obligaciones ficticias con `npm run datos:prueba -- --cantidad 5000` o un script equivalente en Oracle de desarrollo.

## 3. Casos

Formato: ID · caso · resultado esperado. Cada caso incluye, además, la comprobación del rol contrario donde aplique (pantalla «Acceso restringido», API 403).

### RF32 · Consulta avanzada de obligaciones

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-01 | Filtrar por estado 03 | Solo obligaciones en 03, paginado `{ total, resultados }` con `?limite` y `?desplazamiento` |
| CP-E-02 | Filtrar por rango de meses (`desde` y `hasta`) | Solo las del rango. **Por confirmar:** qué fecha se filtra (fecha de corte, de ingreso o de exigibilidad) |
| CP-E-03 | Filtrar por número de obligación (completo y parcial) | Coinciden por número; sin distinguir mayúsculas |
| CP-E-04 | Filtrar por número de identificación | Encuentra la obligación, y la respuesta la trae **enmascarada** (`******0001`), nunca completa |
| CP-E-05 | Filtros combinados sin resultados | `total: 0`, `resultados: []`; la pantalla muestra el estado vacío |
| CP-E-06 | Parámetros inválidos (estado 99, `desde` posterior a `hasta`, `limite` 500) | 400 con `{ detail }` (formato de paginación inválida del contrato 0.9.3) |
| CP-E-07 | Filtro por semáforo del score (RF42) | Solo las del color pedido |

### RF33 · Exportación a Excel o CSV

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-08 | Exportar a `.xlsx` una consulta | `Content-Type` de Excel, `Content-Disposition` con nombre `.xlsx`, encabezados en español y tantas filas como el `total` de la consulta (sin paginar) |
| CP-E-09 | Exportar a CSV | Abre bien en Excel con tildes y ñ. **Por confirmar:** separador (`;` o `,`) y codificación (UTF-8 con BOM) |
| CP-E-10 | La exportación respeta los mismos filtros de RF32 | Mismas obligaciones que la consulta en pantalla |
| CP-E-11 | Identificación en el archivo | Enmascarada |
| CP-E-12 | Exportar el histórico de un corte (`corte_id`) | Las filas de ese corte; corte inexistente → 404 |
| CP-E-13 | Formato no soportado (`?formato=pdf`) | 400 con mensaje en español |

### RF34 · Respaldo del archivo enviado a TransUnion

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-14 | Generar el archivo plano de un corte | Queda un respaldo con el corte, la fecha, el usuario y el hash SHA-256; el hash coincide con el del archivo descargado |
| CP-E-15 | Regenerar el archivo del mismo corte | Queda un respaldo nuevo y el anterior se conserva. **Por confirmar** con el diseño de Clara |
| CP-E-16 | Falla el guardado del respaldo | No se entrega un archivo sin respaldo (todo en la misma transacción) |
| CP-E-17 | El contenido respaldado | Igual byte a byte al archivo generado, en Windows-1252 |

### RF36 · Notificación previa al deudor

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-18 | E19: notificar una obligación nueva en mora | Se envía el correo (Apps Script) y se registran fecha, canal y estado `ENVIADA` |
| CP-E-19 | E20: notificar sin correo del titular | No se envía; mensaje claro; queda `PENDIENTE`. **Por confirmar** el canal alternativo |
| CP-E-20 | E21: notificada hace menos del plazo | Esa obligación se bloquea en la validación del corte (correctiva). Plazo: `DIAS_PREAVISO` (hoy 20) **en días hábiles, por confirmar con jurídica** |
| CP-E-21 | E22: notificada hace más del plazo | No bloquea |
| CP-E-22 | Notificar otra vez con una notificación vigente | 409 con mensaje en español |
| CP-E-23 | Falla el servicio de correo | No queda `ENVIADA`; se informa el error y se puede reintentar |
| CP-E-24 | Obligación al día, o que ya se reportó en mora antes | `NO REQUERIDA`; no bloquea |
| CP-E-25 | Conteo de días hábiles con festivos de Colombia | Los festivos no cuentan. **Por confirmar** la fuente de festivos |

### RF37 · Caducidad del dato negativo

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-26 | Cálculo de la fecha de caducidad | Fecha base + el plazo de RF56. **Por confirmar con jurídica:** la fecha base y el plazo (el documento dice «4 años desde la extinción»; la Ley 2157 también habla del doble de la mora y de 8 años desde la exigibilidad) |
| CP-E-27 | Comando de caducidad con `--simular` | Lista lo que caducaría y no cambia nada |
| CP-E-28 | E23: obligación caducada | Se registra la eliminación (RF50), queda en la bitácora y no vuelve a reportarse |
| CP-E-29 | Correr el comando dos veces | No duplica eliminaciones |
| CP-E-30 | E24: vence mañana | No se elimina (frontera) |

### RF56 · Parámetros de notificación y caducidad

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-31 | El Administrador cambia el plazo de notificación y el de caducidad | Se guardan, quedan en la bitácora y CP-E-20 y CP-E-26 cambian de resultado sin tocar código |
| CP-E-32 | Valores inválidos (0, negativo, texto) | 400 por campo |
| CP-E-33 | El Analista intenta cambiarlos | 403 |

### RF38 · Dashboard ejecutivo

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-34 | KPIs con los datos de prueba | El total de activas cuadra; la suma por estado es igual al total; la evolución trae 6 meses (E27); las notificaciones pendientes coinciden con CP-E-18 a CP-E-19 |
| CP-E-35 | Sin cortes ni obligaciones | Todo en cero, sin error 500; la pantalla muestra el estado vacío |
| CP-E-36 | Rol | **Por confirmar** si el Administrador lo ve (hoy `GET /panel/resumen/` es solo del Analista) |
| CP-E-37 | Rendimiento con 5.000 obligaciones | Responde dentro del umbral. **Por confirmar** el umbral (RNF de rendimiento) |

### RF39 · Drill-down del dashboard

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-38 | Clic en el estado 03 | Abre la consulta con `?estado=03`, sin recargar la página, y la tabla muestra solo esas |
| CP-E-39 | Abrir el detalle y volver | Se conserva el filtro |
| CP-E-40 | Exportar lo que se ve | Mismas filas que la tabla (RF33) |

### RF40 · Cálculo del score de riesgo

Fórmula del documento, con los pesos por defecto (edad 40 %, historial 30 %, saldo 30 %):
`score = 0,4 × (edad/14 × 100) + 0,3 × min(veces/5, 1) × 100 + 0,3 × (saldo/valor inicial) × 100`, redondeado a dos decimales.

| ID | Edad (Tabla 9) | Veces en mora | Saldo relativo | Score esperado | Semáforo |
|---|---|---|---|---|---|
| CP-E-41 | 00 | 0 | 0,00 | 0,00 | Verde |
| CP-E-42 | 14 | 5 | 1,00 | 100,00 | Rojo |
| CP-E-43 | 07 | 2 | 0,50 | 47,00 | Amarillo |
| CP-E-44 | 01 | 1 | 0,20 | 14,86 | Verde |
| CP-E-45 | 12 | 10 | 0,90 | 91,29 | Rojo |

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-46 | E26: saldo mayor que el valor inicial | El saldo relativo se limita a 1. **Por confirmar** |
| CP-E-47 | Valor inicial en cero | No hay división por cero: el saldo relativo vale 0. **Por confirmar** |
| CP-E-48 | Obligaciones cerradas (02, 07) o eliminadas | No reciben score |
| CP-E-49 | Calcular dos veces el mismo corte | Reemplaza el resultado, no lo duplica |

### RF41 · Parametrización del score

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-50 | El Administrador cambia los pesos (50/25/25) | Se guardan, quedan en la bitácora y el score del último corte se recalcula (el caso de CP-E-43 pasa de 47,00 a 47,50) |
| CP-E-51 | Pesos que no suman 100 o negativos | 400 por campo; no se recalcula nada |
| CP-E-52 | El Analista intenta cambiarlos | 403 |

### RF42 · Visualización del score

| ID | Caso | Resultado esperado |
|---|---|---|
| CP-E-53 | Fronteras del semáforo: 33, 34, 66 y 67 | 33 verde, 34 amarillo, 66 amarillo, 67 rojo |
| CP-E-54 | Scores con decimales entre rangos (33,40 y 33,60) | **Por confirmar:** con dos decimales hay valores entre 33 y 34. Propuesta: el semáforo usa el score redondeado a entero (33,40 → verde; 33,60 → amarillo) |
| CP-E-55 | Detalle de la obligación (`GET /obligaciones/{id}/`) | Trae `score_riesgo` y `semaforo` |
| CP-E-56 | Histograma del dashboard | La suma de los tres rangos es igual al total de obligaciones activas con score |
| CP-E-57 | Accesibilidad | El semáforo no depende solo del color: lleva el número y el texto «Riesgo bajo / medio / alto» (contraste AA) |

## 4. Trazabilidad

| RF | Casos | N.º |
|---|---|---|
| RF32 | CP-E-01 a CP-E-07 | 7 |
| RF33 | CP-E-08 a CP-E-13 | 6 |
| RF34 | CP-E-14 a CP-E-17 | 4 |
| RF36 | CP-E-18 a CP-E-25 | 8 |
| RF37 | CP-E-26 a CP-E-30 | 5 |
| RF56 | CP-E-31 a CP-E-33 | 3 |
| RF38 | CP-E-34 a CP-E-37 | 4 |
| RF39 | CP-E-38 a CP-E-40 | 3 |
| RF40 | CP-E-41 a CP-E-49 | 9 |
| RF41 | CP-E-50 a CP-E-52 | 3 |
| RF42 | CP-E-53 a CP-E-57 | 5 |
| **Total** | | **57** |

## 5. Observaciones antes de codificar

| N.º | Observación | Dueño |
|---|---|---|
| OBS-E-01 | Los prompts de la distribución piden TypeScript y styled-components (el frontend es JavaScript con Tailwind), variables `:nombre` y `ROWNUM` de cx_Oracle (el backend exige `%s` y lo vigila `tests/test_sql_marcadores.py`), paginación `page_size` (el proyecto usa `?limite` y `?desplazamiento`) y un enmascarado «4 caracteres + ***» (la regla es `******0001`). Hay que adaptarlos antes de usarlos | Todo el equipo |
| OBS-E-02 | Las tablas nuevas (tarea 152, Angel) están al final del cronograma (3 dic), pero el backend las necesita desde el bloque E1 (30 nov) | Angel · Clara |
| OBS-E-03 | RF36: la base ya tendría `NV_NOTIFICACION`, la vista `V_PREAVISO_PENDIENTE` y el parámetro `DIAS_PREAVISO` (script base 01, no versionado). Confirmar en Oracle antes de crear `NV_NOTIFICACION_PREVIA`, para no duplicar | Angel · Clara |
| OBS-E-04 | RF38: `GET /panel/resumen/` ya entrega la distribución por estado y varios conteos. Conviene ampliarlo en vez de crear un `/dashboard/` paralelo | Clara · Johan |
| OBS-E-05 | RF37: las obligaciones en 02 y 07 ya no se reportan (RF13, RF16) y la permanencia del dato negativo la administra TransUnion. Confirmar con jurídica qué debe hacer NexoVolt al caducar y desde qué fecha se cuenta | Johan (tarea 125) |
| OBS-E-06 | Numeración: en las fichas de la Iteración 2, RF56 era «oportunidad y caducidad del dato negativo»; aquí RF56 son los parámetros y RF37 la caducidad. Hay además una rama vieja `feature/RF37-tabla-9-consolidacion`. Confirmar contra el FP-15 | Johan · Santiago |
| OBS-E-07 | RF40 menciona `NV_CORTE_HISTORIAL` y RF37 `FECHA_EXTINCION`, que no existen. El historial está en `NV_REPORTE_DETALLE` (una fila por obligación y corte) y la fecha de cierre en `NV_OBLIGACION.FECHA_CIERRE` | Clara |
