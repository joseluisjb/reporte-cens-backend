from django.db import connection, transaction

from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from ciclo import score
from ciclo.servicios import _obtener_ultimo_corte_ciclo


class ScoreNoEncontrado(Exception):
    pass


class ScoreNoAplicable(Exception):
    pass


class ParametrosScoreNoEncontrados(Exception):
    pass


def recalcular_score_obligacion(obligacion_id, usuario=None):
    """Calcula y persiste el score para la obligación en el último ciclo ejecutado."""
    with transaction.atomic():
        corte_id = _obtener_ultimo_corte_ciclo()
        if corte_id is None:
            raise ScoreNoEncontrado()

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT OBLIGACION_ID FROM NEXOVOLT.NV_OBLIGACION "
                "WHERE OBLIGACION_ID = %s FOR UPDATE",
                [obligacion_id],
            )
            if cursor.fetchone() is None:
                raise ScoreNoEncontrado()

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rd.CORTE_ID, rd.EDAD_MORA, NVL(rd.VALOR_SALDO, 0), "
                "NVL(rd.VALOR_INICIAL, 0), rd.ESTADO_TU, NVL(o.ELIMINADA, 'N') "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
                "WHERE rd.CORTE_ID = %s AND rd.OBLIGACION_ID = %s",
                [corte_id, obligacion_id],
            )
            obligacion = cursor.fetchone()
        if obligacion is None:
            raise ScoreNoEncontrado()
        if obligacion[4] in ("02", "07") or obligacion[5] == "S":
            raise ScoreNoAplicable()

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE h "
                "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = h.CORTE_ID "
                "WHERE h.OBLIGACION_ID = %s "
                "AND c.FECHA_CORTE < (SELECT FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
                "WHERE CORTE_ID = %s) "
                "AND c.ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
                "AND NVL(h.VALOR_MORA, 0) > 0 "
                "AND h.ESTADO_TU NOT IN ('02', '07')",
                [obligacion_id, corte_id],
            )
            veces_en_mora = cursor.fetchone()[0]

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT PESO_EDAD_MORA, PESO_VECES_MORA, PESO_SALDO "
                "FROM NEXOVOLT.NV_PARAM_SCORE WHERE PARAMETRO_SCORE_ID = 1"
            )
            pesos_row = cursor.fetchone()
        if pesos_row is None:
            raise ParametrosScoreNoEncontrados()

        pesos = {
            "edad_mora": pesos_row[0],
            "historial": pesos_row[1],
            "saldo": pesos_row[2],
        }
        valor = score.calcular_score(
            obligacion[1], veces_en_mora, obligacion[2], obligacion[3], pesos
        )
        semaforo = score.semaforo(valor)
        with connection.cursor() as cursor:
            cursor.execute(
                "MERGE INTO NEXOVOLT.NV_SCORE_RIESGO d "
                "USING (SELECT %s AS CORTE_ID, %s AS OBLIGACION_ID FROM DUAL) s "
                "ON (d.CORTE_ID = s.CORTE_ID AND d.OBLIGACION_ID = s.OBLIGACION_ID) "
                "WHEN MATCHED THEN UPDATE SET d.SCORE = %s, d.SEMAFORO = %s, "
                "d.FECHA_CALCULO = SYSTIMESTAMP "
                "WHEN NOT MATCHED THEN INSERT "
                "(SCORE_RIESGO_ID, CORTE_ID, OBLIGACION_ID, SCORE, SEMAFORO, FECHA_CALCULO) "
                "VALUES (NEXOVOLT.SEQ_NV_SCORE_RIESGO.NEXTVAL, s.CORTE_ID, "
                "s.OBLIGACION_ID, %s, %s, SYSTIMESTAMP)",
                [corte_id, obligacion_id, valor, semaforo, valor, semaforo],
            )

    with tolerar_fallo_bitacora("SCORE_RIESGO_RECALCULADO"):
        registrar_bitacora(
            "SCORE_RIESGO_RECALCULADO",
            "NV_SCORE_RIESGO",
            str(obligacion_id),
            f"Corte {corte_id}; score {valor}; semáforo {semaforo}",
            usuario=usuario,
        )
    return {
        "corte_id": corte_id,
        "obligacion_id": obligacion_id,
        "score_riesgo": valor,
        "semaforo": semaforo,
        "semaforo_texto": score.TEXTO_SEMAFORO[semaforo],
    }
