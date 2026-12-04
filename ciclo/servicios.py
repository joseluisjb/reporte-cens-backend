import logging
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import connection, transaction
from django.utils import timezone

from cartera import archivo_plano
from cartera.archivo_plano import fecha_exigibilidad
from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from config.estados_tu import nombre_estado
from config.formatos import ahora_para_bd, enmascarar_identificacion, fecha_str, timestamp_str
from usuarios.models import Usuario

logger = logging.getLogger(__name__)


# ── Excepciones ───────────────────────────────────────────────────────────────

class CorteBorradorNoEncontrado(Exception):
    pass


class FechaCorteAnterior(Exception):
    def __init__(self, ultimo_enviado):
        self.ultimo_enviado = ultimo_enviado
        super().__init__(f"La fecha de corte debe ser posterior al último corte enviado.")


class CicloNoEncontrado(Exception):
    pass


class ObligacionNoEncontrada(Exception):
    pass


# ── Tabla 9 · RF11 ────────────────────────────────────────────────────────────

_TRAMOS_EDAD = [
    (30, "00"), (60, "01"), (90, "02"), (120, "03"),
    (150, "04"), (180, "05"), (210, "06"), (240, "07"),
    (270, "08"), (300, "09"), (330, "10"), (360, "11"),
    (540, "12"), (730, "13"),
]


def _calcular_edad_mora(dias_mora):
    """Código Tabla 9 (00–14) a partir de los días de mora reales."""
    for limite, codigo in _TRAMOS_EDAD:
        if dias_mora < limite:
            return codigo
    return "14"


_ESTADOS_VALIDOS = {"01", "02", "03", "04", "06", "07", "08", "10", "11", "12"}

# Códigos Tabla 10 (modo de extinción) y Tabla 31 (tipo de pago)
# Valores por confirmar con CENS/TransUnion; se parametrizan aquí.
_MODOS_EXTINCION = {"01": "Voluntario"}
_TIPOS_PAGO = {"01": "Voluntario"}

# Estados de origen cuyo cierre por pago total es Cartera Recuperada (07).
_ESTADOS_ORIGEN_RECUPERADA = {"03", "06"}


# ── Validación 881 (primer reporte) ──────────────────────────────────────────

def _valida_881(estado_tu, valor_mora, edad_mora):
    """True si el estado + comportamiento están permitidos en primer reporte (Manual p. 38-39)."""
    if estado_tu == "01":
        return True
    if estado_tu == "03":
        return valor_mora is not None and valor_mora > 0
    if estado_tu == "06":
        return (
            edad_mora is not None and edad_mora > "00"
            and valor_mora is not None and valor_mora > 0
        )
    if estado_tu == "07":
        return False
    # 02, 04, 08, 10, 11, 12: por confirmar con TransUnion
    return True


# ── Helpers ───────────────────────────────────────────────────────────────────

def _obtener_corte_borrador(fecha_corte):
    """Devuelve corte_id si existe un BORRADOR con esa fecha; lanza CorteBorradorNoEncontrado si no."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID FROM NEXOVOLT.NV_CORTE "
            "WHERE FECHA_CORTE = %s AND ESTADO = 'BORRADOR'",
            [fecha_corte],
        )
        row = cursor.fetchone()
    if row is None:
        raise CorteBorradorNoEncontrado()
    return row[0]


def _verificar_fecha_posterior(fecha_corte):
    """Lanza FechaCorteAnterior si fecha_corte no es posterior al último corte ENVIADO."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT MAX(FECHA_CORTE) FROM NEXOVOLT.NV_CORTE WHERE ESTADO = 'ENVIADO'"
        )
        row = cursor.fetchone()
    if row and row[0] is not None:
        ultimo = row[0]
        if hasattr(ultimo, "date"):
            ultimo = ultimo.date()
        if fecha_corte <= ultimo:
            raise FechaCorteAnterior(ultimo)


def _limpiar_ciclo_anterior(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM NEXOVOLT.NV_CICLO_TRANSICION WHERE CORTE_ID = %s", [corte_id]
        )
        cursor.execute(
            "DELETE FROM NEXOVOLT.NV_INCONSISTENCIA "
            "WHERE CORTE_ID = %s AND REGLA IN ('PRIMER_REPORTE_INVALIDO', 'CAMBIO_ESTADO_INVALIDO')",
            [corte_id],
        )
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET PRIMER_REPORTE = 'N', REQUIERE_REVISION = 'N', MOTIVO_REVISION = NULL "
            "WHERE CORTE_ID = %s",
            [corte_id],
        )
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE rd "
            "SET (rd.ESTADO_TU, rd.EDAD_MORA, rd.VALOR_MORA, rd.CUOTAS_MORA, rd.VALOR_CUOTA) = ("
            "  SELECT v.ESTADO_TU, v.EDAD_MORA, v.VALOR_MORA, v.CUOTAS_MORA, v.VALOR_CUOTA "
            "  FROM NEXOVOLT.V_CALCULO_CORTE v "
            "  WHERE v.OBLIGACION_ID = rd.OBLIGACION_ID AND v.CORTE_ID = %s"
            ") "
            "WHERE rd.CORTE_ID = %s "
            "AND EXISTS (SELECT 1 FROM NEXOVOLT.V_CALCULO_CORTE v2 "
            "WHERE v2.OBLIGACION_ID = rd.OBLIGACION_ID AND v2.CORTE_ID = %s)",
            [corte_id, corte_id, corte_id],
        )
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET FECHA_PAGO = NULL, MODO_EXTINCION = NULL, TIPO_PAGO = NULL "
            "WHERE CORTE_ID = %s",
            [corte_id],
        )


_COLUMNAS_COPIADAS_ORIGINAL = (
    "TIPO_ID_TU, NUMERO_IDENTIFICACION, NOMBRE_TITULAR, FECHA_LIMITE_PAGO, CODIGO_SUCURSAL, "
    "CALIDAD, TIPO_CARTERA, ESTADO_TU, EDAD_MORA, FECHA_INICIO, PERIODICIDAD, CUOTAS_MORA, "
    "VALOR_INICIAL, VALOR_MORA, VALOR_SALDO, VALOR_CUOTA, LINEA_CREDITO, "
    "OBLIGACION_REFINANCIADA, CORREO, CELULAR"
)
_COLUMNAS_COPIADAS_ORIGINAL_2 = (
    "ESTADO_SAC, N_CREDITOS, DIAS_MORA, ORIGEN_DIAS_MORA, FECHA_ULTIMO_PAGO, "
    "ATRASOS_PERMITIDOS"
)


def _incluir_originales_refinanciadas(corte_id, fecha_corte):
    """
    RF18 paso 2 / RF21 / MJ-08: agrega al corte la obligacion ORIGINAL de cada
    refinanciacion registrada hasta la fecha de corte que aun no reporto su cierre.

    Al registrar la refinanciacion la original queda con CIERRE_DEFINITIVO = 'S',
    asi que V_CALCULO_CORTE puede dejar de traerla y saldria sin reportar el cierre
    (02/07 con modo de extincion 16). Por eso se copia su fila del ultimo corte
    enviado, sin filtrar por CIERRE_DEFINITIVO a proposito. El resto de campos de
    cierre (FECHA_PAGO, MODO_EXTINCION, TIPO_PAGO) los pone el ciclo.
    """
    columnas = _COLUMNAS_COPIADAS_ORIGINAL + ", " + _COLUMNAS_COPIADAS_ORIGINAL_2
    columnas_ant = ", ".join(f"ant.{c.strip()}" for c in columnas.split(","))
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_REPORTE_DETALLE "
            f"(CORTE_ID, OBLIGACION_ID, {columnas}, VALOR_REAL_PAGADO, CADUCADO) "
            f"SELECT %s, vu.OBLIGACION_ID, {columnas_ant}, 0, NVL(ant.CADUCADO, 'N') "
            "FROM NEXOVOLT.V_ULTIMO_REPORTE vu "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE ant "
            "  ON ant.CORTE_ID = vu.CORTE_ID AND ant.OBLIGACION_ID = vu.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = vu.OBLIGACION_ID "
            "WHERE vu.ESTADO_TU NOT IN ('02', '07') "
            "AND NVL(o.ELIMINADA, 'N') = 'N' "
            "AND vu.OBLIGACION_ID IN ("
            "  SELECT r.OBLIGACION_ORIGEN_ID FROM NEXOVOLT.NV_REFINANCIACION r "
            "  WHERE r.FECHA <= %s"
            ") "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "  WHERE rd.CORTE_ID = %s AND rd.OBLIGACION_ID = vu.OBLIGACION_ID"
            ")",
            [corte_id, fecha_corte, corte_id],
        )
        agregadas = cursor.rowcount
        if agregadas and agregadas > 0:
            cursor.execute(
                "UPDATE NEXOVOLT.NV_CORTE SET TOTAL_REGISTROS = ("
                "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s"
                ") WHERE CORTE_ID = %s",
                [corte_id, corte_id],
            )


def _marcar_reestructuradas(corte_id):
    """RF18 / CP-B-37: la obligacion nueva de una refinanciacion lleva 01 en todos los cortes."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE SET OBLIGACION_REFINANCIADA = '01' "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID IN ("
            "SELECT OBLIGACION_NUEVA_ID FROM NEXOVOLT.NV_REFINANCIACION)",
            [corte_id],
        )


def _cargar_refinanciaciones(fecha_corte):
    """{OBLIGACION_ORIGEN_ID: FECHA} de las refinanciaciones hasta la fecha de corte (RF18)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT OBLIGACION_ORIGEN_ID, FECHA FROM NEXOVOLT.NV_REFINANCIACION "
            "WHERE FECHA <= %s ORDER BY FECHA DESC, REFINANCIACION_ID DESC",
            [fecha_corte],
        )
        rows = cursor.fetchall()
    # Orden descendente: la ultima asignacion que queda es la de menor FECHA.
    return {r[0]: r[1] for r in rows}


def _cargar_obligaciones_corte(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.OBLIGACION_ID, rd.ESTADO_TU, rd.VALOR_MORA, rd.EDAD_MORA, "
            "rd.NOMBRE_TITULAR, o.NUMERO_OBLIGACION_TU, "
            "rd.DIAS_MORA, rd.FECHA_LIMITE_PAGO, rd.VALOR_REAL_PAGADO, "
            "rd.VALOR_SALDO, rd.FECHA_PAGO, "
            "NVL(rd.CADUCADO, 'N'), NVL(rd.ATRASOS_PERMITIDOS, 0), rd.CUOTAS_MORA "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            "WHERE rd.CORTE_ID = %s AND NVL(o.ELIMINADA, 'N') = 'N' "
            "ORDER BY rd.OBLIGACION_ID",
            [corte_id],
        )
        return cursor.fetchall()


