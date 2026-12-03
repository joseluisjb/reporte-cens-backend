"""Aviso previo, revisión jurídica y retención de una obligación (contrato 0.11).

Lo usan la consulta de una obligación (RF32, `GET /obligaciones/{id}/cumplimiento/`) y los reportes
complementarios (RF33). Las reglas son las de la guía (`docs/CAMBIOS_GUIA_TU.md` del frontend):

- Aviso previo (RF36, C-39): entre el aviso y el corte deben pasar al menos `PLAZO_AVISO_PREVIO` días
  calendario (20 por la Ley 2157; parámetro de NV_PARAMETRO). Un aviso rebotado no cuenta.
- Revisión jurídica (RF56 propuesto, C-41): alerta si el primer reporte negativo llegaría más de 18
  meses después de la fecha de exigibilidad, o si pasaron 8 años o más (dato caducado).
- Retención: una obligación en mora sin aviso a tiempo, o con alerta jurídica sin un concepto que
  autorice reportar, no va en el archivo de ese corte.

Las rutas para enviar avisos (RF36, RF37) y registrar conceptos (RF56) no están aquí: son de la parte
de aviso previo y revisión jurídica. Este módulo solo lee NV_AVISO_PREVIO y NV_CONCEPTO_JURIDICO
(script 28).
"""
from datetime import timedelta

from django.db import connection

from config.formatos import fecha_str
from usuarios.models import Usuario

PLAZO_AVISO_POR_DEFECTO = 20
MESES_PRIMER_REPORTE = 18
MESES_CADUCIDAD = 96
_DIAS_POR_MES = 30.44
_ESTADOS_CIERRE = ("02", "07")
_CORTES_ENVIADOS = "('ENVIADO', 'ENVIADO_CON_INCONSISTENCIAS')"


class ObligacionNoEncontrada(Exception):
    pass


def _como_fecha(valor):
    if valor is None:
        return None
    return valor.date() if hasattr(valor, "date") else valor


# ── Reglas (sin base de datos) ────────────────────────────────────────────────

def situacion_aviso(avisos, fecha_corte, plazo):
    """A_TIEMPO, FUERA_DE_PLAZO, REBOTADO o SIN_AVISO para un corte.

    `avisos`: dicts con `id`, `fecha` (date) y `estado`. Devuelve (situacion, aviso, puede_reportar_desde).
    """
    limite = fecha_corte - timedelta(days=plazo)
    ordenados = sorted(avisos, key=lambda a: (a["fecha"], a["id"]), reverse=True)
    validos = [a for a in ordenados if a["estado"] != "REBOTADO"]
    a_tiempo = next((a for a in validos if a["fecha"] <= limite), None)
    if a_tiempo:
        return "A_TIEMPO", a_tiempo, a_tiempo["fecha"] + timedelta(days=plazo)
    if validos:
        return "FUERA_DE_PLAZO", validos[0], validos[0]["fecha"] + timedelta(days=plazo)
    if ordenados:
        return "REBOTADO", ordenados[0], None
    return "SIN_AVISO", None, None


def meses_entre(desde, hasta):
    return int((hasta - desde).days // _DIAS_POR_MES)


def alerta_juridica(fecha_exigibilidad, reportada_en_negativo, en_mora, fecha_corte):
    """DATO_CADUCADO, PRIMER_REPORTE_TARDIO o None."""
    if fecha_exigibilidad is None or not en_mora:
        return None
    meses = meses_entre(fecha_exigibilidad, fecha_corte)
    if meses >= MESES_CADUCIDAD:
        return "DATO_CADUCADO"
    if not reportada_en_negativo and meses > MESES_PRIMER_REPORTE:
        return "PRIMER_REPORTE_TARDIO"
    return None


def retencion(en_mora, alerta, concepto, situacion):
    """REVISION_JURIDICA, AVISO_PREVIO o None (puede reportarse)."""
    if not en_mora:
        return None
    if alerta and (concepto or {}).get("decision") != "REPORTAR":
        return "REVISION_JURIDICA"
    if situacion != "A_TIEMPO":
        return "AVISO_PREVIO"
    return None


def enmascarar_contacto(medio, contacto):
    """Correo: primera letra y dominio. SMS: últimos 4 dígitos. Carta: no se muestra la dirección."""
    texto = str(contacto or "").strip()
    if medio == "CORREO":
        usuario, arroba, dominio = texto.partition("@")
        return f"{usuario[:1]}•••••@{dominio}" if arroba and usuario else "•••••"
    if medio == "SMS":
        digitos = "".join(c for c in texto if c.isdigit())
        return f"3•• ••• {digitos[-4:]}" if len(digitos) >= 4 else "•••••"
    return f"Dirección registrada (•••{texto[-2:]})" if len(texto) >= 2 else "Dirección registrada"


# ── Lecturas ──────────────────────────────────────────────────────────────────

def plazo_aviso():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT VALOR FROM NEXOVOLT.NV_PARAMETRO WHERE CLAVE = %s", ["PLAZO_AVISO_PREVIO"]
        )
        fila = cursor.fetchone()
    try:
        return int(fila[0]) if fila else PLAZO_AVISO_POR_DEFECTO
    except (TypeError, ValueError):
        return PLAZO_AVISO_POR_DEFECTO


