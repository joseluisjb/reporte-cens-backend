/* =============================================================================
   NexoVolt - Automatizacion del Reporte de Cartera a Centrales de Riesgo (CENS)
   Script: 04_datos_prueba_hu_e.sql (Iteracion 3, HU-E, tarea 155)
   Responsable: Santiago Cepeda (Lider de QA)
   Esquema: SAC (clientes simulados) y NEXOVOLT (Oracle Autonomous)
   Aplica en: Entorno de DESARROLLO unicamente, DESPUES de 03_datos_prueba_v2.sql
              y de los scripts 24, 28 y 29.

   Descripcion:
     Escenarios E19 a E31 del plan de pruebas de la Iteracion 3
     (docs/pruebas/plan-pruebas-iteracion3.md, seccion 2). Todos ficticios:
     clientes 900119 a 900134, obligaciones 900119 a 900144 con numero
     PRU-E.., avisos y cortes 990001 a 990011.

     C = 30/09/2026 es el corte 901 de los datos v2 (ENVIADO). Este script:
       - agrega 11 cortes ENVIADOS anteriores (oct 2025 a ago 2026), para tener
         12 cortes mensuales (E27, score y evolucion del dashboard);
       - escribe las filas de NV_REPORTE_DETALLE de cada escenario en esos
         cortes y en el 901;
       - registra la actualizacion mensual (NV_CICLO) del 901 con la hora
         actual, para que las consultas de cumplimiento (aviso previo, revision
         juridica, retencion) se hagan sobre el 901.

     No pasa por la extraccion del SAC: las reglas de HU-E leen
     NV_REPORTE_DETALLE, NV_AVISO_PREVIO y NV_CONCEPTO_JURIDICO. Los datos de
     contacto para enviar un aviso salen de SAC.CLIENTES (CORREO,
     TELEFONO_CELULAR y DIRECCION).

   Antes de ejecutar: correr la seccion 0 y revisar que
     (a) no haya otros cortes ENVIADOS entre el 01/10/2025 y el 30/09/2026
         fuera de 901 y 990001 a 990011: el score toma un corte por mes y
         cambiaria los resultados esperados;
     (b) no haya un corte ENVIADO posterior al 30/09/2026: el score y el
         dashboard tomarian ese como ultimo corte;
     (c) existan las columnas que usa el script (lista de la seccion 0).

   Correos: solo dominios example.com (RFC 2606, no se entregan). Ningun
   cliente tiene celular, para no enviar SMS a un numero que pueda existir.

   Limpieza: extraccion/sql/04_limpiar_datos_prueba_hu_e.sql
   Resultados esperados: extraccion/sql/README_datos_prueba_hu_e.md
   ============================================================================= */

-- =============================================================================
-- 0. VERIFICACION PREVIA (solo lectura)
-- =============================================================================

-- 0a. Cortes ENVIADOS que se cruzarian con los de este script (debe dar 0 filas)
SELECT CORTE_ID, FECHA_CORTE, ESTADO
FROM NEXOVOLT.NV_CORTE
WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS')
  AND (FECHA_CORTE BETWEEN DATE '2025-10-01' AND DATE '2026-09-30'
       OR FECHA_CORTE > DATE '2026-09-30')
  AND CORTE_ID NOT IN (901, 990001, 990002, 990003, 990004, 990005, 990006,
                       990007, 990008, 990009, 990010, 990011)
ORDER BY FECHA_CORTE;

-- 0b. El corte 901 de los datos v2 debe existir y estar ENVIADO (1 fila)
SELECT CORTE_ID, FECHA_CORTE, ESTADO FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = 901;