def _cargar_datos_previos(corte_id):
    """
    Batch query that returns a dict:
      {obligacion_id: (es_primer_reporte, edad_anterior, estado_anterior, mora_anterior)}

    Uses V_ULTIMO_REPORTE to detect primer reporte and get the last reported
    estado, edad and valor_mora (needed for RF14 matrix validation).
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.OBLIGACION_ID, "
            "CASE WHEN vu.OBLIGACION_ID IS NULL THEN 'S' ELSE 'N' END, "
            "vu.EDAD_MORA, vu.ESTADO_TU, vu.VALOR_MORA "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "LEFT JOIN NEXOVOLT.V_ULTIMO_REPORTE vu ON vu.OBLIGACION_ID = rd.OBLIGACION_ID "
            "WHERE rd.CORTE_ID = %s "
            "ORDER BY rd.OBLIGACION_ID",
            [corte_id],
        )
        rows = cursor.fetchall()
    return {
        r[0]: (r[1] == "S", r[2], r[3], int(r[4]) if r[4] is not None else 0)
        for r in rows
    }


def _marcar_primer_reporte(corte_id, obligacion_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET PRIMER_REPORTE = 'S' "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            [corte_id, obligacion_id],
        )


# NV_TRANSICION_ESTADO (script base 01, sección 3.6): TIPO_CARTERA, ESTADO_ORIGEN, MORA_ORIGEN,
# ESTADO_DESTINO, MORA_DESTINO y PERMITIDO, con la mora como 'M' (con mora) o 'N' (sin mora).
# Se devuelve con la mora en 'S'/'N', que es lo que usa el resto del ciclo. Servicios = TIPO_CARTERA 2.
_SQL_MATRIZ = (
    "SELECT ESTADO_ORIGEN, CASE MORA_ORIGEN WHEN 'M' THEN 'S' ELSE 'N' END, "
    "ESTADO_DESTINO, CASE MORA_DESTINO WHEN 'M' THEN 'S' ELSE 'N' END, PERMITIDO "
    "FROM NEXOVOLT.NV_TRANSICION_ESTADO WHERE TIPO_CARTERA = 2"
)


def _cargar_transiciones_permitidas():
    """Devuelve el conjunto de transiciones S de NV_TRANSICION_ESTADO para validar la Matriz."""
    with connection.cursor() as cursor:
        cursor.execute(_SQL_MATRIZ + " AND PERMITIDO = 'S'")
        rows = cursor.fetchall()
    return {(r[0], r[1], r[2], r[3]) for r in rows}


def _cargar_marcas_castigo(corte_id):
    """Set de OBLIGACION_IDs con marca en NV_MARCA_CASTIGO para las obligaciones del corte (RF45)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.OBLIGACION_ID "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_MARCA_CASTIGO mc "
            "  ON mc.CLIENTE_ID = o.CLIENTE_ID AND mc.NUMERO_PROCESO = o.NUMERO_PROCESO "
            "WHERE rd.CORTE_ID = %s",
            [corte_id],
        )
        rows = cursor.fetchall()
    return {r[0] for r in rows}


def _transicion_permitida(matriz, estado_desde, con_mora_desde, estado_hacia, con_mora_hacia):
    """True si la Matriz permite el cambio de estado (RF14)."""
    return (
        estado_desde,
        'S' if con_mora_desde else 'N',
        estado_hacia,
        'S' if con_mora_hacia else 'N',
    ) in matriz


def _insertar_inconsistencia_713(corte_id, obligacion_id, mensaje):
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_INCONSISTENCIA "
            "(CORTE_ID, OBLIGACION_ID, REGLA, SEVERIDAD, MENSAJE) "
            "VALUES (%s, %s, 'CAMBIO_ESTADO_INVALIDO', 'CORRECTIVA', %s)",
            [corte_id, obligacion_id, mensaje],
        )


def _actualizar_estado_obligacion(corte_id, obligacion_id, nuevo_estado):
    """Revierte ESTADO_TU en NV_REPORTE_DETALLE cuando la Matriz rechaza la transición (713)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET ESTADO_TU = %s "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            [nuevo_estado, corte_id, obligacion_id],
        )


def _insertar_inconsistencia_881(corte_id, obligacion_id, mensaje):
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_INCONSISTENCIA "
            "(CORTE_ID, OBLIGACION_ID, REGLA, SEVERIDAD, MENSAJE) "
            "VALUES (%s, %s, 'PRIMER_REPORTE_INVALIDO', 'CORRECTIVA', %s)",
            [corte_id, obligacion_id, mensaje],
        )



def _cerrar_obligacion(corte_id, obligacion_id, estado_cierre, fecha_pago, modo_ext, tipo_pago):
    """Aplica el cierre en NV_REPORTE_DETALLE: estado, mora a cero, campos de cierre."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET ESTADO_TU = %s, EDAD_MORA = '00', VALOR_MORA = 0, "
            "CUOTAS_MORA = 0, VALOR_CUOTA = 0, "
            "FECHA_PAGO = %s, MODO_EXTINCION = %s, TIPO_PAGO = %s "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            [estado_cierre, fecha_pago, modo_ext, tipo_pago, corte_id, obligacion_id],
        )


def _cerrar_por_refinanciacion(corte_id, obligacion_id, destino, fecha_refinanciacion):
    """RF18: cierra la original con modo de extincion 16 (Refinanciacion) y saldo en cero.

    Tipo de pago 02 (No voluntario): el Manual v34 (p. 17) pide que un pago Voluntario (01) lleve
    modo de extincion Voluntario (01), asi que el modo 16 va con tipo de pago 02.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET ESTADO_TU = %s, EDAD_MORA = '00', VALOR_MORA = 0, "
            "CUOTAS_MORA = 0, VALOR_CUOTA = 0, VALOR_SALDO = 0, "
            "FECHA_PAGO = %s, MODO_EXTINCION = '16', TIPO_PAGO = '02' "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            [destino, fecha_refinanciacion, corte_id, obligacion_id],
        )


def _texto_cambio_no_aceptado(estado_desde, estado_hasta):
    """Texto de la inconsistencia 713 con los nombres de los estados, sin códigos."""
    return (
        f"TransUnion no acepta pasar de {nombre_estado(estado_desde)} "
        f"a {nombre_estado(estado_hasta)}"
    )


def _rechazar_cierre_713(
    corte_id, obligacion_id, numero_obl, nombre_titular,
    estado_anterior, destino, mensaje, motivo,
):
    """Registra la inconsistencia 713 de un cierre y devuelve el dict del rechazo."""
    _insertar_inconsistencia_713(corte_id, obligacion_id, mensaje)
    return {
        "obligacion_id": obligacion_id,
        "numero_obligacion": numero_obl,
        "nombre_titular": nombre_titular,
        "estado_anterior": estado_anterior,
        "estado_calculado": destino,
        "codigo": "713",
        "motivo": motivo,
    }


def _registrar_pago_mora(corte_id, obligacion_id, fecha_pago, modo_ext, tipo_pago):
    """RF47: registra fecha_pago, modo_extincion y tipo_pago sin cambiar el estado."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET FECHA_PAGO = %s, MODO_EXTINCION = %s, TIPO_PAGO = %s "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            [fecha_pago, modo_ext, tipo_pago, corte_id, obligacion_id],
        )


def _actualizar_revisiones(updates):
    """Batch UPDATE NV_REPORTE_DETALLE con REQUIERE_REVISION y MOTIVO_REVISION."""
    if not updates:
        return
    with connection.cursor() as cursor:
        cursor.executemany(
            "UPDATE NEXOVOLT.NV_REPORTE_DETALLE "
            "SET REQUIERE_REVISION = %s, MOTIVO_REVISION = %s "
            "WHERE CORTE_ID = %s AND OBLIGACION_ID = %s",
            updates,
        )


def _guardar_ciclo(corte_id, fecha_ejecucion, usuario_id, conteos):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_CICLO WHERE CORTE_ID = %s", [corte_id]
        )
        existe = cursor.fetchone()[0] > 0

    if existe:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE NEXOVOLT.NV_CICLO "
                "SET FECHA_EJEC = %s, USUARIO_ID = %s, "
                "PRIMER_REPORTE = %s, CAMBIOS_ESTADO = %s, CIERRES = %s, RECHAZADOS = %s, "
                "CON_PAGOS = %s, A_DUDOSO = %s, A_CASTIGADA = %s, NORMALIZADAS = %s "
                "WHERE CORTE_ID = %s",
                [
                    fecha_ejecucion, usuario_id,
                    conteos["primer_reporte"], conteos["cambios_estado"],
                    conteos["cierres"], conteos["rechazados"],
                    conteos["con_pagos"], conteos["a_dudoso"],
                    conteos["a_castigada"], conteos["normalizadas"],
                    corte_id,
                ],
            )
    else:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_CICLO "
                "(CORTE_ID, FECHA_EJEC, USUARIO_ID, "
                "PRIMER_REPORTE, CAMBIOS_ESTADO, CIERRES, RECHAZADOS, "
                "CON_PAGOS, A_DUDOSO, A_CASTIGADA, NORMALIZADAS) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    corte_id, fecha_ejecucion, usuario_id,
                    conteos["primer_reporte"], conteos["cambios_estado"],
                    conteos["cierres"], conteos["rechazados"],
                    conteos["con_pagos"], conteos["a_dudoso"],
                    conteos["a_castigada"], conteos["normalizadas"],
                ],
            )