def _nombres(ids):
    ids = {i for i in ids if i is not None}
    return dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre")) if ids else {}


_SQL_AVISOS = (
    "SELECT AVISO_ID, OBLIGACION_ID, NUMERO_OBLIGACION, FECHA, MEDIO, CONTACTO, ESTADO, USUARIO_ID "
    "FROM NEXOVOLT.NV_AVISO_PREVIO "
)


def _filas_a_avisos(filas):
    nombres = _nombres(f[7] for f in filas)
    return [
        {
            "id": int(f[0]),
            "obligacion_id": int(f[1]) if f[1] is not None else None,
            "numero_obligacion": f[2],
            "fecha": _como_fecha(f[3]),
            "medio": f[4],
            "contacto": enmascarar_contacto(f[4], f[5]),
            "estado": f[6],
            "enviado_por": nombres.get(f[7]),
        }
        for f in filas
    ]


def avisos_de(numero_obligacion):
    with connection.cursor() as cursor:
        cursor.execute(
            _SQL_AVISOS + "WHERE NUMERO_OBLIGACION = %s ORDER BY FECHA DESC, AVISO_ID DESC",
            [numero_obligacion],
        )
        return _filas_a_avisos(cursor.fetchall())


def listar_avisos(numeros=None):
    """Todos los avisos (o los de esos números), del más reciente al más antiguo."""
    sql, params = _SQL_AVISOS, []
    if numeros is not None:
        if not numeros:
            return []
        sql += "WHERE NUMERO_OBLIGACION IN (" + ", ".join(["%s"] * len(numeros)) + ") "
        params = list(numeros)
    with connection.cursor() as cursor:
        cursor.execute(sql + "ORDER BY FECHA DESC, AVISO_ID DESC", params)
        return _filas_a_avisos(cursor.fetchall())


