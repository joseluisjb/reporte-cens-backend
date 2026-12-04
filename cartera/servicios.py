import hashlib
import re
from datetime import date
from django.db import connection, transaction, IntegrityError

from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from config.formatos import (
    ahora_para_bd, enmascarar_correo, enmascarar_identificacion, fecha_str, hoy_bogota, timestamp_str,
)
from usuarios.models import Usuario


# ── Excepciones ───────────────────────────────────────────────────────────────

class FechaInvalida(Exception):
    pass


class GrupoNoEncontrado(Exception):
    pass


class GrupoInactivo(Exception):
    pass


class CorteEnEstadoFijo(Exception):
    pass


class BorradorOtraFecha(Exception):
    def __init__(self, fecha, corte_id=None):
        self.fecha = fecha
        self.corte_id = corte_id
        super().__init__(f"Ya existe un corte en borrador con fecha {fecha}.")


class CorteNoEncontrado(Exception):
    pass


class CorteNoEsBorrador(Exception):
    pass


class CorteNoEsValidado(Exception):
    pass


class SinArchivo(Exception):
    """El corte no tiene archivo plano generado (0.9)."""


class ArchivoNoApto(Exception):
    """El último archivo del corte no es apto para envío (RF57)."""


class SinRespaldo(Exception):
    """El último archivo del corte todavía no tiene respaldo verificable."""


class RespaldoNoEncontrado(Exception):
    pass


class CorteConErroresCorrectivos(Exception):
    def __init__(self, errores):
        self.errores = errores
        super().__init__("El corte tiene errores correctivos que deben resolverse.")


class FechaAnteriorAlUltimoEnviado(Exception):
    pass


class NumeroDuplicado(Exception):
    pass


# ── Helpers internos ──────────────────────────────────────────────────────────

def _todos_los_conceptos_reportables():
    sql = (
        "SELECT CODIGO_CONCEPTO FROM NEXOVOLT.NV_CONCEPTO_REPORTABLE "
        "WHERE REPORTABLE = 'S' ORDER BY CODIGO_CONCEPTO"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql)
        rows = cursor.fetchall()
    return ",".join(str(r[0]) for r in rows)


def _validar_grupo(grupo_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NOMBRE, ACTIVO FROM NEXOVOLT.NV_GRUPO_CONCEPTO WHERE GRUPO_ID = %s",
            [grupo_id],
        )
        row = cursor.fetchone()
    if row is None:
        raise GrupoNoEncontrado()
    nombre, activo = row
    if activo != "S":
        raise GrupoInactivo()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CODIGO_CONCEPTO FROM NEXOVOLT.NV_GRUPO_CONCEPTO_DET "
            "WHERE GRUPO_ID = %s ORDER BY CODIGO_CONCEPTO",
            [grupo_id],
        )
        rows = cursor.fetchall()
    conceptos_usados = ",".join(str(r[0]) for r in rows)
    return nombre, conceptos_usados


def _verificar_corte_existente(fecha_corte):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID, ESTADO FROM NEXOVOLT.NV_CORTE WHERE FECHA_CORTE = %s",
            [fecha_corte],
        )
        row = cursor.fetchone()
    if row is not None:
        corte_id, estado = row
        if estado == "BORRADOR":
            return corte_id, True
        raise CorteEnEstadoFijo()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID, FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
            "WHERE ESTADO = 'BORRADOR' AND ROWNUM = 1"
        )
        row = cursor.fetchone()
    if row is not None:
        raise BorradorOtraFecha(row[1], corte_id=row[0])

    return None, False


def _limpiar_corte(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s", [corte_id]
        )
        cursor.execute(
            "DELETE FROM NEXOVOLT.NV_INCONSISTENCIA WHERE CORTE_ID = %s", [corte_id]
        )


def _persistir_corte(
    corte_id_existente, fecha_corte, grupo_id, grupo_nombre, conceptos_usados, usuario_id=None
):
    if corte_id_existente is None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT NEXOVOLT.SEQ_NV_CORTE.NEXTVAL FROM DUAL")
            corte_id = cursor.fetchone()[0]
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_CORTE "
                "(CORTE_ID, FECHA_CORTE, TIPO_REPORTE, ESTADO, FECHA_GENERACION, "
                "USUARIO_ID, TOTAL_REGISTROS, GRUPO_ID, GRUPO_NOMBRE, CONCEPTOS_USADOS) "
                "VALUES (%s, %s, '01', 'BORRADOR', %s, %s, 0, %s, %s, %s)",
                [corte_id, fecha_corte, ahora_para_bd(), usuario_id, grupo_id, grupo_nombre,
                 conceptos_usados],
            )
        return corte_id
    else:
        # Regenerar el borrador lo deja a nombre de quien lo regeneró.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE NEXOVOLT.NV_CORTE "
                "SET FECHA_GENERACION = %s, TOTAL_REGISTROS = 0, USUARIO_ID = %s, "
                "GRUPO_ID = %s, GRUPO_NOMBRE = %s, CONCEPTOS_USADOS = %s "
                "WHERE CORTE_ID = %s",
                [ahora_para_bd(), usuario_id, grupo_id, grupo_nombre, conceptos_usados,
                 corte_id_existente],
            )
        return corte_id_existente


def _insertar_obligaciones_nuevas():
    sql_select = (
        "SELECT CLIENTE_ID, NUMERO_PROCESO, NUMERO_OBLIGACION_PROPUESTO, FECHA_INICIO "
        "FROM NEXOVOLT.V_CALCULO_CORTE WHERE INCLUIR = 'S' AND OBLIGACION_ID IS NULL"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql_select)
        filas = cursor.fetchall()
    if not filas:
        return
    sql_insert = (
        "INSERT INTO NEXOVOLT.NV_OBLIGACION "
        "(OBLIGACION_ID, CLIENTE_ID, NUMERO_PROCESO, NUMERO_OBLIGACION_TU, FECHA_INICIO) "
        "VALUES (NEXOVOLT.SEQ_NV_OBLIGACION.NEXTVAL, %s, %s, %s, %s)"
    )
    try:
        with connection.cursor() as cursor:
            cursor.executemany(sql_insert, [(r[0], r[1], r[2], r[3]) for r in filas])
    except IntegrityError:
        raise NumeroDuplicado()


def _insertar_reporte_detalle():
    sql = (
        "INSERT INTO NEXOVOLT.NV_REPORTE_DETALLE ("
        "CORTE_ID, OBLIGACION_ID, TIPO_ID_TU, NUMERO_IDENTIFICACION, NOMBRE_TITULAR, "
        "FECHA_LIMITE_PAGO, CODIGO_SUCURSAL, CALIDAD, TIPO_CARTERA, ESTADO_TU, EDAD_MORA, "
        "FECHA_INICIO, PERIODICIDAD, CUOTAS_MORA, VALOR_INICIAL, VALOR_MORA, VALOR_SALDO, "
        "VALOR_CUOTA, LINEA_CREDITO, OBLIGACION_REFINANCIADA, CORREO, CELULAR, "
        "VALOR_REAL_PAGADO, ESTADO_SAC, N_CREDITOS, DIAS_MORA, ORIGEN_DIAS_MORA, FECHA_ULTIMO_PAGO, "
        "CADUCADO, ATRASOS_PERMITIDOS"
        ") SELECT "
        "CORTE_ID, OBLIGACION_ID, TIPO_ID_TU, NUMERO_IDENTIFICACION, NOMBRE_TITULAR, "
        "FECHA_LIMITE_PAGO, CODIGO_SUCURSAL, CALIDAD, TIPO_CARTERA, ESTADO_TU, EDAD_MORA, "
        "FECHA_INICIO, PERIODICIDAD, CUOTAS_MORA, VALOR_INICIAL, VALOR_MORA, VALOR_SALDO, "
        "VALOR_CUOTA, LINEA_CREDITO, OBLIGACION_REFINANCIADA, CORREO, CELULAR, "
        "VALOR_REAL_PAGADO, ESTADO_SAC, N_CREDITOS, DIAS_MORA, ORIGEN_DIAS_MORA, FECHA_ULTIMO_PAGO, "
        "NVL(CADUCADO, 'N'), ATRASOS_PERMITIDOS "
        "FROM NEXOVOLT.V_CALCULO_CORTE v WHERE v.INCLUIR = 'S' "
        # RF18: la obligacion nueva de una refinanciacion comparte cliente y proceso con la
        # original, asi que la vista la trae siempre. No entra a un corte anterior a la fecha
        # de la refinanciacion: en ese corte la original sigue abierta y saldria duplicada.
        "AND NOT EXISTS (SELECT 1 FROM NEXOVOLT.NV_REFINANCIACION r "
        "WHERE r.OBLIGACION_NUEVA_ID = v.OBLIGACION_ID AND r.FECHA > v.FECHA_CORTE)"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql)