-- 0c. Columnas que usa el script (deben aparecer las 38)
SELECT TABLE_NAME, COLUMN_NAME
FROM ALL_TAB_COLUMNS
WHERE (OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_REPORTE_DETALLE' AND COLUMN_NAME IN (
          'CORTE_ID', 'OBLIGACION_ID', 'TIPO_ID_TU', 'NUMERO_IDENTIFICACION', 'NOMBRE_TITULAR',
          'TIPO_CARTERA', 'ESTADO_TU', 'EDAD_MORA', 'DIAS_MORA', 'CUOTAS_MORA', 'VALOR_INICIAL',
          'VALOR_SALDO', 'VALOR_MORA', 'VALOR_CUOTA', 'VALOR_REAL_PAGADO', 'FECHA_EXIGIBILIDAD',
          'CORREO', 'CELULAR', 'REQUIERE_REVISION', 'MOVIMIENTO_POSTERIOR', 'CADUCADO'))
   OR (OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_AVISO_PREVIO' AND COLUMN_NAME IN (
          'AVISO_ID', 'OBLIGACION_ID', 'NUMERO_OBLIGACION', 'FECHA', 'MEDIO', 'CONTACTO',
          'ESTADO', 'USUARIO_ID'))
   OR (OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_EDAD_MORA' AND COLUMN_NAME IN (
          'CODIGO', 'DIAS_DESDE', 'DIAS_HASTA'))
   OR (OWNER = 'SAC' AND TABLE_NAME = 'CLIENTES' AND COLUMN_NAME IN (
          'CORREO', 'TELEFONO_CELULAR', 'DIRECCION'))
   OR (OWNER = 'NEXOVOLT' AND TABLE_NAME = 'NV_CICLO' AND COLUMN_NAME IN (
          'CORTE_ID', 'FECHA_EJEC', 'USUARIO_ID'))
ORDER BY TABLE_NAME, COLUMN_NAME;

-- =============================================================================
-- 1. CLIENTES FICTICIOS (SAC.CLIENTES y NEXOVOLT.NV_TITULAR, 900119 a 900134)
-- =============================================================================
-- Mismas columnas obligatorias que 03_datos_prueba_v2.sql, mas el contacto.
-- Sin correo: E20 (sin contacto) y E26-B (homonimo, no se le envia nada).

INSERT INTO SAC.CLIENTES (
  CLIENTE_ID, DV_CLIENTE_ID, NOMBRE, ESTADO_CLIENTE, ESTADO_SUMINISTRO, ESTADO_FACTURACION,
  DIRECCION, DEPTO, MUNICIPIO, CLASE_SERVICIO, ESTRATO, MEDIDA_TENSION, NRO_MEDIDORES,
  FACTOR_UTILIZACION, CARGA_CONTRATADA, CARGA_INSTALADA, CARGA_ADICIONAL, FACTOR_REFERENCIA,
  NUMERO_DIAS, EXENTO_INTERESES, EXENTO_SUSPENSION, IND_SALDO, IND_CRITICA, IND_FACTURACION,
  CANTIDAD_CASAS, TIPO_VENCIMIENTO, TIPO_BLOQUEO, CONSECUTIVO, CORR_CREDITOS, CORR_PAGOS,
  FECHA_CREACION, FECHA_ACCION, FECHA_LECTURA_ANT, FECHA_LECTURA_ACT, FECHA_FACTURACION_ANT,
  FECHA_FACTURACION_ACT, ANTIGUEDAD_SALDO, SALDO_ACTUAL, INTERESES_MES, INTERESES_ACUMULADOS,
  PUNTO_SUSPENSION, CORREO, TELEFONO_CELULAR
)
SELECT 900118 + LEVEL, '0', 'CLIENTE PRUEBA HU-E ' || (900118 + LEVEL), 1, 1, 1,
       'AV 0 #' || (118 + LEVEL) || '-10', 54, 54001, 1, 2, 1, 1, 1, 0, 0, 0, 1, 30, 'N', 'N', 'S', 'N', 'S',
       1, 1, 0, 118 + LEVEL, 1, 1,
       TO_NUMBER(TO_CHAR(DATE '2025-01-01', 'J')), TO_NUMBER(TO_CHAR(DATE '2025-01-01', 'J')),
       TO_NUMBER(TO_CHAR(DATE '2026-08-01', 'J')), TO_NUMBER(TO_CHAR(DATE '2026-09-01', 'J')),
       TO_NUMBER(TO_CHAR(DATE '2026-08-05', 'J')), TO_NUMBER(TO_CHAR(DATE '2026-09-05', 'J')),
       0, 0, 0, 0, 0,
       CASE WHEN 900118 + LEVEL IN (900120, 900129) THEN NULL
            ELSE 'prueba' || (900118 + LEVEL) || '@example.com' END,
       NULL
FROM DUAL CONNECT BY LEVEL <= 16;

