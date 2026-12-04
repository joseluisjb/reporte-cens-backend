"""Aviso previo, revisión jurídica y retención de una obligación (contrato 0.11).

Lo usan la consulta de una obligación (RF32, `GET /obligaciones/{id}/cumplimiento/`) y los reportes
complementarios (RF33). Las reglas son las de la guía (`docs/CAMBIOS_GUIA_TU.md`):

- Aviso previo (RF36, C-39): entre el aviso y el corte deben pasar al menos `PLAZO_AVISO_PREVIO` días
  calendario (20 por defecto; parámetro de NV_PARAMETRO). Un aviso rebotado no cuenta.
- Revisión jurídica (RF56 propuesto, C-41): alerta si el primer reporte negativo llegaría más de 18
  meses después de la fecha de exigibilidad, o si pasaron 8 años o más (dato caducado).
- Retención: una obligación en mora sin aviso a tiempo, o con alerta jurídica sin un concepto que
  autorice reportar, no va en el archivo de ese corte.

El endpoint de envío usa `NV_AVISO_PREVIO` y el backend de Apps Script configurado en Django. Los
festivos colombianos no se descuentan porque el proyecto todavía no define una fuente de festivos.
Los conceptos de revisión jurídica se registran en `NV_CONCEPTO_JURIDICO` (script 28).
"""
import calendar
import json
import urllib.error
import urllib.request
from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import connection, transaction

from config.bitacora import registrar_bitacora, tolerar_fallo_bitacora
from config.correo_apps_script import AppsScriptEmailBackend
from config.formatos import fecha_str, hoy_bogota
from usuarios.models import Usuario

PLAZO_AVISO_POR_DEFECTO = 20
MESES_PRIMER_REPORTE = 18
MESES_CADUCIDAD = 96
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

    El plazo se cuenta en días calendario. Un aviso oportuno sigue siendo válido aunque después
    se haya enviado un recordatorio más reciente.
    """
    ordenados = sorted(avisos, key=lambda a: (a["fecha"], a["id"]), reverse=True)
    validos = [a for a in ordenados if a["estado"] != "REBOTADO"]
    if validos:
        limite = fecha_corte - timedelta(days=plazo)
        oportunos = [a for a in validos if a["fecha"] <= limite]
        aviso = oportunos[0] if oportunos else validos[0]
        return (
            "A_TIEMPO" if oportunos else "FUERA_DE_PLAZO",
            aviso,
            aviso["fecha"] + timedelta(days=plazo),
        )
    if ordenados:
        return "REBOTADO", ordenados[0], None
    return "SIN_AVISO", None, None


def _agregar_meses(fecha, n):
    """Suma *n* meses calendario exactos a *fecha* sin usar días promedio."""
    anio = fecha.year + (fecha.month - 1 + n) // 12
    mes = (fecha.month - 1 + n) % 12 + 1
    ultimo = calendar.monthrange(anio, mes)[1]
    return date(anio, mes, min(fecha.day, ultimo))


def alerta_juridica(fecha_exigibilidad, reportada_en_negativo, en_mora, fecha_corte):
    """DATO_CADUCADO, PRIMER_REPORTE_TARDIO o None."""
    if fecha_exigibilidad is None or not en_mora:
        return None
    if fecha_corte >= _agregar_meses(fecha_exigibilidad, MESES_CADUCIDAD):
        return "DATO_CADUCADO"
    if not reportada_en_negativo and fecha_corte > _agregar_meses(fecha_exigibilidad, MESES_PRIMER_REPORTE):
        return "PRIMER_REPORTE_TARDIO"
    return None


def retencion(en_mora, alerta, concepto, situacion, reportada_en_negativo=False):
    """REVISION_JURIDICA, AVISO_PREVIO o None (puede reportarse)."""
    if not en_mora:
        return None
    if alerta and (concepto or {}).get("decision") != "REPORTAR":
        return "REVISION_JURIDICA"
    if not reportada_en_negativo and situacion != "A_TIEMPO":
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

def plazo_aviso(conexion=None):
    with (conexion or connection).cursor() as cursor:
        cursor.execute(
            "SELECT VALOR FROM NEXOVOLT.NV_PARAMETRO WHERE CLAVE = %s", ["PLAZO_AVISO_PREVIO"]
        )
        fila = cursor.fetchone()
    try:
        return int(fila[0]) if fila else PLAZO_AVISO_POR_DEFECTO
    except (TypeError, ValueError):
        return PLAZO_AVISO_POR_DEFECTO


def guardar_plazo_aviso(valor, usuario=None):
    """Persiste PLAZO_AVISO_PREVIO en NV_PARAMETRO y deja trazabilidad en la bitácora."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "MERGE INTO NEXOVOLT.NV_PARAMETRO d "
                "USING (SELECT %s AS CLAVE, %s AS VALOR FROM DUAL) s "
                "ON (d.CLAVE = s.CLAVE) "
                "WHEN MATCHED THEN UPDATE SET d.VALOR = s.VALOR, "
                "d.FECHA_MODIFICACION = SYSTIMESTAMP "
                "WHEN NOT MATCHED THEN INSERT (CLAVE, VALOR) "
                "VALUES (s.CLAVE, s.VALOR)",
                ["PLAZO_AVISO_PREVIO", str(valor)],
            )
    with tolerar_fallo_bitacora("PLAZO_AVISO_ACTUALIZADO"):
        registrar_bitacora(
            "PLAZO_AVISO_ACTUALIZADO", "NV_PARAMETRO", "PLAZO_AVISO_PREVIO",
            f"{valor} días calendario",
            usuario=usuario,
        )
    return valor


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


