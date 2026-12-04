"""Consulta, actualización, simulación e historial de parámetros de score (RF41)."""
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction

from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from config.formatos import AHORA_BOGOTA_SQL, timestamp_str
from ciclo import score, score_servicios
from usuarios.models import Usuario


class ParametrosScoreNoEncontrados(Exception):
    pass


class ParametrosScoreInvalidos(Exception):
    pass


_CAMPOS_SCORE = (
    "veces_mora",
    "monto_promedio",
    "tendencia",
    "pagos_parciales",
)
_EVENTO_SCORE = "PARAMETROS_SCORE_ACTUALIZADOS"
_SQL_PARAMETROS = (
    "SELECT PESO_VECES_MORA, PESO_MONTO_PROMEDIO, PESO_TENDENCIA, "
    "PESO_PAGOS_PARCIALES, UMBRAL, POR_CONFIRMAR, USUARIO_ID, FECHA_ACTUALIZACION "
    "FROM NEXOVOLT.NV_PARAMETRO_SCORE WHERE PARAMETRO_SCORE_ID = 1"
)


def _nombres_usuarios(ids):
    ids = {usuario_id for usuario_id in ids if usuario_id is not None}
    if not ids:
        return {}
    return dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre"))


def _parametros_desde_fila(fila, nombres):
    return {
        "pesos": {
            "veces_mora": int(fila[0]),
            "monto_promedio": int(fila[1]),
            "tendencia": int(fila[2]),
            "pagos_parciales": int(fila[3]),
        },
        "umbral": int(fila[4]),
        "por_confirmar": fila[5] == "S",
        "actualizado_por": nombres.get(fila[6]),
        "fecha_actualizacion": timestamp_str(fila[7]),
    }


def obtener_parametros_score():
    with connection.cursor() as cursor:
        cursor.execute(_SQL_PARAMETROS)
        fila = cursor.fetchone()
    if fila is None:
        raise ParametrosScoreNoEncontrados()
    pesos = dict(zip(_CAMPOS_SCORE, fila[:4]))
    if score.validar_pesos(pesos):
        raise ParametrosScoreInvalidos()
    try:
        umbral_decimal = Decimal(str(fila[4]))
        umbral = int(umbral_decimal)
    except (InvalidOperation, TypeError, ValueError):
        raise ParametrosScoreInvalidos() from None
    if (
        not umbral_decimal.is_finite()
        or umbral_decimal != umbral
        or not 1 <= umbral <= 100
    ):
        raise ParametrosScoreInvalidos()
    nombres = _nombres_usuarios([fila[6]])
    return _parametros_desde_fila(fila, nombres)


def _validar_parametros(datos):
    errores = score.validar_pesos(datos.get("pesos"))
    if errores:
        raise ParametrosScoreInvalidos()
    try:
        umbral = int(datos["umbral"])
    except (KeyError, TypeError, ValueError):
        raise ParametrosScoreInvalidos() from None
    if umbral < 1 or umbral > 100 or umbral != datos["umbral"]:
        raise ParametrosScoreInvalidos()


def guardar_parametros_score(datos, usuario):
    _validar_parametros(datos)
    usuario_id = getattr(usuario, "pk", None)
    if usuario_id is None:
        raise ParametrosScoreInvalidos()

    pesos = datos["pesos"]
    valores = [pesos[campo] for campo in _CAMPOS_SCORE]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(_SQL_PARAMETROS + " FOR UPDATE")
            if cursor.fetchone() is None:
                raise ParametrosScoreNoEncontrados()
            cursor.execute(
                "UPDATE NEXOVOLT.NV_PARAMETRO_SCORE "
                "SET PESO_VECES_MORA = %s, PESO_MONTO_PROMEDIO = %s, "
                "PESO_TENDENCIA = %s, PESO_PAGOS_PARCIALES = %s, UMBRAL = %s, "
                "POR_CONFIRMAR = 'N', USUARIO_ID = %s, "
                "FECHA_ACTUALIZACION = " + AHORA_BOGOTA_SQL + " "
                "WHERE PARAMETRO_SCORE_ID = 1",
                valores + [datos["umbral"], usuario_id],
            )
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_PARAMETRO_SCORE_HIST "
                "(HISTORIAL_ID, USUARIO_ID, PESO_VECES_MORA, PESO_MONTO_PROMEDIO, "
                "PESO_TENDENCIA, PESO_PAGOS_PARCIALES, UMBRAL, DETALLE, FECHA) "
                "VALUES (NEXOVOLT.SEQ_NV_PARAMETRO_SCORE_HIST.NEXTVAL, %s, %s, %s, %s, %s, %s, %s, "
                + AHORA_BOGOTA_SQL + ")",
                [usuario_id, *valores, datos["umbral"], "Parámetros de score actualizados."],
            )

    detalle = (
        "Pesos: {}/{}/{}/{}; umbral: {}.".format(*valores, datos["umbral"])
    )
    with tolerar_fallo_bitacora(_EVENTO_SCORE):
        registrar_bitacora(
            _EVENTO_SCORE,
            "NV_PARAMETRO_SCORE",
            "1",
            detalle,
            usuario=usuario,
        )
    return obtener_parametros_score()


def obtener_historial_score():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT HISTORIAL_ID, FECHA, USUARIO_ID, PESO_VECES_MORA, "
            "PESO_MONTO_PROMEDIO, PESO_TENDENCIA, PESO_PAGOS_PARCIALES, "
            "UMBRAL, DETALLE "
            "FROM NEXOVOLT.NV_PARAMETRO_SCORE_HIST "
            "ORDER BY FECHA DESC, HISTORIAL_ID DESC"
        )
        filas = cursor.fetchall()
    nombres = _nombres_usuarios([fila[2] for fila in filas])
    return [
        {
            "id": int(fila[0]),
            "fecha": timestamp_str(fila[1]),
            "usuario": nombres.get(fila[2]),
            "pesos": {
                "veces_mora": int(fila[3]),
                "monto_promedio": int(fila[4]),
                "tendencia": int(fila[5]),
                "pagos_parciales": int(fila[6]),
            },
            "umbral": int(fila[7]),
            "detalle": fila[8],
        }
        for fila in filas
    ]


def simular_parametros_score(datos):
    _validar_parametros(datos)
    cartera = score_servicios.obtener_score_cartera()
    alto_actual = sum(deudor["nivel"] == "ALTO" for deudor in cartera["resultados"])
    pesos = datos["pesos"]
    alto_propuesto = 0
    for deudor in cartera["resultados"]:
        variables = deudor["variables"]
        calculado = score.calcular_score(
            variables["veces_en_mora"],
            variables["monto_promedio_adeudado"],
            variables["tendencia_cuotas"],
            variables["pagos_parciales"],
            pesos,
        )
        alto_propuesto += score.nivel_score(calculado, datos["umbral"]) == "ALTO"
    return {
        "alto_riesgo": alto_propuesto,
        "alto_riesgo_actual": alto_actual,
    }
