# NexoVolt · Datos de prueba de HU-E (Iteración 3, tarea 155)

**Responsable:** Santiago Cepeda (Líder de QA)
**Esquemas:** `SAC` y `NEXOVOLT` (Oracle de desarrollo)
**Casos que cubren:** los CP-E de aceptación de `docs/pruebas/plan-pruebas-iteracion3.md` (escenarios E19 a E31)

Todo es ficticio: clientes 900119 a 900134, obligaciones 900119 a 900144 con número `PRU-E…`, correos `@example.com` y ningún celular.

## 1. Orden

> Solo en desarrollo. Nunca en la base de CENS.

```text
1. Requisitos: scripts 24, 28 y 29 aplicados y datos v2 cargados (03_datos_prueba_v2.sql, corte 901).
2. Sección 0 de 04_datos_prueba_hu_e.sql: revisar que (a) no salgan otros cortes ENVIADOS entre
   oct 2025 y sep 2026 ni posteriores, (b) el 901 exista y (c) aparezcan las 38 columnas.
3. @extraccion/sql/04_datos_prueba_hu_e.sql
4. Prueba de aceptación: scripts/aceptacion_hu_e.py (ver su encabezado).
5. @extraccion/sql/04_limpiar_datos_prueba_hu_e.sql   (y después, si se quiere, la limpieza v2)
```

## 2. Cómo funciona

- **C = 30/09/2026**, el corte 901 de los datos v2, que queda como el último corte enviado.
- El script agrega **11 cortes enviados** anteriores (990001 = 31/10/2025 … 990011 = 31/08/2026). Con el 901 son 12 cortes mensuales, que usan el score (RF40) y la evolución del dashboard (RF38).
- Registra la **actualización mensual del 901** (`NV_CICLO`) con la hora actual. Así, la consulta de cumplimiento, los avisos y la revisión jurídica se evalúan sobre el 901. Mientras estén cargados estos datos, el 901 es la «última actualización» de la base de desarrollo; si alguien corre otra, las consultas pasan a ese corte.
- No pasa por la extracción del SAC: las reglas de HU-E leen `NV_REPORTE_DETALLE`, `NV_AVISO_PREVIO` y `NV_CONCEPTO_JURIDICO`. La fecha de exigibilidad es la que calcula `ciclo/cumplimiento.py`: corte − días de mora.
- Si después se genera el corte del 31/10/2026, sus obligaciones abiertas llegan a ese corte por arrastre desde el 901 (RF21). Con esos datos se prueba la retención en el archivo (CP-E-20 y CP-E-87): E19, E20 y E28 siguen sin aviso válido.

## 3. Escenarios y resultado esperado en el corte 901

Calculado con las funciones del backend en `dev` (`4ba2f93`) sobre estos mismos datos. Plazo del aviso: 20 días.

| Escenario | Obligación | Qué tiene | Situación del aviso | Alerta jurídica | Retención | Casos |
|---|---|---|---|---|---|---|
| E19 | `PRU-E19` | En mora 45 días, con correo, sin aviso; entra en el corte (inició el 05/09) | `SIN_AVISO` | — | `AVISO_PREVIO` | CP-E-18, CP-E-60, CP-E-80 |
| E20 | `PRU-E20` | En mora, sin correo ni celular | `SIN_AVISO` | — | `AVISO_PREVIO` | CP-E-19 |
| E21 | `PRU-E21` | Aviso entregado el 11/09 (19 días antes) | `FUERA_DE_PLAZO`, puede reportar desde 01/10 | — | `AVISO_PREVIO` | CP-E-20, CP-E-75 |
| E22 | `PRU-E22` | Aviso entregado el 10/09 (20 días antes) | `A_TIEMPO`, desde 30/09 | — | — | CP-E-21, CP-E-22 |
| E23 | `PRU-E23` | Exigibilidad 30/03/2025 (18 meses exactos), aviso a tiempo | `A_TIEMPO` | — | — | CP-E-83 |
| E24 | `PRU-E24` | Exigibilidad 29/03/2025 (18 meses y un día), sin aviso | `SIN_AVISO` | `PRIMER_REPORTE_TARDIO` | `REVISION_JURIDICA` | CP-E-84, CP-E-88, CP-E-91 |
| E25 | `PRU-E25-MEDIO`, `-BAJO`, `-ALTO` | 12 meses de historia (sección 4) | Ya reportadas en negativo: no piden aviso | — | — | CP-E-101, CP-E-102, CP-E-105 |
| E26 | `PRU-E26-A1`, `-A2` (cliente 900128) y `PRU-E26-B` (900129) | Mismo nombre «HOMONIMO HU-E MISMO NOMBRE», distinta identificación | Ya reportadas | — | — | CP-E-106, CP-E-107 |
| E27 | — | Los 12 cortes enviados con la mora de E25 a E31 | — | — | — | CP-E-34, CP-E-95 |
| E28 | `PRU-E28` | Solo un aviso por correo, rebotado | `REBOTADO` | — | `AVISO_PREVIO` | CP-E-77 |
| E29 | `PRU-E29-8A` | Exigibilidad 30/09/2018 (8 años exactos) y carta a tiempo | `A_TIEMPO` | `DATO_CADUCADO` | `REVISION_JURIDICA` | CP-E-85, CP-E-89 |
| E29 | `PRU-E29-MENOS` | Exigibilidad 01/10/2018 (un día antes de los 8 años), sin aviso | `SIN_AVISO` | `PRIMER_REPORTE_TARDIO` | `REVISION_JURIDICA` | CP-E-85, CP-E-90 |
| E30 | `PRU-E30` | Reportada en negativo en agosto, 24 meses desde la exigibilidad | Ya reportada | — | — | CP-E-86 |
| E31 | `PRU-E31-000` … `PRU-E31-360` | Un deudor con 10 obligaciones con 0, 1, 29, 30, 89, 90, 179, 180, 359 y 360 días de mora; reportadas en agosto | Ya reportadas; la de 0 días no está en mora | — | — | CP-E-94 |