# Candidatas a arrastrar: abiertas en el ultimo corte enviado (misma definicion que la
# regla 15 de V_VALIDACION_CORTE y que _activas_del_ultimo_enviado), sin fila en
# V_CALCULO_CORTE para el corte nuevo y que aun no estan en el. Requiere 2 parametros: corte_id.
_SQL_ARRASTRE_CANDIDATAS = (
    "FROM NEXOVOLT.NV_REPORTE_DETALLE ant "
    "JOIN (SELECT CORTE_ID, FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
    "WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
    "ORDER BY FECHA_CORTE DESC FETCH FIRST 1 ROW ONLY) ult ON ult.CORTE_ID = ant.CORTE_ID "
    "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = ant.OBLIGACION_ID "
    "WHERE ant.ESTADO_TU NOT IN ('02', '07') "
    "AND NVL(o.ELIMINADA, 'N') = 'N' "
    "AND NOT EXISTS (SELECT 1 FROM NEXOVOLT.V_CALCULO_CORTE v "
    "WHERE v.CORTE_ID = %s AND v.OBLIGACION_ID = ant.OBLIGACION_ID) "
    "AND NOT EXISTS (SELECT 1 FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
    "WHERE rd.CORTE_ID = %s AND rd.OBLIGACION_ID = ant.OBLIGACION_ID)"
)


def _arrastrar_abiertas_del_ultimo_enviado(corte_id):
    """
    RF21 / DF-04 (CP-C-08): el corte incluye las obligaciones del ultimo corte enviado
    que no estan cerradas ni eliminadas. Si una de ellas ya no viene del SAC (no tiene
    ninguna fila en V_CALCULO_CORTE), se arrastra al corte nuevo con los datos del
    reporte enviado, sin cambiar su estado, y deja una advertencia INFORMATIVA.

    Las que siguen en V_CALCULO_CORTE, incluso con INCLUIR = 'N' (por ejemplo con estado
    sin homologar), NO se arrastran: siguen bloqueando por OMISION_VS_ULTIMO_CORTE.
    Una original refinanciada arrastrada aqui la cierra luego el ciclo, porque
    _incluir_originales_refinanciadas omite las filas que ya estan en el corte.
    """
    from ciclo.servicios import _COLUMNAS_COPIADAS_ORIGINAL, _COLUMNAS_COPIADAS_ORIGINAL_2

    columnas = _COLUMNAS_COPIADAS_ORIGINAL + ", " + _COLUMNAS_COPIADAS_ORIGINAL_2
    columnas_ant = ", ".join(f"ant.{c.strip()}" for c in columnas.split(","))
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_INCONSISTENCIA "
            "(CORTE_ID, OBLIGACION_ID, REGLA, SEVERIDAD, MENSAJE, FECHA_REGISTRO) "
            "SELECT %s, ant.OBLIGACION_ID, 'OMISION_VS_ULTIMO_CORTE', 'INFORMATIVA', "
            "'Obligacion ' || o.NUMERO_OBLIGACION_TU || ' ya no viene del sistema comercial: se arrastro con "
            "los datos del corte enviado del ' || TO_CHAR(ult.FECHA_CORTE, 'YYYY-MM-DD') || "
            "'. Revise si sigue abierta.', %s "
            + _SQL_ARRASTRE_CANDIDATAS,
            [corte_id, ahora_para_bd(), corte_id, corte_id],
        )
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_REPORTE_DETALLE "
            f"(CORTE_ID, OBLIGACION_ID, {columnas}, VALOR_REAL_PAGADO, CADUCADO) "
            f"SELECT %s, ant.OBLIGACION_ID, {columnas_ant}, 0, NVL(ant.CADUCADO, 'N') "
            + _SQL_ARRASTRE_CANDIDATAS,
            [corte_id, corte_id, corte_id],
        )


