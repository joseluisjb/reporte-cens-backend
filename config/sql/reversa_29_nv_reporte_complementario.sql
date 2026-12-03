/* =============================================================================
   Reversa del Script 29 · Reportes complementarios (RF33)
   Borra la tabla NV_REPORTE_COMPLEMENTARIO (con los reportes generados) y su secuencia.
   ============================================================================= */

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_REPORTE_COMPLEMENTARIO';
    IF v_count > 0 THEN
        EXECUTE IMMEDIATE 'DROP TABLE NEXOVOLT.NV_REPORTE_COMPLEMENTARIO CASCADE CONSTRAINTS';
    END IF;
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_REPORTE_COMPLEMENTARIO';
    IF v_count > 0 THEN
        EXECUTE IMMEDIATE 'DROP SEQUENCE NEXOVOLT.SEQ_NV_REPORTE_COMPLEMENTARIO';
    END IF;
END;
/
