"""RF32 (consulta de una obligación) y RF33 (reportes complementarios) según el contrato 0.11."""
import io
from contextlib import contextmanager
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import cumplimiento, reportes_complementarios as rc, servicios
from ciclo.views import ObligacionesViewSet, ReportesComplementariosViewSet
from tests.ayudas import usuario_con_rol

ANALISTA = "ANALISTA_CARTERA"
CORTE = date(2026, 10, 31)


def _conexion(fetchone=(), fetchall=()):
    conn, cursor = MagicMock(), MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    conn.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = list(fetchone)
    cursor.fetchall.side_effect = list(fetchall)
    return conn, cursor


@contextmanager
def _sin_transaccion():
    yield


def _usuario(rol=ANALISTA):
    u = usuario_con_rol(rol)
    u.pk, u.nombre = 7, "Juan Pérez"
    return u


def _vista(viewset, acciones, metodo, ruta, rol=ANALISTA, datos=None, **kwargs):
    fabrica = APIRequestFactory()
    request = (fabrica.post(ruta, datos, format="json") if metodo == "post"
               else fabrica.get(ruta, datos or {}))
    force_authenticate(request, user=_usuario(rol))
    return viewset.as_view(acciones)(request, **kwargs)


# ── Reglas de aviso previo, revisión jurídica y retención ─────────────────────

def _aviso(id_, fecha, estado="ENTREGADO"):
    return {"id": id_, "fecha": fecha, "estado": estado}


def test_aviso_con_20_dias_o_mas_esta_a_tiempo():
    situacion, aviso, desde = cumplimiento.situacion_aviso(
        [_aviso(1, date(2026, 10, 11))], CORTE, 20
    )
    assert situacion == "A_TIEMPO"
    assert aviso["id"] == 1
    assert desde == date(2026, 10, 31)


def test_aviso_con_menos_de_20_dias_esta_fuera_de_plazo():
    situacion, _, desde = cumplimiento.situacion_aviso([_aviso(1, date(2026, 10, 12))], CORTE, 20)
    assert situacion == "FUERA_DE_PLAZO"
    assert desde == date(2026, 11, 1)


def test_aviso_rebotado_no_cuenta_pero_uno_anterior_valido_si():
    avisos = [_aviso(1, date(2026, 9, 1)), _aviso(2, date(2026, 10, 20), "REBOTADO")]
    assert cumplimiento.situacion_aviso(avisos, CORTE, 20)[0] == "A_TIEMPO"


def test_solo_rebotados_y_sin_avisos():
    assert cumplimiento.situacion_aviso(
        [_aviso(1, date(2026, 9, 1), "REBOTADO")], CORTE, 20
    ) == ("REBOTADO", _aviso(1, date(2026, 9, 1), "REBOTADO"), None)
    assert cumplimiento.situacion_aviso([], CORTE, 20) == ("SIN_AVISO", None, None)


def test_el_plazo_sale_del_parametro():
    situacion, _, _ = cumplimiento.situacion_aviso([_aviso(1, date(2026, 10, 25))], CORTE, 10)
    assert situacion == "FUERA_DE_PLAZO"


def test_aviso_oportuno_sigue_vigente_si_despues_hay_un_recordatorio():
    avisos = [
        _aviso(1, date(2026, 8, 1)),
        _aviso(2, date(2026, 10, 30)),
    ]
    situacion, aviso, _ = cumplimiento.situacion_aviso(avisos, date(2026, 11, 2), 20)
    assert situacion == "A_TIEMPO"
    assert aviso["id"] == 1


