/* =============================================================================
   Script 24 · NV_REPORTE_DETALLE: 9 columnas faltantes

   Columnas confirmadas como MISSING el 12/11/2026 via ALL_TAB_COLUMNS:
     PRIMER_REPORTE, ANIOS_MORA, FECHA_EXIGIBILIDAD, CUOTAS_TOTALES,
     CUOTAS_CANCELADAS, CUOTAS_PAGADAS, ESTADO_CONTRATO,
     N_REESTRUCTURACIONES, NATURALEZA_REESTR

   Referenciadas por:
     ciclo/servicios.py        → PRIMER_REPORTE
     cartera/archivo_plano.py  → ANIOS_MORA, FECHA_EXIGIBILIDAD
     novedades/rectificaciones → CUOTAS_TOTALES, CUOTAS_CANCELADAS,
                                  CUOTAS_PAGADAS, ESTADO_CONTRATO,
                                  N_REESTRUCTURACIONES, NATURALEZA_REESTR

   Es repetible: captura ORA-01430 (columna ya existe) y continua.
   Reversa: ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE DROP COLUMN <col>; (una por una)
   ============================================================================= */

DECLARE
    PROCEDURE agregar(p_ddl VARCHAR2) IS
    BEGIN
        EXECUTE IMMEDIATE p_ddl;
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE = -1430 THEN NULL;  -- columna ya existe, se ignora
            ELSE RAISE;
            END IF;
    END agregar;
BEGIN
    -- ciclo/servicios.py: marca si es el primer reporte enviado a TransUnion
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD PRIMER_REPORTE CHAR(1) DEFAULT ''N'' NOT NULL');

    -- cartera/archivo_plano.py: anios en mora y fecha de exigibilidad (RF49)
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD ANIOS_MORA NUMBER(2) DEFAULT 0 NOT NULL');
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD FECHA_EXIGIBILIDAD DATE');

    -- novedades/rectificaciones.py: cuotas pactadas, canceladas y en mora
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD CUOTAS_TOTALES NUMBER(3) DEFAULT 0 NOT NULL');
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD CUOTAS_CANCELADAS NUMBER(3) DEFAULT 0 NOT NULL');
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD CUOTAS_PAGADAS NUMBER(3) DEFAULT 0 NOT NULL');

    -- novedades/rectificaciones.py: estado del contrato en el SAC
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD ESTADO_CONTRATO VARCHAR2(3)');

    -- novedades/rectificaciones.py: datos de refinanciacion
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD N_REESTRUCTURACIONES NUMBER(3) DEFAULT 0 NOT NULL');
    agregar('ALTER TABLE NEXOVOLT.NV_REPORTE_DETALLE ADD NATURALEZA_REESTR VARCHAR2(2)');
END;
/

-- Verificacion: las 9 columnas deben aparecer
SELECT COLUMN_NAME, DATA_TYPE, NULLABLE, DATA_DEFAULT
FROM ALL_TAB_COLUMNS
WHERE OWNER = 'NEXOVOLT'
  AND TABLE_NAME = 'NV_REPORTE_DETALLE'
  AND COLUMN_NAME IN (
      'PRIMER_REPORTE', 'ANIOS_MORA', 'FECHA_EXIGIBILIDAD',
      'CUOTAS_TOTALES', 'CUOTAS_CANCELADAS', 'CUOTAS_PAGADAS',
      'ESTADO_CONTRATO', 'N_REESTRUCTURACIONES', 'NATURALEZA_REESTR'
  )
ORDER BY COLUMN_NAME;