def _registrar_estados_sin_homologar(corte_id):
    """
    RF48 / DF-05 (CP-B-55): una obligacion del SAC cuyo estado no esta homologado
    (sin fila en NV_HOMOLOGA_ESTADO para su tipo de cartera y estado, o con ACCION nula)
    no llega a NV_REPORTE_DETALLE, asi que la regla 21 de la vista nunca la ve. Se deja
    una inconsistencia CORRECTIVA por obligacion para que el corte quede bloqueado.

    Es una foto a proposito, tomada al generar el corte: V_CALCULO_CORTE solo tiene el
    corte en BORRADOR y, si alguien homologa sin regenerar, la obligacion seguiria
    faltando. _limpiar_corte borra estas filas al regenerar y el ciclo solo borra 881/713.
    Un estado con ACCION = 'CIERRE' y ESTADO_TU nulo (p. ej. F) esta homologado y no se marca.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_INCONSISTENCIA "
            "(CORTE_ID, OBLIGACION_ID, REGLA, SEVERIDAD, MENSAJE, FECHA_REGISTRO) "
            "SELECT %s, v.OBLIGACION_ID, 'ESTADO_SIN_HOMOLOGAR', 'CORRECTIVA', "
            "'Obligacion ' || NVL(o.NUMERO_OBLIGACION_TU, v.NUMERO_OBLIGACION_PROPUESTO) "
            "|| ': el estado ' || NVL(v.ESTADO_SAC, '(vacio)') || ' del sistema comercial no tiene equivalencia "
            "y la obligacion no entra al corte. Asignele una en Homologacion de Estados y vuelva a generar el corte.', %s "
            "FROM NEXOVOLT.V_CALCULO_CORTE v "
            "LEFT JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = v.OBLIGACION_ID "
            "WHERE v.CORTE_ID = %s "
            "AND NVL(o.ELIMINADA, 'N') = 'N' "
            "AND NOT EXISTS (SELECT 1 FROM NEXOVOLT.NV_HOMOLOGA_ESTADO h "
            "WHERE h.TIPO_CARTERA = v.TIPO_CARTERA AND h.ESTADO_SAC = v.ESTADO_SAC "
            "AND h.ACCION IS NOT NULL)",
            [corte_id, ahora_para_bd(), corte_id],
        )


def _finalizar_y_resumir(corte_id, fecha_corte, grupo_id, grupo_nombre, ejecutada_por=None):
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_CORTE "
            "SET TOTAL_REGISTROS = (SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s) "
            "WHERE CORTE_ID = %s",
            [corte_id, corte_id],
        )
        cursor.execute(
            "SELECT TOTAL_REGISTROS, FECHA_GENERACION FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s",
            [corte_id],
        )
        total, fecha_gen = cursor.fetchone()
        cursor.execute(
            "SELECT NVL(SUM(VALOR_SALDO), 0) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s",
            [corte_id],
        )
        saldo = cursor.fetchone()[0]
    return {
        "id":               corte_id,
        "fecha_corte":      fecha_corte,
        "fecha_ejecucion":  fecha_gen,
        "grupo":            {"id": grupo_id, "nombre": grupo_nombre} if grupo_id is not None else None,
        "obligaciones":     total or 0,
        "saldo_consolidado": int(saldo),
        "estado":           "BORRADOR",
        "ejecutada_por":    ejecutada_por,
    }


_SQL_RESUMEN = (
    "SELECT c.CORTE_ID, c.FECHA_CORTE, c.ESTADO, c.FECHA_GENERACION, "
    "NVL(c.TOTAL_REGISTROS, 0), c.GRUPO_ID, c.GRUPO_NOMBRE, "
    "NVL(SUM(d.VALOR_SALDO), 0), c.USUARIO_ID "
    "FROM NEXOVOLT.NV_CORTE c "
    "LEFT JOIN NEXOVOLT.NV_REPORTE_DETALLE d ON c.CORTE_ID = d.CORTE_ID "
)
_SQL_RESUMEN_GROUP = (
    " GROUP BY c.CORTE_ID, c.FECHA_CORTE, c.ESTADO, c.FECHA_GENERACION, "
    "c.TOTAL_REGISTROS, c.GRUPO_ID, c.GRUPO_NOMBRE, c.USUARIO_ID"
)


def _nombres_de_usuarios(filas):
    # El nombre se toma de la tabla de usuarios de Django (no hay columna de nombre en NV_CORTE).
    ids = {fila[8] for fila in filas if fila[8] is not None}
    if not ids:
        return {}
    return dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre"))


def _fila_a_resumen(row, nombres=None):
    corte_id, fecha_corte, estado, fecha_gen, total, grupo_id, grupo_nombre, saldo, usuario_id = row
    return {
        "id":               corte_id,
        "fecha_corte":      fecha_corte,
        "fecha_ejecucion":  fecha_gen,
        "grupo":            {"id": grupo_id, "nombre": grupo_nombre} if grupo_id is not None else None,
        "obligaciones":     total or 0,
        "saldo_consolidado": int(saldo),
        "estado":           estado,
        # null si lo generó el proceso mensual o si el corte es anterior a la fila 42.
        "ejecutada_por":    (nombres or {}).get(usuario_id),
    }


# ── API pública ───────────────────────────────────────────────────────────────

def generar_corte(fecha_corte, grupo_id=None, usuario=None):
    # `usuario` es el de la sesión; el proceso mensual (RF9) no lo pasa y el corte queda sin autor.
    usuario_id = getattr(usuario, "pk", None)
    ejecutada_por = getattr(usuario, "nombre", None) if usuario_id is not None else None
    with transaction.atomic():
        if fecha_corte > hoy_bogota():
            raise FechaInvalida("La fecha de corte no puede ser futura.")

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
                raise FechaAnteriorAlUltimoEnviado()

        if grupo_id is not None:
            grupo_nombre, conceptos_usados = _validar_grupo(grupo_id)
        else:
            grupo_nombre = None
            conceptos_usados = _todos_los_conceptos_reportables()

        corte_id_existente, reemplazar = _verificar_corte_existente(fecha_corte)

        if reemplazar:
            _limpiar_corte(corte_id_existente)

        corte_id = _persistir_corte(
            corte_id_existente, fecha_corte, grupo_id, grupo_nombre, conceptos_usados, usuario_id
        )

        _insertar_obligaciones_nuevas()
        _insertar_reporte_detalle()
        _arrastrar_abiertas_del_ultimo_enviado(corte_id)
        _registrar_estados_sin_homologar(corte_id)
        return _finalizar_y_resumir(corte_id, fecha_corte, grupo_id, grupo_nombre, ejecutada_por)


def listar_cortes():
    sql = (
        _SQL_RESUMEN
        + "WHERE c.ESTADO != 'ANULADO'"
        + _SQL_RESUMEN_GROUP
        + " ORDER BY c.FECHA_GENERACION DESC"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql)
        rows = cursor.fetchall()
    nombres = _nombres_de_usuarios(rows)
    return [_fila_a_resumen(r, nombres) for r in rows]


def obtener_corte(corte_id):
    sql = (
        _SQL_RESUMEN
        + "WHERE c.CORTE_ID = %s"
        + _SQL_RESUMEN_GROUP
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, [corte_id])
        row = cursor.fetchone()
    return _fila_a_resumen(row, _nombres_de_usuarios([row])) if row else None


def obtener_ultimo_corte():
    sql = (
        "SELECT * FROM ("
        + _SQL_RESUMEN
        + "WHERE c.ESTADO != 'ANULADO'"
        + _SQL_RESUMEN_GROUP
        + " ORDER BY FECHA_GENERACION DESC"
        + ") WHERE ROWNUM = 1"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql)
        row = cursor.fetchone()
    return _fila_a_resumen(row, _nombres_de_usuarios([row])) if row else None


def listar_obligaciones(corte_id, limite=20, desplazamiento=0):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
        )
        if cursor.fetchone()[0] == 0:
            raise CorteNoEncontrado()

        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s",
            [corte_id],
        )
        total = cursor.fetchone()[0]

        cursor.execute(
            "SELECT o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR, rd.NUMERO_IDENTIFICACION, "
            "rd.ESTADO_TU, rd.EDAD_MORA, rd.DIAS_MORA, rd.CUOTAS_MORA, "
            "rd.VALOR_MORA, rd.VALOR_SALDO, rd.N_CREDITOS, "
            # Campos de la plantilla de CENS (contrato 0.9.7), las mismas columnas del archivo plano.
            "rd.TIPO_ID_TU, rd.FECHA_LIMITE_PAGO, rd.CALIDAD, c.FECHA_CORTE, rd.FECHA_INICIO, "
            "rd.PERIODICIDAD, rd.VALOR_INICIAL, rd.VALOR_CUOTA, rd.OBLIGACION_REFINANCIADA, "
            "rd.CORREO, rd.CELULAR, rd.VALOR_REAL_PAGADO "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = rd.CORTE_ID "
            "WHERE rd.CORTE_ID = %s "
            "ORDER BY rd.OBLIGACION_ID "
            "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY",
            [corte_id, desplazamiento, limite],
        )
        filas = cursor.fetchall()

    # La sucursal del archivo sale del parámetro de la entidad, no de la fila (RF57).
    sucursal = None
    if filas:
        from parametros.servicios import datos_entidad

        sucursal = datos_entidad()["codigo_sucursal"]

    resultados = [
        {
            "numero_obligacion":    row[0],
            "nombre_titular":       row[1],
            "numero_identificacion": enmascarar_identificacion(row[2]),
            "estado_tu":            row[3],
            "edad_mora":            row[4],
            "dias_mora":            row[5],
            "cuotas_mora":          row[6],
            "valor_mora":           int(row[7]) if row[7] is not None else None,
            "valor_saldo":          int(row[8]) if row[8] is not None else None,
            "n_creditos":           row[9],
            "campos_reporte":       _campos_reporte(row, sucursal),
        }
        for row in filas
    ]
    return {"total": total, "resultados": resultados}


def _pesos(valor):
    return int(valor) if valor is not None else None


def _campos_reporte(row, sucursal):
    """Los 22 campos de la plantilla de CENS, en su orden (contrato 0.9.7, RF5).

    Lo mismo que lleva el registro tipo 2, pero en pesos (el archivo los lleva en miles) y con los
    datos personales enmascarados. La línea de crédito no va: en Servicios no aplica.
    """
    return {
        "tipo_identificacion": row[10],
        "numero_identificacion": enmascarar_identificacion(row[2]),
        "nombre_titular": row[1],
        "fecha_limite_pago": fecha_str(row[11]) if row[11] else None,
        "numero_obligacion": row[0],
        "codigo_sucursal": sucursal,
        "calidad": row[12],
        "estado_tu": row[3],
        "edad_mora": row[4],
        "fecha_corte": fecha_str(row[13]),
        "fecha_inicio": fecha_str(row[14]) if row[14] else None,
        "periodicidad": row[15],
        "cuotas_mora": row[6] or 0,
        "valor_inicial": _pesos(row[16]),
        "valor_mora": _pesos(row[7]),
        "valor_saldo": _pesos(row[8]),
        "valor_cuota": _pesos(row[17]),
        # Como en el archivo (V_REPORTE_TU v2): sin dato, 02.
        "obligacion_refinanciada": "01" if row[18] == "01" else "02",
        "correo": enmascarar_correo(row[19]),
        "celular": enmascarar_identificacion(row[20]) if row[20] else None,
        "valor_real_pagado": _pesos(row[21]),
    }


# ── RF21 / RF22 / RF52 / RF53 — Reglas del Manual sobre el corte ─────────────

# regla: (título, RF, campo que falla). El orden es el de la lista de la pantalla 12.
_REGLAS = {
    "ACTUALIZACION_MENSUAL": ("Actualización mensual del corte", ["RF10", "RF11"], None),
    "OMISION_VS_ULTIMO_CORTE": ("Obligaciones del último corte", ["RF21"], None),
    "CIERRE_INCOMPLETO": ("Campos de cierre", ["RF22"], None),
    "SIN_IDENTIFICACION": ("Identificación del titular", ["RF53"], "numero_identificacion"),
    "SIN_NOMBRE": ("Nombre del titular", ["RF53"], "nombre_titular"),
    "SIN_NUMERO_OBLIGACION": ("Número de obligación asignado", ["RF53"], "numero_obligacion"),
    "NUMERO_OBLIGACION_INVALIDO": ("Número de obligación (hasta 20 caracteres permitidos)", ["RF53"], "numero_obligacion"),
    "SIN_SUCURSAL": ("Código de sucursal", ["RF53"], "codigo_sucursal"),
    "SIN_CALIDAD": ("Calidad del titular", ["RF53"], "calidad"),
    "SIN_ESTADO": ("Estado TransUnion", ["RF53"], "estado"),
    "SIN_EDAD": ("Edad de mora", ["RF53"], "edad_mora"),
    "FECHA_CORTE_NO_POSTERIOR": ("Fecha de corte posterior al último enviado", ["RF53"], None),
    "FECHA_EXIGIBILIDAD_FUTURA": ("Fecha de exigibilidad no futura", ["RF49", "RF53"], "fecha_limite_pago"),
    "SIN_FECHA_LIMITE_PAGO": ("Fecha límite de pago", ["RF49", "RF53"], "fecha_limite_pago"),
    "ESTADO_SIN_HOMOLOGAR": ("Estado homologado en el catálogo TransUnion", ["RF48", "RF53"], "estado"),
    "EDAD_SIN_VALOR_MORA": ("Edad de mora con valor de mora", ["RF19", "RF53"], "valor_mora"),
    "PRIMER_REPORTE_INVALIDO": ("Primer reporte", ["RF10"], "estado"),
    "CAMBIO_ESTADO_INVALIDO": ("Cambios de estado permitidos", ["RF53"], "estado"),
    "CUOTAS_MORA_INCOHERENTE": ("Cuotas en mora y valor de mora", ["RF19"], "cuotas_mora"),
    "SALDO_MAYOR_VALOR_INICIAL": ("Saldo frente al valor inicial", ["RF52"], "valor_saldo"),
    "VALOR_FUERA_DE_RANGO": ("Valores entre $10.000 y $99 millones", ["RF51"], "valor_saldo"),
    "EDAD_ALTA_SIN_EXIGIBILIDAD": ("Edad 12 a 14 con fecha de exigibilidad", ["RF49"], "fecha_limite_pago"),
    "VALORES_EN_MILES": ("Valores en miles de pesos", ["RF51"], None),
    "ENTIDAD_CON_MARCADOR": ("Datos de la entidad", ["RF57"], None),
}
# CIERRE_INCOMPLETO dice en el mensaje qué falló (script 17, regla 14).
_CAMPO_CIERRE = (
    ("Saldo", "valor_saldo"), ("Valor de mora", "valor_mora"), ("Cuotas en mora", "cuotas_mora"),
    ("Valor de cuota", "valor_cuota"), ("Edad de mora", "edad_mora"), ("Fecha de pago", "fecha_pago"),
    ("Modo o tipo", "modo_extincion"), ("Incoherencia entre tipo y modo", "modo_extincion"),
)
_REGLAS_DEL_CICLO = ("PRIMER_REPORTE_INVALIDO", "CAMBIO_ESTADO_INVALIDO")
_DETALLE_MILES = (
    "Los valores se reportan en miles de pesos, como enteros."
)
# Mensajes de V_VALIDACION_CORTE que se reemplazan antes de mostrarlos (la vista vive en Oracle).
_MENSAJES_FIJOS = {
    "ENTIDAD_CON_MARCADOR": (
        "Los datos de la entidad ante TransUnion todavía son provisionales: el archivo saldrá "
        "no apto para envío hasta que el Administrador los cambie en «Datos de la Entidad»."
    ),
}


def _campo_de(regla, mensaje):
    if regla == "CIERRE_INCOMPLETO":
        motivo = (mensaje or "").rsplit(": ", 1)[-1]
        return next((campo for prefijo, campo in _CAMPO_CIERRE if motivo.startswith(prefijo)), None)
    return _REGLAS.get(regla, (None, None, None))[2]


def _evaluar_reglas(corte_id):
    """Resultados de las reglas del Manual para el corte, sin cambiar nada (RF53).

    Une V_VALIDACION_CORTE, los cambios de estado que la Matriz rechazó en el ciclo (713),
    las advertencias de arrastre de obligaciones del último corte (DF-04), los estados
    del SAC sin homologar registrados al generar el corte (DF-05) y la
    actualización mensual pendiente.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_CICLO WHERE CORTE_ID = %s", [corte_id]
        )
        tiene_ciclo = cursor.fetchone()[0] > 0

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT v.REGLA, v.SEVERIDAD, v.MENSAJE, v.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU "
            "FROM NEXOVOLT.V_VALIDACION_CORTE v "
            "LEFT JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = v.OBLIGACION_ID "
            "WHERE v.CORTE_ID = %s "
            "UNION ALL "
            "SELECT i.REGLA, i.SEVERIDAD, i.MENSAJE, i.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU "
            "FROM NEXOVOLT.NV_INCONSISTENCIA i "
            "LEFT JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = i.OBLIGACION_ID "
            "WHERE i.CORTE_ID = %s AND (i.REGLA = 'CAMBIO_ESTADO_INVALIDO' "
            "OR (i.REGLA = 'OMISION_VS_ULTIMO_CORTE' AND i.SEVERIDAD = 'INFORMATIVA') "
            "OR (i.REGLA = 'ESTADO_SIN_HOMOLOGAR' AND i.SEVERIDAD = 'CORRECTIVA'))",
            [corte_id, corte_id],
        )
        filas = cursor.fetchall()

    resultados = [
        {
            "regla": regla, "severidad": severidad, "mensaje": _MENSAJES_FIJOS.get(regla, mensaje),
            "obligacion_id": obligacion_id, "numero_obligacion": numero,
            "campo": _campo_de(regla, mensaje),
        }
        for regla, severidad, mensaje, obligacion_id, numero in filas
    ]
    if not tiene_ciclo:
        resultados.insert(0, {
            "regla": "ACTUALIZACION_MENSUAL", "severidad": "CORRECTIVA",
            "mensaje": "Falta ejecutar la actualización mensual de este corte.",
            "obligacion_id": None, "numero_obligacion": None, "campo": None,
        })
    return resultados


