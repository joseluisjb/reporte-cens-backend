/* =============================================================================
   NexoVolt - Automatizacion del Reporte de Cartera a Centrales de Riesgo (CENS)
   Script 28: Tablas de la Iteracion 3 (HU-E, contrato 0.11)
   RF aplicables: RF34, RF36, RF37, RF40, RF41, RF42, RF56 (guia C-39 y C-41)
   Responsable DBA: Angel Jhoan Diaz Vanegas
   Esquema: NEXOVOLT (Oracle Autonomous Database)

   Objetos creados:
     1. NV_AVISO_PREVIO y SEQ_NV_AVISO_PREVIO (RF36, RF37)
     2. NV_RESPALDO_ARCHIVO y SEQ_NV_RESPALDO_ARCHIVO (RF34)
     3. NV_CONCEPTO_JURIDICO y SEQ_NV_CONCEPTO_JURIDICO (RF56, guia C-41)
     4. NV_PARAMETRO_SCORE con semilla inicial 35/25/25/15 y umbral 60 (RF40, RF41, RF42)
     5. NV_PARAMETRO_SCORE_HIST y SEQ_NV_PARAMETRO_SCORE_HIST (RF41, RF42)
     6. Parametro PLAZO_AVISO_PREVIO = 20 en NV_PARAMETRO (RF36, guia C-39)

   Nota sobre RF41:
     RF41 (Parametrizacion del score: ponderaciones, umbral e historial de cambios)
     queda cubierto por NV_PARAMETRO_SCORE y NV_PARAMETRO_SCORE_HIST (que soportan
     el calculo de RF40 y la visualizacion de RF42).

   Es seguro repetirlo: bloques PL/SQL verifican ALL_SEQUENCES y ALL_TABLES antes
   de cada DDL y usan MERGE para semillas.

   Reversa:
     Ver config/sql/reversa_28_hu_e_tablas.sql

   Verificacion:
     Ver config/sql/verificacion_28_hu_e_tablas.sql
   ============================================================================= */

-- =============================================================================
-- 1. SECUENCIAS
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_AVISO_PREVIO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE 'CREATE SEQUENCE NEXOVOLT.SEQ_NV_AVISO_PREVIO START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_RESPALDO_ARCHIVO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE 'CREATE SEQUENCE NEXOVOLT.SEQ_NV_RESPALDO_ARCHIVO START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_CONCEPTO_JURIDICO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE 'CREATE SEQUENCE NEXOVOLT.SEQ_NV_CONCEPTO_JURIDICO START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT' AND SEQUENCE_NAME = 'SEQ_NV_PARAMETRO_SCORE_HIST';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE 'CREATE SEQUENCE NEXOVOLT.SEQ_NV_PARAMETRO_SCORE_HIST START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

-- =============================================================================
-- 2. NV_AVISO_PREVIO (RF36, RF37)
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_AVISO_PREVIO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_AVISO_PREVIO (
                AVISO_ID            NUMBER(19)                          NOT NULL,
                OBLIGACION_ID       NUMBER(19),
                NUMERO_OBLIGACION   VARCHAR2(20 CHAR)                   NOT NULL,
                FECHA               DATE                                NOT NULL,
                MEDIO               VARCHAR2(10 CHAR)                   NOT NULL,
                CONTACTO            VARCHAR2(150 CHAR)                  NOT NULL,
                ESTADO              VARCHAR2(10 CHAR)                   NOT NULL,
                USUARIO_ID          NUMBER(19),
                FECHA_REGISTRO      TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
                CONSTRAINT PK_NV_AVISO_PREVIO PRIMARY KEY (AVISO_ID),
                CONSTRAINT FK_NV_AP_OBLIGACION FOREIGN KEY (OBLIGACION_ID)
                    REFERENCES NEXOVOLT.NV_OBLIGACION (OBLIGACION_ID),
                CONSTRAINT CK_NV_AP_MEDIO CHECK (MEDIO IN (''CORREO'', ''SMS'', ''CARTA'')),
                CONSTRAINT CK_NV_AP_ESTADO CHECK (ESTADO IN (''ENVIADO'', ''ENTREGADO'', ''REBOTADO''))
            )';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_AP_NUM_OBLIG ON NEXOVOLT.NV_AVISO_PREVIO (NUMERO_OBLIGACION)';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_AP_OBLIG_ID ON NEXOVOLT.NV_AVISO_PREVIO (OBLIGACION_ID)';
    END IF;
END;
/

