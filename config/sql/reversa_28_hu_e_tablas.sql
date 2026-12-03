/* =============================================================================
   Reversa del Script 28 · Tablas de la Iteracion 3 (HU-E)
   Responsable DBA: Angel Jhoan Diaz Vanegas
   Esquema: NEXOVOLT · Oracle Autonomous Database

   Elimina en orden seguro el parametro PLAZO_AVISO_PREVIO, las 5 tablas
   nuevas de HU-E y sus 4 secuencias.
   ============================================================================= */

DELETE FROM NEXOVOLT.NV_PARAMETRO WHERE CLAVE = 'PLAZO_AVISO_PREVIO';
COMMIT;

DECLARE
    PROCEDURE drop_table_if_exists(p_name VARCHAR2) IS
        v_count NUMBER;
    BEGIN
        SELECT COUNT(*) INTO v_count FROM ALL_TABLES
        WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = p_name;
        IF v_count > 0 THEN
            EXECUTE IMMEDIATE 'DROP TABLE NEXOVOLT.' || p_name || ' CASCADE CONSTRAINTS';
        END IF;
    END;

    PROCEDURE drop_seq_if_exists(p_name VARCHAR2) IS
        v_count NUMBER;
    BEGIN
        SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
        WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = p_name;
        IF v_count > 0 THEN
            EXECUTE IMMEDIATE 'DROP SEQUENCE NEXOVOLT.' || p_name;
        END IF;
    END;
BEGIN
    drop_table_if_exists('NV_PARAMETRO_SCORE_HIST');
    drop_table_if_exists('NV_PARAMETRO_SCORE');
    drop_table_if_exists('NV_CONCEPTO_JURIDICO');
    drop_table_if_exists('NV_RESPALDO_ARCHIVO');
    drop_table_if_exists('NV_AVISO_PREVIO');

    drop_seq_if_exists('SEQ_NV_PARAMETRO_SCORE_HIST');
    drop_seq_if_exists('SEQ_NV_CONCEPTO_JURIDICO');
    drop_seq_if_exists('SEQ_NV_RESPALDO_ARCHIVO');
    drop_seq_if_exists('SEQ_NV_AVISO_PREVIO');
END;
/
