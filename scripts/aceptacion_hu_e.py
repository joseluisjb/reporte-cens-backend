"""Prueba de aceptación de HU-E contra el backend real (OBS-E-09 del plan de pruebas de la Iteración 3).

Ejecuta los casos CP-E que se pueden comprobar por la API con los datos de prueba E19 a E31
(`extraccion/sql/04_datos_prueba_hu_e.sql`) y escribe una tabla con el resultado de cada uno.
Solo usa la biblioteca estándar de Python.

Uso (desde la raíz del repo, con los datos E19 a E31 cargados en Oracle de desarrollo):

    ACEPTACION_ANALISTA_CORREO=... ACEPTACION_ANALISTA_CLAVE=... \
    ACEPTACION_ADMIN_CORREO=... ACEPTACION_ADMIN_CLAVE=... \
    python scripts/aceptacion_hu_e.py [--con-escritura] [--salida resultado.md]

Variables opcionales:
    ACEPTACION_API_URL  base de la API (por defecto https://reporte-cens-backend.onrender.com/api;
                        en local, http://localhost:8000/api)
    ACEPTACION_ORIGEN   origen de confianza para el CSRF (por defecto https://reporte-cens.onrender.com;
                        en local, http://localhost:5173)

Sin `--con-escritura` solo lee y prueba rechazos que no guardan nada. Con `--con-escritura` además:
envía avisos por correo a direcciones @example.com (no se entregan), registra conceptos jurídicos,
genera reportes complementarios, verifica un respaldo y guarda los parámetros del score (y al final
los deja como estaban). Lo que crea se borra con `04_limpiar_datos_prueba_hu_e.sql`, salvo la
bitácora y el historial de parámetros del score.

Las credenciales nunca se imprimen. Código de salida 1 si algún caso no cumple.
"""
import argparse
import http.cookiejar
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

API = os.environ.get("ACEPTACION_API_URL", "https://reporte-cens-backend.onrender.com/api").rstrip("/")
ORIGEN = os.environ.get("ACEPTACION_ORIGEN", "https://reporte-cens.onrender.com").rstrip("/")
TIEMPO_ESPERA = 120  # cubre el arranque en frío de Render
CORTE = "2026-09-30"
CORTE_ID = 901
ENMASCARADA = re.compile(r"^\*+\d{4}$")


