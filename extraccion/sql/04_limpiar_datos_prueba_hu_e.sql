/* =============================================================================
   NexoVolt - Automatizacion del Reporte de Cartera a Centrales de Riesgo (CENS)
   Script: 04_limpiar_datos_prueba_hu_e.sql (Iteracion 3, HU-E, tarea 155)
   Responsable: Santiago Cepeda (Lider de QA)
   Aplica en: Entorno de DESARROLLO unicamente.

   Descripcion:
     Borra lo que crea 04_datos_prueba_hu_e.sql y lo que la prueba de
     aceptacion haya creado sobre esas obligaciones por la API (avisos,
     conceptos juridicos, inconsistencias y filas de cortes posteriores).
     No toca los datos v2 (900101 a 900118, corte 901): para borrarlos se
     corre despues 03_limpiar_datos_prueba_v2.sql.

     Lo que NO borra: los parametros del score que se hayan guardado por la
     API (la prueba de aceptacion los devuelve a como estaban), la bitacora
     (NV_BITACORA es el registro de auditoria) y los reportes complementarios
     generados (NV_REPORTE_COMPLEMENTARIO no guarda la obligacion, salvo el
     historico de una).
   ============================================================================= */

-- 1. Lo que la API crea sobre estas obligaciones
DELETE FROM NEXOVOLT.NV_CONCEPTO_JURIDICO
 WHERE NUMERO_OBLIGACION LIKE 'PRU-E%'
    OR OBLIGACION_ID BETWEEN 900119 AND 900144;

DELETE FROM NEXOVOLT.NV_AVISO_PREVIO
 WHERE NUMERO_OBLIGACION LIKE 'PRU-E%'
    OR OBLIGACION_ID BETWEEN 900119 AND 900144;

DELETE FROM NEXOVOLT.NV_REPORTE_COMPLEMENTARIO
 WHERE OBLIGACION_ID BETWEEN 900119 AND 900144;

DELETE FROM NEXOVOLT.NV_INCONSISTENCIA
 WHERE OBLIGACION_ID BETWEEN 900119 AND 900144;

DELETE FROM NEXOVOLT.NV_CICLO_TRANSICION
 WHERE OBLIGACION_ID BETWEEN 900119 AND 900144;

-- 2. Detalle en todos los cortes (los de este script, el 901 y los que se generen despues)
DELETE FROM NEXOVOLT.NV_REPORTE_DETALLE
 WHERE OBLIGACION_ID BETWEEN 900119 AND 900144;

-- 3. Cortes anteriores de este script y la actualizacion mensual del 901
DELETE FROM NEXOVOLT.NV_REPORTE_DETALLE
 WHERE CORTE_ID BETWEEN 990001 AND 990011;

DELETE FROM NEXOVOLT.NV_CICLO
 WHERE CORTE_ID = 901
    OR CORTE_ID BETWEEN 990001 AND 990011;

DELETE FROM NEXOVOLT.NV_CORTE
 WHERE CORTE_ID BETWEEN 990001 AND 990011;

-- 4. Obligaciones y clientes
DELETE FROM NEXOVOLT.NV_OBLIGACION
 WHERE OBLIGACION_ID BETWEEN 900119 AND 900144;

DELETE FROM NEXOVOLT.NV_TITULAR
 WHERE CLIENTE_ID BETWEEN 900119 AND 900134;

DELETE FROM SAC.CLIENTES
 WHERE CLIENTE_ID BETWEEN 900119 AND 900134;

COMMIT;

-- Verificacion: todo debe dar 0
SELECT 'NV_OBLIGACION' AS TABLA, COUNT(*) AS FILAS FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID BETWEEN 900119 AND 900144
UNION ALL SELECT 'NV_REPORTE_DETALLE', COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE OBLIGACION_ID BETWEEN 900119 AND 900144 OR CORTE_ID BETWEEN 990001 AND 990011
UNION ALL SELECT 'NV_CORTE', COUNT(*) FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID BETWEEN 990001 AND 990011
UNION ALL SELECT 'NV_AVISO_PREVIO', COUNT(*) FROM NEXOVOLT.NV_AVISO_PREVIO WHERE NUMERO_OBLIGACION LIKE 'PRU-E%'
UNION ALL SELECT 'NV_CONCEPTO_JURIDICO', COUNT(*) FROM NEXOVOLT.NV_CONCEPTO_JURIDICO WHERE NUMERO_OBLIGACION LIKE 'PRU-E%'
UNION ALL SELECT 'SAC.CLIENTES', COUNT(*) FROM SAC.CLIENTES WHERE CLIENTE_ID BETWEEN 900119 AND 900134;