@pytest.mark.parametrize("exigibilidad, reportada, en_mora, esperado", [
    (date(2025, 3, 1), False, True, "PRIMER_REPORTE_TARDIO"),  # 20 meses
    (date(2025, 3, 1), True, True, None),  # ya se reportó en negativo
    (date(2025, 6, 1), False, True, None),  # 17 meses
    (date(2018, 3, 1), True, True, "DATO_CADUCADO"),  # más de 8 años
    (date(2018, 3, 1), False, False, None),  # no está en mora
    (None, False, True, None),
    # DF-06 (CP-E-84): meses de calendario, no de 30,44 días. Corte 31/10/2026.
    (date(2025, 4, 30), False, True, "PRIMER_REPORTE_TARDIO"),  # 18 meses y un día
    (date(2025, 5, 1), False, True, None),  # 17 meses y 30 días
    (date(2025, 4, 30), True, True, None),  # tardío, pero ya se reportó
    (date(2018, 10, 31), True, True, "DATO_CADUCADO"),  # 8 años exactos
    (date(2018, 11, 1), True, True, None),  # un día antes de los 8 años
])
def test_alerta_juridica(exigibilidad, reportada, en_mora, esperado):
    assert cumplimiento.alerta_juridica(exigibilidad, reportada, en_mora, CORTE) == esperado


@pytest.mark.parametrize("en_mora, alerta, concepto, situacion, esperado", [
    (False, "DATO_CADUCADO", None, None, None),
    (True, "PRIMER_REPORTE_TARDIO", None, "A_TIEMPO", "REVISION_JURIDICA"),
    (True, "PRIMER_REPORTE_TARDIO", {"decision": "NO_REPORTAR"}, "A_TIEMPO", "REVISION_JURIDICA"),
    (True, "PRIMER_REPORTE_TARDIO", {"decision": "REPORTAR"}, "A_TIEMPO", None),
    (True, "PRIMER_REPORTE_TARDIO", {"decision": "REPORTAR"}, "SIN_AVISO", "AVISO_PREVIO"),
    (True, None, None, "FUERA_DE_PLAZO", "AVISO_PREVIO"),
    (True, None, None, "A_TIEMPO", None),
])
def test_retencion(en_mora, alerta, concepto, situacion, esperado):
    assert cumplimiento.retencion(en_mora, alerta, concepto, situacion) == esperado


def test_obligacion_ya_reportada_no_se_retiene_por_aviso_previo():
    assert cumplimiento.retencion(
        True, None, None, "SIN_AVISO", reportada_en_negativo=True
    ) is None


@pytest.mark.parametrize("medio, contacto, esperado", [
    ("CORREO", "maria.ortiz@example.com", "m•••••@example.com"),
    ("SMS", "310 555 5543", "3•• ••• 5543"),
    ("CARTA", "Calle 10 # 4-25 Cúcuta", "Dirección registrada (•••ta)"),
])
def test_contacto_enmascarado(medio, contacto, esperado):
    assert cumplimiento.enmascarar_contacto(medio, contacto) == esperado


def test_plazo_por_defecto_si_no_hay_parametro():
    conn, _ = _conexion(fetchone=[None])
    with patch("ciclo.cumplimiento.connection", conn):
        assert cumplimiento.plazo_aviso() == 20


# ── RF32: cumplimiento de una obligación ──────────────────────────────────────

def _fila_corte(valor_mora=320000, dias_mora=600, eliminada="N", estado="03", reportada="N"):
    return (2, "2258-7731", "Taller Mecánico Los Pinos", estado, valor_mora, dias_mora, eliminada,
            datetime(2026, 10, 31), reportada)


def _cumplimiento(fila, avisos=(), concepto=None):
    conn, cursor = _conexion(fetchone=[("2258-7731",), fila])
    with patch("ciclo.cumplimiento.connection", conn), \
            patch("ciclo.cumplimiento.avisos_de", return_value=list(avisos)), \
            patch("ciclo.cumplimiento.conceptos_juridicos",
                  return_value={"2258-7731": concepto} if concepto else {}), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento._ultimo_corte_ciclo", return_value=21):
        return cumplimiento.obtener_cumplimiento(2), cursor