def conceptos_juridicos():
    """El concepto más reciente de cada número de obligación."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NUMERO_OBLIGACION, DECISION, REFERENCIA, FECHA, OBSERVACION, USUARIO_ID "
            "FROM NEXOVOLT.NV_CONCEPTO_JURIDICO ORDER BY FECHA_REGISTRO, CONCEPTO_ID"
        )
        filas = cursor.fetchall()
    nombres = _nombres(f[5] for f in filas)
    conceptos = {}
    for numero, decision, referencia, fecha, observacion, usuario_id in filas:
        conceptos[numero] = {
            "decision": decision,
            "referencia": referencia,
            "fecha": fecha_str(fecha),
            "observacion": observacion or "",
            "registrado_por": nombres.get(usuario_id),
        }
    return conceptos


def _ultimo_corte_ciclo():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID FROM NEXOVOLT.NV_CICLO ORDER BY FECHA_EJEC DESC FETCH FIRST 1 ROW ONLY"
        )
        fila = cursor.fetchone()
    return fila[0] if fila else None


# Filas del corte con lo que necesitan las reglas; la última columna dice si ya se reportó en negativo
# en un corte enviado anterior a este.
_SQL_FILAS_CORTE = (
    "SELECT o.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, rd.NOMBRE_TITULAR, rd.ESTADO_TU, "
    "rd.VALOR_MORA, rd.DIAS_MORA, NVL(o.ELIMINADA, 'N'), c.FECHA_CORTE, "
    "(SELECT CASE WHEN COUNT(*) > 0 THEN 'S' ELSE 'N' END "
    " FROM NEXOVOLT.NV_REPORTE_DETALLE ra JOIN NEXOVOLT.NV_CORTE ca ON ca.CORTE_ID = ra.CORTE_ID "
    " WHERE ra.OBLIGACION_ID = o.OBLIGACION_ID AND ra.VALOR_MORA > 0 "
    f" AND ca.ESTADO IN {_CORTES_ENVIADOS} AND ca.FECHA_CORTE < c.FECHA_CORTE) "
    "FROM NEXOVOLT.NV_OBLIGACION o "
    "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
    "JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = rd.CORTE_ID "
    "WHERE rd.CORTE_ID = %s "
)


def _fila_a_obligacion(f):
    fecha_corte = _como_fecha(f[7])
    valor_mora = int(f[4] or 0)
    dias_mora = int(f[5] or 0)
    en_mora = valor_mora > 0 and f[6] != "S" and f[3] not in _ESTADOS_CIERRE
    return {
        "obligacion_id": int(f[0]),
        "numero_obligacion": f[1],
        "nombre_titular": f[2],
        "estado_tu": f[3],
        "valor_mora": valor_mora,
        "en_mora": en_mora,
        "fecha_corte": fecha_corte,
        # Vencimiento de la cuota impaga más antigua (como el campo 18 del archivo, RF49).
        "fecha_exigibilidad": fecha_corte - timedelta(days=dias_mora) if dias_mora > 0 else None,
        "reportada_en_negativo": f[8] == "S",
    }


def _evaluar(obligacion, avisos, concepto, plazo):
    fecha_corte = obligacion["fecha_corte"]
    situacion, puede_desde = None, None
    if obligacion["en_mora"]:
        situacion, _, puede_desde = situacion_aviso(avisos, fecha_corte, plazo)
    alerta = alerta_juridica(
        obligacion["fecha_exigibilidad"], obligacion["reportada_en_negativo"],
        obligacion["en_mora"], fecha_corte,
    )
    return {
        "situacion_aviso": situacion,
        "puede_reportar_desde": puede_desde,
        "alerta_juridica": alerta,
        "retencion": retencion(obligacion["en_mora"], alerta, concepto, situacion),
    }


def obtener_cumplimiento(obligacion_id):
    """CumplimientoObligacion del contrato para el último corte con ciclo."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NUMERO_OBLIGACION_TU FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID = %s",
            [obligacion_id],
        )
        fila = cursor.fetchone()
    if fila is None:
        raise ObligacionNoEncontrada()
    numero = fila[0]
    avisos = avisos_de(numero)
    concepto = conceptos_juridicos().get(numero)

    corte_id = _ultimo_corte_ciclo()
    obligacion = None
    if corte_id is not None:
        with connection.cursor() as cursor:
            cursor.execute(_SQL_FILAS_CORTE + "AND rd.OBLIGACION_ID = %s", [corte_id, obligacion_id])
            fila = cursor.fetchone()
        obligacion = _fila_a_obligacion(fila) if fila else None

    evaluacion = (
        _evaluar(obligacion, avisos, concepto, plazo_aviso()) if obligacion
        else {"situacion_aviso": None, "puede_reportar_desde": None, "alerta_juridica": None,
              "retencion": None}
    )
    return {
        "fecha_corte": fecha_str(obligacion["fecha_corte"]) if obligacion else None,
        "en_mora": bool(obligacion and obligacion["en_mora"]),
        "situacion_aviso": evaluacion["situacion_aviso"],
        "puede_reportar_desde": fecha_str(evaluacion["puede_reportar_desde"]),
        "alerta_juridica": evaluacion["alerta_juridica"],
        "concepto_juridico": concepto,
        "retencion": evaluacion["retencion"],
        "avisos": [aviso_a_contrato(a) for a in avisos],
    }


def aviso_a_contrato(aviso):
    return {**aviso, "fecha": fecha_str(aviso["fecha"])}


def cumplimiento_corte(corte_id):
    """Cada obligación del corte con su situación de aviso, alerta jurídica y retención (RF33)."""
    with connection.cursor() as cursor:
        cursor.execute(_SQL_FILAS_CORTE + "ORDER BY o.NUMERO_OBLIGACION_TU", [corte_id])
        filas = cursor.fetchall()
    obligaciones = [_fila_a_obligacion(f) for f in filas]
    if not obligaciones:
        return []
    avisos = listar_avisos([o["numero_obligacion"] for o in obligaciones])
    por_numero = {}
    for aviso in avisos:
        por_numero.setdefault(aviso["numero_obligacion"], []).append(aviso)
    conceptos = conceptos_juridicos()
    plazo = plazo_aviso()
    resultado = []
    for o in obligaciones:
        concepto = conceptos.get(o["numero_obligacion"])
        resultado.append({
            **o,
            **_evaluar(o, por_numero.get(o["numero_obligacion"], []), concepto, plazo),
            "concepto_juridico": concepto,
        })
    return resultado