def _sin_severidad(resultado):
    return {k: v for k, v in resultado.items() if k != "severidad"}


def validar_corte(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ESTADO FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
        )
        row = cursor.fetchone()
    if row is None:
        raise CorteNoEncontrado()
    if row[0] != "BORRADOR":
        raise CorteNoEsBorrador()

    resultados = _evaluar_reglas(corte_id)
    correctivos = [_sin_severidad(r) for r in resultados if r["severidad"] == "CORRECTIVA"]
    if correctivos:
        raise CorteConErroresCorrectivos(correctivos)

    advertencias = [r for r in resultados if r["severidad"] == "INFORMATIVA"]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE NEXOVOLT.NV_CORTE SET ESTADO = 'VALIDADO' WHERE CORTE_ID = %s",
                [corte_id],
            )
            # RF53: el resultado de la validación queda en NV_INCONSISTENCIA. Las del ciclo
            # (881, 713) las escribe y limpia el propio ciclo.
            cursor.execute(
                "DELETE FROM NEXOVOLT.NV_INCONSISTENCIA WHERE CORTE_ID = %s "
                "AND REGLA NOT IN (%s, %s)",
                [corte_id, *_REGLAS_DEL_CICLO],
            )
            if advertencias:
                cursor.executemany(
                    "INSERT INTO NEXOVOLT.NV_INCONSISTENCIA "
                    "(CORTE_ID, OBLIGACION_ID, REGLA, SEVERIDAD, MENSAJE, FECHA_REGISTRO) "
                    "VALUES (%s, %s, %s, 'INFORMATIVA', %s, %s)",
                    [
                        (corte_id, r["obligacion_id"], r["regla"], r["mensaje"], ahora_para_bd())
                        for r in advertencias
                    ],
                )

    return {
        "corte": obtener_corte(corte_id),
        "advertencias": [_sin_severidad(r) for r in advertencias],
    }


def _activas_del_ultimo_enviado():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
            "WHERE rd.CORTE_ID = (SELECT CORTE_ID FROM NEXOVOLT.NV_CORTE "
            "WHERE ESTADO IN ('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS') "
            "ORDER BY FECHA_CORTE DESC FETCH FIRST 1 ROW ONLY) "
            "AND rd.ESTADO_TU NOT IN ('02', '07') AND NVL(o.ELIMINADA, 'N') = 'N'"
        )
        return cursor.fetchone()[0]


def _detalle(regla, items):
    if regla == "VALORES_EN_MILES":
        return _DETALLE_MILES
    if regla == "OMISION_VS_ULTIMO_CORTE":
        activas = _activas_del_ultimo_enviado()
        omitidas = sum(1 for i in items if i["severidad"] == "CORRECTIVA")
        arrastradas = len(items) - omitidas
        texto = f"{activas - omitidas} de {activas} obligaciones activas del último corte incluidas."
        if arrastradas:
            texto += (
                f" {arrastradas} arrastrada(s) con los datos del último corte enviado "
                "porque ya no vienen del sistema comercial; revíselas."
            )
        return texto
    if regla == "ESTADO_SIN_HOMOLOGAR" and items:
        return (
            f"{len(items)} obligación(es) con un estado del sistema comercial sin equivalencia: "
            "asígnela en Homologación de Estados y vuelva a generar el corte."
        )
    if not items:
        return "Sin observaciones."
    if all(i["obligacion_id"] is None for i in items):
        return items[0]["mensaje"]
    return f"{len(items)} obligación(es) con observaciones."


def _nivel(regla, items):
    if regla == "VALORES_EN_MILES":
        return "informativa"
    if not items:
        return "ok"
    if regla == "ENTIDAD_CON_MARCADOR":
        return "advertencia"
    return "correctiva" if any(i["severidad"] == "CORRECTIVA" for i in items) else "informativa"