def listar_avisos(numeros=None, conexion=None):
    """Todos los avisos (o los de esos números), del más reciente al más antiguo."""
    sql, params = _SQL_AVISOS, []
    if numeros is not None:
        if not numeros:
            return []
        sql += "WHERE NUMERO_OBLIGACION IN (" + ", ".join(["%s"] * len(numeros)) + ") "
        params = list(numeros)
    with (conexion or connection).cursor() as cursor:
        cursor.execute(sql + "ORDER BY FECHA DESC, AVISO_ID DESC", params)
        return _filas_a_avisos(cursor.fetchall())


def conceptos_juridicos(conexion=None):
    """El concepto más reciente de cada número de obligación."""
    with (conexion or connection).cursor() as cursor:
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
        "retencion": retencion(
            obligacion["en_mora"],
            alerta,
            concepto,
            situacion,
            obligacion["reportada_en_negativo"],
        ),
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


def cumplimiento_corte(corte_id, conexion=None):
    """Cada obligación del corte con su situación de aviso, alerta jurídica y retención (RF33)."""
    conexion = conexion or connection
    with conexion.cursor() as cursor:
        cursor.execute(_SQL_FILAS_CORTE + "ORDER BY o.NUMERO_OBLIGACION_TU", [corte_id])
        filas = cursor.fetchall()
    obligaciones = [_fila_a_obligacion(f) for f in filas]
    if not obligaciones:
        return []
    avisos = listar_avisos([o["numero_obligacion"] for o in obligaciones], conexion=conexion)
    por_numero = {}
    for aviso in avisos:
        por_numero.setdefault(aviso["numero_obligacion"], []).append(aviso)
    conceptos = conceptos_juridicos(conexion=conexion)
    plazo = plazo_aviso(conexion=conexion)
    resultado = []
    for o in obligaciones:
        concepto = conceptos.get(o["numero_obligacion"])
        resultado.append({
            **o,
            **_evaluar(o, por_numero.get(o["numero_obligacion"], []), concepto, plazo),
            "concepto_juridico": concepto,
        })
    return resultado


class RevisionJuridicaNoEncontrada(Exception):
    pass


def _revision_a_contrato(obligacion):
    return {
        "numero_obligacion": obligacion["numero_obligacion"],
        "nombre_titular": obligacion["nombre_titular"],
        "alerta_juridica": obligacion["alerta_juridica"],
        "fecha_exigibilidad": fecha_str(obligacion["fecha_exigibilidad"]),
        "valor_mora": obligacion["valor_mora"],
        "concepto_juridico": obligacion["concepto_juridico"],
        "retencion": obligacion["retencion"],
    }


def listar_revision_juridica():
    corte_id = _ultimo_corte_ciclo()
    if corte_id is None:
        return []
    return [
        _revision_a_contrato(obligacion)
        for obligacion in cumplimiento_corte(corte_id)
        if obligacion["alerta_juridica"]
    ]