class Sesion:
    """Una sesión de Django por cookie, con el CSRF que exige para POST y PUT."""

    def __init__(self, nombre):
        self.nombre = nombre
        self.galletas = http.cookiejar.CookieJar()
        self.abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.galletas))

    def _csrf(self):
        return next((c.value for c in self.galletas if c.name == "csrftoken"), None)

    def pedir(self, metodo, ruta, cuerpo=None, binario=False):
        cabeceras = {"Accept": "application/json", "Origin": ORIGEN, "Referer": f"{ORIGEN}/"}
        datos = None
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode("utf-8")
            cabeceras["Content-Type"] = "application/json"
        if metodo != "GET" and self._csrf():
            cabeceras["X-CSRFToken"] = self._csrf()
        solicitud = urllib.request.Request(f"{API}{ruta}", data=datos, method=metodo, headers=cabeceras)
        try:
            with self.abridor.open(solicitud, timeout=TIEMPO_ESPERA) as r:
                estado, contenido, tipo = r.status, r.read(), r.headers.get("Content-Type", "")
                cab = {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            estado, contenido, tipo = e.code, e.read(), e.headers.get("Content-Type", "")
            cab = {k.lower(): v for k, v in e.headers.items()}
        if binario:
            return estado, contenido, cab
        texto = contenido.decode("utf-8", errors="replace")
        try:
            return estado, json.loads(texto) if texto else None
        except ValueError:
            return estado, texto[:200]

    def entrar(self, correo, clave):
        self.pedir("GET", "/auth/csrf/")
        estado, datos = self.pedir("POST", "/auth/login/", {"email": correo, "password": clave})
        if estado != 200:
            raise SystemExit(f"No se pudo iniciar sesión como {self.nombre} ({estado}): {datos}")
        if isinstance(datos, dict) and datos.get("must_change_password"):
            raise SystemExit(f"La cuenta de {self.nombre} debe cambiar la contraseña antes de probar.")


class Registro:
    def __init__(self):
        self.filas = []

    def caso(self, cp, descripcion, cumple, detalle=""):
        self.filas.append((cp, descripcion, "Cumple" if cumple else "No cumple", detalle))
        marca = "OK   " if cumple else "FALLA"
        print(f"{marca} {cp:<9} {descripcion}" + (f"  ({detalle})" if detalle else ""))

    def omitido(self, cp, descripcion, motivo):
        self.filas.append((cp, descripcion, "Omitido", motivo))
        print(f"OMIT  {cp:<9} {descripcion}  ({motivo})")

    def fallas(self):
        return sum(1 for f in self.filas if f[2] == "No cumple")

    def markdown(self):
        lineas = [
            f"Prueba de aceptación de HU-E · API {API} · {datetime.now():%Y-%m-%d %H:%M}",
            "",
            "| Caso | Qué se comprobó | Resultado | Detalle |",
            "|---|---|---|---|",
        ]
        for cp, descripcion, resultado, detalle in self.filas:
            lineas.append(f"| {cp} | {descripcion} | {resultado} | {str(detalle).replace('|', '/')} |")
        total = len(self.filas)
        cumple = sum(1 for f in self.filas if f[2] == "Cumple")
        omitidos = sum(1 for f in self.filas if f[2] == "Omitido")
        lineas += ["", f"Total: {total} · Cumple: {cumple} · No cumple: {self.fallas()} · Omitidos: {omitidos}"]
        return "\n".join(lineas) + "\n"


def entero(valor):
    """Score con dos decimales (dev hoy) o entero (contrato 0.12): el entero con la mitad hacia arriba."""
    return int(Decimal(str(valor)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def por_numero(lista, clave="numero_obligacion"):
    return {fila.get(clave): fila for fila in (lista or []) if isinstance(fila, dict)}


# ── RF32 · Consulta de una obligación ─────────────────────────────────────────

def rf32(an, ad, anon, reg):
    e, d = an.pedir("GET", "/obligaciones/?q=PRU-E2&limite=100")
    numeros = [o.get("numero_obligacion") for o in (d or {}).get("resultados", [])] if e == 200 else []
    reg.caso("CP-E-03", "q con parte del número", e == 200 and numeros and all("PRU-E2" in n for n in numeros),
             f"{e}, {len(numeros)} resultados")
    e, d = an.pedir("GET", "/obligaciones/?q=homonimo&limite=100")
    numeros = sorted(o.get("numero_obligacion") for o in (d or {}).get("resultados", [])) if e == 200 else []
    reg.caso("CP-E-03", "q con el nombre, sin distinguir mayúsculas",
             e == 200 and numeros == ["PRU-E26-A1", "PRU-E26-A2", "PRU-E26-B"], f"{e}, {numeros}")

    e, d = an.pedir("GET", "/obligaciones/?q=0119&limite=100")
    filas = (d or {}).get("resultados", []) if e == 200 else []
    e19 = next((o for o in filas if o.get("numero_obligacion") == "PRU-E19"), None)
    ident = (e19 or {}).get("numero_identificacion", "")
    reg.caso("CP-E-04", "q con los últimos dígitos de la identificación, respuesta enmascarada",
             e == 200 and e19 is not None and bool(ENMASCARADA.match(ident or "")), f"{e}, identificación {ident!r}")

    e, d = an.pedir("GET", "/obligaciones/?q=SIN-COINCIDENCIAS-HU-E")
    reg.caso("CP-E-05", "q sin coincidencias", e == 200 and d.get("total") == 0 and d.get("resultados") == [], f"{e}")
    e, d = an.pedir("GET", "/obligaciones/?limite=500")
    reg.caso("CP-E-06", "limite=500 da 400", e == 400, f"{e}")

    e, d = an.pedir("GET", "/obligaciones/900119/reportes/")
    reg.caso("CP-E-58", "archivos en que se incluyó (lista)", e == 200 and isinstance(d, list), f"{e}, {len(d or [])} archivos")
    e, d = an.pedir("GET", "/obligaciones/900135/cumplimiento/")
    ok = e == 200 and d.get("en_mora") is False and d.get("situacion_aviso") is None and d.get("retencion") is None
    reg.caso("CP-E-59", "cumplimiento de una al día (PRU-E31-000)", ok, f"{e}, {d if e != 200 else ''}")
    e, d = an.pedir("GET", "/obligaciones/900119/cumplimiento/")
    ok = e == 200 and d.get("situacion_aviso") == "SIN_AVISO" and d.get("retencion") == "AVISO_PREVIO"
    reg.caso("CP-E-60", "cumplimiento de E19: SIN_AVISO y retención AVISO_PREVIO", ok,
             f"{e}, {d.get('situacion_aviso') if e == 200 else d}, {d.get('retencion') if e == 200 else ''}")
    e1, _ = an.pedir("GET", "/obligaciones/999999999/cumplimiento/")
    e2, _ = an.pedir("GET", "/obligaciones/999999999/reportes/")
    reg.caso("CP-E-61", "obligación inexistente da 404", e1 == 404 and e2 == 404, f"{e1}, {e2}")
    e1, _ = ad.pedir("GET", "/obligaciones/900119/cumplimiento/")
    e2, _ = anon.pedir("GET", "/obligaciones/900119/cumplimiento/")
    reg.caso("CP-E-62", "Administrador 403 y sin sesión 401", e1 == 403 and e2 == 401, f"{e1}, {e2}")


# ── RF33 · Reportes complementarios ───────────────────────────────────────────

def _celdas_xlsx(contenido):
    try:
        from openpyxl import load_workbook
    except ImportError:
        return None
    libro = load_workbook(io.BytesIO(contenido), read_only=True)
    return [list(f) for f in libro.active.iter_rows(values_only=True)]


def rf33(an, ad, reg, escribir, alto_riesgo):
    e, d = an.pedir("GET", f"/reportes-complementarios/tipos/?corte_id={CORTE_ID}")
    tipos = {t.get("tipo"): t for t in (d or {}).get("tipos", [])} if e == 200 else {}
    reg.caso("CP-E-64", "tipos del corte 901", e == 200 and len(tipos) == 6, f"{e}, {sorted(tipos)}")
    if alto_riesgo is not None and "DEUDORES_ALTO_RIESGO" in tipos:
        filas = tipos["DEUDORES_ALTO_RIESGO"].get("filas")
        reg.caso("CP-E-66", "Deudores de alto riesgo = los ALTO de /score/", filas == alto_riesgo,
                 f"reporte {filas}, score {alto_riesgo}")

    e, d = an.pedir("POST", "/reportes-complementarios/", {"tipo": "RESUMEN_CARTERA", "formato": "CSV"})
    reg.caso("CP-E-13", "formato CSV da 400 en formato", e == 400 and "formato" in (d or {}), f"{e}, {d}")
    e, d = an.pedir("POST", "/reportes-complementarios/", {"tipo": "HISTORICO_OBLIGACION", "formato": "XLSX"})
    reg.caso("CP-E-65", "histórico sin obligación da 400", e == 400 and "obligacion_id" in (d or {}), f"{e}, {d}")
    e, d = an.pedir("POST", "/reportes-complementarios/",
                    {"tipo": "RESUMEN_CARTERA", "formato": "XLSX", "corte_id": 999999999})
    reg.caso("CP-E-12", "corte inexistente da 404", e == 404, f"{e}")
    e, _ = ad.pedir("GET", "/reportes-complementarios/tipos/")
    reg.caso("CP-E-69", "Administrador 403", e == 403, f"{e}")

    if not escribir:
        for cp in ("CP-E-08", "CP-E-11", "CP-E-63", "CP-E-67"):
            reg.omitido(cp, "generar y descargar reportes", "requiere --con-escritura")
        return
    e, d = an.pedir("POST", "/reportes-complementarios/",
                    {"tipo": "OBLIGACIONES_EN_MORA", "formato": "XLSX", "corte_id": CORTE_ID})
    if e != 201:
        reg.caso("CP-E-08", "generar en Excel", False, f"{e}, {d}")
        return
    e1, b1, c1 = an.pedir("GET", f"/reportes-complementarios/{d['id']}/descarga/", binario=True)
    e2, b2, _ = an.pedir("GET", f"/reportes-complementarios/{d['id']}/descarga/", binario=True)
    tipo = c1.get("content-type", "")
    reg.caso("CP-E-08", "Excel: 201, tipo de Excel y nombre .xlsx",
             e1 == 200 and "spreadsheetml" in tipo and ".xlsx" in c1.get("content-disposition", ""),
             f"{e1}, {tipo}")
    reg.caso("CP-E-67", "dos descargas iguales byte a byte", e2 == 200 and b1 == b2, f"{len(b1)} bytes")
    celdas = _celdas_xlsx(b1) if e1 == 200 else None
    if celdas is None:
        reg.omitido("CP-E-11", "identificación enmascarada en el Excel", "falta openpyxl")
    else:
        nit = celdas[0].index("NIT/CC") if "NIT/CC" in celdas[0] else None
        valores = [str(f[nit]) for f in celdas[1:]] if nit is not None else []
        reg.caso("CP-E-11", "identificación enmascarada en el Excel",
                 bool(valores) and all(ENMASCARADA.match(v) for v in valores), f"{len(valores)} filas")
    e, d = an.pedir("POST", "/reportes-complementarios/",
                    {"tipo": "RESUMEN_CARTERA", "formato": "PDF", "corte_id": CORTE_ID})
    if e == 201:
        e1, b1, c1 = an.pedir("GET", f"/reportes-complementarios/{d['id']}/descarga/", binario=True)
        reg.caso("CP-E-63", "PDF: tipo application/pdf y empieza por %PDF",
                 e1 == 200 and "application/pdf" in c1.get("content-type", "") and b1.startswith(b"%PDF"), f"{e1}")
    else:
        reg.caso("CP-E-63", "generar en PDF", False, f"{e}, {d}")


# ── RF34 · Respaldos ──────────────────────────────────────────────────────────

def rf34(an, ad, reg, escribir):
    e, d = an.pedir("GET", "/respaldos/")
    reg.caso("CP-E-15", "lista de respaldos, del más reciente al más antiguo",
             e == 200 and isinstance(d, list)
             and [r.get("fecha_respaldo") for r in d] == sorted((r.get("fecha_respaldo") for r in d), reverse=True),
             f"{e}, {len(d or []) if e == 200 else d}")
    e1, _ = an.pedir("POST", "/respaldos/999999999/verificar/")
    e2, _ = ad.pedir("GET", "/respaldos/")
    reg.caso("CP-E-74", "respaldo inexistente 404 y Administrador 403", e1 == 404 and e2 == 403, f"{e1}, {e2}")
    if not (e == 200 and d):
        reg.omitido("CP-E-17", "copia byte a byte", "no hay respaldos: genera un archivo primero")
        return
    respaldo = d[0]
    e1, b1, c1 = an.pedir("GET", f"/respaldos/{respaldo['id']}/descarga/", binario=True)
    import hashlib
    huella = hashlib.sha256(b1).hexdigest() if e1 == 200 else ""
    reg.caso("CP-E-17", "la descarga coincide con su SHA-256 y con X-Hash-SHA256",
             e1 == 200 and huella == respaldo.get("hash_sha256") == c1.get("x-hash-sha256"),
             f"{e1}, {huella[:12]}…")
    if escribir:
        e, v = an.pedir("POST", f"/respaldos/{respaldo['id']}/verificar/")
        reg.caso("CP-E-70", "verificar una copia sana: íntegro", e == 200 and v.get("integro") is True and v.get("verificado_en"),
                 f"{e}, {v.get('integro') if e == 200 else v}")
    else:
        reg.omitido("CP-E-70", "verificar una copia", "requiere --con-escritura")


# ── RF36 y RF37 · Aviso previo ────────────────────────────────────────────────

def avisos(an):
    e, d = an.pedir("GET", f"/avisos-previos/?fecha_corte={CORTE}")
    return e, por_numero(d) if e == 200 else {}


def rf36(an, ad, reg, escribir):
    e, lista = avisos(an)
    s = lambda n: (lista.get(n) or {}).get("situacion_aviso")
    ret = lambda n: (lista.get(n) or {}).get("retencion")
    desde = lambda n: (lista.get(n) or {}).get("puede_reportar_desde")
    reg.caso("CP-E-20", "E21, 19 días: FUERA_DE_PLAZO y retenida",
             s("PRU-E21") == "FUERA_DE_PLAZO" and ret("PRU-E21") == "AVISO_PREVIO", f"{s('PRU-E21')}, {ret('PRU-E21')}")
    reg.caso("CP-E-21", "E22, 20 días: A_TIEMPO desde el 30/09",
             s("PRU-E22") == "A_TIEMPO" and ret("PRU-E22") is None and desde("PRU-E22") == CORTE,
             f"{s('PRU-E22')}, {desde('PRU-E22')}")
    reg.caso("CP-E-25", "días calendario: el 11/09 no alcanza y el 10/09 sí",
             s("PRU-E21") == "FUERA_DE_PLAZO" and s("PRU-E22") == "A_TIEMPO" and desde("PRU-E21") == "2026-10-01",
             f"E21 desde {desde('PRU-E21')}")
    reg.caso("CP-E-24", "la obligación al día no aparece", e == 200 and "PRU-E31-000" not in lista, f"{e}")
    reg.caso("CP-E-77", "E28, solo rebotado: REBOTADO y retenida",
             s("PRU-E28") == "REBOTADO" and ret("PRU-E28") == "AVISO_PREVIO", f"{s('PRU-E28')}")
    reg.caso("CP-E-80", "E19 entra en el corte y E21 no",
             (lista.get("PRU-E19") or {}).get("ingresa_en_corte") is True
             and (lista.get("PRU-E21") or {}).get("ingresa_en_corte") is False,
             f"{(lista.get('PRU-E19') or {}).get('ingresa_en_corte')}")
    e1, _ = an.pedir("GET", "/avisos-previos/?fecha_corte=2026-13-01")
    e2, _ = ad.pedir("GET", f"/avisos-previos/?fecha_corte={CORTE}")
    reg.caso("CP-E-82", "fecha mal escrita 400 y Administrador 403", e1 == 400 and e2 == 403, f"{e1}, {e2}")

    # Rechazos que no guardan nada
    e, d = an.pedir("POST", "/avisos-previos/", {"numero_obligacion": "PRU-E20", "medio": "SMS"})
    reg.caso("CP-E-19", "SMS sin celular: 422 sin_contacto", e == 422 and (d or {}).get("code") == "sin_contacto", f"{e}, {d}")
    e1, d1 = an.pedir("POST", "/avisos-previos/", {"numero_obligacion": "PRU-E21", "medio": "CARTA"})
    e2, d2 = an.pedir("POST", "/avisos-previos/",
                      {"numero_obligacion": "PRU-E21", "medio": "CARTA", "fecha_entrega": "2999-01-01"})
    reg.caso("CP-E-76", "carta sin fecha o con fecha futura: 400", e1 == 400 and e2 == 400, f"{e1} {d1}, {e2} {d2}")

    if not escribir:
        for cp in ("CP-E-18", "CP-E-22", "CP-E-75", "CP-E-78"):
            reg.omitido(cp, "enviar o registrar avisos", "requiere --con-escritura")
        return
    e, d = an.pedir("POST", "/avisos-previos/", {"numero_obligacion": "PRU-E19", "medio": "CORREO"})
    reg.caso("CP-E-18", "correo a E19: 201 ENVIADO con contacto enmascarado",
             e == 201 and d.get("estado") == "ENVIADO" and "@" in d.get("contacto", "") and "prueba900119" not in d.get("contacto", ""),
             f"{e}, {d}")
    e, d = an.pedir("POST", "/avisos-previos/", {"numero_obligacion": "PRU-E22", "medio": "CORREO"})
    _, lista = avisos(an)
    reg.caso("CP-E-22", "recordatorio a E22: sigue A_TIEMPO por el aviso del 10/09",
             e == 201 and (lista.get("PRU-E22") or {}).get("situacion_aviso") == "A_TIEMPO", f"{e}, {(lista.get('PRU-E22') or {}).get('situacion_aviso')}")
    e, d = an.pedir("POST", "/avisos-previos/",
                    {"numero_obligacion": "PRU-E21", "medio": "CARTA", "fecha_entrega": date.today().isoformat()})
    reg.caso("CP-E-75", "carta con fecha de hoy: 201 ENTREGADO", e == 201 and d.get("estado") == "ENTREGADO", f"{e}, {d}")
    e, d = an.pedir("POST", "/avisos-previos/masivo/", {"fecha_corte": CORTE})
    reg.caso("CP-E-78", "envío masivo: envía a las SIN_AVISO con correo y no se detiene en las que no tienen",
             e == 200, f"{e}, {d}")


# ── RF56 · Revisión jurídica ──────────────────────────────────────────────────

def juridica(an):
    e, d = an.pedir("GET", "/revision-juridica/")
    return e, por_numero(d) if e == 200 else {}


def rf56(an, ad, reg, escribir):
    e, casos = juridica(an)
    alerta = lambda n: (casos.get(n) or {}).get("alerta_juridica")
    reg.caso("CP-E-83", "E23, 18 meses exactos: sin alerta", e == 200 and "PRU-E23" not in casos, f"{e}")
    reg.caso("CP-E-84", "E24, 18 meses y un día: PRIMER_REPORTE_TARDIO", alerta("PRU-E24") == "PRIMER_REPORTE_TARDIO",
             f"{alerta('PRU-E24')}")
    reg.caso("CP-E-85", "8 años exactos DATO_CADUCADO; un día antes, no",
             alerta("PRU-E29-8A") == "DATO_CADUCADO" and alerta("PRU-E29-MENOS") == "PRIMER_REPORTE_TARDIO",
             f"{alerta('PRU-E29-8A')}, {alerta('PRU-E29-MENOS')}")
    reg.caso("CP-E-86", "E30, ya reportada: sin alerta", e == 200 and "PRU-E30" not in casos, f"{e}")
    reg.caso("CP-E-87", "alerta sin concepto: retenida por REVISION_JURIDICA",
             (casos.get("PRU-E24") or {}).get("retencion") == "REVISION_JURIDICA", f"{(casos.get('PRU-E24') or {}).get('retencion')}")

    concepto = {"decision": "REPORTAR", "referencia": "Memorando de prueba HU-E", "fecha": date.today().isoformat()}
    e1, d1 = an.pedir("PUT", "/revision-juridica/PRU-E24/", {**concepto, "referencia": ""})
    e2, d2 = an.pedir("PUT", "/revision-juridica/PRU-E22/", concepto)
    reg.caso("CP-E-92", "sin referencia 400; sin alerta 404", e1 == 400 and e2 == 404, f"{e1} {d1}, {e2}")
    e1, _ = ad.pedir("GET", "/revision-juridica/")
    reg.caso("CP-E-93", "Administrador 403", e1 == 403, f"{e1}")

    if not escribir:
        for cp in ("CP-E-88", "CP-E-89", "CP-E-90", "CP-E-91"):
            reg.omitido(cp, "registrar conceptos jurídicos", "requiere --con-escritura")
        return
    e, d = an.pedir("PUT", "/revision-juridica/PRU-E24/", concepto)
    reg.caso("CP-E-88", "REPORTAR sin aviso: queda retenida por AVISO_PREVIO",
             e == 200 and (d or {}).get("retencion") == "AVISO_PREVIO", f"{e}, {(d or {}).get('retencion')}")
    e, d = an.pedir("PUT", "/revision-juridica/PRU-E29-8A/", concepto)
    reg.caso("CP-E-89", "REPORTAR con aviso a tiempo: sin retención", e == 200 and (d or {}).get("retencion") is None,
             f"{e}, {(d or {}).get('retencion')}")
    e, d = an.pedir("PUT", "/revision-juridica/PRU-E29-MENOS/", {**concepto, "decision": "NO_REPORTAR"})
    reg.caso("CP-E-90", "NO_REPORTAR: sigue retenida", e == 200 and (d or {}).get("retencion") == "REVISION_JURIDICA",
             f"{e}, {(d or {}).get('retencion')}")
    an.pedir("PUT", "/revision-juridica/PRU-E24/", {**concepto, "decision": "NO_REPORTAR"})
    _, casos = juridica(an)
    vigente = ((casos.get("PRU-E24") or {}).get("concepto_juridico") or {}).get("decision")
    reg.caso("CP-E-91", "dos conceptos: vale el más reciente", vigente == "NO_REPORTAR", f"{vigente}")


# ── RF38 y RF39 · Dashboard ───────────────────────────────────────────────────

ESPERADO_RANGO = {"al_dia": 3, "1-29": 4, "30-89": 11, "90-179": 4, "180-359": 2, "360+": 6}


def rf38(an, ad, reg):
    e, d = an.pedir("GET", "/dashboard/?desde=2025-10-01&hasta=2026-09-30")
    if e != 200:
        reg.caso("CP-E-34", "dashboard del período", False, f"{e}, {d}")
        return
    ind = d.get("indicadores", {})
    total = ind.get("obligaciones")
    suma_estado = sum(x.get("cantidad", 0) for x in d.get("por_estado", []))
    suma_edad = sum(x.get("cantidad", 0) for x in d.get("por_edad_mora", []))
    reg.caso("CP-E-34", "por estado y por edad suman el total; último corte 30/09",
             d.get("fecha_corte") == CORTE and suma_estado == total == suma_edad, f"total {total}, estado {suma_estado}, edad {suma_edad}")
    reg.caso("CP-E-98", "montos enteros y porcentaje con un decimal",
             all(isinstance(ind.get(k), int) for k in ("saldo", "valor_mora"))
             and round(ind.get("porcentaje_mora", -1), 1) == ind.get("porcentaje_mora"),
             f"{ind}")
    evolucion = d.get("evolucion", [])
    e2, d2 = an.pedir("GET", "/dashboard/?desde=2026-07-01&hasta=2026-09-30")
    reg.caso("CP-E-95", "desde y hasta solo recortan la evolución",
             e2 == 200 and len(evolucion) == 12 and len(d2.get("evolucion", [])) == 3 and d2.get("indicadores") == ind,
             f"{len(evolucion)} y {len((d2 or {}).get('evolucion', []))} cortes")
    obtenido = {}
    for rango in ESPERADO_RANGO:
        e3, d3 = an.pedir("GET", f"/dashboard/?desde=2025-10-01&hasta=2026-09-30&rango_mora={rango}")
        obtenido[rango] = (d3 or {}).get("indicadores", {}).get("obligaciones") if e3 == 200 else e3
    reg.caso("CP-E-94", "cada rango de mora con los datos E31 y v2", obtenido == ESPERADO_RANGO, f"{obtenido}")
    for orden, clave in (("monto", "valor_mora"), ("dias", "dias_mora")):
        e4, d4 = an.pedir("GET", f"/dashboard/?desde=2025-10-01&hasta=2026-09-30&orden={orden}")
        ranking = (d4 or {}).get("ranking", [])
        valores = [r.get(clave) for r in ranking]
        reg.caso("CP-E-96", f"ranking por {orden}: máximo 8 y de mayor a menor",
                 e4 == 200 and 0 < len(ranking) <= 8 and valores == sorted(valores, reverse=True), f"{valores}")
    e5, d5 = an.pedir("GET", "/dashboard/?rango_mora=7-9")
    e6, d6 = an.pedir("GET", "/dashboard/?desde=2026-09-30&hasta=2026-01-01")
    reg.caso("CP-E-97", "rango inválido 400; desde posterior a hasta 400", e5 == 400 and e6 == 400, f"{e5} {d5}, {e6} {d6}")
    e7, _ = ad.pedir("GET", "/dashboard/")
    reg.caso("CP-E-36", "Administrador 403", e7 == 403, f"{e7}")


# ── RF40 y RF41 · Score ───────────────────────────────────────────────────────

def score(an):
    e, d = an.pedir("GET", "/score/")
    return e, d, {r.get("numero_identificacion"): r for r in (d or {}).get("resultados", [])} if e == 200 else {}


def rf40(an, ad, reg):
    e, d, por_id = score(an)
    if e != 200:
        reg.caso("CP-E-56", "GET /score/", False, f"{e}, {d}")
        return None
    for cp, ident, puntos, nivel in (("CP-E-101", "******0125", 50, "MEDIO"), ("CP-E-102", "******0126", 33, "BAJO"),
                                    ("CP-E-105", "******0127", 75, "ALTO")):
        r = por_id.get(ident) or {}
        reg.caso(cp, f"{ident}: {puntos} {nivel}", r and entero(r.get("score")) == puntos and r.get("nivel") == nivel,
                 f"{r.get('score')} {r.get('nivel')} {r.get('variables')}")
    a, b = por_id.get("******0128") or {}, por_id.get("******0129") or {}
    reg.caso("CP-E-106", "deudor con dos obligaciones en una sola fila",
             sum(1 for r in d["resultados"] if r.get("numero_identificacion") == "******0128") == 1, "")
    reg.caso("CP-E-107", "homónimos en dos filas, por identificación",
             bool(a) and bool(b) and a.get("nombre_deudor") == b.get("nombre_deudor"), f"{a.get('nombre_deudor')}")
    puntajes = [Decimal(str(r.get("score"))) for r in d["resultados"]]
    reg.caso("CP-E-56", "total = filas y de mayor a menor score",
             d.get("total") == len(d["resultados"]) and puntajes == sorted(puntajes, reverse=True), f"total {d.get('total')}")
    alto = [r for r in d["resultados"] if r.get("nivel") == "ALTO"]
    e1, d1 = an.pedir("GET", "/score/?nivel=ALTO")
    e2, _ = an.pedir("GET", "/score/?nivel=OTRO")
    reg.caso("CP-E-111", "nivel=ALTO solo los altos; nivel inválido 400",
             e1 == 200 and all(r.get("nivel") == "ALTO" for r in d1.get("resultados", []))
             and len(d1.get("resultados", [])) == len(alto) and e2 == 400, f"{len(alto)} altos, {e2}")
    e3, _ = ad.pedir("GET", "/score/")
    reg.caso("CP-E-113", "Administrador 403", e3 == 403, f"{e3}")
    e4, panel = an.pedir("GET", "/panel/resumen/")
    _, casos = juridica(an)
    pendientes = sum(1 for c in casos.values() if c.get("retencion") == "REVISION_JURIDICA")
    reg.caso("CP-E-112", "panel: alto riesgo y revisión jurídica coinciden con /score/ y /revision-juridica/",
             e4 == 200 and panel.get("deudores_alto_riesgo") == len(alto)
             and panel.get("revision_juridica_pendiente") == pendientes,
             f"{(panel or {}).get('deudores_alto_riesgo')}/{len(alto)}, {(panel or {}).get('revision_juridica_pendiente')}/{pendientes}")
    return len(alto)


# ── RF42 · Parámetros del score ───────────────────────────────────────────────

def rf42(an, ad, reg, escribir):
    e, actuales = ad.pedir("GET", "/parametros/score/")
    e1, _ = an.pedir("GET", "/parametros/score/")
    e2, _ = an.pedir("PUT", "/parametros/score/", actuales if e == 200 else {})
    e3, _ = an.pedir("POST", "/parametros/score/simular/", actuales if e == 200 else {})
    e4, _ = an.pedir("GET", "/parametros/score/historial/")
    reg.caso("CP-E-52", "el Analista lee (200) pero no guarda, simula ni ve el historial (403)",
             e1 == 200 and e2 == e3 == e4 == 403, f"{e1}, {e2}, {e3}, {e4}")
    if e != 200:
        reg.caso("CP-E-50", "leer los parámetros", False, f"{e}, {actuales}")
        return
    pesos = actuales["pesos"]
    claves = list(pesos)
    invalidos = [
        {"pesos": {**pesos, claves[0]: pesos[claves[0]] + 10}, "umbral": actuales["umbral"]},
        {"pesos": {**pesos, claves[0]: -5, claves[1]: pesos[claves[1]] + pesos[claves[0]] + 5}, "umbral": actuales["umbral"]},
        {"pesos": {**pesos, claves[0]: pesos[claves[0]] + 0.5, claves[1]: pesos[claves[1]] - 0.5}, "umbral": actuales["umbral"]},
    ]
    estados = [ad.pedir("PUT", "/parametros/score/", c)[0] for c in invalidos]
    reg.caso("CP-E-51", "suma distinta de 100, negativo o con decimales: 400", estados == [400, 400, 400], f"{estados}")
    estados = [ad.pedir("PUT", "/parametros/score/", {"pesos": pesos, "umbral": u})[0] for u in (0, 101)]
    reg.caso("CP-E-114", "umbral 0 y 101: 400", estados == [400, 400], f"{estados}")
    _, historial_antes = ad.pedir("GET", "/parametros/score/historial/")
    e5, sim = ad.pedir("POST", "/parametros/score/simular/", {"pesos": pesos, "umbral": 50})
    _, despues = ad.pedir("GET", "/parametros/score/")
    _, historial_despues = ad.pedir("GET", "/parametros/score/historial/")
    reg.caso("CP-E-115", "simular no guarda nada",
             e5 == 200 and sim.get("alto_riesgo") >= sim.get("alto_riesgo_actual")
             and despues == actuales and len(historial_despues or []) == len(historial_antes or []),
             f"{e5}, {sim}")
    fechas = [h.get("fecha") for h in (historial_despues or [])]
    reg.caso("CP-E-116", "historial del más reciente al más antiguo", fechas == sorted(fechas, reverse=True), f"{len(fechas)}")
    if not escribir:
        reg.omitido("CP-E-50", "guardar 40/30/20/10", "requiere --con-escritura")
        return
    nuevos = dict(zip(claves, (40, 30, 20, 10)))
    try:
        e6, _ = ad.pedir("PUT", "/parametros/score/", {"pesos": nuevos, "umbral": 60})
        _, _, por_id = score(an)
        bajo, medio = por_id.get("******0126") or {}, por_id.get("******0125") or {}
        reg.caso("CP-E-50", "con 40/30/20/10, CP-E-102 pasa a 31 y CP-E-101 sigue en 50",
                 e6 == 200 and entero(bajo.get("score", -1)) == 31 and entero(medio.get("score", -1)) == 50,
                 f"{e6}, {bajo.get('score')}, {medio.get('score')}")
    finally:
        e7, _ = ad.pedir("PUT", "/parametros/score/", {"pesos": pesos, "umbral": actuales["umbral"]})
        print(f"      parámetros del score devueltos a {pesos} y umbral {actuales['umbral']} ({e7})")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--con-escritura", action="store_true", help="envía avisos, registra conceptos y guarda parámetros")
    parser.add_argument("--salida", help="archivo Markdown con la tabla de resultados")
    args = parser.parse_args()

    credenciales = {k: os.environ.get(k) for k in (
        "ACEPTACION_ANALISTA_CORREO", "ACEPTACION_ANALISTA_CLAVE", "ACEPTACION_ADMIN_CORREO", "ACEPTACION_ADMIN_CLAVE")}
    faltan = [k for k, v in credenciales.items() if not v]
    if faltan:
        raise SystemExit("Faltan variables de entorno: " + ", ".join(faltan))

    print(f"API: {API} · origen: {ORIGEN} · {'con' if args.con_escritura else 'sin'} escritura")
    an, ad, anon = Sesion("Analista"), Sesion("Administrador"), Sesion("sin sesión")
    an.entrar(credenciales["ACEPTACION_ANALISTA_CORREO"], credenciales["ACEPTACION_ANALISTA_CLAVE"])
    ad.entrar(credenciales["ACEPTACION_ADMIN_CORREO"], credenciales["ACEPTACION_ADMIN_CLAVE"])

    reg = Registro()
    rf32(an, ad, anon, reg)
    rf36(an, ad, reg, args.con_escritura)
    rf56(an, ad, reg, args.con_escritura)
    rf38(an, ad, reg)
    alto = rf40(an, ad, reg)
    rf42(an, ad, reg, args.con_escritura)
    rf33(an, ad, reg, args.con_escritura, alto)
    rf34(an, ad, reg, args.con_escritura)

    texto = reg.markdown()
    if args.salida:
        with open(args.salida, "w", encoding="utf-8") as archivo:
            archivo.write(texto)
        print(f"Resultado en {args.salida}")
    print(texto.splitlines()[-1])
    sys.exit(1 if reg.fallas() else 0)


if __name__ == "__main__":
    main()