Después de un concepto jurídico (CP-E-88 a CP-E-90):

| Obligación | Concepto | Retención esperada |
|---|---|---|
| `PRU-E24` | `REPORTAR` | `AVISO_PREVIO`: jurídica autoriza, pero sigue sin aviso |
| `PRU-E29-8A` | `REPORTAR` | Ninguna: tiene aviso a tiempo |
| `PRU-E29-MENOS` | `NO_REPORTAR` | `REVISION_JURIDICA` |

## 4. Score esperado (RF40)

Pesos 35/25/25/15 y umbral 60. Solo los deudores de estos datos: las filas v2 no tienen identificación y el score las omite.

| Deudor | Veces en mora | Monto promedio | Tendencia | Pagos parciales | Score | Nivel |
|---|---|---|---|---|---|---|
| `******0127` (E25 ALTO) | 7 | 3.100.000 | +3 | 2 | 75 | ALTO |
| `******0125` (E25 MEDIO) | 6 | 1.500.000 | 0 | 3 | 50 | MEDIO |
| `******0134` (E31) | 2 | 666.667 | +3 | 0 | 36 | MEDIO |
| `******0126` (E25 BAJO) | 3 | 600.000 | +1 | 1 | 33 | BAJO |

Los otros 12 deudores quedan en BAJO, entre 20 y 33 puntos. En total: 1 ALTO, 2 MEDIO y 13 BAJO. Hoy `dev` devuelve el score con dos decimales (75,42, 50,00, 36,39 y 32,92); con el PR #139 pasa a entero.

El homónimo de E26 sale en dos filas, una por identificación (`******0128` y `******0129`).

## 5. Dashboard esperado en el corte 901 (RF38, RF39)

Con los datos v2, que agregan 4 filas al 901 (E5, E8, E9 y E12):

| Indicador | Valor |
|---|---|
| Obligaciones | 30 |
| Saldo | 22.850.000 |
| Valor en mora | 7.000.000 |
| Porcentaje de mora | 30,6 |

| `rango_mora` | Obligaciones | De E31 |
|---|---|---|
| `al_dia` | 3 | `PRU-E31-000` |
| `1-29` | 4 | `-001`, `-029` |
| `30-89` | 11 | `-030`, `-089` |
| `90-179` | 4 | `-090`, `-179` |
| `180-359` | 2 | `-180`, `-359` |
| `360+` | 6 | `-360` |

Evolución con `desde=2025-10-01&hasta=2026-09-30`: 12 cortes. De octubre a febrero, 3 obligaciones sin mora. Agosto: 17 obligaciones y 1.960.000 en mora. Septiembre: 30 y 7.000.000. Sin `desde` ni `hasta`, el dashboard toma los últimos 6 meses hasta hoy, que con estos datos son julio, agosto y septiembre.

## 6. Consulta de verificación

Las secciones 6a a 6c de `04_datos_prueba_hu_e.sql` muestran las filas por corte, la exigibilidad y los avisos de cada escenario, y que la última actualización mensual sea la del 901.