def validaciones_corte(corte_id):
    """GET /extracciones/{id}/validaciones/: las reglas agrupadas, sin cambiar el corte."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ESTADO, FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
        )
        row = cursor.fetchone()
    if row is None:
        raise CorteNoEncontrado()
    estado, fecha_corte = row

    por_regla = {}
    for r in _evaluar_reglas(corte_id):
        por_regla.setdefault(r["regla"], []).append(r)
    reglas = list(_REGLAS) + [r for r in por_regla if r not in _REGLAS]

    resultados = []
    for regla in reglas:
        items = por_regla.get(regla, [])
        titulo, rfs, _ = _REGLAS.get(regla, (regla, [], None))
        resultados.append({
            "regla": regla,
            "titulo": titulo,
            "nivel": _nivel(regla, items),
            "detalle": _detalle(regla, items),
            "rf": rfs,
            "por_confirmar": regla == "VALORES_EN_MILES",
            "obligaciones": [
                {k: i[k] for k in ("obligacion_id", "numero_obligacion", "campo", "mensaje")}
                for i in items if i["obligacion_id"] is not None or i["numero_obligacion"]
            ],
        })
    hay_correctivas = any(r["nivel"] == "correctiva" for r in resultados)
    return {
        "corte_id": corte_id,
        "fecha_corte": fecha_str(fecha_corte),
        "estado_corte": estado,
        "puede_generar": estado == "VALIDADO" and not hay_correctivas,
        "resultados": resultados,
    }


def registrar_envio(corte_id, fecha_envio=None):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ESTADO, FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s",
            [corte_id],
        )
        row = cursor.fetchone()
    if row is None:
        raise CorteNoEncontrado()

    estado = row[0]
    fecha_corte_corte = row[1]
    if hasattr(fecha_corte_corte, "date"):
        fecha_corte_corte = fecha_corte_corte.date()

    if fecha_envio is None:
        fecha_envio = hoy_bogota()
    if fecha_envio > hoy_bogota():
        raise FechaInvalida("La fecha de envío no puede ser futura.")
    if fecha_envio < fecha_corte_corte:
        raise FechaInvalida("La fecha de envío no puede ser anterior a la fecha de corte.")

    if estado != "VALIDADO":
        raise CorteNoEsValidado()

    # 0.9 (RF20, RF57): se envía el último archivo generado y debe ser apto.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ARCHIVO_ID, APTO_ENVIO FROM NEXOVOLT.NV_ARCHIVO WHERE CORTE_ID = %s "
            "ORDER BY ARCHIVO_ID DESC FETCH FIRST 1 ROWS ONLY",
            [corte_id],
        )
        archivo = cursor.fetchone()
    if archivo is None:
        raise SinArchivo()
    if archivo[1] != "S":
        raise ArchivoNoApto()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_RESPALDO_ARCHIVO WHERE ARCHIVO_ID = %s",
            [archivo[0]],
        )
        tiene_respaldo = cursor.fetchone()[0] > 0
    if not tiene_respaldo:
        raise SinRespaldo()

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_ARCHIVO SET ENVIADO = 'S', FECHA_ENVIO = %s WHERE ARCHIVO_ID = %s",
            [fecha_envio, archivo[0]],
        )
        cursor.execute(
            "UPDATE NEXOVOLT.NV_CORTE SET ESTADO = 'ENVIADO', FECHA_ENVIO = %s "
            "WHERE CORTE_ID = %s",
            [fecha_envio, corte_id],
        )
        # RF13/RF16: marcar cierre definitivo para Saldada (02) y Cartera Recuperada (07)
        cursor.execute(
            "UPDATE NEXOVOLT.NV_OBLIGACION "
            "SET CIERRE_DEFINITIVO = 'S', FECHA_CIERRE = %s "
            "WHERE OBLIGACION_ID IN ("
            "  SELECT rd.OBLIGACION_ID FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "  WHERE rd.CORTE_ID = %s AND rd.ESTADO_TU IN ('02', '07')"
            ")",
            [fecha_corte_corte, corte_id],
        )

    return obtener_corte(corte_id)


def eliminar_borrador(corte_id):
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ESTADO, FECHA_CORTE, GRUPO_NOMBRE "
                "FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s",
                [corte_id],
            )
            row = cursor.fetchone()
        if row is None:
            raise CorteNoEncontrado()
        if row[0] != "BORRADOR":
            raise CorteNoEsBorrador()

        grupo_nombre = row[2] or "todos"
        detalle = f"Fecha: {fecha_str(row[1])}, Grupo: {grupo_nombre}"

        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s", [corte_id]
            )
            cursor.execute(
                "DELETE FROM NEXOVOLT.NV_INCONSISTENCIA WHERE CORTE_ID = %s", [corte_id]
            )
            cursor.execute(
                "DELETE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
            )
        with tolerar_fallo_bitacora("ELIMINACION_BORRADOR"):
            registrar_bitacora("ELIMINACION_BORRADOR", "NV_CORTE", corte_id, detalle)


# ── RF54 — Excepciones ────────────────────────────────────────────────────────

class ArchivoNoEncontrado(Exception):
    pass


class ArchivoNoEnviado(Exception):
    pass


class SinResultados(Exception):
    pass


class ArchivoDeOtroCorte(Exception):
    def __init__(self, nombre, fecha_en_archivo, fecha_corte):
        self.nombre = nombre
        self.fecha_en_archivo = fecha_en_archivo
        self.fecha_corte = fecha_corte
        super().__init__(
            f"El archivo {nombre} es del corte "
            f"{fecha_en_archivo.strftime('%d/%m/%Y')}, "
            f"no del {fecha_corte.strftime('%d/%m/%Y')}."
        )


class EstructuraInvalida(Exception):
    def __init__(self, detalle):
        self.detalle = detalle
        super().__init__(detalle)


# ── RF54 — Helpers de parseo ──────────────────────────────────────────────────

# Patrones del Manual p. 43. Orden: más específico primero.
_PATRONES_TIPO_ARCHIVO = [
    (re.compile(r"^953_Detalle_Inco_", re.IGNORECASE), "DETALLE_953"),
    (re.compile(r"^Detalle_Inco_.+_Correctivas_", re.IGNORECASE), "CORRECTIVAS"),
    (re.compile(r"^Detalle_Inco_.+_Alertas_", re.IGNORECASE), "ALERTAS"),
    (re.compile(r"^Detalle_Inco_.+_Especiales_", re.IGNORECASE), "ESPECIALES"),
    (re.compile(r"^Esta_Inco_", re.IGNORECASE), "ESTADISTICOS"),
    (re.compile(r"^est\.", re.IGNORECASE), "ESTADISTICOS"),
    (re.compile(r"^norep\.", re.IGNORECASE), "NOREP"),
]


def _detectar_tipo_archivo(nombre):
    for patron, tipo in _PATRONES_TIPO_ARCHIVO:
        if patron.match(nombre):
            return tipo
    raise EstructuraInvalida(
        f"El archivo '{nombre}' no tiene el nombre de un archivo de resultados de TransUnion."
    )


def _extraer_fecha_archivo(nombre):
    """Extrae la fecha AAAAMMDD del nombre. Acepta los formatos del Manual p. 43."""
    for m in re.finditer(r"(?<!\d)(\d{8})(?!\d)", nombre):
        fecha_s = m.group(1)
        try:
            return date(int(fecha_s[:4]), int(fecha_s[4:6]), int(fecha_s[6:]))
        except ValueError:
            continue
    return None


def _validar_fecha_archivo(nombre, fecha_corte):
    fecha_en_archivo = _extraer_fecha_archivo(nombre)
    if fecha_en_archivo is None:
        raise EstructuraInvalida(
            f"El archivo '{nombre}' no contiene una fecha válida en el nombre."
        )
    if fecha_en_archivo != fecha_corte:
        raise ArchivoDeOtroCorte(nombre, fecha_en_archivo, fecha_corte)


def _parsear_lineas_inconsistencia(nombre, lineas, tipo):
    """CORRECTIVAS y ALERTAS: cada línea es NUMERO_OBLIGACION|CODIGO|DESCRIPCION."""
    result = []
    for i, linea in enumerate(lineas, 1):
        partes = linea.split("|")
        if len(partes) < 3:
            raise EstructuraInvalida(
                f"El archivo {nombre} no tiene la estructura esperada "
                f"(línea {i}: se esperaban al menos 3 campos separados por |)."
            )
        result.append({
            "numero_obligacion": partes[0].strip(),
            "codigo": partes[1].strip(),
            "descripcion": "|".join(p.strip() for p in partes[2:]),
            "tipo": tipo,
        })
    return result


def _parsear_norep(lineas):
    """NOREP: cada línea es NUMERO_OBLIGACION."""
    return [
        {
            "numero_obligacion": l.strip(),
            "codigo": "R",
            "descripcion": "Obligación no reportada",
            "tipo": "NO_REPORTADA",
        }
        for l in lineas if l.strip()
    ]


def _parsear_archivo(nombre, contenido_bytes):
    """Returns (tipo, inconsistencias, n_filas)."""
    tipo = _detectar_tipo_archivo(nombre)
    try:
        texto = contenido_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            texto = contenido_bytes.decode("cp1252")
        except Exception:
            raise EstructuraInvalida(
                f"El archivo '{nombre}' tiene una codificación no compatible."
            )

    lineas = [l for l in texto.splitlines() if l.strip()]
    n_filas = len(lineas)

    if tipo == "CORRECTIVAS":
        inconsistencias = _parsear_lineas_inconsistencia(nombre, lineas, "CORRECTIVA")
    elif tipo == "ALERTAS":
        inconsistencias = _parsear_lineas_inconsistencia(nombre, lineas, "INFORMATIVA")
    elif tipo == "NOREP":
        inconsistencias = _parsear_norep(lineas)
    else:
        inconsistencias = []

    return tipo, inconsistencias, n_filas


def _resolver_obligacion_ids(numeros, corte_id):
    """Busca en lote los OBLIGACION_ID para un conjunto de NUMERO_OBLIGACION_TU del corte."""
    if not numeros:
        return {}
    placeholders = ",".join(["%s"] * len(numeros))
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.NUMERO_OBLIGACION_TU, o.OBLIGACION_ID "
            "FROM NEXOVOLT.NV_OBLIGACION o "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            f"WHERE rd.CORTE_ID = %s AND o.NUMERO_OBLIGACION_TU IN ({placeholders})",
            [corte_id] + list(numeros),
        )
        rows = cursor.fetchall()
    return {row[0]: row[1] for row in rows}


def _construir_resultado(archivo_id, corte_id, fecha_corte, estado_corte, usuario_id,
                          fecha_carga, archivos_cargados, all_inconsistencias, recibidos):
    cargado_por = None
    if usuario_id is not None:
        nombres = dict(Usuario.objects.filter(pk=usuario_id).values_list("pk", "nombre"))
        cargado_por = nombres.get(usuario_id)

    no_reportadas = sum(1 for i in all_inconsistencias if i["tipo"] == "NO_REPORTADA")
    cargados = max(0, recibidos - no_reportadas)
    con_inconsistencias = len(all_inconsistencias)

    return {
        "archivo_id": archivo_id,
        "corte_id": corte_id,
        "fecha_corte": fecha_corte,
        "fecha_carga": fecha_carga,
        "cargado_por": cargado_por,
        "estado_corte": estado_corte,
        "archivos_cargados": archivos_cargados,
        "recibidos": recibidos,
        "cargados": cargados,
        "con_inconsistencias": con_inconsistencias,
        "no_reportadas": no_reportadas,
        "inconsistencias": all_inconsistencias,
    }


# ── RF54 — API pública ────────────────────────────────────────────────────────

def cargar_resultados(archivo_id, archivos_subidos, usuario):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.CORTE_ID, c.FECHA_CORTE, c.ESTADO, a.ENVIADO "
            "FROM NEXOVOLT.NV_ARCHIVO a "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = a.CORTE_ID "
            "WHERE a.ARCHIVO_ID = %s",
            [archivo_id],
        )
        row = cursor.fetchone()

    if row is None:
        raise ArchivoNoEncontrado()

    corte_id, fecha_corte, _estado_actual, enviado = row
    if hasattr(fecha_corte, "date"):
        fecha_corte = fecha_corte.date()

    if enviado != "S":
        raise ArchivoNoEnviado()

    # Parsear y validar todos los archivos antes de escribir nada.
    parsed = []
    for archivo in archivos_subidos:
        nombre = archivo.name
        contenido = archivo.read()
        _validar_fecha_archivo(nombre, fecha_corte)
        tipo, inconsistencias, n_filas = _parsear_archivo(nombre, contenido)
        parsed.append((nombre, tipo, inconsistencias, n_filas))

    usuario_id = getattr(usuario, "pk", None)
    fecha_carga = ahora_para_bd()

    with transaction.atomic():
        all_inconsistencias = []
        archivos_cargados_result = []

        for nombre, tipo, inconsistencias, n_filas in parsed:
            with connection.cursor() as cursor:
                cursor.execute("SELECT NEXOVOLT.SEQ_NV_CARGUE_RESULTADO.NEXTVAL FROM DUAL")
                cargue_id = cursor.fetchone()[0]

            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO NEXOVOLT.NV_CARGUE_RESULTADO "
                    "(CARGUE_ID, ARCHIVO_ID, CORTE_ID, TIPO_ARCHIVO, NOMBRE_ARCHIVO, "
                    "FECHA_CARGA, USUARIO_ID, N_FILAS) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [cargue_id, archivo_id, corte_id, tipo, nombre,
                     fecha_carga, usuario_id, n_filas],
                )

            archivos_cargados_result.append({
                "nombre_archivo": nombre,
                "tipo_archivo": tipo,
                "n_filas": n_filas,
            })

            if inconsistencias:
                numeros = {inc["numero_obligacion"] for inc in inconsistencias}
                id_map = _resolver_obligacion_ids(numeros, corte_id)

                for inc in inconsistencias:
                    obligacion_id = id_map.get(inc["numero_obligacion"])
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT NEXOVOLT.SEQ_NV_CARGUE_INCONSISTENCIA.NEXTVAL FROM DUAL"
                        )
                        inc_id = cursor.fetchone()[0]
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "INSERT INTO NEXOVOLT.NV_CARGUE_INCONSISTENCIA "
                            "(ID, CARGUE_ID, CORTE_ID, OBLIGACION_ID, NUMERO_OBLIGACION_TU, "
                            "CODIGO, DESCRIPCION, TIPO) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                            [inc_id, cargue_id, corte_id, obligacion_id,
                             inc["numero_obligacion"], inc["codigo"],
                             inc["descripcion"], inc["tipo"]],
                        )
                    all_inconsistencias.append({
                        "obligacion_id": obligacion_id,
                        "numero_obligacion": inc["numero_obligacion"],
                        "tipo": inc["tipo"],
                        "codigo": inc["codigo"],
                        "descripcion": inc["descripcion"],
                    })

        # Consulta todas las correctivas de este archivo (incluye uploads previos)
        # para que un segundo POST sin correctivas no revierta ENVIADO_CON_INCONSISTENCIAS.
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) "
                "FROM NEXOVOLT.NV_CARGUE_INCONSISTENCIA i "
                "JOIN NEXOVOLT.NV_CARGUE_RESULTADO cr ON cr.CARGUE_ID = i.CARGUE_ID "
                "WHERE cr.ARCHIVO_ID = %s AND i.TIPO = 'CORRECTIVA'",
                [archivo_id],
            )
            tiene_correctivas = cursor.fetchone()[0] > 0
        nuevo_estado = "ENVIADO_CON_INCONSISTENCIAS" if tiene_correctivas else "ENVIADO"

        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE NEXOVOLT.NV_CORTE SET ESTADO = %s WHERE CORTE_ID = %s",
                [nuevo_estado, corte_id],
            )

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s",
                [corte_id],
            )
            recibidos = cursor.fetchone()[0]

    with tolerar_fallo_bitacora("CARGUE_RESULTADOS"):
        registrar_bitacora(
            "CARGUE_RESULTADOS", "NV_CARGUE_RESULTADO", archivo_id,
            f"Archivos: {len(parsed)}, Inconsistencias: {len(all_inconsistencias)}",
        )

    return _construir_resultado(
        archivo_id, corte_id, fecha_corte, nuevo_estado, usuario_id,
        fecha_carga, archivos_cargados_result, all_inconsistencias, recibidos,
    )


def obtener_resultados(archivo_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.CORTE_ID, c.FECHA_CORTE, c.ESTADO "
            "FROM NEXOVOLT.NV_ARCHIVO a "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = a.CORTE_ID "
            "WHERE a.ARCHIVO_ID = %s",
            [archivo_id],
        )
        row = cursor.fetchone()

    if row is None:
        raise ArchivoNoEncontrado()

    corte_id, fecha_corte, estado_corte = row
    if hasattr(fecha_corte, "date"):
        fecha_corte = fecha_corte.date()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT cr.TIPO_ARCHIVO, cr.NOMBRE_ARCHIVO, cr.N_FILAS, "
            "cr.FECHA_CARGA, cr.USUARIO_ID "
            "FROM NEXOVOLT.NV_CARGUE_RESULTADO cr "
            "WHERE cr.ARCHIVO_ID = %s "
            "ORDER BY cr.CARGUE_ID",
            [archivo_id],
        )
        cargue_rows = cursor.fetchall()

    if not cargue_rows:
        raise SinResultados()

    archivos_cargados = [
        {"nombre_archivo": r[1], "tipo_archivo": r[0], "n_filas": r[2]}
        for r in cargue_rows
    ]
    fecha_carga = cargue_rows[-1][3]
    usuario_id = cargue_rows[-1][4]

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.OBLIGACION_ID, i.NUMERO_OBLIGACION_TU, i.TIPO, i.CODIGO, i.DESCRIPCION "
            "FROM NEXOVOLT.NV_CARGUE_INCONSISTENCIA i "
            "JOIN NEXOVOLT.NV_CARGUE_RESULTADO cr ON cr.CARGUE_ID = i.CARGUE_ID "
            "WHERE cr.ARCHIVO_ID = %s "
            "ORDER BY i.ID",
            [archivo_id],
        )
        inc_rows = cursor.fetchall()

    all_inconsistencias = [
        {
            "obligacion_id": r[0],
            "numero_obligacion": r[1],
            "tipo": r[2],
            "codigo": r[3],
            "descripcion": r[4],
        }
        for r in inc_rows
    ]

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s",
            [corte_id],
        )
        recibidos = cursor.fetchone()[0]

    return _construir_resultado(
        archivo_id, corte_id, fecha_corte, estado_corte, usuario_id,
        fecha_carga, archivos_cargados, all_inconsistencias, recibidos,
    )


# ── RF20 / RF51 — Archivo plano del reporte total ─────────────────────────────

class CamposInvalidos(Exception):
    """Algún campo no cabe en su posición o no es de su tipo: no se genera el archivo."""
    def __init__(self, errores):
        super().__init__("Campos inválidos en el archivo para TransUnion")
        self.errores = errores


# Longitud declarada por el Manual v34 para el registro tipo 2; sus campos suman 929.
# Por confirmar con TransUnion: se toma de NV_PARAMETRO si existe la clave.
LONGITUD_TIPO2_MANUAL = 930
MOTIVO_NO_APTO = "Faltan los datos de la entidad ante TransUnion: el archivo sería rechazado."

_COLUMNAS_TIPO2 = (
    "OBLIGACION_ID", "NUMERO_OBLIGACION_TU", "TIPO_ID_TU", "NUMERO_IDENTIFICACION",
    "NOMBRE_TITULAR", "FECHA_LIMITE_PAGO", "CALIDAD", "ESTADO_TU", "EDAD_MORA", "ANIOS_MORA",
    "FECHA_INICIO", "FECHA_PAGO", "MODO_EXTINCION", "TIPO_PAGO", "PERIODICIDAD", "CUOTAS_MORA",
    "VALOR_INICIAL", "VALOR_MORA", "VALOR_SALDO", "VALOR_CUOTA", "OBLIGACION_REFINANCIADA",
    "CORREO", "CELULAR", "VALOR_REAL_PAGADO", "ELIMINADA", "DIAS_MORA",
)
# Los datos del titular se toman de NV_REPORTE_DETALLE (V_REPORTE_TU v2 aún no los expone).
_SQL_OBLIGACIONES_ARCHIVO = (
    "SELECT rd.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, rd.TIPO_ID_TU, rd.NUMERO_IDENTIFICACION, "
    "rd.NOMBRE_TITULAR, rd.FECHA_LIMITE_PAGO, rd.CALIDAD, rd.ESTADO_TU, rd.EDAD_MORA, "
    "TRUNC(NVL(rd.DIAS_MORA, 0) / 365), rd.FECHA_INICIO, rd.FECHA_PAGO, rd.MODO_EXTINCION, "
    "rd.TIPO_PAGO, rd.PERIODICIDAD, rd.CUOTAS_MORA, rd.VALOR_INICIAL, rd.VALOR_MORA, "
    "rd.VALOR_SALDO, rd.VALOR_CUOTA, rd.OBLIGACION_REFINANCIADA, rd.CORREO, rd.CELULAR, "
    "rd.VALOR_REAL_PAGADO, NVL(o.ELIMINADA, 'N'), rd.DIAS_MORA "
    "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
    "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
    "WHERE rd.CORTE_ID = %s ORDER BY o.NUMERO_OBLIGACION_TU"
)
_SQL_ARCHIVO = (
    "SELECT a.ARCHIVO_ID, a.CORTE_ID, c.FECHA_CORTE, a.NOMBRE, a.TIPO_REPORTE, "
    "a.FECHA_GENERACION, a.USUARIO_ID, a.N_REGISTROS, a.N_EXCLUIDAS, a.SALDO_TOTAL, "
    "a.APTO_ENVIO, a.ENVIADO, a.FECHA_ENVIO, c.ESTADO, "
    "(SELECT COUNT(*) FROM NEXOVOLT.NV_CARGUE_RESULTADO r WHERE r.ARCHIVO_ID = a.ARCHIVO_ID) "
    "FROM NEXOVOLT.NV_ARCHIVO a JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = a.CORTE_ID "
)


class _Blob:
    """Bytes como BLOB temporal: Oracle rechaza binds RAW de más de 32 KB (ORA-01460)."""
    def __init__(self, datos):
        self.datos = datos

    def bind_parameter(self, cursor):
        import oracledb
        return connection.connection.createlob(oracledb.DB_TYPE_BLOB, self.datos)


def _parametros(claves):
    marcadores = ", ".join(["%s"] * len(claves))
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT CLAVE, VALOR FROM NEXOVOLT.NV_PARAMETRO WHERE CLAVE IN ({marcadores})",
            list(claves),
        )
        return dict(cursor.fetchall())


def _leer_obligaciones_archivo(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(_SQL_OBLIGACIONES_ARCHIVO, [corte_id])
        return [dict(zip(_COLUMNAS_TIPO2, fila)) for fila in cursor.fetchall()]


def _reestructuraciones(filas):
    """{obligacion_nueva_id: (naturaleza, n)} a partir de (origen_id, nueva_id, naturaleza).

    n es la profundidad de la cadena de refinanciaciones (RF18, campo 46): la nueva de una
    refinanciacion cuya original fue a su vez la nueva de otra cuenta 2, y asi. Se calcula en
    Python y esta protegida contra ciclos. La naturaleza es la de la refinanciacion de la nueva.
    """
    origen_de = {}
    for origen_id, nueva_id, naturaleza in filas:
        origen_de.setdefault(nueva_id, (origen_id, naturaleza))
    resultado = {}
    for nueva_id, (_, naturaleza) in origen_de.items():
        visitadas, actual, n = {nueva_id}, nueva_id, 0
        while actual in origen_de:
            origen_id = origen_de[actual][0]
            n += 1
            if origen_id in visitadas:
                break
            visitadas.add(origen_id)
            actual = origen_id
        resultado[nueva_id] = (naturaleza, n)
    return resultado


def _completar_reestructuraciones(filas):
    """Agrega NATURALEZA_REESTR y N_REESTRUCTURACIONES (campos 45 y 46) a cada obligacion."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT OBLIGACION_ORIGEN_ID, OBLIGACION_NUEVA_ID, NATURALEZA "
            "FROM NEXOVOLT.NV_REFINANCIACION ORDER BY REFINANCIACION_ID"
        )
        vinculos = _reestructuraciones(cursor.fetchall())
    for fila in filas:
        naturaleza, n = vinculos.get(fila["OBLIGACION_ID"], (None, 0))
        fila["NATURALEZA_REESTR"] = naturaleza
        fila["N_REESTRUCTURACIONES"] = n
    return filas


