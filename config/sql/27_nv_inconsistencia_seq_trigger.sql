/* =============================================================================
   Script 27 · NV_INCONSISTENCIA: secuencia y trigger BEFORE INSERT para PK

   Que hace:
     Los INSERT de cartera/servicios.py y ciclo/servicios.py no incluyen
     INCONSISTENCIA_ID en la lista de columnas; confian en que la BD lo genere.
     La tabla existe pero no tiene secuencia ni trigger, por lo que Oracle inserta
     NULL y falla con ORA-01400.

     Este script:
       1. Crea SEQ_NV_INCONSISTENCIA si no existe.
       2. Crea/reemplaza TRG_NV_INCONSISTENCIA_BI que asigna el nextval al PK
          cuando el INSERT no lo proporciona.

   Es repetible:
     - La secuencia se crea solo si no existe (captura ORA-00955).
     - El trigger usa CREATE OR REPLACE.

   Reversa:
     DROP TRIGGER NEXOVOLT.TRG_NV_INCONSISTENCIA_BI;
     DROP SEQUENCE NEXOVOLT.SEQ_NV_INCONSISTENCIA;
   ============================================================================= */

DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count
    FROM ALL_SEQUENCES
    WHERE SEQUENCE_OWNER = 'NEXOVOLT'
      AND SEQUENCE_NAME  = 'SEQ_NV_INCONSISTENCIA';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE
            'CREATE SEQUENCE NEXOVOLT.SEQ_NV_INCONSISTENCIA '
            'START WITH 1 INCREMENT BY 1 NOCACHE NOCYCLE';
    END IF;
END;
/

CREATE OR REPLACE TRIGGER NEXOVOLT.TRG_NV_INCONSISTENCIA_BI
BEFORE INSERT ON NEXOVOLT.NV_INCONSISTENCIA
FOR EACH ROW
BEGIN
    IF :NEW.INCONSISTENCIA_ID IS NULL THEN
        :NEW.INCONSISTENCIA_ID := NEXOVOLT.SEQ_NV_INCONSISTENCIA.NEXTVAL;
    END IF;
END;
/

-- Verificacion: el trigger debe aparecer ENABLED
SELECT TRIGGER_NAME, STATUS
FROM ALL_TRIGGERS
WHERE OWNER        = 'NEXOVOLT'
  AND TRIGGER_NAME = 'TRG_NV_INCONSISTENCIA_BI';
