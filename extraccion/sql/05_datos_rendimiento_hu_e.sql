/* =============================================================================
   NexoVolt - Automatizacion del Reporte de Cartera a Centrales de Riesgo (CENS)
   Script: 05_datos_rendimiento_hu_e.sql (Iteracion 3, HU-E, tarea 159)
   Responsable: Santiago Cepeda (Lider de QA)
   Aplica en: Entorno de DESARROLLO unicamente, DESPUES de 04_datos_prueba_hu_e.sql
              (usa sus 12 cortes: 990001 a 990011 y 901).

   Descripcion:
     Agrega 5.000 obligaciones ficticias (OBLIGACION_ID 950001 a 955000, numero
     REN-000001 ...) y una fila por obligacion en cada uno de los 12 cortes
     mensuales: 60.000 filas en NV_REPORTE_DETALLE. Con eso se miden
     GET /api/dashboard/ y GET /api/score/ (docs/pruebas/informe-rendimiento-iteracion3.md).

     Los valores son deterministas (sin DBMS_RANDOM): dos ejecuciones dan los
     mismos datos. Cada titular tiene 2 obligaciones (2.500 deudores en el score),
     con mora en la mitad de los meses aproximadamente.

     Para otro volumen, cambiar 5000 en la seccion 1 (y el rango de la limpieza).

   Correr la prueba de aceptacion ANTES: estas filas cambian los conteos del
   corte 901 que espera README_datos_prueba_hu_e.md.

   Limpieza: extraccion/sql/05_limpiar_datos_rendimiento_hu_e.sql
   ============================================================================= */

-- 0. Verificacion previa: los 12 cortes de 04_datos_prueba_hu_e.sql (12 filas)
SELECT CORTE_ID, FECHA_CORTE, ESTADO FROM NEXOVOLT.NV_CORTE
WHERE CORTE_ID = 901 OR CORTE_ID BETWEEN 990001 AND 990011
ORDER BY FECHA_CORTE;

-- 1. Obligaciones
INSERT INTO NEXOVOLT.NV_OBLIGACION (OBLIGACION_ID, CLIENTE_ID, NUMERO_PROCESO, NUMERO_OBLIGACION_TU, FECHA_INICIO, ELIMINADA, CIERRE_DEFINITIVO, FECHA_CIERRE)
SELECT 950000 + LEVEL,
       950000 + CEIL(LEVEL / 2),                -- dos obligaciones por titular
       300000 + LEVEL,
       'REN-' || LPAD(LEVEL, 6, '0'),
       DATE '2025-01-01' + MOD(LEVEL, 250),
       'N', 'N', NULL
FROM DUAL CONNECT BY LEVEL <= 5000;

-- 2. Una fila por obligacion y por corte (12 cortes)
INSERT INTO NEXOVOLT.NV_REPORTE_DETALLE (
    CORTE_ID, OBLIGACION_ID, TIPO_ID_TU, NUMERO_IDENTIFICACION, NOMBRE_TITULAR,
    TIPO_CARTERA, ESTADO_TU, EDAD_MORA, DIAS_MORA, CUOTAS_MORA, VALOR_INICIAL,
    VALOR_SALDO, VALOR_MORA, VALOR_CUOTA, VALOR_REAL_PAGADO, FECHA_EXIGIBILIDAD,
    CORREO, CELULAR, REQUIERE_REVISION, MOVIMIENTO_POSTERIOR, CADUCADO
)
SELECT c.CORTE_ID,
       o.OBLIGACION_ID,
       '01',
       TO_CHAR(2090000000 + o.CLIENTE_ID),
       'RENDIMIENTO TITULAR ' || o.CLIENTE_ID,
       2,
       CASE WHEN MOD(o.OBLIGACION_ID, 10) = 0 THEN '03' ELSE '01' END,
       CASE WHEN x.DIAS = 0 THEN '00' ELSE LPAD(LEAST(14, FLOOR(x.DIAS / 30)), 2, '0') END,
       x.DIAS,
       x.CUOTAS,
       2000000 + MOD(o.OBLIGACION_ID, 7) * 500000,
       1000000 + MOD(o.OBLIGACION_ID * 37, 2500000),
       x.CUOTAS * 80000,
       80000,
       CASE WHEN x.CUOTAS > 0 AND MOD(o.OBLIGACION_ID + c.MES, 5) = 0 THEN 40000 ELSE 0 END,
       CASE WHEN x.DIAS > 0 THEN c.FECHA_CORTE - x.DIAS END,
       NULL, NULL, 'N', 'N', 'N'
FROM NEXOVOLT.NV_OBLIGACION o
CROSS JOIN (
    SELECT CORTE_ID, FECHA_CORTE,
           ROW_NUMBER() OVER (ORDER BY FECHA_CORTE) AS MES
    FROM NEXOVOLT.NV_CORTE
    WHERE CORTE_ID = 901 OR CORTE_ID BETWEEN 990001 AND 990011
) c
CROSS APPLY (
    SELECT CASE WHEN MOD(o.OBLIGACION_ID * 7 + c.MES * 3, 4) < 2
                THEN 0 ELSE 1 + MOD(o.OBLIGACION_ID + c.MES, 6) END AS CUOTAS,
           CASE WHEN MOD(o.OBLIGACION_ID * 7 + c.MES * 3, 4) < 2
                THEN 0 ELSE (1 + MOD(o.OBLIGACION_ID + c.MES, 6)) * 30 - 10 END AS DIAS
    FROM DUAL
) x
WHERE o.OBLIGACION_ID BETWEEN 950001 AND 955000;

COMMIT;

-- 3. Estadisticas al dia para que el optimizador vea el volumen nuevo
BEGIN
    DBMS_STATS.GATHER_TABLE_STATS('NEXOVOLT', 'NV_REPORTE_DETALLE');
    DBMS_STATS.GATHER_TABLE_STATS('NEXOVOLT', 'NV_OBLIGACION');
END;
/

-- 4. Verificacion: 5.000 obligaciones y 60.000 filas
SELECT COUNT(*) AS OBLIGACIONES FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID BETWEEN 950001 AND 955000;
SELECT rd.CORTE_ID, COUNT(*) AS FILAS, SUM(rd.VALOR_MORA) AS MORA
FROM NEXOVOLT.NV_REPORTE_DETALLE rd
WHERE rd.OBLIGACION_ID BETWEEN 950001 AND 955000
GROUP BY rd.CORTE_ID ORDER BY rd.CORTE_ID;