def _fila_a_archivo(fila, nombres, longitud_tipo2, respaldo=None):
    (archivo_id, corte_id, fecha_corte, nombre, tipo_reporte, fecha_gen, usuario_id,
     n_registros, n_excluidas, saldo, apto, enviado, fecha_envio, estado, n_cargues) = fila
    return {
        "id": archivo_id,
        "corte_id": corte_id,
        "fecha_corte": fecha_str(fecha_corte),
        "nombre": nombre,
        "tipo_reporte": tipo_reporte,
        "fecha_generacion": timestamp_str(fecha_gen),
        "generado_por": nombres.get(usuario_id),
        "n_registros": n_registros,
        "total_registros": n_registros + 2,
        "n_excluidas": n_excluidas,
        "saldo_total": int(saldo),
        "longitud_registro_tipo2": longitud_tipo2,
        "apto_envio": apto == "S",
        "motivo_no_apto": None if apto == "S" else MOTIVO_NO_APTO,
        "enviado": enviado == "S",
        "fecha_envio": fecha_str(fecha_envio),
        "estado_corte": estado,
        "tiene_resultados": n_cargues > 0,
        "respaldo": respaldo,
    }


def _fila_a_respaldo(fila, nombres):
    (respaldo_id, archivo_id, corte_id, nombre_archivo, fecha_corte, fecha_respaldo,
     hash_sha256, tamano_bytes, obligaciones_fuente, pagos_fuente, usuario_id,
     verificado_en, integro, archivo_enviado) = fila
    return {
        "id": respaldo_id,
        "archivo_id": archivo_id,
        "corte_id": corte_id,
        "nombre_archivo": nombre_archivo,
        "fecha_corte": fecha_str(fecha_corte),
        "fecha_respaldo": timestamp_str(fecha_respaldo),
        "hash_sha256": hash_sha256.strip(),
        "tamano_bytes": int(tamano_bytes),
        "obligaciones_fuente": int(obligaciones_fuente),
        "pagos_fuente": int(pagos_fuente),
        "usuario": nombres.get(usuario_id),
        "verificado_en": timestamp_str(verificado_en),
        "integro": None if integro is None else integro == "S",
        "archivo_enviado": archivo_enviado == "S",
    }