def test_cumplimiento_en_mora_sin_aviso_y_con_alerta_se_retiene_por_juridica():
    resultado, cursor = _cumplimiento(_fila_corte())
    assert resultado["fecha_corte"] == "2026-10-31"
    assert resultado["en_mora"] is True
    assert resultado["situacion_aviso"] == "SIN_AVISO"
    assert resultado["alerta_juridica"] == "PRIMER_REPORTE_TARDIO"
    assert resultado["retencion"] == "REVISION_JURIDICA"
    assert resultado["avisos"] == []
    assert cursor.execute.call_args_list[1].args[1] == [21, 2]


def test_cumplimiento_con_aviso_a_tiempo_y_sin_alerta_puede_reportarse():
    aviso = {"id": 4, "obligacion_id": 2, "numero_obligacion": "2258-7731",
             "fecha": date(2026, 9, 15), "medio": "CORREO", "contacto": "m•••••@example.com",
             "estado": "ENTREGADO", "enviado_por": None}
    resultado, _ = _cumplimiento(_fila_corte(dias_mora=47), avisos=[aviso])
    assert resultado["situacion_aviso"] == "A_TIEMPO"
    assert resultado["puede_reportar_desde"] == "2026-10-05"
    assert resultado["alerta_juridica"] is None
    assert resultado["retencion"] is None
    assert resultado["avisos"][0]["fecha"] == "2026-09-15"


def test_cumplimiento_al_dia_no_pide_aviso():
    resultado, _ = _cumplimiento(_fila_corte(valor_mora=0, dias_mora=0, estado="01"))
    assert resultado["en_mora"] is False
    assert resultado["situacion_aviso"] is None
    assert resultado["retencion"] is None


def test_cumplimiento_obligacion_inexistente():
    conn, _ = _conexion(fetchone=[None])
    with patch("ciclo.cumplimiento.connection", conn), \
            pytest.raises(cumplimiento.ObligacionNoEncontrada):
        cumplimiento.obtener_cumplimiento(999)


def test_vista_cumplimiento_404_y_403():
    with patch("ciclo.views.cumplimiento.obtener_cumplimiento",
               side_effect=cumplimiento.ObligacionNoEncontrada):
        r = _vista(ObligacionesViewSet, {"get": "cumplimiento"}, "get", "/x/", pk="9")
    assert r.status_code == 404
    assert r.data == {"detail": "Obligación no encontrada."}
    r = _vista(ObligacionesViewSet, {"get": "cumplimiento"}, "get", "/x/", rol="ADMINISTRADOR",
               pk="9")
    assert r.status_code == 403


# ── RF32: archivos de una obligación y búsqueda ───────────────────────────────

def test_reportes_de_obligacion_mapea_el_contrato():
    fila = (2, datetime(2026, 9, 30), "SSRXXXXXX20260930", datetime(2026, 10, 1, 9, 20), "S", "N",
            "VALIDADO", None)
    conn, cursor = _conexion(fetchone=[("2258-7731",)], fetchall=[[fila]])
    with patch("ciclo.servicios.connection", conn):
        resultado = servicios.reportes_de_obligacion(5)
    assert resultado == [{
        "archivo_id": 2, "fecha_corte": "2026-09-30", "nombre": "SSRXXXXXX20260930",
        "fecha_generacion": "2026-10-01T09:20:00-05:00", "apto_envio": True, "enviado": False,
        "estado_corte": "VALIDADO",
    }]
    assert cursor.execute.call_args_list[1].args[1] == [5]


def _archivo_con(*numeros):
    """Contenido de un archivo plano con un registro tipo 1, uno tipo 2 por número y uno tipo 9."""
    lineas = ["1" + "0" * 30] + ["2".ljust(88) + n.rjust(20) + "0" * 40 for n in numeros] + ["9" + "0" * 30]
    return "\r\n".join(lineas).encode("cp1252")