INSERT INTO NEXOVOLT.NV_TITULAR (
    TITULAR_ID, CLIENTE_ID, TIPO_IDENTIFICACION, NUMERO_IDENTIFICACION,
    PRIMER_APELLIDO, SEGUNDO_APELLIDO, NOMBRES, ESTADO_CIUDADANO, FECHA_EXPEDICION, LUGAR_EXPEDICION
)
SELECT 900118 + LEVEL, 900118 + LEVEL, '13', TO_CHAR(1090900118 + LEVEL),
       -- E26: 900128 y 900129 tienen el mismo nombre y distinta identificacion
       CASE WHEN 900118 + LEVEL IN (900128, 900129) THEN 'HOMONIMO' ELSE 'PRUEBA' END,
       'HU-E',
       CASE WHEN 900118 + LEVEL IN (900128, 900129) THEN 'MISMO NOMBRE'
            ELSE 'CLIENTE ' || (900118 + LEVEL) END,
       '01', DATE '2015-05-10', '54001'
FROM DUAL CONNECT BY LEVEL <= 16;

-- =============================================================================
-- 2. OBLIGACIONES (NEXOVOLT.NV_OBLIGACION, 900119 a 900144)
-- =============================================================================
-- FECHA_INICIO posterior al corte anterior (31/08/2026) = entra en el corte 901
-- (E19, CP-E-80). Las demas empezaron antes.

INSERT INTO NEXOVOLT.NV_OBLIGACION (OBLIGACION_ID, CLIENTE_ID, NUMERO_PROCESO, NUMERO_OBLIGACION_TU, FECHA_INICIO, ELIMINADA, CIERRE_DEFINITIVO, FECHA_CIERRE)
SELECT o.OBLIGACION_ID, o.CLIENTE_ID, 200000 + (o.OBLIGACION_ID - 900000), o.NUMERO, o.INICIO, 'N', 'N', NULL
FROM (
    SELECT 900119 AS OBLIGACION_ID, 900119 AS CLIENTE_ID, 'PRU-E19' AS NUMERO, DATE '2026-09-05' AS INICIO FROM DUAL UNION ALL
    SELECT 900120, 900120, 'PRU-E20',        DATE '2026-01-15' FROM DUAL UNION ALL
    SELECT 900121, 900121, 'PRU-E21',        DATE '2026-01-15' FROM DUAL UNION ALL
    SELECT 900122, 900122, 'PRU-E22',        DATE '2026-01-15' FROM DUAL UNION ALL
    SELECT 900123, 900123, 'PRU-E23',        DATE '2024-10-01' FROM DUAL UNION ALL
    SELECT 900124, 900124, 'PRU-E24',        DATE '2024-10-01' FROM DUAL UNION ALL
    SELECT 900125, 900125, 'PRU-E25-MEDIO',  DATE '2025-06-01' FROM DUAL UNION ALL
    SELECT 900126, 900126, 'PRU-E25-BAJO',   DATE '2025-06-01' FROM DUAL UNION ALL
    SELECT 900127, 900127, 'PRU-E25-ALTO',   DATE '2025-06-01' FROM DUAL UNION ALL
    SELECT 900128, 900128, 'PRU-E26-A1',     DATE '2026-02-01' FROM DUAL UNION ALL
    SELECT 900129, 900128, 'PRU-E26-A2',     DATE '2026-03-01' FROM DUAL UNION ALL
    SELECT 900130, 900129, 'PRU-E26-B',      DATE '2026-02-01' FROM DUAL UNION ALL
    SELECT 900131, 900130, 'PRU-E28',        DATE '2026-01-15' FROM DUAL UNION ALL
    SELECT 900132, 900131, 'PRU-E29-8A',     DATE '2018-01-15' FROM DUAL UNION ALL
    SELECT 900133, 900132, 'PRU-E29-MENOS',  DATE '2018-01-15' FROM DUAL UNION ALL
    SELECT 900134, 900133, 'PRU-E30',        DATE '2024-01-15' FROM DUAL UNION ALL
    SELECT 900135, 900134, 'PRU-E31-000',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900136, 900134, 'PRU-E31-001',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900137, 900134, 'PRU-E31-029',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900138, 900134, 'PRU-E31-030',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900139, 900134, 'PRU-E31-089',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900140, 900134, 'PRU-E31-090',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900141, 900134, 'PRU-E31-179',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900142, 900134, 'PRU-E31-180',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900143, 900134, 'PRU-E31-359',    DATE '2025-01-15' FROM DUAL UNION ALL
    SELECT 900144, 900134, 'PRU-E31-360',    DATE '2025-01-15' FROM DUAL
) o;