def _longitud_tipo2():
    valor = _parametros(["LONGITUD_REGISTRO_TIPO2"]).get("LONGITUD_REGISTRO_TIPO2")
    return int(valor) if valor else LONGITUD_TIPO2_MANUAL


def _contar_pagos_fuente(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) "
            "FROM SAC.CLI_PAGOS p "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = %s "
            "WHERE p.FECHA_PAGO BETWEEN "
            "TO_NUMBER(TO_CHAR(TRUNC(c.FECHA_CORTE, 'MM'), 'J')) "
            "AND TO_NUMBER(TO_CHAR(c.FECHA_CORTE, 'J')) "
            "AND EXISTS ("
            "SELECT 1 FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
            "WHERE rd.CORTE_ID = c.CORTE_ID "
            "AND o.CLIENTE_ID = p.CLIENTE_ID "
            "AND o.NUMERO_PROCESO = p.NUMERO_PROCESO)",
            [corte_id],
        )
        return int(cursor.fetchone()[0] or 0)


def listar_archivos(corte_id=None, archivo_id=None):
    donde, params = "", []
    if archivo_id is not None:
        donde, params = "WHERE a.ARCHIVO_ID = %s ", [archivo_id]
    elif corte_id is not None:
        donde, params = "WHERE a.CORTE_ID = %s ", [corte_id]
    with connection.cursor() as cursor:
        cursor.execute(_SQL_ARCHIVO + donde + "ORDER BY a.ARCHIVO_ID DESC", params)
        filas = cursor.fetchall()
    ids = {f[6] for f in filas if f[6] is not None}
    nombres = dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre")) if ids else {}
    respaldos = _respaldos_por_archivo({f[0] for f in filas})
    longitud = _longitud_tipo2()
    return [
        _fila_a_archivo(f, nombres, longitud, respaldos.get(f[0]))
        for f in filas
    ]


