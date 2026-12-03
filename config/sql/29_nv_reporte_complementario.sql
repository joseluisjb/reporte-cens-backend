/* =============================================================================
   NexoVolt - Automatizacion del Reporte de Cartera a Centrales de Riesgo (CENS)
   Script 29: Reportes complementarios (RF33, contrato 0.11, pantalla 17)
   Esquema: NEXOVOLT (Oracle Autonomous Database)

   Objetos creados:
     1. SEQ_NV_REPORTE_COMPLEMENTARIO
     2. NV_REPORTE_COMPLEMENTARIO: cada reporte generado en Excel o PDF, con su
        contenido, para listarlo y descargar el mismo archivo despues.

   Es seguro repetirlo: cada DDL verifica antes ALL_SEQUENCES y ALL_TABLES.
   Requiere NV_CORTE y NV_OBLIGACION.

   Reversa:      config/sql/reversa_29_nv_reporte_complementario.sql
   Verificacion: config/sql/verificacion_29_nv_reporte_complementario.sql
   ============================================================================= */

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_REPORTE_COMPLEMENTARIO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE 'CREATE SEQUENCE NEXOVOLT.SEQ_NV_REPORTE_COMPLEMENTARIO START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_REPORTE_COMPLEMENTARIO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_REPORTE_COMPLEMENTARIO (
                REPORTE_ID          NUMBER(19)          NOT NULL,
                TIPO                VARCHAR2(30 CHAR)   NOT NULL,
                NOMBRE              VARCHAR2(120 CHAR)  NOT NULL,
                CORTE_ID            NUMBER(19),
                OBLIGACION_ID       NUMBER(19),
                FORMATO             VARCHAR2(4 CHAR)    NOT NULL,
                FILAS               NUMBER(10) DEFAULT 0 NOT NULL,
                NOMBRE_ARCHIVO      VARCHAR2(150 CHAR)  NOT NULL,
                CONTENIDO           BLOB                NOT NULL,
                USUARIO_ID          NUMBER(19),
                FECHA_GENERACION    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
                CONSTRAINT PK_NV_REPORTE_COMPLEMENTARIO PRIMARY KEY (REPORTE_ID),
                CONSTRAINT FK_NV_RC_CORTE FOREIGN KEY (CORTE_ID)
                    REFERENCES NEXOVOLT.NV_CORTE (CORTE_ID),
                CONSTRAINT FK_NV_RC_OBLIGACION FOREIGN KEY (OBLIGACION_ID)
                    REFERENCES NEXOVOLT.NV_OBLIGACION (OBLIGACION_ID),
                CONSTRAINT CK_NV_RC_TIPO CHECK (TIPO IN (''RESUMEN_CARTERA'', ''INCONSISTENCIAS'',
                    ''OBLIGACIONES_EN_MORA'', ''DEUDORES_ALTO_RIESGO'', ''AVISOS_PREVIOS'',
                    ''REVISION_JURIDICA'', ''HISTORICO_OBLIGACION'')),
                CONSTRAINT CK_NV_RC_FORMATO CHECK (FORMATO IN (''XLSX'', ''PDF'')),
                CONSTRAINT CK_NV_RC_FILAS CHECK (FILAS >= 0),
                CONSTRAINT CK_NV_RC_ORIGEN CHECK (
                    (TIPO = ''HISTORICO_OBLIGACION'' AND OBLIGACION_ID IS NOT NULL)
                    OR (TIPO <> ''HISTORICO_OBLIGACION'' AND CORTE_ID IS NOT NULL)
                )
            )';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_RC_FECHA ON NEXOVOLT.NV_REPORTE_COMPLEMENTARIO (FECHA_GENERACION DESC)';
    END IF;
END;
/