def _insertar_transiciones(transiciones):
    if not transiciones:
        return
    sql = (
        "INSERT INTO NEXOVOLT.NV_CICLO_TRANSICION "
        "(CORTE_ID, OBLIGACION_ID, ESTADO_ANTERIOR, ESTADO_NUEVO, "
        "EDAD_ANTERIOR, EDAD_NUEVA, PRIMER_REPORTE, REQUIERE_REVISION, "
        "REGLA_RF, REGLA_TEXTO, REGLA_POR_CONFIRMAR) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    with connection.cursor() as cursor:
        cursor.executemany(sql, transiciones)


def _nombres_usuarios(ids):
    if not ids:
        return {}
    return dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre"))


def _fila_ciclo_a_resumen(row, nombres=None):
    corte_id, fecha_corte, fecha_ejec, usuario_id, primer_rep, cambios, cierres, rechazados = row
    return {
        "corte_id": corte_id,
        "fecha_corte": fecha_corte,
        "fecha_ejecucion": fecha_ejec,
        "ejecutada_por": (nombres or {}).get(usuario_id),
        "primer_reporte": primer_rep or 0,
        "cambios_estado": cambios or 0,
        "cierres": cierres or 0,
        "rechazados": rechazados or 0,
    }


def _fila_ciclo_a_detalle(row, nombres, transiciones, rechazos):
    resumen = _fila_ciclo_a_resumen(row[:8], nombres)
    _, _, _, _, _, _, _, _, con_pagos, a_dudoso, a_castigada, normalizadas = row
    resumen.update({
        "con_pagos": con_pagos or 0,
        "a_dudoso": a_dudoso or 0,
        "a_castigada": a_castigada or 0,
        "normalizadas": normalizadas or 0,
        "transiciones": transiciones,
        "rechazos": rechazos,
    })
    return resumen


def _obtener_ultimo_corte_ciclo():
    """Retorna el CORTE_ID del ciclo más reciente, o None si no hay ninguno."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID FROM NEXOVOLT.NV_CICLO "
            "ORDER BY FECHA_EJEC DESC FETCH FIRST 1 ROW ONLY"
        )
        row = cursor.fetchone()
    return row[0] if row else None


# ── API pública ───────────────────────────────────────────────────────────────

def ejecutar_ciclo(fecha_corte, usuario=None):
    usuario_id = getattr(usuario, "pk", None)
    ejecutada_por = getattr(usuario, "nombre", None) if usuario_id is not None else None
    fecha_ejecucion = ahora_para_bd()

    with transaction.atomic():
        _verificar_fecha_posterior(fecha_corte)
        corte_id = _obtener_corte_borrador(fecha_corte)
        _limpiar_ciclo_anterior(corte_id)
        _incluir_originales_refinanciadas(corte_id, fecha_corte)
        _marcar_reestructuradas(corte_id)

        filas = _cargar_obligaciones_corte(corte_id)
        datos_previos = _cargar_datos_previos(corte_id)
        matriz = _cargar_transiciones_permitidas()
        marcas_castigo = _cargar_marcas_castigo(corte_id)
        refinanciaciones = _cargar_refinanciaciones(fecha_corte)

        transiciones_data = []
        rechazos = []
        filas_insert_trans = []
        updates_revision = []
        n_primer_reporte = 0
        n_cambios_estado = 0
        n_cierres = 0
        n_a_dudoso = 0
        n_a_castigada = 0
        n_con_pagos = 0
        n_normalizadas = 0

        for fila in filas:
            # cols 0-8 base; 9-10 RF12/RF15 (saldo, fecha_pago); 11-13 RF14 (caducado, atrasos, cuotas)
            obligacion_id, estado_tu, valor_mora, edad_mora, nombre_titular, numero_obl, \
                dias_mora, fecha_limite_pago, valor_real_pagado, \
                valor_saldo, fecha_ultimo_pago, *extra = fila

            caducado_flag = extra[0] if len(extra) > 0 else 'N'
            atrasos_permitidos_int = int(extra[1]) if len(extra) > 1 and extra[1] is not None else 0
            cuotas_mora_obl = int(extra[2]) if len(extra) > 2 and extra[2] is not None else 0

            valor_mora_int = int(valor_mora) if valor_mora is not None else None
            dias_mora_int = int(dias_mora) if dias_mora is not None else 0
            valor_pagado_int = int(valor_real_pagado) if valor_real_pagado is not None else 0
            valor_saldo_int = int(valor_saldo) if valor_saldo is not None else 0

            datos = datos_previos.get(obligacion_id, (True, None, None, 0))
            es_primer = datos[0]
            edad_anterior = datos[1]
            estado_anterior = datos[2] if len(datos) > 2 else None
            mora_anterior = datos[3] if len(datos) > 3 else 0

            if es_primer:
                # RF10: primer reporte
                if not _valida_881(estado_tu, valor_mora_int, edad_mora):
                    _insertar_inconsistencia_881(
                        corte_id, obligacion_id,
                        "Estado y comportamiento no permitido en primer reporte",
                    )
                    rechazos.append({
                        "obligacion_id": obligacion_id,
                        "numero_obligacion": numero_obl,
                        "nombre_titular": nombre_titular,
                        "estado_anterior": None,
                        "estado_calculado": estado_tu,
                        "codigo": "881",
                        "motivo": "TransUnion no acepta ese estado en el primer reporte",
                    })
                    continue

                _marcar_primer_reporte(corte_id, obligacion_id)
                n_primer_reporte += 1
                requiere_revision = estado_tu == "01" and (
                    valor_mora_int is None or valor_mora_int == 0
                )
                updates_revision.append((
                    "S" if requiere_revision else "N",
                    "Vigente sin mora en primer reporte; verificar si el crédito está caducado." if requiere_revision else None,
                    corte_id, obligacion_id,
                ))
                filas_insert_trans.append((
                    corte_id, obligacion_id, None, estado_tu,
                    None, edad_mora or "00",
                    "S", "S" if requiere_revision else "N",
                    "RF10", "Entra con su estado y su mora reales", "N",
                ))
                transiciones_data.append({
                    "obligacion_id": obligacion_id,
                    "numero_obligacion": numero_obl,
                    "nombre_titular": nombre_titular,
                    "estado_anterior": None,
                    "estado_nuevo": estado_tu,
                    "edad_anterior": None,
                    "edad_nueva": edad_mora or "00",
                    "primer_reporte": True,
                    "requiere_revision": requiere_revision,
                    "reglas": [
                        {
                            "rf": "RF10",
                            "texto": "Entra con su estado y su mora reales",
                            "por_confirmar": False,
                        }
                    ],
                })

            elif obligacion_id in refinanciaciones and estado_anterior not in (None, "02", "07"):
                # RF18: la original de una refinanciacion se cierra con modo de
                # extincion 16: 07 si estaba en 03/06, 02 en los demas casos. Se
                # valida con la Matriz igual que el cierre por pago total (DF-01).
                destino = "07" if estado_anterior in _ESTADOS_ORIGEN_RECUPERADA else "02"
                con_mora_anterior = mora_anterior > 0
                if _transicion_permitida(
                    matriz, estado_anterior, con_mora_anterior, destino, False
                ):
                    _cerrar_por_refinanciacion(
                        corte_id, obligacion_id, destino, refinanciaciones[obligacion_id]
                    )
                    n_cierres += 1
                    rf_texto = (
                        f"Refinanciación: se cierra como {nombre_estado(destino)}"
                    )
                    filas_insert_trans.append((
                        corte_id, obligacion_id, estado_anterior, destino,
                        edad_mora or "00", "00",
                        "N", "N",
                        "RF18", rf_texto, "N",
                    ))
                    transiciones_data.append({
                        "obligacion_id": obligacion_id,
                        "numero_obligacion": numero_obl,
                        "nombre_titular": nombre_titular,
                        "estado_anterior": estado_anterior,
                        "estado_nuevo": destino,
                        "edad_anterior": edad_mora or "00",
                        "edad_nueva": "00",
                        "primer_reporte": False,
                        "requiere_revision": False,
                        "reglas": [{"rf": "RF18", "texto": rf_texto, "por_confirmar": False}],
                    })
                else:
                    texto_713 = _texto_cambio_no_aceptado(estado_anterior, destino)
                    rechazos.append(_rechazar_cierre_713(
                        corte_id, obligacion_id, numero_obl, nombre_titular,
                        estado_anterior, destino, texto_713, texto_713,
                    ))

            elif valor_saldo_int == 0 and fecha_ultimo_pago is not None:
                # RF12/RF15: cierre por pago total. El destino candidato es 07
                # desde 03/06 (RF15) y 02 en los demás casos (RF12); si la Matriz
                # (Manual v34 p. 40) no permite el origen (con o sin mora del
                # último corte enviado) → destino sin mora, es inconsistencia 713.
                # Sin estado anterior o ya cerrada (02/07): sin transición (RF11).
                if estado_anterior is not None and estado_anterior not in ("02", "07"):
                    destino = "07" if estado_anterior in _ESTADOS_ORIGEN_RECUPERADA else "02"
                    con_mora_anterior = mora_anterior > 0
                    if _transicion_permitida(
                        matriz, estado_anterior, con_mora_anterior, destino, False
                    ):
                        _cerrar_obligacion(
                            corte_id, obligacion_id, destino, fecha_ultimo_pago, "01", "01"
                        )
                        n_cierres += 1
                        if destino == "07":
                            rf_codigo = "RF15"
                            rf_texto = "Pago total: Castigada recuperada"
                        else:
                            rf_codigo = "RF12"
                            rf_texto = "Pago total: Saldada"
                        filas_insert_trans.append((
                            corte_id, obligacion_id, estado_anterior, destino,
                            edad_mora or "00", "00",
                            "N", "N",
                            rf_codigo, rf_texto, "N",
                        ))
                        transiciones_data.append({
                            "obligacion_id": obligacion_id,
                            "numero_obligacion": numero_obl,
                            "nombre_titular": nombre_titular,
                            "estado_anterior": estado_anterior,
                            "estado_nuevo": destino,
                            "edad_anterior": edad_mora or "00",
                            "edad_nueva": "00",
                            "primer_reporte": False,
                            "requiere_revision": False,
                            "reglas": [{"rf": rf_codigo, "texto": rf_texto, "por_confirmar": False}],
                        })
                    else:
                        texto_713 = _texto_cambio_no_aceptado(estado_anterior, destino)
                        rechazos.append(_rechazar_cierre_713(
                            corte_id, obligacion_id, numero_obl, nombre_titular,
                            estado_anterior, destino, texto_713, texto_713,
                        ))

            else:
                # ── RF46: Normalización sin pago total ───────────────────────
                _ESTADOS_MORA = {"03", "06", "10", "11", "12"}
                if (
                    estado_anterior in _ESTADOS_MORA
                    and mora_anterior > 0
                    and (valor_mora_int is None or valor_mora_int == 0)
                    and valor_saldo_int > 0
                ):
                    _actualizar_estado_obligacion(corte_id, obligacion_id, "01")
                    n_normalizadas += 1
                    n_cambios_estado += 1
                    rf46_texto = (
                        "Pagó la mora sin cancelar el saldo: vuelve a Vigente"
                    )
                    old_edad = edad_anterior or "00"
                    new_edad = edad_mora or "00"
                    requiere_revision_rf46 = False

                    # RF47: mora liquidada → reportar modo/tipo siempre; sin fecha queda en revisión
                    _registrar_pago_mora(corte_id, obligacion_id, fecha_ultimo_pago, "01", "01")
                    if fecha_ultimo_pago is not None:
                        requiere_revision_rf47 = False
                        rf47_texto = (
                            "Quedó al día: se reportan fecha de pago, "
                            "modo de extinción y tipo de pago"
                        )
                    else:
                        requiere_revision_rf47 = True
                        rf47_texto = (
                            "Quedó al día sin fecha de pago registrada; "
                            "requiere revisión para completar el reporte"
                        )
                        updates_revision.append((
                            "S",
                            rf47_texto,
                            corte_id, obligacion_id,
                        ))

                    filas_insert_trans.append((
                        corte_id, obligacion_id, estado_anterior, "01",
                        old_edad, new_edad,
                        "N", "S" if requiere_revision_rf47 else "N",
                        "RF46", rf46_texto, "S",
                    ))
                    filas_insert_trans.append((
                        corte_id, obligacion_id, estado_anterior, "01",
                        old_edad, new_edad,
                        "N", "S" if requiere_revision_rf47 else "N",
                        "RF47", rf47_texto, "S",
                    ))
                    transiciones_data.append({
                        "obligacion_id": obligacion_id,
                        "numero_obligacion": numero_obl,
                        "nombre_titular": nombre_titular,
                        "estado_anterior": estado_anterior,
                        "estado_nuevo": "01",
                        "edad_anterior": old_edad,
                        "edad_nueva": new_edad,
                        "primer_reporte": False,
                        "requiere_revision": requiere_revision_rf47,
                        "reglas": [
                            {"rf": "RF46", "texto": rf46_texto, "por_confirmar": True},
                            {"rf": "RF47", "texto": rf47_texto, "por_confirmar": True},
                        ],
                    })
                    continue

                # ── RF45 + RF14: Castigo y Caducado ──────────────────────────
                nuevo_estado = estado_tu
                regla_rf = "RF11"
                regla_texto = None
                regla_por_confirmar = False
                castigo_procesado = False

                # ── RF45: Transición a Castigada ─────────────────────────────
                if obligacion_id in marcas_castigo:
                    if valor_mora_int is not None and valor_mora_int > 0:
                        con_mora_ant = mora_anterior > 0
                        estado_desde = estado_anterior or estado_tu
                        if not _transicion_permitida(
                            matriz, estado_desde, con_mora_ant, '06', True
                        ):
                            _insertar_inconsistencia_713(
                                corte_id, obligacion_id,
                                _texto_cambio_no_aceptado(estado_desde, "06"),
                            )
                            rechazos.append({
                                "obligacion_id": obligacion_id,
                                "numero_obligacion": numero_obl,
                                "nombre_titular": nombre_titular,
                                "estado_anterior": estado_anterior,
                                "estado_calculado": "06",
                                "codigo": "713",
                                "motivo": _texto_cambio_no_aceptado(estado_desde, "06"),
                            })
                            if estado_tu != estado_anterior:
                                _actualizar_estado_obligacion(
                                    corte_id, obligacion_id, estado_anterior
                                )
                            continue
                        else:
                            if nuevo_estado != '06':
                                _actualizar_estado_obligacion(corte_id, obligacion_id, '06')
                                nuevo_estado = '06'
                            n_a_castigada += 1
                            n_cambios_estado += 1
                            castigo_procesado = True
                            regla_rf = "RF45"
                            regla_texto = "CENS la castigó contablemente: Castigada"
                            regla_por_confirmar = False
                    else:
                        # Castigo sin mora: no se puede reportar 06; marcar para revisión
                        updates_revision.append((
                            "S",
                            "Castigo contable sin mora; verificar.",
                            corte_id, obligacion_id,
                        ))
                        filas_insert_trans.append((
                            corte_id, obligacion_id, estado_anterior, nuevo_estado,
                            edad_anterior or "00", edad_mora or "00",
                            "N", "S",
                            "RF45",
                            "Castigo contable sin mora; requiere revisión",
                            "S",
                        ))
                        transiciones_data.append({
                            "obligacion_id": obligacion_id,
                            "numero_obligacion": numero_obl,
                            "nombre_titular": nombre_titular,
                            "estado_anterior": estado_anterior,
                            "estado_nuevo": nuevo_estado,
                            "edad_anterior": edad_anterior or "00",
                            "edad_nueva": edad_mora or "00",
                            "primer_reporte": False,
                            "requiere_revision": True,
                            "reglas": [{
                                "rf": "RF45",
                                "texto": "Castigo contable sin mora; requiere revisión",
                                "por_confirmar": True,
                            }],
                        })
                        continue

                # ── RF14: Transición a Dudoso Recaudo ────────────────────────
                if caducado_flag == 'S' and not castigo_procesado:
                    if valor_mora_int is not None and valor_mora_int > 0:
                        # Crédito caducado con mora: intentar transición a 03
                        con_mora_ant = mora_anterior > 0
                        if not _transicion_permitida(
                            matriz, estado_anterior or estado_tu, con_mora_ant, '03', True
                        ):
                            # 713: Matriz no permite el cambio
                            _insertar_inconsistencia_713(
                                corte_id, obligacion_id,
                                _texto_cambio_no_aceptado(estado_anterior, "03"),
                            )
                            rechazos.append({
                                "obligacion_id": obligacion_id,
                                "numero_obligacion": numero_obl,
                                "nombre_titular": nombre_titular,
                                "estado_anterior": estado_anterior,
                                "estado_calculado": "03",
                                "codigo": "713",
                                "motivo": _texto_cambio_no_aceptado(estado_anterior, "03"),
                            })
                            # Revertir el estado calculado por la extracción
                            if estado_tu == '03':
                                _actualizar_estado_obligacion(corte_id, obligacion_id, estado_anterior)
                            continue
                        else:
                            # Transición permitida → pasar a 03
                            if nuevo_estado != '03':
                                _actualizar_estado_obligacion(corte_id, obligacion_id, '03')
                                nuevo_estado = '03'
                            n_a_dudoso += 1
                            n_cambios_estado += 1
                            regla_rf = "RF14"
                            regla_texto = (
                                f"Crédito caducado en el sistema comercial "
                                f"({cuotas_mora_obl} cuotas en mora)"
                            )
                            regla_por_confirmar = True
                    else:
                        # Caducado sin mora: marcar para revisión (no pasa a 03)
                        updates_revision.append((
                            "S",
                            "Crédito caducado en el sistema comercial sin mora; verificar si debe pasar a Dudoso recaudo.",
                            corte_id, obligacion_id,
                        ))
                        filas_insert_trans.append((
                            corte_id, obligacion_id, estado_anterior, nuevo_estado,
                            edad_anterior or "00", edad_mora or "00",
                            "N", "S",
                            "RF14",
                            "Crédito caducado en el sistema comercial sin mora; requiere revisión",
                            "S",
                        ))
                        transiciones_data.append({
                            "obligacion_id": obligacion_id,
                            "numero_obligacion": numero_obl,
                            "nombre_titular": nombre_titular,
                            "estado_anterior": estado_anterior,
                            "estado_nuevo": nuevo_estado,
                            "edad_anterior": edad_anterior or "00",
                            "edad_nueva": edad_mora or "00",
                            "primer_reporte": False,
                            "requiere_revision": True,
                            "reglas": [{
                                "rf": "RF14",
                                "texto": "Crédito caducado en el sistema comercial sin mora; requiere revisión",
                                "por_confirmar": True,
                            }],
                        })
                        continue

                # ── RF11: evolución mensual de la edad de mora ───────────────
                old_edad = edad_anterior or "00"
                new_edad = edad_mora or "00"
                old_idx = int(old_edad)
                new_idx = int(new_edad)

                requiere_revision = False
                motivo_revision = None

                if new_idx > old_idx + 1:
                    requiere_revision = True
                    motivo_revision = (
                        f"La edad avanzó más de un tramo "
                        f"(de {old_edad} a {new_edad})."
                    )
                elif new_idx < old_idx and valor_pagado_int == 0:
                    requiere_revision = True
                    motivo_revision = (
                        f"La edad bajó de {old_edad} a {new_edad} "
                        f"sin un abono en el periodo."
                    )

                if regla_rf == "RF11":
                    fecha_antigua = (
                        fecha_exigibilidad(fecha_corte, dias_mora_int) if dias_mora_int > 0 else None
                    )
                    fecha_fl = fecha_str(fecha_antigua) if fecha_antigua else "sin fecha"
                    regla_texto = (
                        f"{dias_mora_int} días desde la cuota más antigua "
                        f"sin pagar ({fecha_fl}): edad {old_edad} → {new_edad}"
                    )

                updates_revision.append(
                    ("S" if requiere_revision else "N", motivo_revision, corte_id, obligacion_id)
                )
                filas_insert_trans.append((
                    corte_id, obligacion_id, estado_anterior, nuevo_estado,
                    old_edad, new_edad,
                    "N", "S" if requiere_revision else "N",
                    regla_rf, regla_texto, "S" if regla_por_confirmar else "N",
                ))
                transiciones_data.append({
                    "obligacion_id": obligacion_id,
                    "numero_obligacion": numero_obl,
                    "nombre_titular": nombre_titular,
                    "estado_anterior": estado_anterior,
                    "estado_nuevo": nuevo_estado,
                    "edad_anterior": old_edad,
                    "edad_nueva": new_edad,
                    "primer_reporte": False,
                    "requiere_revision": requiere_revision,
                    "reglas": [{"rf": regla_rf, "texto": regla_texto, "por_confirmar": regla_por_confirmar}],
                })

                # RF17: abono parcial registrado en el SAC para esta obligación
                if valor_pagado_int > 0:
                    n_con_pagos += 1
                    fecha_fl = fecha_str(fecha_limite_pago) if fecha_limite_pago else "sin fecha"
                    rf17_texto = (
                        f"Pago de ${valor_pagado_int:,} aplicado a: "
                        f"cuota {fecha_fl}"
                    )
                    filas_insert_trans.append((
                        corte_id, obligacion_id, estado_anterior, nuevo_estado,
                        old_edad, new_edad,
                        "N", "N",
                        "RF17", rf17_texto, "S",
                    ))
                    transiciones_data[-1]["reglas"].append({
                        "rf": "RF17",
                        "texto": rf17_texto,
                        "por_confirmar": True,
                    })

                # RF47: mora previa liquidada sin cierre (estado distinto de 03/06/10-12)
                if (
                    mora_anterior > 0
                    and (valor_mora_int is None or valor_mora_int == 0)
                    and valor_saldo_int > 0
                ):
                    # Siempre almacena modo/tipo; sin fecha queda en revisión
                    _registrar_pago_mora(corte_id, obligacion_id, fecha_ultimo_pago, "01", "01")
                    if fecha_ultimo_pago is not None:
                        requiere_revision_rf47 = False
                        rf47_texto = (
                            "Quedó al día: se reportan fecha de pago, "
                            "modo de extinción y tipo de pago"
                        )
                    else:
                        requiere_revision_rf47 = True
                        rf47_texto = (
                            "Quedó al día sin fecha de pago registrada; "
                            "requiere revisión para completar el reporte"
                        )
                        updates_revision[-1] = (
                            "S", rf47_texto, corte_id, obligacion_id
                        )

                    filas_insert_trans.append((
                        corte_id, obligacion_id, estado_anterior, nuevo_estado,
                        old_edad, new_edad,
                        "N", "S" if requiere_revision_rf47 else "N",
                        "RF47", rf47_texto, "S",
                    ))
                    transiciones_data[-1]["reglas"].append({
                        "rf": "RF47",
                        "texto": rf47_texto,
                        "por_confirmar": True,
                    })
                    if requiere_revision_rf47:
                        transiciones_data[-1]["requiere_revision"] = True

        _insertar_transiciones(filas_insert_trans)
        _actualizar_revisiones(updates_revision)

        # RF13: alertas de movimiento posterior al cierre
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rd.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR, rd.ESTADO_TU "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "JOIN NEXOVOLT.NV_OBLIGACION o ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
                "WHERE rd.CORTE_ID = %s AND NVL(rd.MOVIMIENTO_POSTERIOR, 'N') = 'S'",
                [corte_id],
            )
            mp_rows = cursor.fetchall()
        for r in mp_rows:
            transiciones_data.append({
                "obligacion_id": r[0],
                "numero_obligacion": r[1],
                "nombre_titular": r[2],
                "estado_anterior": r[3],
                "estado_nuevo": r[3],
                "edad_anterior": "00",
                "edad_nueva": "00",
                "primer_reporte": False,
                "requiere_revision": True,
                "reglas": [{
                    "rf": "RF13",
                    "texto": "Movimiento posterior al cierre: solo puede corregirse por rectificación.",
                    "por_confirmar": False,
                }],
            })

        conteos = {
            "primer_reporte": n_primer_reporte,
            "cambios_estado": n_cambios_estado,
            "cierres": n_cierres,
            "rechazados": len(rechazos),
            "con_pagos": n_con_pagos,
            "a_dudoso": n_a_dudoso,
            "a_castigada": n_a_castigada,
            "normalizadas": n_normalizadas,
        }
        _guardar_ciclo(corte_id, fecha_ejecucion, usuario_id, conteos)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
        )
        fecha_corte_bd = cursor.fetchone()[0]

    # RF24: novedades automáticas para pagos posteriores al corte (MOVIMIENTO_POSTERIOR='S')
    for r in mp_rows:
        try:
            from novedades.servicios import crear_novedad_automatica
            crear_novedad_automatica(r[0], r[1], usuario_id)
        except Exception:
            logger.warning(
                "RF24: no se pudo crear la novedad automática para la obligación %s", r[0]
            )

    with tolerar_fallo_bitacora("ACTUALIZACION_MENSUAL"):
        registrar_bitacora(
            "ACTUALIZACION_MENSUAL", "NV_CICLO", str(corte_id),
            f"Fecha: {fecha_corte}, primeros: {n_primer_reporte}, rechazados: {len(rechazos)}",
            usuario=usuario,
        )

    return {
        "corte_id": corte_id,
        "fecha_corte": fecha_corte_bd if hasattr(fecha_corte_bd, "date") else fecha_corte,
        "fecha_ejecucion": fecha_ejecucion,
        "ejecutada_por": ejecutada_por,
        **conteos,
        "transiciones": transiciones_data,
        "rechazos": rechazos,
    }


def listar_ciclos():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ci.CORTE_ID, c.FECHA_CORTE, CAST(ci.FECHA_EJEC AS TIMESTAMP), ci.USUARIO_ID, "
            "ci.PRIMER_REPORTE, ci.CAMBIOS_ESTADO, ci.CIERRES, ci.RECHAZADOS "
            "FROM NEXOVOLT.NV_CICLO ci "
            "JOIN NEXOVOLT.NV_CORTE c ON ci.CORTE_ID = c.CORTE_ID "
            "ORDER BY ci.FECHA_EJEC DESC"
        )
        rows = cursor.fetchall()
    ids = {r[3] for r in rows if r[3] is not None}
    nombres = _nombres_usuarios(ids)
    return [_fila_ciclo_a_resumen(r, nombres) for r in rows]


def obtener_ciclo(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ci.CORTE_ID, c.FECHA_CORTE, CAST(ci.FECHA_EJEC AS TIMESTAMP), ci.USUARIO_ID, "
            "ci.PRIMER_REPORTE, ci.CAMBIOS_ESTADO, ci.CIERRES, ci.RECHAZADOS, "
            "ci.CON_PAGOS, ci.A_DUDOSO, ci.A_CASTIGADA, ci.NORMALIZADAS "
            "FROM NEXOVOLT.NV_CICLO ci "
            "JOIN NEXOVOLT.NV_CORTE c ON ci.CORTE_ID = c.CORTE_ID "
            "WHERE ci.CORTE_ID = %s",
            [corte_id],
        )
        row = cursor.fetchone()
    if row is None:
        return None

    nombres = _nombres_usuarios({row[3]} if row[3] else set())

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ct.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR, "
            "ct.ESTADO_ANTERIOR, ct.ESTADO_NUEVO, ct.EDAD_ANTERIOR, ct.EDAD_NUEVA, "
            "ct.PRIMER_REPORTE, ct.REQUIERE_REVISION, "
            "ct.REGLA_RF, ct.REGLA_TEXTO, ct.REGLA_POR_CONFIRMAR "
            "FROM NEXOVOLT.NV_CICLO_TRANSICION ct "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON ct.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd "
            "  ON rd.OBLIGACION_ID = ct.OBLIGACION_ID AND rd.CORTE_ID = ct.CORTE_ID "
            "WHERE ct.CORTE_ID = %s "
            "ORDER BY ct.TRANSICION_ID",
            [corte_id],
        )
        trans_rows = cursor.fetchall()

    # Group by OBLIGACION_ID so an obligation with multiple rules (e.g. RF11+RF17)
    # appears as a single transición with a reglas list (RF17 adds a second row).
    grouped: dict = {}
    for r in trans_rows:
        obl_id = r[0]
        if obl_id not in grouped:
            grouped[obl_id] = {
                "obligacion_id": r[0],
                "numero_obligacion": r[1],
                "nombre_titular": r[2],
                "estado_anterior": r[3],
                "estado_nuevo": r[4],
                "edad_anterior": r[5],
                "edad_nueva": r[6],
                "primer_reporte": r[7] == "S",
                "requiere_revision": r[8] == "S",
                "reglas": [],
            }
        if r[9]:
            grouped[obl_id]["reglas"].append({
                "rf": r[9],
                "texto": r[10],
                "por_confirmar": r[11] == "S",
            })
    transiciones = list(grouped.values())

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR, "
            "i.REGLA, i.MENSAJE "
            "FROM NEXOVOLT.NV_INCONSISTENCIA i "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON i.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd "
            "  ON rd.OBLIGACION_ID = i.OBLIGACION_ID AND rd.CORTE_ID = i.CORTE_ID "
            "WHERE i.CORTE_ID = %s AND i.REGLA = 'PRIMER_REPORTE_INVALIDO' "
            "ORDER BY i.OBLIGACION_ID",
            [corte_id],
        )
        rechazo_rows = cursor.fetchall()

    estados_rechazados = {}
    if rechazo_rows:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rd.OBLIGACION_ID, rd.ESTADO_TU "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "WHERE rd.CORTE_ID = %s "
                "AND rd.OBLIGACION_ID IN ("
                + ",".join(["%s"] * len(rechazo_rows))
                + ")",
                [corte_id] + [r[0] for r in rechazo_rows],
            )
            estados_rechazados = dict(cursor.fetchall())

    rechazos = [
        {
            "obligacion_id": r[0],
            "numero_obligacion": r[1],
            "nombre_titular": r[2],
            "estado_anterior": None,
            "estado_calculado": estados_rechazados.get(r[0], ""),
            "codigo": "881",
            "motivo": "TransUnion no acepta ese estado en el primer reporte",
        }
        for r in rechazo_rows
    ]

    return _fila_ciclo_a_detalle(row, nombres, transiciones, rechazos)


# Transiciones posibles por estado para el próximo ciclo (RF → texto → por_confirmar).
# Las reglas que dependen de CENS (C-29, C-53) o de TransUnion tienen por_confirmar=True.
_POSIBLES_TRANSICIONES = {
    "01": [
        {"rf": "RF12", "texto": "Pago total: pasa a Saldada", "por_confirmar": False},
        {"rf": "RF14", "texto": "Crédito caducado con mora: pasa a Dudoso recaudo", "por_confirmar": True},
        {"rf": "RF45", "texto": "Castigo contable: pasa a Castigada", "por_confirmar": True},
        {"rf": "RF47", "texto": "Pago de la mora (sin cierre)", "por_confirmar": True},
    ],
    "08": [
        {"rf": "RF12", "texto": "Pago total: pasa a Saldada", "por_confirmar": False},
        {"rf": "RF14", "texto": "Crédito caducado con mora: pasa a Dudoso recaudo", "por_confirmar": True},
        {"rf": "RF45", "texto": "Castigo contable: pasa a Castigada", "por_confirmar": True},
    ],
    "03": [
        {"rf": "RF15", "texto": "Pago total: pasa a Castigada recuperada", "por_confirmar": False},
        {"rf": "RF46", "texto": "Normalización: pasa a Vigente", "por_confirmar": True},
    ],
    "06": [
        {"rf": "RF15", "texto": "Pago total: pasa a Castigada recuperada", "por_confirmar": False},
        {"rf": "RF46", "texto": "Normalización: pasa a Vigente", "por_confirmar": True},
    ],
}


def obtener_matriz():
    with connection.cursor() as cursor:
        cursor.execute(_SQL_MATRIZ + " ORDER BY 1, 2, 3, 4")
        rows = cursor.fetchall()
    transiciones = [
        {
            "desde": r[0],
            "desde_con_mora": r[1] == "S",
            "hacia": r[2],
            "hacia_con_mora": r[3] == "S",
            "permitida": r[4] == "S",
        }
        for r in rows
    ]
    return {
        "tipo_cartera": 2,
        "estados": ["01", "02", "04", "08", "06", "07", "03", "10", "11", "12"],
        "transiciones": transiciones,
    }


def listar_obligaciones(
    limite, desplazamiento,
    estado_tu=None, eliminada=False, cuotas_mora_min=None, q=None, abierta=False, corte_id=None,
):
    """`q` busca por número, titular o últimos dígitos de la identificación (RF32).

    `corte_id` (RF33) lee las filas de ese corte en vez del último ciclo. `eliminada=None` no
    filtra por eliminación.
    """
    if estado_tu is not None and estado_tu not in _ESTADOS_VALIDOS:
        raise ValueError(f"Estado no válido: {estado_tu}")

    ultimo_corte = corte_id if corte_id is not None else _obtener_ultimo_corte_ciclo()
    if ultimo_corte is None:
        return {"total": 0, "resultados": []}

    where = "WHERE rd.CORTE_ID = %s"
    params = [ultimo_corte]

    # RF50: filtrar por estado de eliminación; ?abierta=true lo sobreescribe (RF18)
    if abierta:
        where += " AND rd.ESTADO_TU NOT IN ('02', '07') AND NVL(o.ELIMINADA, 'N') = 'N'"
    elif eliminada is not None:
        where += " AND NVL(o.ELIMINADA, 'N') = %s"
        params.append("S" if eliminada else "N")

    if estado_tu is not None:
        params.append(estado_tu)
        where += " AND rd.ESTADO_TU = %s"
    if cuotas_mora_min is not None:
        params.append(cuotas_mora_min)
        where += " AND rd.CUOTAS_MORA >= %s"
    if q is not None:
        params.extend([q, q])
        condicion = (
            "o.NUMERO_OBLIGACION_TU LIKE '%%' || %s || '%%'"
            " OR UPPER(rd.NOMBRE_TITULAR) LIKE '%%' || UPPER(%s) || '%%'"
        )
        # RF32 (0.11): con solo dígitos, también los últimos de la identificación. Se compara con el
        # número real y la respuesta sigue enmascarada; la cédula completa nunca va en la URL.
        if q.isdigit():
            params.append(q)
            condicion += " OR rd.NUMERO_IDENTIFICACION LIKE '%%' || %s"
        where += f" AND ({condicion})"

    base = (
        "FROM NEXOVOLT.NV_OBLIGACION o "
        "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
        + where
    )

    with connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) " + base, params)
        total = cursor.fetchone()[0]

        cursor.execute(
            "SELECT o.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, "
            "rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION, "
            "rd.ESTADO_TU, rd.EDAD_MORA, rd.DIAS_MORA, rd.CUOTAS_MORA, "
            "rd.VALOR_MORA, rd.VALOR_SALDO, "
            "CASE WHEN rd.ESTADO_TU IN ('02', '07') THEN 'S' ELSE 'N' END, "
            "rd.PRIMER_REPORTE, NVL(rd.REQUIERE_REVISION, 'N'), "
            "NVL(rd.CADUCADO, 'N'), NVL(o.ELIMINADA, 'N'), "
            "(SELECT CASE WHEN COUNT(*) > 0 THEN 'S' ELSE 'N' END "
            " FROM NEXOVOLT.NV_RECLAMO r "
            " WHERE r.OBLIGACION_ID = o.OBLIGACION_ID AND r.ESTADO = 'EN_RECLAMO') "
            + base +
            " ORDER BY o.NUMERO_OBLIGACION_TU "
            "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY",
            params + [desplazamiento, limite],
        )
        filas = cursor.fetchall()

    resultados = [
        {
            "obligacion_id": r[0],
            "numero_obligacion": r[1],
            "nombre_titular": r[2],
            "numero_identificacion": enmascarar_identificacion(r[3]),
            "estado_tu": r[4],
            "edad_mora": r[5] or "00",
            "dias_mora": int(r[6]) if r[6] is not None else 0,
            "cuotas_mora": int(r[7]) if r[7] is not None else 0,
            "valor_mora": int(r[8]) if r[8] is not None else 0,
            "valor_saldo": int(r[9]) if r[9] is not None else 0,
            "cerrada": r[10] == "S",
            "primer_reporte": r[11] == "S",
            "caducado": r[13] == "S",
            "en_reclamo": r[15] == "S",
            "eliminada": r[14] == "S",
            "requiere_revision": r[12] == "S",
        }
        for r in filas
    ]
    return {"total": total, "resultados": resultados}


# ── RF32: archivos en que se incluyó una obligación ─────────────────────────

def _numeros_en_archivo(contenido):
    """Números de obligación de los registros tipo 2 de un archivo plano (bytes en cp1252)."""
    campo = next(c for c in archivo_plano.REGISTRO_2 if c[1] == "numero_obligacion")
    inicio, longitud = campo[2] - 1, campo[3]
    texto = bytes(contenido or b"").decode(archivo_plano.CODIFICACION)
    return {
        linea[inicio:inicio + longitud].strip()
        for linea in texto.splitlines()
        if linea.startswith("2")
    }


def reportes_de_obligacion(obligacion_id):
    """ReporteDeObligacion del contrato: archivos en que se incluyó la obligación.

    Si el archivo tiene copia de respaldo (RF34), se mira si el número de la obligación está en sus
    registros tipo 2: una obligación retenida por aviso previo o revisión jurídica estaba en el corte,
    pero no en el archivo (OBS-E-14). Los archivos anteriores a RF34 no tienen copia y se siguen
    tomando por el corte.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NUMERO_OBLIGACION_TU FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID = %s",
            [obligacion_id],
        )
        obligacion = cursor.fetchone()
        if obligacion is None:
            raise ObligacionNoEncontrada()
        cursor.execute(
            "SELECT a.ARCHIVO_ID, c.FECHA_CORTE, a.NOMBRE, a.FECHA_GENERACION, "
            "NVL(a.APTO_ENVIO, 'N'), NVL(a.ENVIADO, 'N'), c.ESTADO, r.CONTENIDO "
            "FROM NEXOVOLT.NV_ARCHIVO a "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = a.CORTE_ID "
            "LEFT JOIN (SELECT ARCHIVO_ID, CONTENIDO, ROW_NUMBER() OVER "
            "(PARTITION BY ARCHIVO_ID ORDER BY RESPALDO_ID DESC) rn "
            "FROM NEXOVOLT.NV_RESPALDO_ARCHIVO) r ON r.ARCHIVO_ID = a.ARCHIVO_ID AND r.rn = 1 "
            "WHERE EXISTS (SELECT 1 FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "WHERE rd.CORTE_ID = a.CORTE_ID AND rd.OBLIGACION_ID = %s) "
            "ORDER BY a.FECHA_GENERACION DESC, a.ARCHIVO_ID DESC",
            [obligacion_id],
        )
        filas = []
        for fila in cursor.fetchall():
            contenido = fila[7]
            if hasattr(contenido, "read"):
                contenido = contenido.read()
            filas.append((*fila[:7], contenido))
    numero = str(obligacion[0] or "").strip()
    return [
        {
            "archivo_id": int(f[0]),
            "fecha_corte": fecha_str(f[1]),
            "nombre": f[2],
            "fecha_generacion": timestamp_str(f[3]),
            "apto_envio": f[4] == "S",
            "enviado": f[5] == "S",
            "estado_corte": f[6],
        }
        for f in filas
        if f[7] is None or numero in _numeros_en_archivo(f[7])
    ]


