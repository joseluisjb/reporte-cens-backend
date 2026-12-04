/* =============================================================================
   NexoVolt - Script: 05_limpiar_datos_rendimiento_hu_e.sql (Iteracion 3, tarea 159)
   Aplica en: Entorno de DESARROLLO unicamente.
   Borra las 5.000 obligaciones de 05_datos_rendimiento_hu_e.sql y sus filas.
   No toca los datos de 04_datos_prueba_hu_e.sql ni los v2.
   ============================================================================= */

DELETE FROM NEXOVOLT.NV_REPORTE_DETALLE
 WHERE OBLIGACION_ID BETWEEN 950001 AND 955000;

DELETE FROM NEXOVOLT.NV_OBLIGACION
 WHERE OBLIGACION_ID BETWEEN 950001 AND 955000;

COMMIT;

BEGIN
    DBMS_STATS.GATHER_TABLE_STATS('NEXOVOLT', 'NV_REPORTE_DETALLE');
    DBMS_STATS.GATHER_TABLE_STATS('NEXOVOLT', 'NV_OBLIGACION');
END;
/

-- Verificacion: debe dar 0 y 0
SELECT COUNT(*) FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID BETWEEN 950001 AND 955000;
SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE OBLIGACION_ID BETWEEN 950001 AND 955000;