-- =============================================================================
-- 3. NV_RESPALDO_ARCHIVO (RF34)
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_RESPALDO_ARCHIVO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_RESPALDO_ARCHIVO (
                RESPALDO_ID         NUMBER(19)                          NOT NULL,
                ARCHIVO_ID          NUMBER(19)                          NOT NULL,
                CORTE_ID            NUMBER(19)                          NOT NULL,
                CONTENIDO           BLOB                                NOT NULL,
                HASH_SHA256         CHAR(64 CHAR)                       NOT NULL,
                TAMANO_BYTES        NUMBER(12)                          NOT NULL,
                OBLIGACIONES_FUENTE NUMBER(10) DEFAULT 0                NOT NULL,
                PAGOS_FUENTE        NUMBER(10) DEFAULT 0                NOT NULL,
                FECHA_RESPALDO      TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
                USUARIO_ID          NUMBER(19),
                VERIFICADO_EN       TIMESTAMP WITH TIME ZONE,
                INTEGRO             CHAR(1 CHAR),
                CONSTRAINT PK_NV_RESPALDO_ARCHIVO PRIMARY KEY (RESPALDO_ID),
                CONSTRAINT FK_NV_RA_ARCHIVO FOREIGN KEY (ARCHIVO_ID)
                    REFERENCES NEXOVOLT.NV_ARCHIVO (ARCHIVO_ID),
                CONSTRAINT FK_NV_RA_CORTE FOREIGN KEY (CORTE_ID)
                    REFERENCES NEXOVOLT.NV_CORTE (CORTE_ID),
                CONSTRAINT CK_NV_RA_TAMANO CHECK (TAMANO_BYTES >= 0),
                CONSTRAINT CK_NV_RA_HASH CHECK (REGEXP_LIKE(HASH_SHA256, ''^[0-9a-f]{64}$'')),
                CONSTRAINT CK_NV_RA_INTEGRO CHECK (INTEGRO IN (''S'', ''N''))
            )';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_RA_ARCHIVO_ID ON NEXOVOLT.NV_RESPALDO_ARCHIVO (ARCHIVO_ID)';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_RA_CORTE_ID ON NEXOVOLT.NV_RESPALDO_ARCHIVO (CORTE_ID)';
    END IF;
END;
/

-- =============================================================================
-- 4. NV_CONCEPTO_JURIDICO (RF56, guia C-41)
--    Sin restriccion UNIQUE en NUMERO_OBLIGACION para permitir conceptos
--    sucesivos (revision o actualizacion del concepto sobre una obligacion).
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_CONCEPTO_JURIDICO';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_CONCEPTO_JURIDICO (
                CONCEPTO_ID         NUMBER(19)                          NOT NULL,
                OBLIGACION_ID       NUMBER(19),
                NUMERO_OBLIGACION   VARCHAR2(20 CHAR)                   NOT NULL,
                DECISION            VARCHAR2(15 CHAR)                   NOT NULL,
                REFERENCIA          VARCHAR2(80 CHAR)                   NOT NULL,
                FECHA               DATE                                NOT NULL,
                OBSERVACION         VARCHAR2(200 CHAR),
                USUARIO_ID          NUMBER(19),
                FECHA_REGISTRO      TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
                CONSTRAINT PK_NV_CONCEPTO_JURIDICO PRIMARY KEY (CONCEPTO_ID),
                CONSTRAINT FK_NV_CJ_OBLIGACION FOREIGN KEY (OBLIGACION_ID)
                    REFERENCES NEXOVOLT.NV_OBLIGACION (OBLIGACION_ID),
                CONSTRAINT CK_NV_CJ_DECISION CHECK (DECISION IN (''REPORTAR'', ''NO_REPORTAR''))
            )';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_CJ_NUM_OBLIG ON NEXOVOLT.NV_CONCEPTO_JURIDICO (NUMERO_OBLIGACION)';
    END IF;
END;
/