-- =============================================================================
-- 3. CORTES ENVIADOS ANTERIORES (990001 a 990011) Y ACTUALIZACION DEL 901
-- =============================================================================

MERGE INTO NEXOVOLT.NV_CORTE d
USING (
    SELECT 990000 + LEVEL AS CORTE_ID,
           LAST_DAY(ADD_MONTHS(DATE '2025-10-01', LEVEL - 1)) AS FECHA_CORTE
    FROM DUAL CONNECT BY LEVEL <= 11
) s
ON (d.CORTE_ID = s.CORTE_ID)
WHEN NOT MATCHED THEN INSERT (CORTE_ID, FECHA_CORTE, TIPO_REPORTE, ESTADO, FECHA_GENERACION, FECHA_ENVIO, USUARIO_ID, TOTAL_REGISTROS, GRUPO_ID, GRUPO_NOMBRE, CONCEPTOS_USADOS)
VALUES (s.CORTE_ID, s.FECHA_CORTE, '01', 'ENVIADO',
        FROM_TZ(CAST(s.FECHA_CORTE AS TIMESTAMP) + INTERVAL '23:59:59' HOUR TO SECOND, 'America/Bogota'),
        s.FECHA_CORTE + 1, 1, 0, 1, 'ENERGIA GENERAL', '30');

-- Las consultas de cumplimiento usan el corte de la ultima actualizacion mensual
-- (NV_CICLO por FECHA_EJEC). El 901 queda como la mas reciente.
MERGE INTO NEXOVOLT.NV_CICLO d
USING (SELECT 901 AS CORTE_ID FROM DUAL) s
ON (d.CORTE_ID = s.CORTE_ID)
WHEN MATCHED THEN UPDATE SET d.FECHA_EJEC = SYSTIMESTAMP
WHEN NOT MATCHED THEN INSERT (CORTE_ID, FECHA_EJEC, USUARIO_ID) VALUES (901, SYSTIMESTAMP, NULL);

-- =============================================================================
-- 4. DETALLE POR CORTE (NV_REPORTE_DETALLE)
-- =============================================================================