_SQL_RESPALDOS = (
    "SELECT r.RESPALDO_ID, r.ARCHIVO_ID, r.CORTE_ID, a.NOMBRE, c.FECHA_CORTE, "
    "r.FECHA_RESPALDO, r.HASH_SHA256, r.TAMANO_BYTES, r.OBLIGACIONES_FUENTE, "
    "r.PAGOS_FUENTE, r.USUARIO_ID, r.VERIFICADO_EN, r.INTEGRO, a.ENVIADO "
    "FROM NEXOVOLT.NV_RESPALDO_ARCHIVO r "
    "JOIN NEXOVOLT.NV_ARCHIVO a ON a.ARCHIVO_ID = r.ARCHIVO_ID "
    "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = r.CORTE_ID "
)


def _respaldos_por_archivo(archivo_ids):
    if not archivo_ids:
        return {}
    marcadores = ", ".join(["%s"] * len(archivo_ids))
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT RESPALDO_ID, ARCHIVO_ID, CORTE_ID, NOMBRE, FECHA_CORTE, "
            "FECHA_RESPALDO, HASH_SHA256, TAMANO_BYTES, OBLIGACIONES_FUENTE, "
            "PAGOS_FUENTE, USUARIO_ID, VERIFICADO_EN, INTEGRO, ENVIADO "
            "FROM (SELECT r.RESPALDO_ID, r.ARCHIVO_ID, r.CORTE_ID, a.NOMBRE, "
            "c.FECHA_CORTE, r.FECHA_RESPALDO, r.HASH_SHA256, r.TAMANO_BYTES, "
            "r.OBLIGACIONES_FUENTE, r.PAGOS_FUENTE, r.USUARIO_ID, r.VERIFICADO_EN, "
            "r.INTEGRO, a.ENVIADO, ROW_NUMBER() OVER (PARTITION BY r.ARCHIVO_ID "
            "ORDER BY r.FECHA_RESPALDO DESC, r.RESPALDO_ID DESC) AS POSICION "
            "FROM NEXOVOLT.NV_RESPALDO_ARCHIVO r "
            "JOIN NEXOVOLT.NV_ARCHIVO a ON a.ARCHIVO_ID = r.ARCHIVO_ID "
            "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = r.CORTE_ID "
            f"WHERE r.ARCHIVO_ID IN ({marcadores})) WHERE POSICION = 1",
            sorted(archivo_ids),
        )
        filas = cursor.fetchall()
    usuario_ids = {f[10] for f in filas if f[10] is not None}
    nombres = dict(Usuario.objects.filter(pk__in=usuario_ids).values_list("pk", "nombre")) \
        if usuario_ids else {}
    resultado = {}
    for fila in filas:
        respaldo = _fila_a_respaldo(fila, nombres)
        archivo_id = respaldo.pop("archivo_id")
        respaldo.pop("corte_id")
        respaldo.pop("nombre_archivo")
        respaldo.pop("fecha_corte")
        respaldo.pop("archivo_enviado")
        resultado[archivo_id] = respaldo
    return resultado


def listar_respaldos():
    with connection.cursor() as cursor:
        cursor.execute(_SQL_RESPALDOS + "ORDER BY r.FECHA_RESPALDO DESC, r.RESPALDO_ID DESC")
        filas = cursor.fetchall()
    usuario_ids = {f[10] for f in filas if f[10] is not None}
    nombres = dict(Usuario.objects.filter(pk__in=usuario_ids).values_list("pk", "nombre")) \
        if usuario_ids else {}
    return [_fila_a_respaldo(fila, nombres) for fila in filas]


def verificar_respaldo(respaldo_id, usuario=None):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT HASH_SHA256, CONTENIDO FROM NEXOVOLT.NV_RESPALDO_ARCHIVO "
            "WHERE RESPALDO_ID = %s",
            [respaldo_id],
        )
        fila = cursor.fetchone()
    if fila is None:
        raise RespaldoNoEncontrado()
    contenido = fila[1].read() if hasattr(fila[1], "read") else fila[1]
    contenido = bytes(contenido or b"")
    integro = hashlib.sha256(contenido).hexdigest() == fila[0].strip().lower()
    verificado_en = ahora_para_bd()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE NEXOVOLT.NV_RESPALDO_ARCHIVO "
            "SET VERIFICADO_EN = %s, INTEGRO = %s WHERE RESPALDO_ID = %s",
            [verificado_en, "S" if integro else "N", respaldo_id],
        )
    with tolerar_fallo_bitacora("RESPALDO_VERIFICADO"):
        registrar_bitacora(
            "RESPALDO_VERIFICADO",
            "NV_RESPALDO_ARCHIVO",
            str(respaldo_id),
            f"Integridad {'correcta' if integro else 'incorrecta'}",
            usuario=usuario,
        )
    return {
        "id": respaldo_id,
        "verificado_en": timestamp_str(verificado_en),
        "integro": integro,
    }


def contenido_respaldo(respaldo_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.NOMBRE, r.CONTENIDO, r.HASH_SHA256 "
            "FROM NEXOVOLT.NV_RESPALDO_ARCHIVO r "
            "JOIN NEXOVOLT.NV_ARCHIVO a ON a.ARCHIVO_ID = r.ARCHIVO_ID "
            "WHERE r.RESPALDO_ID = %s",
            [respaldo_id],
        )
        fila = cursor.fetchone()
    if fila is None:
        raise RespaldoNoEncontrado()
    contenido = fila[1].read() if hasattr(fila[1], "read") else fila[1]
    return fila[0], bytes(contenido or b""), fila[2].strip()


def generar_archivo(corte_id, usuario=None):
    from cartera.archivo_plano import armar_archivo
    from parametros.servicios import datos_entidad

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ESTADO, FECHA_CORTE FROM NEXOVOLT.NV_CORTE WHERE CORTE_ID = %s", [corte_id]
        )
        row = cursor.fetchone()
    if row is None:
        raise CorteNoEncontrado()
    estado, fecha_corte = row
    if estado != "VALIDADO":
        raise CorteNoEsValidado()
    if hasattr(fecha_corte, "date"):
        fecha_corte = fecha_corte.date()

    params = _parametros(["CODIGO_PAQUETE", "TIPO_REPORTE", "CATEGORIA_SERVICIO", "DIVISOR_VALORES"])
    entidad = datos_entidad()
    cabecera = {
        "codigo_paquete": params.get("CODIGO_PAQUETE"),
        "tipo_reporte": params.get("TIPO_REPORTE"),
        "categoria_servicios": params.get("CATEGORIA_SERVICIO"),
        "tipo_entidad": entidad["tipo_entidad"],
        "codigo_entidad": entidad["codigo_entidad"],
        "codigo_sucursal": entidad["codigo_sucursal"],
        "fecha_corte": fecha_corte,
    }
    filas = _completar_reestructuraciones(_leer_obligaciones_archivo(corte_id))
    reportadas = [f for f in filas if f["ELIMINADA"] != "S"]
    pagos_fuente = _contar_pagos_fuente(corte_id)
    contenido, errores = armar_archivo(
        cabecera, reportadas, int(params.get("DIVISOR_VALORES") or 1000), _longitud_tipo2()
    )
    if errores:
        raise CamposInvalidos(errores)

    nombre = f"{entidad['prefijo_archivo']}{fecha_corte:%Y%m%d}"
    apto = "N" if entidad["con_marcador"] else "S"
    saldo = sum(int(f["VALOR_SALDO"] or 0) for f in reportadas)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT NEXOVOLT.SEQ_NV_ARCHIVO.NEXTVAL FROM DUAL")
            archivo_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_ARCHIVO (ARCHIVO_ID, CORTE_ID, NOMBRE, FECHA_GENERACION, "
                "USUARIO_ID, TIPO_REPORTE, N_REGISTROS, N_EXCLUIDAS, SALDO_TOTAL, APTO_ENVIO, "
                "ENVIADO, CONTENIDO) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'N', %s)",
                [archivo_id, corte_id, nombre, ahora_para_bd(), getattr(usuario, "pk", None),
                 cabecera["tipo_reporte"], len(reportadas), len(filas) - len(reportadas), saldo,
                 apto, _Blob(contenido)],
            )
            cursor.execute("SELECT NEXOVOLT.SEQ_NV_RESPALDO_ARCHIVO.NEXTVAL FROM DUAL")
            respaldo_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_RESPALDO_ARCHIVO "
                "(RESPALDO_ID, ARCHIVO_ID, CORTE_ID, CONTENIDO, HASH_SHA256, TAMANO_BYTES, "
                "OBLIGACIONES_FUENTE, PAGOS_FUENTE, USUARIO_ID) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    respaldo_id, archivo_id, corte_id, _Blob(contenido),
                    hashlib.sha256(contenido).hexdigest(), len(contenido), len(filas),
                    pagos_fuente, getattr(usuario, "pk", None),
                ],
            )
    return listar_archivos(archivo_id=archivo_id)[0]


def contenido_archivo(archivo_id):
    """(nombre, bytes) del archivo tal cual se carga en STRANSFER."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NOMBRE, CONTENIDO FROM NEXOVOLT.NV_ARCHIVO WHERE ARCHIVO_ID = %s", [archivo_id]
        )
        row = cursor.fetchone()
    if row is None:
        raise ArchivoNoEncontrado()
    nombre, contenido = row
    if hasattr(contenido, "read"):
        contenido = contenido.read()
    return nombre, bytes(contenido or b"")