def registrar_concepto_juridico(numero_obligacion, datos, usuario):
    corte_id = _ultimo_corte_ciclo()
    if corte_id is None:
        raise RevisionJuridicaNoEncontrada()
    obligacion = next(
        (
            fila for fila in cumplimiento_corte(corte_id)
            if fila["numero_obligacion"] == numero_obligacion and fila["alerta_juridica"]
        ),
        None,
    )
    if obligacion is None:
        raise RevisionJuridicaNoEncontrada()

    usuario_id = getattr(usuario, "pk", None)
    if usuario_id is None:
        raise ValueError("El usuario autenticado no tiene identificador.")
    observacion = datos.get("observacion") or None
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO NEXOVOLT.NV_CONCEPTO_JURIDICO "
                "(CONCEPTO_ID, OBLIGACION_ID, NUMERO_OBLIGACION, DECISION, "
                "REFERENCIA, FECHA, OBSERVACION, USUARIO_ID) "
                "VALUES (NEXOVOLT.SEQ_NV_CONCEPTO_JURIDICO.NEXTVAL, %s, %s, %s, %s, %s, %s, %s)",
                [
                    obligacion["obligacion_id"],
                    numero_obligacion,
                    datos["decision"],
                    datos["referencia"],
                    datos["fecha"],
                    observacion,
                    usuario_id,
                ],
            )

    concepto = {
        "decision": datos["decision"],
        "referencia": datos["referencia"],
        "fecha": fecha_str(datos["fecha"]),
        "observacion": observacion or "",
        "registrado_por": getattr(usuario, "nombre", None),
    }
    with tolerar_fallo_bitacora("CONCEPTO_JURIDICO_REGISTRADO"):
        registrar_bitacora(
            "CONCEPTO_JURIDICO_REGISTRADO",
            "NV_CONCEPTO_JURIDICO",
            numero_obligacion,
            f"Decisión: {datos['decision']}; referencia: {datos['referencia']}.",
            usuario=usuario,
        )

    obligacion_actualizada = {
        **obligacion,
        "concepto_juridico": concepto,
        "retencion": retencion(
            obligacion["en_mora"],
            obligacion["alerta_juridica"],
            concepto,
            obligacion["situacion_aviso"],
            obligacion["reportada_en_negativo"],
        ),
    }
    return _revision_a_contrato(obligacion_actualizada)


class AvisoVigente(Exception):
    pass


class EnvioAvisoFallido(Exception):
    pass


class AvisoNoRequerido(Exception):
    pass


class FechaEntregaFutura(Exception):
    pass


class ContactoNoDisponible(Exception):
    def __init__(self, medio):
        self.medio = medio


def avisos_previos_en_corte(fecha_corte):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.CORTE_ID FROM NEXOVOLT.NV_CORTE c "
            "JOIN NEXOVOLT.NV_CICLO ci ON ci.CORTE_ID = c.CORTE_ID "
            "WHERE c.FECHA_CORTE = %s ORDER BY ci.FECHA_EJEC DESC "
            "FETCH FIRST 1 ROW ONLY",
            [fecha_corte],
        )
        fila = cursor.fetchone()
    if fila is None:
        return []

    corte_id = fila[0]
    obligaciones = [
        obligacion for obligacion in cumplimiento_corte(corte_id)
        if obligacion["en_mora"]
    ]
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT MAX(FECHA_CORTE) FROM NEXOVOLT.NV_CORTE "
            f"WHERE FECHA_CORTE < %s AND ESTADO IN {_CORTES_ENVIADOS}",
            [fecha_corte],
        )
        corte_anterior = cursor.fetchone()[0]
        if corte_anterior is None:
            cursor.execute(
                "SELECT OBLIGACION_ID FROM NEXOVOLT.NV_REPORTE_DETALLE WHERE CORTE_ID = %s",
                [corte_id],
            )
        else:
            cursor.execute(
                "SELECT o.OBLIGACION_ID FROM NEXOVOLT.NV_OBLIGACION o "
                "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
                "WHERE rd.CORTE_ID = %s AND o.FECHA_INICIO > %s",
                [corte_id, corte_anterior],
            )
        ingresan = {row[0] for row in cursor.fetchall()}

    return [
        {
            "obligacion_id": obligacion["obligacion_id"],
            "numero_obligacion": obligacion["numero_obligacion"],
            "nombre_titular": obligacion["nombre_titular"],
            "estado_tu": obligacion["estado_tu"],
            "valor_mora": obligacion["valor_mora"],
            "fecha_corte": fecha_str(obligacion["fecha_corte"]),
            "situacion_aviso": obligacion["situacion_aviso"],
            "puede_reportar_desde": fecha_str(obligacion["puede_reportar_desde"]),
            "retencion": obligacion["retencion"],
            "ingresa_en_corte": obligacion["obligacion_id"] in ingresan,
        }
        for obligacion in obligaciones
    ]