DECLARE
    TYPE t_cortes IS TABLE OF NUMBER INDEX BY PLS_INTEGER;
    v_corte t_cortes;            -- mes 1 = oct 2025 ... mes 11 = ago 2026, mes 12 = 901 (sep 2026)
    c_sep CONSTANT DATE := DATE '2026-09-30';

    FUNCTION fecha_de(p_corte NUMBER) RETURN DATE IS
        v DATE;
    BEGIN
        SELECT FECHA_CORTE INTO v FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = p_corte;
        RETURN v;
    END;

    FUNCTION edad(p_dias NUMBER) RETURN VARCHAR2 IS
        v VARCHAR2(2);
    BEGIN
        IF p_dias <= 0 THEN RETURN '00'; END IF;
        SELECT NVL(MIN(CODIGO), '00') INTO v FROM NEXOVOLT.NV_EDAD_MORA
        WHERE p_dias BETWEEN DIAS_DESDE AND DIAS_HASTA;
        RETURN v;
    END;

    -- Una fila de NV_REPORTE_DETALLE. La fecha de exigibilidad = corte - dias de mora,
    -- como la calcula ciclo/cumplimiento.py.
    PROCEDURE fila(p_corte NUMBER, p_obligacion NUMBER, p_cliente NUMBER, p_nombre VARCHAR2,
                   p_inicial NUMBER, p_saldo NUMBER, p_mora NUMBER, p_cuota NUMBER,
                   p_cuotas NUMBER, p_dias NUMBER, p_pagado NUMBER, p_correo VARCHAR2) IS
        v_fecha DATE := fecha_de(p_corte);
    BEGIN
        INSERT INTO NEXOVOLT.NV_REPORTE_DETALLE (
            CORTE_ID, OBLIGACION_ID, TIPO_ID_TU, NUMERO_IDENTIFICACION, NOMBRE_TITULAR,
            TIPO_CARTERA, ESTADO_TU, EDAD_MORA, DIAS_MORA, CUOTAS_MORA, VALOR_INICIAL,
            VALOR_SALDO, VALOR_MORA, VALOR_CUOTA, VALOR_REAL_PAGADO, FECHA_EXIGIBILIDAD,
            CORREO, CELULAR, REQUIERE_REVISION, MOVIMIENTO_POSTERIOR, CADUCADO
        ) VALUES (
            p_corte, p_obligacion, '01', TO_CHAR(1090000000 + p_cliente), p_nombre,
            2, '01', edad(p_dias), p_dias, p_cuotas, p_inicial,
            p_saldo, p_mora, p_cuota, p_pagado,
            CASE WHEN p_dias > 0 THEN v_fecha - p_dias END,
            p_correo, NULL, 'N', 'N', 'N'
        );
    END;

    -- Serie de 12 meses: un digito por mes con las cuotas en mora y otro con 1 si hubo
    -- un pago parcial ese mes (abono con mora pendiente). Saldo constante.
    PROCEDURE serie(p_obligacion NUMBER, p_cliente NUMBER, p_nombre VARCHAR2, p_inicial NUMBER,
                    p_saldo NUMBER, p_cuota NUMBER, p_cuotas VARCHAR2, p_pagos VARCHAR2) IS
        v_cuotas NUMBER;
    BEGIN
        FOR m IN 1 .. 12 LOOP
            v_cuotas := TO_NUMBER(SUBSTR(p_cuotas, m, 1));
            fila(v_corte(m), p_obligacion, p_cliente, p_nombre, p_inicial, p_saldo,
                 v_cuotas * p_cuota, p_cuota, v_cuotas,
                 CASE WHEN v_cuotas > 0 THEN v_cuotas * 30 - 10 ELSE 0 END,
                 CASE WHEN SUBSTR(p_pagos, m, 1) = '1' THEN p_cuota / 2 ELSE 0 END,
                 'prueba' || p_cliente || '@example.com');
        END LOOP;
    END;
