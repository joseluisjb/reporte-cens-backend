/* =============================================================================
   Verificacion del Script 29 · Reportes complementarios (RF33)
   Esperado: la tabla NV_REPORTE_COMPLEMENTARIO con 11 columnas y la secuencia
   SEQ_NV_REPORTE_COMPLEMENTARIO.
   ============================================================================= */

SELECT COLUMN_NAME, DATA_TYPE, NULLABLE
FROM ALL_TAB_COLUMNS
WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_REPORTE_COMPLEMENTARIO'
ORDER BY COLUMN_ID;

SELECT SEQUENCE_NAME
FROM ALL_SEQUENCES
WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_REPORTE_COMPLEMENTARIO';
