/* =============================================================================
   Script 22 · NV_PARAMETRO: columna FECHA_MODIFICACION

   Que hace:
     Agrega FECHA_MODIFICACION TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL a
     NV_PARAMETRO. La columna está en el diseño (NexoVolt_BD_completa_autonomous.sql)
     pero no se incluyó en la creación inicial de la tabla en Oracle real.
     El MERGE de parametros/servicios.py la actualiza al modificar un parámetro.

   Es repetible: el ALTER verifica antes si la columna ya existe.
   Reversa: ALTER TABLE NEXOVOLT.NV_PARAMETRO DROP COLUMN FECHA_MODIFICACION;
   ============================================================================= */

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'NEXOVOLT'
      AND TABLE_NAME = 'NV_PARAMETRO'
      AND COLUMN_NAME = 'FECHA_MODIFICACION';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'ALTER TABLE NEXOVOLT.NV_PARAMETRO '
            'ADD (FECHA_MODIFICACION TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL)';
    END IF;
END;
/

-- Verificación
SELECT COLUMN_NAME, DATA_TYPE, NULLABLE
FROM ALL_TAB_COLUMNS
WHERE OWNER = 'NEXOVOLT'
  AND TABLE_NAME = 'NV_PARAMETRO'
  AND COLUMN_NAME = 'FECHA_MODIFICACION';
