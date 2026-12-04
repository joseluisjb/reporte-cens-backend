"""Reportes complementarios en Excel o PDF (RF33, pantalla 17, contrato 0.11).

Cada reporte se genera al pedirlo, se guarda en NV_REPORTE_COMPLEMENTARIO (script 29) con su contenido
y queda en la auditoría como `exportacion`. La descarga devuelve el mismo archivo que se generó. Las
identificaciones van enmascaradas.
"""
import io

from django.db import connection, transaction

from cartera.servicios import _Blob
from ciclo import cumplimiento
from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from config.estados_tu import nombre_estado
from config.formatos import ahora_para_bd, fecha_str, timestamp_str
from usuarios.models import Usuario

TIPOS = {
    "RESUMEN_CARTERA": (
        "Resumen de cartera", "Obligaciones, saldo y mora por estado y por edad de mora"),
    "INCONSISTENCIAS": (
        "Obligaciones con inconsistencias",
        "Cambios rechazados, validaciones del corte y respuestas de TransUnion"),
    "OBLIGACIONES_EN_MORA": (
        "Obligaciones en mora", "Valor en mora, días, edad y cuotas en mora de cada obligación"),
    "DEUDORES_ALTO_RIESGO": (
        "Deudores de alto riesgo", "Score, nivel y variables de los deudores sobre el umbral"),
    "AVISOS_PREVIOS": (
        "Avisos previos al deudor", "Fecha, medio, contacto y estado de cada aviso enviado"),
    "REVISION_JURIDICA": (
        "Revisión jurídica", "Obligaciones con alerta jurídica y el concepto registrado"),
}
HISTORICO = "HISTORICO_OBLIGACION"
NOMBRE_HISTORICO = "Histórico de la obligación"
FORMATOS = ("XLSX", "PDF")
TIPO_CONTENIDO = {
    "XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "PDF": "application/pdf",
}
_TOPE_FILAS = 50000
_ALERTAS = {
    "PRIMER_REPORTE_TARDIO": "Primer reporte negativo tardío",
    "DATO_CADUCADO": "Dato negativo caducado",
}
_RETENCIONES = {
    "AVISO_PREVIO": "Sin aviso previo a tiempo",
    "REVISION_JURIDICA": "Pendiente de revisión jurídica",
}
_MEDIOS = {"CORREO": "Correo electrónico", "SMS": "SMS", "CARTA": "Carta"}


class CorteNoEncontrado(Exception):
    pass


class ObligacionNoEncontrada(Exception):
    pass


class ReporteNoEncontrado(Exception):
    pass


# ── Cortes ────────────────────────────────────────────────────────────────────

