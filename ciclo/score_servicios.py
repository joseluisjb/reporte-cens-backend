"""Consultas de solo lectura y cálculo del score de riesgo por deudor (RF40)."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import connection

from config.formatos import enmascarar_identificacion, fecha_str
from ciclo import score


class ParametrosScoreNoEncontrados(Exception):
    pass


class ParametrosScoreInvalidos(Exception):
    pass


class CorteScoreNoEncontrado(Exception):
    pass


_SQL_CORTES_SCORE = (
    "WITH cortes_mes AS ("
    " SELECT c.CORTE_ID, c.FECHA_CORTE, "
    " ROW_NUMBER() OVER (PARTITION BY TRUNC(c.FECHA_CORTE, 'MM') "
    " ORDER BY c.FECHA_CORTE DESC, c.CORTE_ID DESC) AS POSICION "
    " FROM NEXOVOLT.NV_CORTE c "
    " WHERE c.ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
    " AND c.FECHA_CORTE >= ADD_MONTHS(TRUNC(%s, 'MM'), -11) "
    " AND c.FECHA_CORTE <= %s"
    "), cortes AS ("
    " SELECT CORTE_ID, FECHA_CORTE FROM cortes_mes WHERE POSICION = 1"
    "), detalle_activo AS ("
    " SELECT rd.CORTE_ID, rd.NUMERO_IDENTIFICACION, rd.NOMBRE_TITULAR, "
    " rd.VALOR_MORA, rd.VALOR_SALDO, "
    " rd.CUOTAS_MORA, rd.VALOR_REAL_PAGADO "
    " FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
    " JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
    " WHERE rd.ESTADO_TU NOT IN ('02', '07') AND NVL(o.ELIMINADA, 'N') = 'N'"
    ") "
    "SELECT rd.NUMERO_IDENTIFICACION, MAX(rd.NOMBRE_TITULAR), c.FECHA_CORTE, "
    " NVL(SUM(NVL(rd.VALOR_MORA, 0)), 0), "
    " NVL(SUM(NVL(rd.VALOR_SALDO, 0)), 0), "
    " NVL(SUM(NVL(rd.CUOTAS_MORA, 0)), 0), "
    " NVL(MAX(CASE WHEN NVL(rd.VALOR_REAL_PAGADO, 0) > 0 "
    " AND NVL(rd.VALOR_MORA, 0) > 0 THEN 1 ELSE 0 END), 0), "
    " (SELECT COUNT(*) FROM cortes) "
    "FROM cortes c LEFT JOIN detalle_activo rd ON rd.CORTE_ID = c.CORTE_ID "
    "GROUP BY rd.NUMERO_IDENTIFICACION, c.FECHA_CORTE "
    "ORDER BY c.FECHA_CORTE, rd.NUMERO_IDENTIFICACION"
)


def _obtener_pesos_y_umbral():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT PESO_VECES_MORA, PESO_MONTO_PROMEDIO, PESO_TENDENCIA, "
            "PESO_PAGOS_PARCIALES, UMBRAL "
            "FROM NEXOVOLT.NV_PARAMETRO_SCORE WHERE PARAMETRO_SCORE_ID = 1"
        )
        fila = cursor.fetchone()
    if fila is None:
        raise ParametrosScoreNoEncontrados()

    pesos = {
        "veces_mora": fila[0],
        "monto_promedio": fila[1],
        "tendencia": fila[2],
        "pagos_parciales": fila[3],
    }
    if score.validar_pesos(pesos):
        raise ParametrosScoreInvalidos()
    try:
        umbral_decimal = Decimal(str(fila[4]))
        umbral = int(umbral_decimal)
    except (InvalidOperation, TypeError, ValueError):
        raise ParametrosScoreInvalidos() from None
    if not umbral_decimal.is_finite() or umbral < 1 or umbral > 100 or umbral_decimal != umbral:
        raise ParametrosScoreInvalidos()
    return pesos, umbral


def _obtener_fecha_referencia(corte_id=None):
    with connection.cursor() as cursor:
        if corte_id is None:
            cursor.execute(
                "SELECT CORTE_ID, FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
                "WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
                "ORDER BY FECHA_CORTE DESC, CORTE_ID DESC FETCH FIRST 1 ROWS ONLY"
            )
            fila = cursor.fetchone()
            return (fila[0], fila[1]) if fila else (None, None)

        cursor.execute(
            "SELECT FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
            "WHERE CORTE_ID = %s AND ESTADO != 'ANULADO'",
            [corte_id],
        )
        fila = cursor.fetchone()
        if fila is None:
            raise CorteScoreNoEncontrado()
        fecha_solicitada = fila[0]

        cursor.execute(
            "SELECT CORTE_ID, FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
            "WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
            "AND FECHA_CORTE <= %s "
            "ORDER BY FECHA_CORTE DESC, CORTE_ID DESC FETCH FIRST 1 ROWS ONLY",
            [fecha_solicitada],
        )
        fila = cursor.fetchone()
        return (fila[0], fila[1]) if fila else (None, None)


def _mes(fecha):
    return fecha.year, fecha.month


def _desplazar_mes(mes, desplazamiento):
    indice = mes[0] * 12 + mes[1] - 1 + desplazamiento
    return indice // 12, indice % 12 + 1


def _redondear_pesos(valor):
    return int(Decimal(valor).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def obtener_score_cartera(nivel=None, corte_id=None):
    """Calcula el ScoreCartera con hasta 12 cortes mensuales enviados; no escribe en Oracle."""
    pesos, umbral = _obtener_pesos_y_umbral()
    _, fecha_referencia = _obtener_fecha_referencia(corte_id)
    if fecha_referencia is None:
        return {
            "fecha_corte": None,
            "nivel": nivel,
            "umbral": umbral,
            "total": 0,
            "resultados": [],
        }

    with connection.cursor() as cursor:
        cursor.execute(_SQL_CORTES_SCORE, [fecha_referencia, fecha_referencia])
        filas = cursor.fetchall()

    deudores = {}
    meses_disponibles = set()
    numero_cortes = 0
    for fila in filas:
        (
            identificacion, nombre, fecha, mora, saldo, cuotas, pago_parcial, total_cortes,
        ) = fila
        if fecha is None:
            continue
        mes = _mes(fecha)
        meses_disponibles.add(mes)
        numero_cortes = int(total_cortes or 0)
        if identificacion is None:
            continue

        deudor = deudores.setdefault(
            identificacion,
            {
                "nombre_deudor": nombre or "",
                "numero_identificacion": enmascarar_identificacion(identificacion),
                "cuotas_por_mes": {},
                "veces_en_mora": 0,
                "saldo_acumulado": Decimal("0"),
                "pagos_parciales": 0,
            },
        )
        mora_mes = Decimal(str(mora or 0))
        cuotas_mes = int(cuotas or 0)
        deudor["cuotas_por_mes"][mes] = cuotas_mes
        deudor["veces_en_mora"] += int(mora_mes > 0)
        deudor["saldo_acumulado"] += Decimal(str(saldo or 0))
        deudor["pagos_parciales"] += int(pago_parcial or 0)

    if meses_disponibles:
        mes_actual = max(meses_disponibles)
        mes_hace_dos = _desplazar_mes(mes_actual, -2)
    else:
        mes_actual = mes_hace_dos = None

    resultados = []
    for deudor in deudores.values():
        if (
            mes_actual is not None
            and mes_hace_dos in meses_disponibles
            and mes_actual in meses_disponibles
        ):
            cambio = (
                deudor["cuotas_por_mes"].get(mes_actual, 0)
                - deudor["cuotas_por_mes"].get(mes_hace_dos, 0)
            )
        else:
            cambio = 0
        tendencia = max(-3, min(cambio, 3))
        monto_promedio = (
            deudor["saldo_acumulado"] / numero_cortes if numero_cortes else Decimal("0")
        )
        monto_promedio = _redondear_pesos(monto_promedio)
        valor_score = score.calcular_score(
            deudor["veces_en_mora"],
            monto_promedio,
            tendencia,
            deudor["pagos_parciales"],
            pesos,
        )
        resultados.append({
            "nombre_deudor": deudor["nombre_deudor"],
            "numero_identificacion": deudor["numero_identificacion"],
            "score": valor_score,
            "nivel": score.nivel_score(valor_score, umbral),
            "variables": {
                "veces_en_mora": deudor["veces_en_mora"],
                "monto_promedio_adeudado": monto_promedio,
                "tendencia_cuotas": tendencia,
                "pagos_parciales": deudor["pagos_parciales"],
            },
        })

    resultados.sort(key=lambda item: (-item["score"], item["nombre_deudor"].casefold()))
    if nivel is not None:
        resultados = [item for item in resultados if item["nivel"] == nivel]
    return {
        "fecha_corte": fecha_str(fecha_referencia),
        "nivel": nivel,
        "umbral": umbral,
        "total": len(resultados),
        "resultados": resultados,
    }
