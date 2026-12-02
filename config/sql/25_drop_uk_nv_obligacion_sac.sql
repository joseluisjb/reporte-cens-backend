/* =============================================================================
   Script 25 · NV_OBLIGACION: eliminar UK_NV_OBLIGACION_SAC

   Que hace:
     Elimina la constraint UNIQUE (CLIENTE_ID, NUMERO_PROCESO) de NV_OBLIGACION.
     Esta constraint no está en el diseño (NexoVolt_BD_completa_autonomous.sql)
     y bloquea las refinanciaciones: crear_refinanciacion inserta una nueva
     obligación para el mismo (CLIENTE_ID, NUMERO_PROCESO) del crédito
     refinanciado, que es el comportamiento correcto.
     La unicidad para TransUnion la garantiza UK_NV_OBLIGACION_TU
     sobre NUMERO_OBLIGACION_TU.

   Es repetible: captura ORA-02443 (constraint no existe) y continúa.
   Reversa:
     ALTER TABLE NEXOVOLT.NV_OBLIGACION
       ADD CONSTRAINT UK_NV_OBLIGACION_SAC UNIQUE (CLIENTE_ID, NUMERO_PROCESO);
   ============================================================================= */

DECLARE
BEGIN
    EXECUTE IMMEDIATE
        'ALTER TABLE NEXOVOLT.NV_OBLIGACION DROP CONSTRAINT UK_NV_OBLIGACION_SAC';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;  -- constraint no existe, se ignora
        ELSE RAISE;
        END IF;
END;
/

-- Verificación: no debe devolver filas
SELECT CONSTRAINT_NAME FROM ALL_CONSTRAINTS
WHERE OWNER = 'NEXOVOLT'
  AND TABLE_NAME = 'NV_OBLIGACION'
  AND CONSTRAINT_NAME = 'UK_NV_OBLIGACION_SAC';
