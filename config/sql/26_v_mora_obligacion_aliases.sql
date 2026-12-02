/* =============================================================================
   Script 26 · V_MORA_OBLIGACION: añadir aliases FECHA_VENCIMIENTO, PENDIENTE, DIAS

   Que hace:
     Recrea V_MORA_OBLIGACION (y V_MORA_OBLIGACION_RESUMEN) agregando tres columnas
     alias requeridas por ciclo/servicios.py (RF17 detalle per-cuota):
       FECHA_VENCIMIENTO = FECHA_EXIGIBILIDAD
       PENDIENTE         = VALOR_MORA
       DIAS              = DIAS_MORA

   Por que no se usa novedades/sql/16_v_mora_obligacion.sql:
     SAC.CLI_FACTURACION no tiene NUMERO_PROCESO (anotado en config/sql/16, nota de
     diseno). El JOIN f.NUMERO_PROCESO de esa version falla con ORA-00904.
     Con el esquema actual del SAC el detalle verdadero por cuota no es posible; se
     expone la exigibilidad agregada como unica "cuota" pendiente.

   Es repetible: CREATE OR REPLACE.
   Reversa: ejecutar config/sql/16_v_mora_obligacion.sql (version sin los aliases).
   ============================================================================= */

CREATE OR REPLACE VIEW NEXOVOLT.V_MORA_OBLIGACION AS
WITH fac_vencida AS (
    SELECT
        f.CLIENTE_ID,
        TO_DATE(TO_CHAR(f.FECHA_VENCIMIENTO), 'J') AS FECHA_VENCIMIENTO,
        ROW_NUMBER() OVER (
            PARTITION BY f.CLIENTE_ID
            ORDER BY f.FECHA_VENCIMIENTO DESC, f.CONSECUTIVO DESC
        ) AS RN
    FROM SAC.CLI_FACTURACION f
    WHERE f.FECHA_VENCIMIENTO > 1000000
      AND f.FECHA_VENCIMIENTO <= TO_NUMBER(TO_CHAR(TRUNC(SYSDATE), 'J'))
),
pago_periodo AS (
    SELECT
        cr.CLIENTE_ID,
        cr.NUMERO_PROCESO,
        ROUND(SUM(cr.VALOR_ULTIMO_PAGO)) AS VALOR_PAGADO_PERIODO
    FROM NEXOVOLT.V_CREDITO_REPORTABLE cr
    WHERE cr.FECHA_ULTIMO_PAGO >= TRUNC(SYSDATE, 'MM')
      AND cr.FECHA_ULTIMO_PAGO <= TRUNC(SYSDATE)
    GROUP BY cr.CLIENTE_ID, cr.NUMERO_PROCESO
)
SELECT
    o.CLIENTE_ID,
    o.NUMERO_PROCESO,
    o.VALOR_INICIAL,
    o.VALOR_SALDO,
    o.VALOR_MORA,
    o.VALOR_CUOTA,
    o.CUOTAS_MORA,
    GREATEST(o.CUOTAS_PACTADAS - o.CUOTAS_MORA, 0)             AS CUOTAS_PAGADAS,
    fv.FECHA_VENCIMIENTO                                         AS FECHA_EXIGIBILIDAD,
    CASE
        WHEN o.VALOR_MORA = 0            THEN 0
        WHEN fv.FECHA_VENCIMIENTO IS NOT NULL
             THEN GREATEST(TRUNC(SYSDATE) - fv.FECHA_VENCIMIENTO, 0)
        ELSE o.CUOTAS_MORA * 30
    END                                                          AS DIAS_MORA,
    CASE
        WHEN o.VALOR_MORA = 0            THEN 0
        WHEN fv.FECHA_VENCIMIENTO IS NOT NULL
             THEN TRUNC(GREATEST(TRUNC(SYSDATE) - fv.FECHA_VENCIMIENTO, 0) / 365)
        ELSE TRUNC(o.CUOTAS_MORA * 30 / 365)
    END                                                          AS ANIOS_MORA,
    NVL(p.VALOR_PAGADO_PERIODO, 0)                              AS VALOR_PAGADO_PERIODO,
    CASE
        WHEN o.VALOR_MORA = 0                 THEN 'SIN_MORA'
        WHEN fv.FECHA_VENCIMIENTO IS NOT NULL THEN 'CALCULADO'
        ELSE 'ESTIMADO'
    END                                                          AS ORIGEN_DIAS_MORA,
    -- Aliases para ciclo/servicios.py RF17 (CLI_FACTURACION no tiene NUMERO_PROCESO:
    -- se expone la exigibilidad agregada como unica cuota pendiente por obligacion)
    fv.FECHA_VENCIMIENTO                                         AS FECHA_VENCIMIENTO,
    o.VALOR_MORA                                                 AS PENDIENTE,
    CASE
        WHEN o.VALOR_MORA = 0            THEN 0
        WHEN fv.FECHA_VENCIMIENTO IS NOT NULL
             THEN GREATEST(TRUNC(SYSDATE) - fv.FECHA_VENCIMIENTO, 0)
        ELSE o.CUOTAS_MORA * 30
    END                                                          AS DIAS
FROM NEXOVOLT.V_OBLIGACION_SAC o
LEFT JOIN fac_vencida fv
    ON  fv.CLIENTE_ID = o.CLIENTE_ID
    AND fv.RN         = o.CUOTAS_MORA
LEFT JOIN pago_periodo p
    ON  p.CLIENTE_ID    = o.CLIENTE_ID
    AND p.NUMERO_PROCESO = o.NUMERO_PROCESO;
/

CREATE OR REPLACE VIEW NEXOVOLT.V_MORA_OBLIGACION_RESUMEN AS
SELECT
    CLIENTE_ID,
    NUMERO_PROCESO,
    VALOR_INICIAL,
    VALOR_SALDO,
    VALOR_MORA,
    VALOR_CUOTA,
    CUOTAS_MORA,
    CUOTAS_PAGADAS,
    FECHA_EXIGIBILIDAD,
    DIAS_MORA,
    ANIOS_MORA,
    VALOR_PAGADO_PERIODO,
    ORIGEN_DIAS_MORA
FROM NEXOVOLT.V_MORA_OBLIGACION;
/

-- Verificacion: las tres columnas alias deben aparecer
SELECT FECHA_VENCIMIENTO, PENDIENTE, DIAS
FROM NEXOVOLT.V_MORA_OBLIGACION
WHERE ROWNUM <= 3;
