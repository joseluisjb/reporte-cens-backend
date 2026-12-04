# Informe de rendimiento — Iteración 3 (HU-E)

**Tarea 159 · CP-E-37 · Responsable: Santiago (Líder de QA) · Versión 1, 04/12/2026**

## Estado

**Pendiente de ejecutar en Oracle de desarrollo.** No hay tiempos ni planes registrados todavía: se necesita la conexión a Oracle de desarrollo y una cuenta de Analista. Las tablas de resultados se llenan con la salida de los scripts, sin editar los números a mano.

## Qué se mide

| Ruta | Por qué |
|---|---|
| `GET /api/dashboard/` sin filtros, con fechas (12 cortes) y con rango de mora | RF38 y RF39. Agrega sobre `NV_REPORTE_DETALLE` del último corte y de la evolución |
| `GET /api/score/` | RF40 y RF41. Lee 12 cortes mensuales por deudor y calcula en Python |
| `GET /api/panel/resumen/`, `GET /api/avisos-previos/`, `GET /api/revision-juridica/` | No los pidió el reparto, pero recorren el corte en Python con una subconsulta por obligación (riesgo R-1) |

## Datos

| Escenario | Obligaciones en el corte 901 | Filas en los 12 cortes | Cómo |
|---|---|---|---|
| Base | 30 (E19 a E31 y v2) | 77 | `03_datos_prueba_v2.sql` + `04_datos_prueba_hu_e.sql` |
| Con 5.000 | 5.030 | 60.077 | Además `05_datos_rendimiento_hu_e.sql` (2.500 deudores, dos obligaciones cada uno) |

## Procedimiento

1. Cargar la base y correr la prueba de aceptación (`scripts/aceptacion_hu_e.py`).
2. `python scripts/medir_rendimiento_hu_e.py --etiqueta "base" --salida docs/pruebas/informe-rendimiento-iteracion3.md`
3. `@extraccion/sql/06_explain_plan_hu_e.sql` y pegar los planes en la sección «Planes».
4. `@extraccion/sql/05_datos_rendimiento_hu_e.sql` (incluye `DBMS_STATS`).
5. Repetir los pasos 2 y 3 con `--etiqueta "con 5.000"`.
6. `@extraccion/sql/05_limpiar_datos_rendimiento_hu_e.sql`.

Cada ruta: una petición de calentamiento (descarta el arranque en frío de Render, unos 20 s) y 5 mediciones. Se informa mínimo, mediana y máximo del tiempo visto por el cliente, que incluye la red. Para separar la red, se puede repetir contra `python manage.py runserver` en local con `ACEPTACION_API_URL=http://localhost:8000/api` y `ACEPTACION_ORIGEN=http://localhost:5173`.

## Umbral

No hay un umbral acordado (CP-E-37 lo deja por confirmar). **Propuesta:** mediana de 2 s por petición sin arranque en frío, y ninguna por encima de 10 s. El límite duro es el `--timeout 120` de gunicorn en Render: por encima, la petición da error. Lo que supere la propuesta abre una OBS con su plan de ejecución, como pidió José Luis.

## Riesgo previsto

**R-1 · Subconsulta por obligación en el cumplimiento.** `_SQL_FILAS_CORTE` (`ciclo/cumplimiento.py`), que usan el panel, los avisos previos, la revisión jurídica y la validación del corte, tiene una subconsulta correlacionada por cada obligación del corte. Busca sus filas en `NV_REPORTE_DETALLE` por `OBLIGACION_ID`, pero la llave primaria es `(CORTE_ID, OBLIGACION_ID)`. Si no hay un índice que empiece por `OBLIGACION_ID`, con 5.000 obligaciones la base podría recorrer la tabla (60.000 filas) una vez por obligación. El panel además vuelve a calcular el score. La última consulta de `06_explain_plan_hu_e.sql` lista los índices de la tabla y el plan dice si es así. No es un defecto confirmado: se confirma o se descarta con la medición.

## Resultados

*(Se agregan aquí con `--salida`.)*

## Planes

*(Salida de `06_explain_plan_hu_e.sql`, base y con 5.000.)*