def test_reportes_de_obligacion_omite_el_archivo_que_la_retuvo():
    """OBS-E-14: con copia de respaldo, solo cuentan los archivos que traen la obligación."""
    base = (datetime(2026, 9, 30), "SSRXXXXXX20260930", datetime(2026, 10, 1, 9, 20), "S", "N", "VALIDADO")
    filas = [
        (3, *base, _archivo_con("2258-7730", "12258-7731")),  # retenida: otro número la contiene
        (2, *base, _archivo_con("2258-7731")),
        (1, *base, None),  # anterior a RF34: se toma por el corte
    ]
    conn, _ = _conexion(fetchone=[("2258-7731",)], fetchall=[filas])
    with patch("ciclo.servicios.connection", conn):
        resultado = servicios.reportes_de_obligacion(5)
    assert [r["archivo_id"] for r in resultado] == [2, 1]


def test_reportes_de_obligacion_inexistente():
    conn, _ = _conexion(fetchone=[None])
    with patch("ciclo.servicios.connection", conn), \
            pytest.raises(servicios.ObligacionNoEncontrada):
        servicios.reportes_de_obligacion(5)


def test_vista_reportes_de_obligacion():
    with patch("ciclo.views.servicios.reportes_de_obligacion", return_value=[]) as servicio:
        r = _vista(ObligacionesViewSet, {"get": "reportes"}, "get", "/x/", pk="5")
    assert r.status_code == 200 and r.data == []
    servicio.assert_called_once_with(5)


def _sql_de_busqueda(q):
    conn, cursor = _conexion(fetchone=[(21,), (0,)], fetchall=[[]])
    with patch("ciclo.servicios.connection", conn), \
            patch("ciclo.servicios._obtener_ultimo_corte_ciclo", return_value=21):
        servicios.listar_obligaciones(20, 0, q=q)
    return cursor.execute.call_args_list[0].args


def test_busqueda_con_digitos_incluye_los_ultimos_de_la_identificacion():
    sql, params = _sql_de_busqueda("0007")
    assert "rd.NUMERO_IDENTIFICACION LIKE '%%' || %s" in sql
    assert params == [21, "N", "0007", "0007", "0007"]


def test_busqueda_con_texto_no_mira_la_identificacion():
    sql, params = _sql_de_busqueda("pinos")
    assert "NUMERO_IDENTIFICACION LIKE" not in sql
    assert params == [21, "N", "pinos", "pinos"]


def test_ya_no_existe_la_busqueda_avanzada_de_la_0_10():
    with patch("ciclo.views.servicios.listar_obligaciones",
               return_value={"total": 0, "resultados": []}) as servicio:
        r = _vista(ObligacionesViewSet, {"get": "list"}, "get", "/obligaciones/",
                   datos={"identificacion": "1090123456", "desde": "2026-01"})
    assert r.status_code == 200
    assert "identificacion" not in servicio.call_args.kwargs
    assert "desde" not in servicio.call_args.kwargs


# ── RF33: archivos Excel y PDF ────────────────────────────────────────────────

def test_xlsx_se_abre_y_neutraliza_formulas():
    from openpyxl import load_workbook

    contenido = rc.a_xlsx([["Titular", "Valor"], ["=HYPERLINK(\"x\")", 5]], "Resumen: de/cartera")
    hoja = load_workbook(io.BytesIO(contenido)).active
    assert hoja.title == "Resumen decartera"
    assert hoja["A2"].value == "'=HYPERLINK(\"x\")"
    assert hoja["B2"].value == 5