def _cortes():
    """Cortes que se pueden elegir (sin anulados), del más reciente al más antiguo."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CORTE_ID, FECHA_CORTE FROM NEXOVOLT.NV_CORTE "
            "WHERE ESTADO != 'ANULADO' ORDER BY FECHA_CORTE DESC, CORTE_ID DESC"
        )
        return [{"corte_id": int(f[0]), "fecha_corte": fecha_str(f[1])} for f in cursor.fetchall()]


def _elegir_corte(cortes, corte_id):
    if corte_id is None:
        if not cortes:
            raise CorteNoEncontrado()
        return cortes[0]
    corte = next((c for c in cortes if c["corte_id"] == corte_id), None)
    if corte is None:
        raise CorteNoEncontrado()
    return corte


# ── Tablas de cada reporte: [encabezados, *filas] ─────────────────────────────

def _texto_seguro(valor):
    # Excel ejecuta como fórmula un texto que empieza por = + - @ (inyección de fórmulas).
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def _resumen_cartera(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rd.ESTADO_TU, NVL(rd.EDAD_MORA, '00'), COUNT(*), "
            "NVL(SUM(rd.VALOR_SALDO), 0), NVL(SUM(rd.VALOR_MORA), 0) "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE rd "
            "JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = rd.OBLIGACION_ID "
            "WHERE rd.CORTE_ID = %s AND NVL(o.ELIMINADA, 'N') = 'N' "
            "GROUP BY rd.ESTADO_TU, NVL(rd.EDAD_MORA, '00')",
            [corte_id],
        )
        grupos = cursor.fetchall()

    def sumar(indice):
        totales = {}
        for g in grupos:
            t = totales.setdefault(g[indice], [0, 0, 0])
            t[0] += int(g[2])
            t[1] += int(g[3])
            t[2] += int(g[4])
        return sorted(totales.items())

    return [
        ["Agrupación", "Obligaciones", "Saldo", "Valor en mora"],
        *[[f"Estado {e} · {nombre_estado(e)}", *t] for e, t in sumar(0)],
        *[[f"Edad de mora {e}", *t] for e, t in sumar(1)],
    ]


def _inconsistencias(corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.NUMERO_OBLIGACION_TU, i.REGLA, i.MENSAJE "
            "FROM NEXOVOLT.NV_INCONSISTENCIA i "
            "LEFT JOIN NEXOVOLT.NV_OBLIGACION o ON o.OBLIGACION_ID = i.OBLIGACION_ID "
            "WHERE i.CORTE_ID = %s ORDER BY o.NUMERO_OBLIGACION_TU, i.INCONSISTENCIA_ID",
            [corte_id],
        )
        del_corte = cursor.fetchall()
        cursor.execute(
            "SELECT NUMERO_OBLIGACION_TU, CODIGO, DESCRIPCION "
            "FROM NEXOVOLT.NV_CARGUE_INCONSISTENCIA WHERE CORTE_ID = %s "
            "ORDER BY NUMERO_OBLIGACION_TU, ID",
            [corte_id],
        )
        de_transunion = cursor.fetchall()
    retenidas = [o for o in cumplimiento.cumplimiento_corte(corte_id) if o["retencion"]]
    return [
        ["N° Obligación", "Origen", "Detalle"],
        *[[n or "", "Validación del corte", f"{r or ''} {m or ''}".strip()] for n, r, m in del_corte],
        *[[n or "", "Respuesta de TransUnion", f"{c or ''} {d or ''}".strip()]
          for n, c, d in de_transunion],
        *[[o["numero_obligacion"], "Retenida del archivo", _RETENCIONES[o["retencion"]]]
          for o in retenidas],
    ]


def _obligaciones_en_mora(corte_id):
    from ciclo.servicios import listar_obligaciones

    filas = listar_obligaciones(_TOPE_FILAS, 0, corte_id=corte_id)["resultados"]
    return [
        ["N° Obligación", "Titular", "NIT/CC", "Valor en mora", "Días de mora", "Edad de mora",
         "Cuotas en mora"],
        *[
            [f["numero_obligacion"], f["nombre_titular"], f["numero_identificacion"],
             f["valor_mora"], f["dias_mora"], f["edad_mora"], f["cuotas_mora"]]
            for f in filas if f["valor_mora"] > 0 and not f["cerrada"]
        ],
    ]


def _deudores_alto_riesgo(corte_id):
    from ciclo.score_servicios import obtener_score_cartera

    cartera = obtener_score_cartera(nivel="ALTO", corte_id=corte_id)
    return [
        ["Deudor", "NIT/CC", "Score", "Nivel", "Veces en mora",
         "Monto promedio adeudado", "Tendencia (cuotas)", "Pagos parciales"],
        *[
            [
                deudor["nombre_deudor"],
                deudor["numero_identificacion"],
                deudor["score"],
                deudor["nivel"],
                deudor["variables"]["veces_en_mora"],
                deudor["variables"]["monto_promedio_adeudado"],
                deudor["variables"]["tendencia_cuotas"],
                deudor["variables"]["pagos_parciales"],
            ]
            for deudor in cartera["resultados"]
        ],
    ]


def _avisos_previos(_corte_id):
    avisos = cumplimiento.listar_avisos()
    return [
        ["N° Obligación", "Fecha", "Medio", "Contacto", "Estado"],
        *[[a["numero_obligacion"], fecha_str(a["fecha"]), _MEDIOS.get(a["medio"], a["medio"]),
           a["contacto"], a["estado"]] for a in avisos],
    ]


def _revision_juridica(corte_id):
    casos = [o for o in cumplimiento.cumplimiento_corte(corte_id) if o["alerta_juridica"]]

    def concepto(c):
        if not c:
            return "Pendiente"
        return "Autorizado para reportar" if c["decision"] == "REPORTAR" else "No reportar"

    return [
        ["N° Obligación", "Titular", "Alerta", "Fecha de exigibilidad", "Valor en mora", "Concepto"],
        *[[o["numero_obligacion"], o["nombre_titular"], _ALERTAS[o["alerta_juridica"]],
           fecha_str(o["fecha_exigibilidad"]), o["valor_mora"], concepto(o["concepto_juridico"])]
          for o in casos],
    ]


def _historico(obligacion_id):
    from historial.servicios import linea_tiempo_deudor

    eventos = linea_tiempo_deudor(obligacion_id)
    filas = []
    for e in eventos:
        dias = int(e["dias_mora"] or 0)
        novedad = (
            f"{dias} días en mora, {int(e['cuotas_mora'] or 0)} cuotas" if dias > 0 else "Al día"
        )
        filas.append([
            fecha_str(e["fecha_corte"]), f"{e['estado_tu']} · {nombre_estado(e['estado_tu'])}",
            e["edad_mora"] or "00", novedad,
        ])
    return [["Fecha de corte", "Estado", "Edad de mora", "Novedad"], *filas]


_TABLAS = {
    "RESUMEN_CARTERA": _resumen_cartera,
    "INCONSISTENCIAS": _inconsistencias,
    "OBLIGACIONES_EN_MORA": _obligaciones_en_mora,
    "DEUDORES_ALTO_RIESGO": _deudores_alto_riesgo,
    "AVISOS_PREVIOS": _avisos_previos,
    "REVISION_JURIDICA": _revision_juridica,
}


def _tabla(tipo, corte_id=None, obligacion_id=None):
    if tipo == HISTORICO:
        return _historico(obligacion_id)
    return _TABLAS[tipo](corte_id)


# ── Archivos ──────────────────────────────────────────────────────────────────

def a_xlsx(tabla, titulo):
    from openpyxl import Workbook

    libro = Workbook(write_only=True)
    # Excel no acepta en el nombre de la hoja : \ / ? * [ ] ni más de 31 caracteres.
    hoja = libro.create_sheet("".join(c for c in titulo if c not in ':\\/?*[]')[:31] or "Reporte")
    for fila in tabla:
        hoja.append([_texto_seguro(v) for v in fila])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


_LINEAS_POR_PAGINA = 44
_ANCHO_LINEA = 150


def _escapar_pdf(texto):
    return texto.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def a_pdf(tabla, titulo):
    """PDF de texto (Helvetica, A4 horizontal) sin librerías: una línea por fila."""
    lineas = [titulo, ""] + [" | ".join("" if v is None else str(v) for v in f) for f in tabla]
    lineas = [ln if len(ln) <= _ANCHO_LINEA else ln[: _ANCHO_LINEA - 1] + "…" for ln in lineas]
    paginas = [lineas[i:i + _LINEAS_POR_PAGINA] for i in range(0, len(lineas), _LINEAS_POR_PAGINA)]

    objetos = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + i * 2} 0 R" for i in range(len(paginas)))
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(paginas)} >>".encode())
    fuente = len(paginas) * 2 + 3
    for i, pagina in enumerate(paginas):
        texto = "\n".join(
            ("" if j == 0 else "0 -12 Td ") + f"({_escapar_pdf(linea)}) Tj"
            for j, linea in enumerate(pagina)
        )
        flujo = f"BT /F1 9 Tf 36 560 Td\n{texto}\nET".encode("cp1252", errors="replace")
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] "
            f"/Resources << /Font << /F1 {fuente} 0 R >> >> /Contents {4 + i * 2} 0 R >>".encode()
        )
        objetos.append(
            f"<< /Length {len(flujo)} >>\nstream\n".encode() + flujo + b"\nendstream"
        )
    objetos.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                   b"/Encoding /WinAnsiEncoding >>")

    salida = bytearray(b"%PDF-1.4\n")
    posiciones = []
    for n, contenido in enumerate(objetos, start=1):
        posiciones.append(len(salida))
        salida += f"{n} 0 obj\n".encode() + contenido + b"\nendobj\n"
    inicio_xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    salida += "".join(f"{p:010d} 00000 n \n" for p in posiciones).encode()
    salida += (f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n"
               f"startxref\n{inicio_xref}\n%%EOF\n").encode()
    return bytes(salida)


# ── API del módulo ────────────────────────────────────────────────────────────

def tipos_disponibles(corte_id=None):
    cortes = _cortes()
    corte = _elegir_corte(cortes, corte_id)
    return {
        "corte_id": corte["corte_id"],
        "fecha_corte": corte["fecha_corte"],
        "cortes": cortes,
        "tipos": [
            {"tipo": tipo, "nombre": nombre, "descripcion": descripcion,
             "filas": len(_tabla(tipo, corte_id=corte["corte_id"])) - 1}
            for tipo, (nombre, descripcion) in TIPOS.items()
        ],
    }


_SQL_REPORTE = (
    "SELECT r.REPORTE_ID, r.TIPO, r.NOMBRE, r.CORTE_ID, c.FECHA_CORTE, r.OBLIGACION_ID, "
    "r.FORMATO, r.FILAS, r.USUARIO_ID, r.FECHA_GENERACION "
    "FROM NEXOVOLT.NV_REPORTE_COMPLEMENTARIO r "
    "LEFT JOIN NEXOVOLT.NV_CORTE c ON c.CORTE_ID = r.CORTE_ID "
)


def _filas_a_reportes(filas):
    ids = {f[8] for f in filas if f[8] is not None}
    nombres = dict(Usuario.objects.filter(pk__in=ids).values_list("pk", "nombre")) if ids else {}
    return [
        {
            "id": int(f[0]),
            "tipo": f[1],
            "nombre": f[2],
            "corte_id": int(f[3]) if f[3] is not None else None,
            "fecha_corte": fecha_str(f[4]),
            "obligacion_id": int(f[5]) if f[5] is not None else None,
            "formato": f[6],
            "filas": int(f[7] or 0),
            "generado_por": nombres.get(f[8]),
            "fecha_generacion": timestamp_str(f[9]),
        }
        for f in filas
    ]


def listar_reportes():
    with connection.cursor() as cursor:
        cursor.execute(_SQL_REPORTE + "ORDER BY r.FECHA_GENERACION DESC, r.REPORTE_ID DESC")
        return _filas_a_reportes(cursor.fetchall())


def _numero_obligacion(obligacion_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NUMERO_OBLIGACION_TU FROM NEXOVOLT.NV_OBLIGACION WHERE OBLIGACION_ID = %s",
            [obligacion_id],
        )
        fila = cursor.fetchone()
    if fila is None:
        raise ObligacionNoEncontrada()
    return fila[0]


def generar_reporte(tipo, formato, corte_id=None, obligacion_id=None, usuario=None):
    """Genera, guarda y registra en la auditoría un reporte. Devuelve ReporteComplementario."""
    ahora = ahora_para_bd()
    if tipo == HISTORICO:
        numero = _numero_obligacion(obligacion_id)
        corte = None
        nombre = f"{NOMBRE_HISTORICO} {numero}"
        base = f"historico_{numero}"
        fecha_archivo = ahora.strftime("%Y%m%d")
    else:
        corte = _elegir_corte(_cortes(), corte_id)
        obligacion_id = None
        nombre = TIPOS[tipo][0]
        base = tipo.lower()
        fecha_archivo = corte["fecha_corte"].replace("-", "")

    tabla = _tabla(tipo, corte_id=corte and corte["corte_id"], obligacion_id=obligacion_id)
    titulo = nombre + (f" · corte {corte['fecha_corte']}" if corte else "")
    contenido = a_xlsx(tabla, nombre) if formato == "XLSX" else a_pdf(tabla, titulo)
    nombre_archivo = f"{base}_{fecha_archivo}.{formato.lower()}"
    filas = len(tabla) - 1
    usuario_id = getattr(usuario, "pk", None)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT NEXOVOLT.SEQ_NV_REPORTE_COMPLEMENTARIO.NEXTVAL FROM DUAL")
            reporte_id = int(cursor.fetchone()[0])
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_REPORTE_COMPLEMENTARIO (REPORTE_ID, TIPO, NOMBRE, "
                "CORTE_ID, OBLIGACION_ID, FORMATO, FILAS, NOMBRE_ARCHIVO, CONTENIDO, USUARIO_ID, "
                "FECHA_GENERACION) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [reporte_id, tipo, nombre, corte and corte["corte_id"], obligacion_id, formato,
                 filas, nombre_archivo, _Blob(contenido), usuario_id, ahora],
            )
        accion = "REPORTE_COMPLEMENTARIO_GENERADO"
        with tolerar_fallo_bitacora(accion):
            registrar_bitacora(
                accion, "NV_REPORTE_COMPLEMENTARIO", reporte_id,
                f"{nombre} en {formato}, {filas} filas", usuario=usuario,
            )

    return {
        "id": reporte_id,
        "tipo": tipo,
        "nombre": nombre,
        "corte_id": corte and corte["corte_id"],
        "fecha_corte": corte and corte["fecha_corte"],
        "obligacion_id": obligacion_id,
        "formato": formato,
        "filas": filas,
        "generado_por": getattr(usuario, "nombre", None),
        "fecha_generacion": timestamp_str(ahora),
    }


def contenido_reporte(reporte_id):
    """(nombre_archivo, tipo_contenido, bytes) de un reporte ya generado."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT NOMBRE_ARCHIVO, FORMATO, CONTENIDO FROM NEXOVOLT.NV_REPORTE_COMPLEMENTARIO "
            "WHERE REPORTE_ID = %s",
            [reporte_id],
        )
        fila = cursor.fetchone()
    if fila is None:
        raise ReporteNoEncontrado()
    nombre, formato, contenido = fila
    if hasattr(contenido, "read"):
        contenido = contenido.read()
    return nombre, TIPO_CONTENIDO[formato], bytes(contenido or b"")