def obtener_obligacion(obligacion_id):
    ultimo_corte = _obtener_ultimo_corte_ciclo()
    if ultimo_corte is None:
        raise ObligacionNoEncontrada()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, "
            "rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION, "
            "rd.ESTADO_TU, rd.EDAD_MORA, rd.DIAS_MORA, rd.CUOTAS_MORA, "
            "rd.VALOR_MORA, rd.VALOR_SALDO, "
            "CASE WHEN rd.ESTADO_TU IN ('02', '07') THEN 'S' ELSE 'N' END, "
            "rd.PRIMER_REPORTE, NVL(rd.REQUIERE_REVISION, 'N'), "
            "rd.MOTIVO_REVISION, "
            "rd.FECHA_INICIO, rd.VALOR_INICIAL, rd.VALOR_CUOTA, rd.FECHA_LIMITE_PAGO, "
            "rd.FECHA_PAGO, rd.MODO_EXTINCION, rd.TIPO_PAGO, "
            "NVL(rd.MOVIMIENTO_POSTERIOR, 'N'), c.FECHA_CORTE, "
            "NVL(rd.CADUCADO, 'N'), rd.ATRASOS_PERMITIDOS, "
            "NVL(rd.VALOR_REAL_PAGADO, 0), NVL(o.ELIMINADA, 'N'), "
            "(SELECT CASE WHEN COUNT(*) > 0 THEN 'S' ELSE 'N' END "
            " FROM NEXOVOLT.NV_RECLAMO r "
            " WHERE r.OBLIGACION_ID = o.OBLIGACION_ID AND r.ESTADO = 'EN_RECLAMO'), "
            "cc.CODIGO_CONCEPTO, cr.DESCRIPCION "
            "FROM NEXOVOLT.NV_OBLIGACION o "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = rd.CORTE_ID "
            # RF52: concepto de la cuota. Sale de los créditos reportables de la financiación
            # (cliente + proceso); si hay varios, el de menor código.
            "LEFT JOIN (SELECT vc.CLIENTE_ID, vc.NUMERO_PROCESO, MIN(vc.CODIGO_CONCEPTO) CODIGO_CONCEPTO "
            " FROM NEXOVOLT.V_CREDITO_REPORTABLE vc GROUP BY vc.CLIENTE_ID, vc.NUMERO_PROCESO) cc "
            "ON cc.CLIENTE_ID = o.CLIENTE_ID AND cc.NUMERO_PROCESO = o.NUMERO_PROCESO "
            "LEFT JOIN NEXOVOLT.NV_CONCEPTO_REPORTABLE cr ON cr.CODIGO_CONCEPTO = cc.CODIGO_CONCEPTO "
            "WHERE rd.OBLIGACION_ID = %s AND rd.CORTE_ID = %s",
            [obligacion_id, ultimo_corte],
        )
        row = cursor.fetchone()

    if row is None:
        raise ObligacionNoEncontrada()

    # RF17: cuotas vencidas sin pagar (per-cuota detail from V_MORA_OBLIGACION)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT vmo.FECHA_VENCIMIENTO, vmo.PENDIENTE, vmo.DIAS "
            "FROM NEXOVOLT.V_MORA_OBLIGACION vmo "
            "JOIN NEXOVOLT.NV_OBLIGACION o "
            "  ON vmo.CLIENTE_ID = o.CLIENTE_ID AND vmo.NUMERO_PROCESO = o.NUMERO_PROCESO "
            "WHERE o.OBLIGACION_ID = %s AND vmo.PENDIENTE > 0 "
            "ORDER BY vmo.FECHA_VENCIMIENTO",
            [obligacion_id],
        )
        cuotas_rows = cursor.fetchall()

    # RF18: ¿es esta obligación la NUEVA de una refinanciación? → reestructuracion
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT r.OBLIGACION_ORIGEN_ID, o_orig.NUMERO_OBLIGACION_TU, "
            "r.NATURALEZA, nat.DESCRIPCION, NVL(nat.CONFIRMADO, 'N'), "
            "(SELECT COUNT(*) FROM NEXOVOLT.NV_REFINANCIACION r_cnt "
            " START WITH r_cnt.OBLIGACION_NUEVA_ID = r.OBLIGACION_NUEVA_ID "
            " CONNECT BY r_cnt.OBLIGACION_NUEVA_ID = PRIOR r_cnt.OBLIGACION_ORIGEN_ID) "
            "FROM NEXOVOLT.NV_REFINANCIACION r "
            "JOIN NEXOVOLT.NV_OBLIGACION o_orig ON o_orig.OBLIGACION_ID = r.OBLIGACION_ORIGEN_ID "
            "LEFT JOIN NEXOVOLT.NV_NATURALEZA_REESTR nat ON nat.CODIGO = r.NATURALEZA "
            "WHERE r.OBLIGACION_NUEVA_ID = %s",
            [obligacion_id],
        )
        refi_nueva_row = cursor.fetchone()

    # RF18: ¿fue esta obligación la ORIGEN de una refinanciación? → refinanciada_en
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT r.OBLIGACION_NUEVA_ID, o_nueva.NUMERO_OBLIGACION_TU "
            "FROM NEXOVOLT.NV_REFINANCIACION r "
            "JOIN NEXOVOLT.NV_OBLIGACION o_nueva ON o_nueva.OBLIGACION_ID = r.OBLIGACION_NUEVA_ID "
            "WHERE r.OBLIGACION_ORIGEN_ID = %s",
            [obligacion_id],
        )
        refi_origen_row = cursor.fetchone()

    reestructuracion = None
    if refi_nueva_row is not None:
        reestructuracion = {
            "numero_reestructuraciones": int(refi_nueva_row[5]) if refi_nueva_row[5] is not None else 1,
            "naturaleza": {
                "codigo": refi_nueva_row[2],
                "descripcion": refi_nueva_row[3],
                "confirmado": refi_nueva_row[4] == "S",
            },
            "obligacion_anterior": {
                "obligacion_id": refi_nueva_row[0],
                "numero_obligacion": refi_nueva_row[1],
            },
        }

    refinanciada_en = None
    if refi_origen_row is not None:
        refinanciada_en = {
            "obligacion_id": refi_origen_row[0],
            "numero_obligacion": refi_origen_row[1],
        }

    dias_mora = int(row[6]) if row[6] is not None else 0
    edad_mora = row[5] or "00"
    anios_mora = dias_mora // 365 if edad_mora == "14" else None
    estado_tu = row[4]
    fecha_pago_bd = row[18]
    modo_ext_code = row[19]
    tipo_pago_code = row[20]
    movimiento_posterior = row[21]
    fecha_corte_bd = row[22]
    caducado = row[23] == "S"
    # None si el SAC no lo tiene: «Caduca a las 0 cuotas» no sería cierto (contrato 0.9.6).
    atrasos_permitidos = int(row[24]) if row[24] is not None else None
    concepto_codigo, concepto_descripcion = row[28], row[29]

    cuotas_vencidas = [
        {
            "fecha_vencimiento": fecha_str(cv[0]),
            "valor_pendiente": int(cv[1]) if cv[1] is not None else 0,
            "dias": int(cv[2]) if cv[2] is not None else 0,
        }
        for cv in cuotas_rows
    ]

    valor_real_pagado = int(row[25]) if row[25] is not None else 0
    pagos = []
    if valor_real_pagado > 0 and fecha_corte_bd is not None:
        oldest_venc = cuotas_rows[0][0] if cuotas_rows else None
        if oldest_venc:
            aplicado_a = f"Cuota del {fecha_str(oldest_venc)}"
        else:
            aplicado_a = "Sin cuota asignada"
        pagos = [{
            "fecha_corte": fecha_str(fecha_corte_bd),
            "valor": valor_real_pagado,
            "aplicado_a": aplicado_a,
            "nota": None,
        }]

    if estado_tu in ("02", "07") and fecha_corte_bd is not None:
        cierre = {
            "fecha_corte": fecha_str(fecha_corte_bd),
            "fecha_pago": fecha_str(fecha_pago_bd) if fecha_pago_bd else None,
            "modo_extincion": {
                "codigo": modo_ext_code,
                "descripcion": _MODOS_EXTINCION.get(modo_ext_code, modo_ext_code),
            } if modo_ext_code else None,
            "tipo_pago": {
                "codigo": tipo_pago_code,
                "descripcion": _TIPOS_PAGO.get(tipo_pago_code, tipo_pago_code),
            } if tipo_pago_code else None,
        }
    else:
        cierre = None

    return {
        "obligacion_id": row[0],
        "numero_obligacion": row[1],
        "nombre_titular": row[2],
        "numero_identificacion": enmascarar_identificacion(row[3]),
        "estado_tu": estado_tu,
        "edad_mora": edad_mora,
        "dias_mora": dias_mora,
        "cuotas_mora": int(row[7]) if row[7] is not None else 0,
        "valor_mora": int(row[8]) if row[8] is not None else 0,
        "valor_saldo": int(row[9]) if row[9] is not None else 0,
        "cerrada": row[10] == "S",
        "primer_reporte": row[11] == "S",
        "caducado": caducado,
        "en_reclamo": row[27] == "S",
        "eliminada": row[26] == "S",
        "requiere_revision": row[12] == "S",
        "motivo_revision": row[13],
        "anios_mora": anios_mora,
        "concepto": {
            "codigo": int(concepto_codigo),
            "descripcion": concepto_descripcion or "",
        } if concepto_codigo is not None else None,
        "fecha_ingreso": fecha_str(row[14]),
        "valor_inicial": int(row[15]) if row[15] is not None else None,
        "valor_cuota": int(row[16]) if row[16] is not None else 0,
        "valor_cuota_antes_cierre": None,
        "fecha_exigibilidad": fecha_str(
            fecha_exigibilidad(fecha_corte_bd, row[6])
            if (row[8] is not None and int(row[8]) > 0 and edad_mora != "00"
                and fecha_corte_bd is not None)
            else None
        ),
        "atrasos_permitidos": atrasos_permitidos,
        "cuotas_atrasadas": int(row[7]) if row[7] is not None else 0,
        "cierre": cierre,
        "pago_mora": {
            "fecha_pago": fecha_str(fecha_pago_bd) if fecha_pago_bd else None,
            "modo_extincion": {
                "codigo": modo_ext_code,
                "descripcion": _MODOS_EXTINCION.get(modo_ext_code, modo_ext_code),
            } if modo_ext_code else None,
            "tipo_pago": {
                "codigo": tipo_pago_code,
                "descripcion": _TIPOS_PAGO.get(tipo_pago_code, tipo_pago_code),
            } if tipo_pago_code else None,
            "valor_real_pagado": int(row[25]) if row[25] is not None else 0,
        } if estado_tu not in ("02", "07") and modo_ext_code is not None else None,
        "reestructuracion": reestructuracion,
        "refinanciada_en": refinanciada_en,
        "movimiento_posterior_cierre": movimiento_posterior == "S",
        "cuotas_vencidas": cuotas_vencidas,
        "pagos": pagos,
        "posibles_transiciones": _POSIBLES_TRANSICIONES.get(estado_tu, []),
        # RF52: alerta informativa del Manual (p. 18), no bloquea.
        "advertencias": [{
            "regla": "SALDO_MAYOR_VALOR_INICIAL",
            "mensaje": "El saldo es mayor que el valor inicial de la obligación.",
        }] if row[15] is not None and row[9] is not None and row[9] > row[15] else [],
    }