def _obligacion_para_aviso(numero_obligacion, corte_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.OBLIGACION_ID, o.NUMERO_OBLIGACION_TU, o.CLIENTE_ID, "
            "rd.ESTADO_TU, rd.VALOR_MORA, "
            "(SELECT CASE WHEN COUNT(*) > 0 THEN 'S' ELSE 'N' END "
            "FROM NEXOVOLT.NV_REPORTE_DETALLE ra "
            "JOIN NEXOVOLT.NV_CORTE ca ON ca.CORTE_ID = ra.CORTE_ID "
            "WHERE ra.OBLIGACION_ID = o.OBLIGACION_ID AND ra.VALOR_MORA > 0 "
            f"AND ca.ESTADO IN {_CORTES_ENVIADOS} AND ca.FECHA_CORTE < co.FECHA_CORTE), "
            "cl.CORREO, cl.TELEFONO_CELULAR, cl.DIRECCION "
            "FROM NEXOVOLT.NV_OBLIGACION o "
            "JOIN NEXOVOLT.NV_REPORTE_DETALLE rd ON rd.OBLIGACION_ID = o.OBLIGACION_ID "
            "JOIN NEXOVOLT.NV_CORTE co ON co.CORTE_ID = rd.CORTE_ID "
            "LEFT JOIN SAC.CLIENTES cl ON cl.CLIENTE_ID = o.CLIENTE_ID "
            "WHERE rd.CORTE_ID = %s AND o.NUMERO_OBLIGACION_TU = %s",
            [corte_id, numero_obligacion],
        )
        return cursor.fetchone()


