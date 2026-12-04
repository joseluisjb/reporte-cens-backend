"""HU-E · Pruebas independientes de las reglas puras (Iteración 3).

Casos CP-E de docs/pruebas/plan-pruebas-iteracion3.md que se deciden sin base de datos: plazo del
aviso previo (RF36), alertas jurídicas y retención (RF56), cálculo y nivel del score (RF40, RF41) y
validación de las ponderaciones (RF42). Las fechas son las de los datos E19 a E31
(extraccion/sql/04_datos_prueba_hu_e.sql), con corte C = 30/09/2026.

Las escribe el responsable independiente (Santiago), sin reutilizar las ayudas de las pruebas de
quien implementó. El score se compara como entero con la mitad hacia arriba (contrato 0.12), para
que la prueba valga con el score de dos decimales de hoy y con el entero del PR #139.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest

from ciclo.cumplimiento import alerta_juridica, retencion, situacion_aviso
from ciclo.score import calcular_score, nivel_score, validar_pesos

C = date(2026, 9, 30)


def aviso(id_, fecha, estado="ENTREGADO"):
    return {"id": id_, "fecha": fecha, "estado": estado}


def entero(score):
    return int(Decimal(str(score)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ── RF36 · Aviso previo, 20 días calendario ───────────────────────────────────

def test_cp_e_20_aviso_19_dias_antes_esta_fuera_de_plazo():
    situacion, _, desde = situacion_aviso([aviso(1, date(2026, 9, 11))], C, 20)
    assert situacion == "FUERA_DE_PLAZO"
    assert desde == date(2026, 10, 1)


def test_cp_e_21_aviso_exactamente_20_dias_antes_esta_a_tiempo():
    situacion, _, desde = situacion_aviso([aviso(1, date(2026, 9, 10))], C, 20)
    assert situacion == "A_TIEMPO"
    assert desde == C


def test_cp_e_22_un_recordatorio_posterior_no_quita_el_aviso_a_tiempo():
    avisos = [aviso(1, date(2026, 9, 10)), aviso(2, date(2026, 9, 25), "ENVIADO")]
    situacion, valido, _ = situacion_aviso(avisos, C, 20)
    assert situacion == "A_TIEMPO"
    assert valido["id"] == 1


def test_cp_e_25_se_cuentan_dias_calendario_aunque_crucen_festivos():
    # 07/12/2026 (lunes) y 08/12/2026 (martes, festivo): 20 días calendario antes del 28/12 es el 08/12.
    corte = date(2026, 12, 28)
    assert situacion_aviso([aviso(1, date(2026, 12, 8))], corte, 20)[0] == "A_TIEMPO"
    assert situacion_aviso([aviso(1, date(2026, 12, 9))], corte, 20)[0] == "FUERA_DE_PLAZO"


def test_cp_e_77_solo_un_aviso_rebotado():
    situacion, _, desde = situacion_aviso([aviso(1, date(2026, 9, 1), "REBOTADO")], C, 20)
    assert situacion == "REBOTADO"
    assert desde is None


def test_cp_e_77_un_rebote_posterior_no_anula_un_aviso_valido_anterior():
    avisos = [aviso(1, date(2026, 9, 1)), aviso(2, date(2026, 9, 20), "REBOTADO")]
    assert situacion_aviso(avisos, C, 20)[0] == "A_TIEMPO"


def test_cp_e_81_el_plazo_sale_del_parametro():
    avisos = [aviso(1, date(2026, 9, 10))]
    assert situacion_aviso(avisos, C, 20)[0] == "A_TIEMPO"
    assert situacion_aviso(avisos, C, 25)[0] == "FUERA_DE_PLAZO"


# ── RF56 · Revisión jurídica (guía C-41) ──────────────────────────────────────

@pytest.mark.parametrize("caso, exigibilidad, reportada, esperado", [
    ("CP-E-83", date(2025, 3, 30), False, None),                       # 18 meses exactos
    ("CP-E-84", date(2025, 3, 29), False, "PRIMER_REPORTE_TARDIO"),    # 18 meses y un día
    ("CP-E-85", date(2018, 9, 30), False, "DATO_CADUCADO"),            # 8 años exactos: «8 años o más»
    ("CP-E-85", date(2018, 10, 1), False, "PRIMER_REPORTE_TARDIO"),    # un día antes de los 8 años
    ("CP-E-86", date(2024, 9, 30), True, None),                        # ya reportada en negativo
    ("CP-E-85", date(2018, 9, 30), True, "DATO_CADUCADO"),             # caduca aunque ya se haya reportado
])
def test_alertas_juridicas_en_las_fronteras(caso, exigibilidad, reportada, esperado):
    assert alerta_juridica(exigibilidad, reportada, True, C) == esperado, caso


def test_cp_e_84_frontera_de_fin_de_mes():
    # 31/03/2025 + 18 meses = 30/09/2026 (septiembre no tiene 31): justo en el corte, sin alerta.
    assert alerta_juridica(date(2025, 3, 31), False, True, C) is None
    assert alerta_juridica(date(2025, 3, 31), False, True, date(2026, 10, 1)) == "PRIMER_REPORTE_TARDIO"


def test_sin_mora_no_hay_alerta_juridica():
    assert alerta_juridica(date(2010, 1, 1), False, False, C) is None


@pytest.mark.parametrize("caso, alerta, concepto, situacion, reportada, esperado", [
    ("CP-E-87", "PRIMER_REPORTE_TARDIO", None, "SIN_AVISO", False, "REVISION_JURIDICA"),
    ("CP-E-88", "PRIMER_REPORTE_TARDIO", {"decision": "REPORTAR"}, "SIN_AVISO", False, "AVISO_PREVIO"),
    ("CP-E-89", "DATO_CADUCADO", {"decision": "REPORTAR"}, "A_TIEMPO", False, None),
    ("CP-E-90", "PRIMER_REPORTE_TARDIO", {"decision": "NO_REPORTAR"}, "A_TIEMPO", False, "REVISION_JURIDICA"),
    ("CP-E-20", None, None, "FUERA_DE_PLAZO", False, "AVISO_PREVIO"),
    ("CP-E-86", None, None, "SIN_AVISO", True, None),
])
def test_retencion(caso, alerta, concepto, situacion, reportada, esperado):
    assert retencion(True, alerta, concepto, situacion, reportada) == esperado, caso


def test_cp_e_24_una_obligacion_al_dia_no_se_retiene():
    assert retencion(False, None, None, None) is None


# ── RF40 y RF41 · Score por deudor ────────────────────────────────────────────

@pytest.mark.parametrize("caso, veces, monto, tendencia, pagos, puntos, nivel", [
    ("CP-E-99", 0, 0, -3, 0, 0, "BAJO"),
    ("CP-E-100", 12, 3000000, 3, 6, 100, "ALTO"),
    ("CP-E-101", 6, 1500000, 0, 3, 50, "MEDIO"),
    ("CP-E-102", 3, 600000, 1, 1, 33, "BAJO"),
    ("CP-E-103", 12, 9000000, 5, 10, 100, "ALTO"),   # todo por encima del tope
    ("CP-E-104", 0, 0, 0, 0, 13, "BAJO"),             # 12,5 sube a 13
    ("CP-E-105", 7, 3100000, 3, 2, 75, "ALTO"),
])
def test_score_con_los_pesos_por_defecto(caso, veces, monto, tendencia, pagos, puntos, nivel):
    score = calcular_score(veces, monto, tendencia, pagos)
    assert entero(score) == puntos, caso
    assert nivel_score(score, 60) == nivel, caso


@pytest.mark.parametrize("score, nivel", [(34, "BAJO"), (35, "MEDIO"), (59, "MEDIO"), (60, "ALTO"), (100, "ALTO")])
def test_cp_e_53_fronteras_del_nivel_con_umbral_60(score, nivel):
    assert nivel_score(score, 60) == nivel


def test_cp_e_50_otros_pesos_cambian_el_score():
    pesos = {"veces_mora": 40, "monto_promedio": 30, "tendencia": 20, "pagos_parciales": 10}
    assert entero(calcular_score(3, 600000, 1, 1, pesos)) == 31
    assert entero(calcular_score(6, 1500000, 0, 3, pesos)) == 50


# ── RF42 · Ponderaciones ──────────────────────────────────────────────────────

VALIDOS = {"veces_mora": 35, "monto_promedio": 25, "tendencia": 25, "pagos_parciales": 15}


def test_cp_e_51_pesos_validos():
    assert validar_pesos(VALIDOS) == {}


@pytest.mark.parametrize("cambio, campo", [
    ({"veces_mora": 45}, "non_field_errors"),                           # suman 110
    ({"veces_mora": -5, "monto_promedio": 65}, "veces_mora"),           # negativo
    ({"veces_mora": 35.5, "monto_promedio": 24.5}, "veces_mora"),       # con decimales
    ({"veces_mora": 101, "monto_promedio": 0, "tendencia": 0, "pagos_parciales": 0}, "veces_mora"),
    ({"veces_mora": "abc"}, "veces_mora"),
])
def test_cp_e_51_pesos_invalidos(cambio, campo):
    assert campo in validar_pesos({**VALIDOS, **cambio})