def test_pdf_valido_con_varias_paginas_y_xref_correcto():
    tabla = [["N°", "Titular"]] + [[i, f"Titular (#{i}) ñandú"] for i in range(100)]
    pdf = rc.a_pdf(tabla, "Obligaciones en mora · corte 2026-10-31")
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"/Count 3" in pdf
    inicio = int(pdf.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
    entradas = pdf[inicio:].split(b"\n")[3:3 + 7]
    for n, entrada in enumerate(entradas, start=1):
        posicion = int(entrada[:10])
        assert pdf[posicion:].startswith(f"{n} 0 obj".encode())
    assert "Titular \\(#5\\) ñandú".encode("cp1252") in pdf


# ── RF33: tablas de cada reporte ──────────────────────────────────────────────

def test_resumen_cartera_suma_por_estado_y_por_edad():
    grupos = [("01", "00", 3, 900, 0), ("03", "02", 1, 500, 200), ("03", "05", 2, 800, 600)]
    conn, _ = _conexion(fetchall=[grupos])
    with patch("ciclo.reportes_complementarios.connection", conn):
        tabla = rc._resumen_cartera(21)
    assert tabla[0] == ["Agrupación", "Obligaciones", "Saldo", "Valor en mora"]
    assert tabla[1] == ["Estado 01 · Vigente", 3, 900, 0]
    assert tabla[2] == ["Estado 03 · Dudoso recaudo", 3, 1300, 800]
    assert tabla[3:] == [["Edad de mora 00", 3, 900, 0], ["Edad de mora 02", 1, 500, 200],
                         ["Edad de mora 05", 2, 800, 600]]


def test_inconsistencias_juntan_corte_transunion_y_retenidas():
    conn, _ = _conexion(fetchall=[[("2250-0987", "881", "Mora sin edad")],
                                  [("2251-1111", "105", "Fecha inválida")]])
    retenida = {"numero_obligacion": "2258-7731", "retencion": "AVISO_PREVIO"}
    with patch("ciclo.reportes_complementarios.connection", conn), \
            patch("ciclo.reportes_complementarios.cumplimiento.cumplimiento_corte",
                  return_value=[retenida, {"numero_obligacion": "x", "retencion": None}]):
        tabla = rc._inconsistencias(21)
    assert tabla[1:] == [
        ["2250-0987", "Validación del corte", "881 Mora sin edad"],
        ["2251-1111", "Respuesta de TransUnion", "105 Fecha inválida"],
        ["2258-7731", "Retenida del archivo", "Sin aviso previo a tiempo"],
    ]


def test_obligaciones_en_mora_solo_abiertas_con_mora():
    filas = [
        {"numero_obligacion": "1", "nombre_titular": "A", "numero_identificacion": "******0007",
         "valor_mora": 100, "dias_mora": 40, "edad_mora": "01", "cuotas_mora": 1, "cerrada": False},
        {"numero_obligacion": "2", "nombre_titular": "B", "numero_identificacion": "******0008",
         "valor_mora": 0, "dias_mora": 0, "edad_mora": "00", "cuotas_mora": 0, "cerrada": False},
    ]
    with patch("ciclo.servicios.listar_obligaciones",
               return_value={"total": 2, "resultados": filas}) as listar:
        tabla = rc._obligaciones_en_mora(21)
    assert tabla[1:] == [["1", "A", "******0007", 100, 40, "01", 1]]
    assert listar.call_args.kwargs == {"corte_id": 21}


def test_revision_juridica_con_su_concepto():
    casos = [
        {"numero_obligacion": "2238-1145", "nombre_titular": "Comercializadora",
         "alerta_juridica": "DATO_CADUCADO", "fecha_exigibilidad": date(2018, 3, 8),
         "valor_mora": 540000, "concepto_juridico": {"decision": "NO_REPORTAR"}},
        {"numero_obligacion": "x", "alerta_juridica": None},
    ]
    with patch("ciclo.reportes_complementarios.cumplimiento.cumplimiento_corte",
               return_value=casos):
        tabla = rc._revision_juridica(21)
    assert tabla[1:] == [["2238-1145", "Comercializadora", "Dato negativo caducado", "2018-03-08",
                          540000, "No reportar"]]


def test_deudores_alto_riesgo_usa_el_score_calculado_para_el_corte():
    cartera = {
        "resultados": [{
            "nombre_deudor": "Deudor A",
            "numero_identificacion": "******7890",
            "score": 75,
            "nivel": "ALTO",
            "variables": {
                "veces_en_mora": 8,
                "monto_promedio_adeudado": 1500000,
                "tendencia_cuotas": 2,
                "pagos_parciales": 4,
            },
        }],
    }
    with patch(
        "ciclo.score_servicios.obtener_score_cartera",
        return_value=cartera,
    ) as obtener:
        tabla = rc._deudores_alto_riesgo(21)
    obtener.assert_called_once_with(nivel="ALTO", corte_id=21)
    assert tabla[1] == ["Deudor A", "******7890", 75, "ALTO", 8, 1500000, 2, 4]


# ── RF33: rutas ───────────────────────────────────────────────────────────────

_CORTES = [{"corte_id": 21, "fecha_corte": "2026-10-31"}, {"corte_id": 2, "fecha_corte": "2026-10-14"}]


def test_tipos_con_filas_del_corte_pedido():
    with patch("ciclo.reportes_complementarios._cortes", return_value=_CORTES), \
            patch("ciclo.reportes_complementarios._tabla", return_value=[["h"], [1], [2]]) as tabla:
        resultado = rc.tipos_disponibles(2)
    assert resultado["corte_id"] == 2 and resultado["fecha_corte"] == "2026-10-14"
    assert [t["tipo"] for t in resultado["tipos"]] == list(rc.TIPOS)
    assert all(t["filas"] == 2 for t in resultado["tipos"])
    assert tabla.call_args.kwargs == {"corte_id": 2}


def test_tipos_corte_inexistente_y_parametro_invalido():
    with patch("ciclo.reportes_complementarios._cortes", return_value=_CORTES):
        r = _vista(ReportesComplementariosViewSet, {"get": "tipos"}, "get", "/x/",
                   datos={"corte_id": "99"})
    assert r.status_code == 404
    r = _vista(ReportesComplementariosViewSet, {"get": "tipos"}, "get", "/x/",
               datos={"corte_id": "abc"})
    assert r.status_code == 400 and "corte_id" in r.data


@pytest.mark.parametrize("datos, campo", [
    ({"tipo": "CSV", "formato": "XLSX"}, "tipo"),
    ({"tipo": "RESUMEN_CARTERA", "formato": "CSV"}, "formato"),
    ({"tipo": "HISTORICO_OBLIGACION", "formato": "PDF"}, "obligacion_id"),
    ({"tipo": "RESUMEN_CARTERA", "formato": "PDF", "corte_id": "21"}, "corte_id"),
])
def test_generar_valida_por_campo(datos, campo):
    with patch("ciclo.views.reportes_complementarios.generar_reporte") as generar:
        r = _vista(ReportesComplementariosViewSet, {"post": "create"}, "post", "/x/", datos=datos)
    assert r.status_code == 400 and campo in r.data
    generar.assert_not_called()


def test_generar_201_y_404():
    reporte = {"id": 3, "tipo": "RESUMEN_CARTERA"}
    with patch("ciclo.views.reportes_complementarios.generar_reporte",
               return_value=reporte) as generar:
        r = _vista(ReportesComplementariosViewSet, {"post": "create"}, "post", "/x/",
                   datos={"tipo": "RESUMEN_CARTERA", "formato": "XLSX", "corte_id": 2})
    assert r.status_code == 201 and r.data == reporte
    assert generar.call_args.args == ("RESUMEN_CARTERA", "XLSX")
    assert generar.call_args.kwargs["corte_id"] == 2

    with patch("ciclo.views.reportes_complementarios.generar_reporte",
               side_effect=rc.ObligacionNoEncontrada):
        r = _vista(ReportesComplementariosViewSet, {"post": "create"}, "post", "/x/",
                   datos={"tipo": "HISTORICO_OBLIGACION", "formato": "PDF", "obligacion_id": 9})
    assert r.status_code == 404


def test_solo_el_analista():
    r = _vista(ReportesComplementariosViewSet, {"get": "list"}, "get", "/x/", rol="ADMINISTRADOR")
    assert r.status_code == 403


def test_generar_guarda_el_archivo_y_registra_la_auditoria():
    conn, cursor = _conexion(fetchone=[(3,)])
    with patch("ciclo.reportes_complementarios.connection", conn), \
            patch("ciclo.reportes_complementarios.transaction.atomic", _sin_transaccion), \
            patch("ciclo.reportes_complementarios._cortes", return_value=_CORTES), \
            patch("ciclo.reportes_complementarios._tabla", return_value=[["h"], [1], [2]]), \
            patch("ciclo.reportes_complementarios.ahora_para_bd",
                  return_value=datetime(2026, 12, 3, 10, 15)), \
            patch("ciclo.reportes_complementarios.registrar_bitacora") as bitacora:
        reporte = rc.generar_reporte("OBLIGACIONES_EN_MORA", "PDF", usuario=_usuario())
    assert reporte == {
        "id": 3, "tipo": "OBLIGACIONES_EN_MORA", "nombre": "Obligaciones en mora", "corte_id": 21,
        "fecha_corte": "2026-10-31", "obligacion_id": None, "formato": "PDF", "filas": 2,
        "generado_por": "Juan Pérez", "fecha_generacion": "2026-12-03T10:15:00-05:00",
    }
    params = cursor.execute.call_args_list[1].args[1]
    assert params[:8] == [3, "OBLIGACIONES_EN_MORA", "Obligaciones en mora", 21, None, "PDF", 2,
                          "obligaciones_en_mora_20261031.pdf"]
    assert params[8].datos.startswith(b"%PDF")
    assert bitacora.call_args.args[0] == "REPORTE_COMPLEMENTARIO_GENERADO"


def test_generar_historico_usa_la_obligacion_y_no_el_corte():
    conn, cursor = _conexion(fetchone=[("2258-7731",), (4,)])
    with patch("ciclo.reportes_complementarios.connection", conn), \
            patch("ciclo.reportes_complementarios.transaction.atomic", _sin_transaccion), \
            patch("ciclo.reportes_complementarios._tabla", return_value=[["h"]]) as tabla, \
            patch("ciclo.reportes_complementarios.ahora_para_bd",
                  return_value=datetime(2026, 12, 3, 10, 15)), \
            patch("ciclo.reportes_complementarios.registrar_bitacora"):
        reporte = rc.generar_reporte("HISTORICO_OBLIGACION", "XLSX", corte_id=21, obligacion_id=2)
    assert reporte["nombre"] == "Histórico de la obligación 2258-7731"
    assert reporte["corte_id"] is None and reporte["obligacion_id"] == 2
    assert tabla.call_args.kwargs == {"corte_id": None, "obligacion_id": 2}
    assert cursor.execute.call_args_list[2].args[1][7] == "historico_2258-7731_20261203.xlsx"


def test_descarga_devuelve_el_archivo_guardado():
    with patch("ciclo.views.reportes_complementarios.contenido_reporte",
               return_value=("resumen_cartera_20261031.xlsx", rc.TIPO_CONTENIDO["XLSX"], b"PK")):
        r = _vista(ReportesComplementariosViewSet, {"get": "descarga"}, "get", "/x/", pk="3")
    assert r.status_code == 200 and r.content == b"PK"
    assert r["Content-Type"] == rc.TIPO_CONTENIDO["XLSX"]
    assert r["Content-Disposition"] == 'attachment; filename="resumen_cartera_20261031.xlsx"'

    with patch("ciclo.views.reportes_complementarios.contenido_reporte",
               side_effect=rc.ReporteNoEncontrado):
        r = _vista(ReportesComplementariosViewSet, {"get": "descarga"}, "get", "/x/", pk="3")
    assert r.status_code == 404