_ESTADOS_CERRADOS = {"02", "07"}


def _contar_en_reclamo():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_RECLAMO WHERE ESTADO = 'EN_RECLAMO'"
        )
        return cursor.fetchone()[0]


def _contar_novedades_pendientes():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_NOVEDAD WHERE ESTADO = 'PENDIENTE'"
        )
        return cursor.fetchone()[0]


def _proximo_corte():
    with connection.cursor() as cursor:
        cursor.execute(
            "WITH ultimo AS ("
            "SELECT MAX(FECHA_CORTE) AS FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
            "WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS')"
            ") SELECT CASE "
            "WHEN FECHA_CORTE IS NULL OR FECHA_CORTE < LAST_DAY(SYSDATE) "
            "THEN LAST_DAY(SYSDATE) "
            "ELSE LAST_DAY(ADD_MONTHS(FECHA_CORTE, 1)) END FROM ultimo"
        )
        fila = cursor.fetchone()
    return fecha_str(fila[0]) if fila and fila[0] else None


def obtener_panel_resumen():
    from cartera.servicios import listar_archivos
    from parametros.servicios import datos_entidad

    ultimo_corte = _obtener_ultimo_corte_ciclo()
    en_reclamo = _contar_en_reclamo()
    novedades_pendientes = _contar_novedades_pendientes()
    entidad_con_marcador = datos_entidad()["con_marcador"]

    if ultimo_corte is None:
        return {
            "fecha_ultimo_ciclo": None,
            "total_obligaciones": 0,
            "distribucion": [],
            "ultimo_archivo": None,
            "en_reclamo": en_reclamo,
            "novedades_pendientes": novedades_pendientes,
            "con_dos_o_mas_cuotas": 0,
            "entidad_con_marcador": entidad_con_marcador,
            "avisos_pendientes": 0,
            "proximo_corte": _proximo_corte(),
            "deudores_alto_riesgo": 0,
            "revision_juridica_pendiente": 0,
        }

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s",
            [ultimo_corte],
        )
        row = cursor.fetchone()
    fecha_ultimo_ciclo = fecha_str(row[0]) if row else None

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.ESTADO_TU, COUNT(*) "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "WHERE rd.CORTE_ID = %s "
            "GROUP BY rd.ESTADO_TU ORDER BY rd.ESTADO_TU",
            [ultimo_corte],
        )
        estados = cursor.fetchall()
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE "
            "WHERE CORTE_ID = %s AND NVL(CUOTAS_MORA, 0) >= 2 "
            "AND ESTADO_TU NOT IN ('02', '07')",
            [ultimo_corte],
        )
        con_dos_o_mas_cuotas = cursor.fetchone()[0] or 0

    from ciclo.cumplimiento import cumplimiento_corte

    filas_cumplimiento = cumplimiento_corte(ultimo_corte)
    avisos_pendientes = sum(
        1 for obligacion in filas_cumplimiento
        if obligacion["en_mora"]
        and not obligacion["reportada_en_negativo"]
        and obligacion["situacion_aviso"] != "A_TIEMPO"
    )
    revision_juridica_pendiente = sum(
        1 for obligacion in filas_cumplimiento
        if obligacion["retencion"] == "REVISION_JURIDICA"
    )
    from ciclo.score_servicios import obtener_score_cartera

    deudores_alto_riesgo = obtener_score_cartera(nivel="ALTO")["total"]

    archivos = listar_archivos()
    ultimo_archivo = archivos[0] if archivos else None

    return {
        "fecha_ultimo_ciclo": fecha_ultimo_ciclo,
        "total_obligaciones": sum(cantidad for _, cantidad in estados),
        "distribucion": [
            {"estado_tu": estado, "cantidad": cantidad}
            for estado, cantidad in estados
        ],
        "ultimo_archivo": ultimo_archivo,
        "en_reclamo": en_reclamo,
        "novedades_pendientes": novedades_pendientes,
        "con_dos_o_mas_cuotas": con_dos_o_mas_cuotas,
        "entidad_con_marcador": entidad_con_marcador,
        "avisos_pendientes": avisos_pendientes,
        "proximo_corte": _proximo_corte(),
        "deudores_alto_riesgo": deudores_alto_riesgo,
        "revision_juridica_pendiente": revision_juridica_pendiente,
    }