def _enviar_sms_apps_script(destinatario, cuerpo):
    url = getattr(settings, "APPS_SCRIPT_URL", "")
    token = getattr(settings, "APPS_SCRIPT_TOKEN", "")
    if not url or not token:
        raise EnvioAvisoFallido()
    try:
        carga = json.dumps({
            "token": token,
            "medio": "SMS",
            "to": destinatario,
            "body": cuerpo,
        }).encode("utf-8")
        solicitud = urllib.request.Request(
            url,
            data=carga,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        with urllib.request.urlopen(
            solicitud,
            timeout=getattr(settings, "EMAIL_TIMEOUT", None) or 10,
        ) as respuesta:
            resultado = json.loads(respuesta.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        raise EnvioAvisoFallido() from exc
    if not isinstance(resultado, dict) or not resultado.get("ok"):
        raise EnvioAvisoFallido()


def registrar_aviso_previo(
    numero_obligacion,
    medio,
    fecha_entrega=None,
    fecha_corte=None,
    usuario=None,
):
    if fecha_corte is None:
        corte_id = _ultimo_corte_ciclo()
    else:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT c.CORTE_ID FROM NEXOVOLT.NV_CORTE c "
                "JOIN NEXOVOLT.NV_CICLO ci ON ci.CORTE_ID = c.CORTE_ID "
                "WHERE c.FECHA_CORTE = %s ORDER BY ci.FECHA_EJEC DESC "
                "FETCH FIRST 1 ROW ONLY",
                [fecha_corte],
            )
            fila = cursor.fetchone()
        corte_id = fila[0] if fila else None
    if corte_id is None:
        raise AvisoNoRequerido()

    obligacion = _obligacion_para_aviso(numero_obligacion, corte_id)
    if obligacion is None:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT OBLIGACION_ID FROM NEXOVOLT.NV_OBLIGACION "
                "WHERE NUMERO_OBLIGACION_TU = %s",
                [numero_obligacion],
            )
            existe = cursor.fetchone()
        if existe is None:
            raise ObligacionNoEncontrada()
        raise AvisoNoRequerido()
    (obligacion_id, numero, _, estado_tu, valor_mora, reportada, correo, celular,
     direccion) = obligacion
    if (not valor_mora or valor_mora <= 0 or estado_tu in _ESTADOS_CIERRE
            or reportada == "S"):
        raise AvisoNoRequerido()

    contacto = {
        "CORREO": str(correo or "").strip(),
        "SMS": str(celular or "").strip(),
        "CARTA": str(direccion or "").strip(),
    }[medio]
    if not contacto:
        raise ContactoNoDisponible(medio)
    if len(contacto) > 150:
        raise ContactoNoDisponible(medio)
    if medio == "CORREO":
        try:
            validate_email(contacto)
        except ValidationError as exc:
            raise ContactoNoDisponible(medio) from exc
    if medio == "CARTA":
        if fecha_entrega is None:
            raise ValueError("La fecha de entrega es obligatoria para CARTA.")
        if fecha_entrega > hoy_bogota():
            raise FechaEntregaFutura()

    hoy = hoy_bogota()
    fecha = fecha_entrega if medio == "CARTA" else hoy
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT FECHA FROM NEXOVOLT.NV_AVISO_PREVIO "
            "WHERE NUMERO_OBLIGACION = %s AND ESTADO IN ('ENVIADO', 'ENTREGADO') "
            "ORDER BY FECHA DESC, AVISO_ID DESC FETCH FIRST 1 ROW ONLY",
            [numero],
        )
        aviso_anterior = cursor.fetchone()
    plazo = plazo_aviso()
    if aviso_anterior and (fecha - _como_fecha(aviso_anterior[0])).days < plazo:
        raise AvisoVigente()

    mensaje = (
        f"CENS le informa que la obligación {numero} presenta una mora pendiente. "
        "Si ya realizó el pago o requiere información, comuníquese con CENS."
    )
    if medio == "CORREO":
        correo_mensaje = EmailMessage(
            subject="Aviso previo de reporte de obligación",
            body=mensaje,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[contacto],
        )
        try:
            enviados = AppsScriptEmailBackend().send_messages([correo_mensaje])
        except (OSError, TimeoutError, ValueError) as exc:
            raise EnvioAvisoFallido() from exc
        if enviados != 1:
            raise EnvioAvisoFallido()
    elif medio == "SMS":
        _enviar_sms_apps_script(contacto, mensaje)

    estado = "ENTREGADO" if medio == "CARTA" else "ENVIADO"
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT NEXOVOLT.SEQ_NV_AVISO_PREVIO.NEXTVAL FROM DUAL")
        aviso_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO NEXOVOLT.NV_AVISO_PREVIO "
            "(AVISO_ID, OBLIGACION_ID, NUMERO_OBLIGACION, FECHA, MEDIO, CONTACTO, "
            "ESTADO, USUARIO_ID) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            [
                aviso_id, obligacion_id, numero, fecha, medio, contacto, estado,
                getattr(usuario, "pk", None),
            ],
        )
    with tolerar_fallo_bitacora("AVISO_PREVIO_REGISTRADO"):
        registrar_bitacora(
            "AVISO_PREVIO_REGISTRADO",
            "NV_AVISO_PREVIO",
            aviso_id,
            f"Obligación: {numero}; medio: {medio}; estado: {estado}",
            usuario=usuario,
        )
    return {
        "id": aviso_id,
        "obligacion_id": obligacion_id,
        "numero_obligacion": numero,
        "fecha": fecha_str(fecha),
        "medio": medio,
        "contacto": enmascarar_contacto(medio, contacto),
        "estado": estado,
    }


def enviar_avisos_previos_masivos(fecha_corte, usuario=None):
    filas = avisos_previos_en_corte(fecha_corte)
    enviados = []
    omitidas = []
    for fila in filas:
        if fila["situacion_aviso"] == "SIN_AVISO" and fila["retencion"] == "AVISO_PREVIO":
            try:
                aviso = registrar_aviso_previo(
                    fila["numero_obligacion"],
                    "CORREO",
                    fecha_corte=fecha_corte,
                    usuario=usuario,
                )
            except ContactoNoDisponible:
                omitidas.append(fila["numero_obligacion"])
                continue
            enviados.append(aviso["numero_obligacion"])
    return {"enviados": len(enviados), "numeros_obligacion": enviados, "omitidas": omitidas}