-- =============================================================================
-- 5. NV_PARAMETRO_SCORE (RF40, RF41, RF42)
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_PARAMETRO_SCORE';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_PARAMETRO_SCORE (
                PARAMETRO_SCORE_ID  NUMBER(19) DEFAULT 1                NOT NULL,
                PESO_VECES_MORA     NUMBER(3) DEFAULT 35                NOT NULL,
                PESO_MONTO_PROMEDIO NUMBER(3) DEFAULT 25                NOT NULL,
                PESO_TENDENCIA      NUMBER(3) DEFAULT 25                NOT NULL,
                PESO_PAGOS_PARCIALES NUMBER(3) DEFAULT 15               NOT NULL,
                UMBRAL              NUMBER(3) DEFAULT 60                NOT NULL,
                POR_CONFIRMAR       CHAR(1 CHAR) DEFAULT ''S''          NOT NULL,
                USUARIO_ID          NUMBER(19),
                FECHA_ACTUALIZACION TIMESTAMP WITH TIME ZONE,
                CONSTRAINT PK_NV_PARAMETRO_SCORE PRIMARY KEY (PARAMETRO_SCORE_ID),
                CONSTRAINT CK_NV_PS_UNICO CHECK (PARAMETRO_SCORE_ID = 1),
                CONSTRAINT CK_NV_PS_VM CHECK (PESO_VECES_MORA BETWEEN 0 AND 100),
                CONSTRAINT CK_NV_PS_MP CHECK (PESO_MONTO_PROMEDIO BETWEEN 0 AND 100),
                CONSTRAINT CK_NV_PS_TE CHECK (PESO_TENDENCIA BETWEEN 0 AND 100),
                CONSTRAINT CK_NV_PS_PP CHECK (PESO_PAGOS_PARCIALES BETWEEN 0 AND 100),
                CONSTRAINT CK_NV_PS_SUMA CHECK (
                    PESO_VECES_MORA + PESO_MONTO_PROMEDIO + PESO_TENDENCIA + PESO_PAGOS_PARCIALES = 100
                ),
                CONSTRAINT CK_NV_PS_UMBRAL CHECK (UMBRAL BETWEEN 1 AND 100),
                CONSTRAINT CK_NV_PS_CONF CHECK (POR_CONFIRMAR IN (''S'', ''N''))
            )';
    END IF;
END;
/

MERGE INTO NEXOVOLT.NV_PARAMETRO_SCORE d
USING (SELECT 1 AS PARAMETRO_SCORE_ID FROM DUAL) s
ON (d.PARAMETRO_SCORE_ID = s.PARAMETRO_SCORE_ID)
WHEN NOT MATCHED THEN
    INSERT (
        PARAMETRO_SCORE_ID, PESO_VECES_MORA, PESO_MONTO_PROMEDIO,
        PESO_TENDENCIA, PESO_PAGOS_PARCIALES, UMBRAL, POR_CONFIRMAR,
        USUARIO_ID, FECHA_ACTUALIZACION
    )
    VALUES (1, 35, 25, 25, 15, 60, 'S', NULL, NULL);

-- =============================================================================
-- 6. NV_PARAMETRO_SCORE_HIST (RF41, RF42)
-- =============================================================================

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM ALL_TABLES
    WHERE OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_PARAMETRO_SCORE_HIST';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE NEXOVOLT.NV_PARAMETRO_SCORE_HIST (
                HISTORIAL_ID        NUMBER(19)                          NOT NULL,
                FECHA               TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
                USUARIO_ID          NUMBER(19)                          NOT NULL,
                PESO_VECES_MORA     NUMBER(3)                           NOT NULL,
                PESO_MONTO_PROMEDIO NUMBER(3)                           NOT NULL,
                PESO_TENDENCIA      NUMBER(3)                           NOT NULL,
                PESO_PAGOS_PARCIALES NUMBER(3)                          NOT NULL,
                UMBRAL              NUMBER(3)                           NOT NULL,
                DETALLE             VARCHAR2(255 CHAR)                  NOT NULL,
                CONSTRAINT PK_NV_PARAMETRO_SCORE_HIST PRIMARY KEY (HISTORIAL_ID)
            )';
        EXECUTE IMMEDIATE 'CREATE INDEX NEXOVOLT.IX_NV_PSH_FECHA ON NEXOVOLT.NV_PARAMETRO_SCORE_HIST (FECHA DESC)';
    END IF;
END;
/

-- =============================================================================
-- 7. PARAMETRO PLAZO_AVISO_PREVIO EN NV_PARAMETRO (RF36, guia C-39)
-- =============================================================================

MERGE INTO NEXOVOLT.NV_PARAMETRO d
USING (SELECT 'PLAZO_AVISO_PREVIO' AS CLAVE FROM DUAL) s
ON (d.CLAVE = s.CLAVE)
WHEN NOT MATCHED THEN
    INSERT (CLAVE, VALOR, DESCRIPCION, CONFIRMADO)
    VALUES (
        'PLAZO_AVISO_PREVIO',
        '20',
        'Dias calendario minimos entre el aviso previo al deudor y el corte (guia C-39)',
        'N'
    );

COMMIT;