_CONDICIONES_RANGO_MORA = {
    "todas": None,
    "al_dia": "NVL(rd.VALOR_MORA, 0) <= 0",
    "1-29": "NVL(rd.DIAS_MORA, 0) BETWEEN 1 AND 29",
    "30-89": "NVL(rd.DIAS_MORA, 0) BETWEEN 30 AND 89",
    "90-179": "NVL(rd.DIAS_MORA, 0) BETWEEN 90 AND 179",
    "180-359": "NVL(rd.DIAS_MORA, 0) BETWEEN 180 AND 359",
    "360+": "NVL(rd.DIAS_MORA, 0) >= 360",
}
_TRAMOS_EDAD_MORA = ("AL_DIA", "00", "01", "02", "03", "04-05", "06-11", "12-13", "14")
_ESTADOS_CORTES_ENVIADOS = "('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS')"


def _meses_antes(fecha, meses):
    indice = fecha.year * 12 + fecha.month - 1 - meses
    return date(indice // 12, indice % 12 + 1, 1)


def _condicion_rango_mora(rango):
    if rango not in _CONDICIONES_RANGO_MORA:
        raise ValueError(f"Rango de mora no válido: {rango}")
    return _CONDICIONES_RANGO_MORA[rango] or "1 = 1"


def _expresion_tramo_edad_mora():
    edad = "NVL(rd.EDAD_MORA, '00')"
    return (
        "CASE WHEN NVL(rd.VALOR_MORA, 0) <= 0 THEN 'AL_DIA' "
        f"WHEN {edad} IN ('04', '05') THEN '04-05' "
        f"WHEN {edad} BETWEEN '06' AND '11' THEN '06-11' "
        f"WHEN {edad} IN ('12', '13') THEN '12-13' "
        f"ELSE {edad} END"
    )


def _entero(valor):
    return int(valor or 0)


def obtener_dashboard(desde=None, hasta=None, rango_mora="todas", orden="monto"):
    """Calcula el dashboard contractual sobre cortes enviados y detalle Oracle."""
    hasta = hasta or timezone.localdate()
    desde = desde or _meses_antes(hasta, 5)
    if desde > hasta:
        raise ValueError("desde debe ser igual o anterior a hasta.")

    condicion = _condicion_rango_mora(rango_mora)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.CORTE_ID, c.FECHA_CORTE FROM NEXOVOLT.NV_CORTE c "
            f"WHERE c.ESTADO IN {_ESTADOS_CORTES_ENVIADOS} "
            "AND c.FECHA_CORTE BETWEEN %s AND %s "
            "ORDER BY c.FECHA_CORTE, c.CORTE_ID",
            [desde, hasta],
        )
        filas_cortes = cursor.fetchall()

    cortes = [
        {"corte_id": int(corte_id), "fecha_corte": fecha_str(fecha)}
        for corte_id, fecha in filas_cortes
    ]
    corte_actual = filas_cortes[-1] if filas_cortes else None
    fecha_corte = fecha_str(corte_actual[1]) if corte_actual else None
    indicadores = {
        "obligaciones": 0,
        "saldo": 0,
        "valor_mora": 0,
        "porcentaje_mora": 0.0,
    }
    por_estado = []
    por_edad_mora = [
        {"tramo": tramo, "cantidad": 0, "valor_mora": 0}
        for tramo in _TRAMOS_EDAD_MORA
    ]
    ranking = []

    if corte_actual is not None:
        corte_id = corte_actual[0]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*), SUM(NVL(rd.VALOR_SALDO, 0)), "
                "SUM(NVL(rd.VALOR_MORA, 0)) "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "WHERE rd.CORTE_ID = %s AND " + condicion,
                [corte_id],
            )
            total, saldo, valor_mora = cursor.fetchone()
        saldo = _entero(saldo)
        valor_mora = _entero(valor_mora)
        porcentaje = (
            (Decimal(valor_mora) * 100 / saldo).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            if saldo
            else Decimal("0.0")
        )
        indicadores = {
            "obligaciones": _entero(total),
            "saldo": saldo,
            "valor_mora": valor_mora,
            "porcentaje_mora": float(porcentaje),
        }

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rd.ESTADO_TU, COUNT(*), SUM(NVL(rd.VALOR_SALDO, 0)) "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "WHERE rd.CORTE_ID = %s AND " + condicion +
                " GROUP BY rd.ESTADO_TU ORDER BY rd.ESTADO_TU",
                [corte_id],
            )
            estados = cursor.fetchall()
        por_estado = [
            {
                "estado": estado,
                "label": nombre_estado(estado),
                "cantidad": _entero(cantidad),
                "monto_total": _entero(monto),
            }
            for estado, cantidad, monto in estados
        ]

        expresion_tramo = _expresion_tramo_edad_mora()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT " + expresion_tramo + ", COUNT(*), SUM(NVL(rd.VALOR_MORA, 0)) "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "WHERE rd.CORTE_ID = %s AND " + condicion +
                " GROUP BY " + expresion_tramo + " ORDER BY 1",
                [corte_id],
            )
            agregados_tramos = {
                tramo: (_entero(cantidad), _entero(mora))
                for tramo, cantidad, mora in cursor.fetchall()
            }
        por_edad_mora = [
            {
                "tramo": tramo,
                "cantidad": agregados_tramos.get(tramo, (0, 0))[0],
                "valor_mora": agregados_tramos.get(tramo, (0, 0))[1],
            }
            for tramo in _TRAMOS_EDAD_MORA
        ]

        orden_sql = (
            "SUM(NVL(rd.VALOR_MORA, 0)) DESC"
            if orden == "monto"
            else "MAX(NVL(rd.DIAS_MORA, 0)) DESC"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION, COUNT(*), "
                "SUM(NVL(rd.VALOR_SALDO, 0)), SUM(NVL(rd.VALOR_MORA, 0)), "
                "MAX(NVL(rd.DIAS_MORA, 0)) "
                "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
                "WHERE rd.CORTE_ID = %s AND " + condicion +
                " GROUP BY rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION "
                "ORDER BY " + orden_sql + ", rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION "
                "FETCH FIRST 8 ROWS ONLY",
                [corte_id],
            )
            filas_ranking = cursor.fetchall()
        ranking = [
            {
                "nombre_deudor": nombre,
                "numero_identificacion": enmascarar_identificacion(identificacion),
                "obligaciones": _entero(cantidad),
                "saldo": _entero(saldo_deudor),
                "valor_mora": _entero(mora),
                "dias_mora": _entero(dias),
            }
            for nombre, identificacion, cantidad, saldo_deudor, mora, dias in filas_ranking
        ]

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT TO_CHAR(c.FECHA_CORTE, 'YYYY-MM-DD'), "
            "SUM(CASE WHEN NVL(rd.VALOR_MORA, 0) > 0 "
            "THEN NVL(rd.VALOR_MORA, 0) ELSE 0 END), "
            "SUM(NVL(rd.VALOR_SALDO, 0)), COUNT(rd.OBLIGACION_ID) "
            "FROM NEXOVOLT.NV_CORTE c "
            "LEFT JOIN NEXOVOLT.NV_REPORTE_DETALLE rd "
            "ON rd.CORTE_ID = c.CORTE_ID AND " + condicion + " "
            f"WHERE c.ESTADO IN {_ESTADOS_CORTES_ENVIADOS} "
            "AND c.FECHA_CORTE BETWEEN %s AND %s "
            "GROUP BY c.CORTE_ID, c.FECHA_CORTE "
            "ORDER BY c.FECHA_CORTE, c.CORTE_ID",
            [desde, hasta],
        )
        evolucion = [
            {
                "fecha_corte": fecha,
                "valor_mora": _entero(mora),
                "saldo": _entero(saldo),
                "obligaciones": _entero(cantidad),
            }
            for fecha, mora, saldo, cantidad in cursor.fetchall()
        ]

    return {
        "fecha_corte": fecha_corte,
        "cortes": cortes,
        "desde": fecha_str(desde),
        "hasta": fecha_str(hasta),
        "rango_mora": rango_mora,
        "orden": orden,
        "indicadores": indicadores,
        "por_estado": por_estado,
        "por_edad_mora": por_edad_mora,
        "evolucion": evolucion,
        "ranking": ranking,
    }