BEGIN
    FOR m IN 1 .. 11 LOOP
        v_corte(m) := 990000 + m;
    END LOOP;
    v_corte(12) := 901;

    -- E19: en mora, con correo, sin aviso; entra en el corte (CP-E-18, CP-E-60, CP-E-80)
    fila(901, 900119, 900119, 'PRUEBA HU-E CLIENTE 900119', 900000, 900000, 90000, 90000, 1, 45, 0, 'prueba900119@example.com');
    -- E20: en mora, sin correo ni celular (CP-E-19)
    fila(901, 900120, 900120, 'PRUEBA HU-E CLIENTE 900120', 900000, 800000, 90000, 90000, 1, 45, 0, NULL);
    -- E21: aviso 19 dias antes del corte (CP-E-20)
    fila(901, 900121, 900121, 'PRUEBA HU-E CLIENTE 900121', 900000, 800000, 90000, 90000, 1, 45, 0, 'prueba900121@example.com');
    -- E22: aviso 20 dias antes del corte (CP-E-21)
    fila(901, 900122, 900122, 'PRUEBA HU-E CLIENTE 900122', 900000, 800000, 90000, 90000, 1, 45, 0, 'prueba900122@example.com');
    -- E23: exigibilidad 30/03/2025, 18 meses exactos; con aviso a tiempo (CP-E-83)
    fila(901, 900123, 900123, 'PRUEBA HU-E CLIENTE 900123', 1500000, 1200000, 600000, 100000, 6, c_sep - DATE '2025-03-30', 0, 'prueba900123@example.com');
    -- E24: exigibilidad 29/03/2025, 18 meses y un dia; sin aviso (CP-E-84, CP-E-88, CP-E-91)
    fila(901, 900124, 900124, 'PRUEBA HU-E CLIENTE 900124', 1500000, 1200000, 600000, 100000, 6, c_sep - DATE '2025-03-29', 0, 'prueba900124@example.com');

    -- E25 y E27: tres deudores con 12 meses de historia (CP-E-101, CP-E-102, CP-E-105)
    --              meses:  O N D E F M A M J J A S
    serie(900125, 900125, 'PRUEBA HU-E CLIENTE 900125', 2000000, 1500000, 100000, '000000111212', '000000111000');
    serie(900126, 900126, 'PRUEBA HU-E CLIENTE 900126', 1000000,  600000,  80000, '000000000112', '000000000010');
    serie(900127, 900127, 'PRUEBA HU-E CLIENTE 900127', 4000000, 3100000, 150000, '000001111124', '000001100000');

    -- E26: deudor con dos obligaciones y un homonimo con otra identificacion (CP-E-106, CP-E-107).
    -- Con mora reportada en agosto, para que no pidan aviso.
    fila(990011, 900128, 900128, 'HOMONIMO HU-E MISMO NOMBRE', 1000000, 800000, 50000, 50000, 1, 20, 0, 'prueba900128@example.com');
    fila(901,    900128, 900128, 'HOMONIMO HU-E MISMO NOMBRE', 1000000, 750000, 100000, 50000, 2, 50, 0, 'prueba900128@example.com');
    fila(990011, 900129, 900128, 'HOMONIMO HU-E MISMO NOMBRE', 600000, 500000, 60000, 60000, 1, 20, 0, 'prueba900128@example.com');
    fila(901,    900129, 900128, 'HOMONIMO HU-E MISMO NOMBRE', 600000, 450000, 60000, 60000, 1, 20, 0, 'prueba900128@example.com');
    fila(990011, 900130, 900129, 'HOMONIMO HU-E MISMO NOMBRE', 700000, 600000, 70000, 70000, 1, 20, 0, NULL);
    fila(901,    900130, 900129, 'HOMONIMO HU-E MISMO NOMBRE', 700000, 550000, 70000, 70000, 1, 20, 0, NULL);

    -- E28: solo un aviso rebotado (CP-E-77)
    fila(901, 900131, 900130, 'PRUEBA HU-E CLIENTE 900130', 900000, 800000, 90000, 90000, 1, 45, 0, 'prueba900130@example.com');
    -- E29: exigibilidad 30/09/2018 (8 anios exactos, con aviso a tiempo) y 01/10/2018 (un dia menos)
    -- (CP-E-85, CP-E-89, CP-E-90)
    fila(901, 900132, 900131, 'PRUEBA HU-E CLIENTE 900131', 1000000, 1000000, 1000000, 50000, 20, c_sep - DATE '2018-09-30', 0, 'prueba900131@example.com');
    fila(901, 900133, 900132, 'PRUEBA HU-E CLIENTE 900132', 1000000, 1000000, 1000000, 50000, 20, c_sep - DATE '2018-10-01', 0, 'prueba900132@example.com');
    -- E30: ya reportada en negativo en agosto, 24 meses desde la exigibilidad (CP-E-86)
    fila(990011, 900134, 900133, 'PRUEBA HU-E CLIENTE 900133', 2000000, 1500000, 900000, 100000, 9, 699, 0, 'prueba900133@example.com');
    fila(901,    900134, 900133, 'PRUEBA HU-E CLIENTE 900133', 2000000, 1500000, 1000000, 100000, 10, c_sep - DATE '2024-09-30', 0, 'prueba900133@example.com');

    -- E31: un deudor con 10 obligaciones en cada frontera de los rangos de mora del
    -- dashboard (0, 1, 29, 30, 89, 90, 179, 180, 359 y 360 dias). Reportadas en agosto.
    FOR r IN (
        SELECT 900134 + LEVEL AS OBLIGACION_ID,
               CASE LEVEL WHEN 1 THEN 0 WHEN 2 THEN 1 WHEN 3 THEN 29 WHEN 4 THEN 30 WHEN 5 THEN 89
                          WHEN 6 THEN 90 WHEN 7 THEN 179 WHEN 8 THEN 180 WHEN 9 THEN 359 ELSE 360 END AS DIAS
        FROM DUAL CONNECT BY LEVEL <= 10
    ) LOOP
        fila(990011, r.OBLIGACION_ID, 900134, 'PRUEBA HU-E CLIENTE 900134', 500000, 400000, 40000, 40000, 1, 20, 0, 'prueba900134@example.com');
        fila(901, r.OBLIGACION_ID, 900134, 'PRUEBA HU-E CLIENTE 900134', 500000, 400000,
             CASE WHEN r.DIAS > 0 THEN 40000 ELSE 0 END, 40000,
             CASE WHEN r.DIAS > 0 THEN 1 ELSE 0 END, r.DIAS, 0, 'prueba900134@example.com');
    END LOOP;