def obtener_resumen_obligaciones():
    """Resumen de la cartera por estado y por cuotas en mora (RF19)."""
    ultimo_corte = _obtener_ultimo_corte_ciclo()
    if ultimo_corte is None:
        return {
            "fecha_ultimo_ciclo": None,
            "total": 0,
            "abiertas": 0,
            "por_estado": [],
            "eliminadas": 0,
            "por_cuotas_mora": {"al_dia": 0, "una": 0, "dos_a_tres": 0, "cuatro_o_mas": 0},
            "financiaciones_nuevas": [],
        }

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s",
            [ultimo_corte],
        )
        row = cursor.fetchone()
    fecha_ultimo_ciclo = fecha_str(row[0]) if row else None

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.ESTADO_TU, COUNT(*) "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "WHERE rd.CORTE_ID = %s "
            "GROUP BY rd.ESTADO_TU "
            "ORDER BY rd.ESTADO_TU",
            [ultimo_corte],
        )
        estado_rows = cursor.fetchall()

    total = sum(r[1] for r in estado_rows)
    abiertas = sum(r[1] for r in estado_rows if r[0] not in _ESTADOS_CERRADOS)
    por_estado = [{"estado_tu": r[0], "cantidad": r[1]} for r in estado_rows]

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT "
            "SUM(CASE WHEN NVL(rd.CUOTAS_MORA, 0) = 0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN NVL(rd.CUOTAS_MORA, 0) = 1 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN NVL(rd.CUOTAS_MORA, 0) BETWEEN 2 AND 3 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN NVL(rd.CUOTAS_MORA, 0) >= 4 THEN 1 ELSE 0 END) "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "WHERE rd.CORTE_ID = %s "
            "AND rd.ESTADO_TU NOT IN ('02', '07')",
            [ultimo_corte],
        )
        mora_row = cursor.fetchone()

    por_cuotas_mora = {
        "al_dia": int(mora_row[0]) if mora_row[0] is not None else 0,
        "una": int(mora_row[1]) if mora_row[1] is not None else 0,
        "dos_a_tres": int(mora_row[2]) if mora_row[2] is not None else 0,
        "cuatro_o_mas": int(mora_row[3]) if mora_row[3] is not None else 0,
    }

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_OBLIGACION WHERE NVL(ELIMINADA, 'N') = 'S'"
        )
        n_eliminadas = cursor.fetchone()[0]

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = rd.CORTE_ID "
            "LEFT JOIN NEXOVOLT.V_ULTIMO_REPORTE vu ON vu.OBLIGACION_ID = rd.OBLIGACION_ID "
            "WHERE c.ESTADO = 'BORRADOR' AND vu.OBLIGACION_ID IS NULL "
            "ORDER BY o.NUMERO_OBLIGACION_TU",
        )
        fin_rows = cursor.fetchall()

    financiaciones_nuevas = [
        {"numero_obligacion": r[0], "nombre_titular": r[1]}
        for r in fin_rows
    ]

    return {
        "fecha_ultimo_ciclo": fecha_ultimo_ciclo,
        "total": total,
        "abiertas": abiertas,
        "por_estado": por_estado,
        "eliminadas": n_eliminadas,
        "por_cuotas_mora": por_cuotas_mora,
        "financiaciones_nuevas": financiaciones_nuevas,
    }