END;
/

-- =============================================================================
-- 5. AVISOS PREVIOS (NEXOVOLT.NV_AVISO_PREVIO, 990001 a 990005)
-- =============================================================================

INSERT INTO NEXOVOLT.NV_AVISO_PREVIO (AVISO_ID, OBLIGACION_ID, NUMERO_OBLIGACION, FECHA, MEDIO, CONTACTO, ESTADO, USUARIO_ID)
SELECT a.AVISO_ID, a.OBLIGACION_ID, a.NUMERO, a.FECHA, a.MEDIO, a.CONTACTO, a.ESTADO, NULL
FROM (
    -- E21: 11/09/2026 = 19 dias antes del 30/09
    SELECT 990001 AS AVISO_ID, 900121 AS OBLIGACION_ID, 'PRU-E21' AS NUMERO, DATE '2026-09-11' AS FECHA, 'CORREO' AS MEDIO, 'prueba900121@example.com' AS CONTACTO, 'ENTREGADO' AS ESTADO FROM DUAL UNION ALL
    -- E22: 10/09/2026 = 20 dias antes
    SELECT 990002, 900122, 'PRU-E22', DATE '2026-09-10', 'CORREO', 'prueba900122@example.com', 'ENTREGADO' FROM DUAL UNION ALL
    -- E23: a tiempo, para que su unica diferencia sea la alerta
    SELECT 990003, 900123, 'PRU-E23', DATE '2026-09-01', 'CORREO', 'prueba900123@example.com', 'ENTREGADO' FROM DUAL UNION ALL
    -- E28: rebotado, sin otro aviso
    SELECT 990004, 900131, 'PRU-E28', DATE '2026-09-01', 'CORREO', 'prueba900130@example.com', 'REBOTADO' FROM DUAL UNION ALL
    -- E29-8A: carta entregada a tiempo (CP-E-89)
    SELECT 990005, 900132, 'PRU-E29-8A', DATE '2026-09-01', 'CARTA', 'AV 0 #131-10', 'ENTREGADO' FROM DUAL
) a;

COMMIT;

-- =============================================================================
-- 6. VERIFICACION (solo lectura)
-- =============================================================================

-- 6a. Filas por corte (12 cortes; 901 con 26 filas de estos datos mas las de los v2)
SELECT rd.CORTE_ID, c.FECHA_CORTE, COUNT(*) AS FILAS_HU_E
FROM NEXOVOLT.NV_REPORTE_DETALLE rd
JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = rd.CORTE_ID
WHERE rd.OBLIGACION_ID BETWEEN 900119 AND 900144
GROUP BY rd.CORTE_ID, c.FECHA_CORTE
ORDER BY c.FECHA_CORTE;

-- 6b. Escenarios del corte 901 con su exigibilidad y avisos
SELECT o.NUMERO_OBLIGACION_TU, rd.VALOR_MORA, rd.DIAS_MORA, rd.FECHA_EXIGIBILIDAD,
       (SELECT LISTAGG(TO_CHAR(a.FECHA, 'YYYY-MM-DD') || ' ' || a.MEDIO || ' ' || a.ESTADO, '; ')
               WITHIN GROUP (ORDER BY a.FECHA)
        FROM NEXOVOLT.NV_AVISO_PREVIO a WHERE a.NUMERO_OBLIGACION = o.NUMERO_OBLIGACION_TU) AS AVISOS
FROM NEXOVOLT.NV_REPORTE_DETALLE rd
JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID
WHERE rd.CORTE_ID = 901 AND rd.OBLIGACION_ID BETWEEN 900119 AND 900144
ORDER BY o.NUMERO_OBLIGACION_TU;

-- 6c. Ultima actualizacion mensual (debe ser el 901)
SELECT CORTE_ID, FECHA_EJEC FROM NEXOVOLT.NV_CICLO ORDER BY FECHA_EJEC DESC FETCH FIRST 1 ROW ONLY;
