"""Score de riesgo (RF40) y semáforo (RF42): casos CP-E-41 a CP-E-54 del plan de pruebas de la Iteración 3."""
from decimal import Decimal

import pytest

from ciclo.score import (
    AMARILLO,
    MSG_PESO,
    MSG_SUMA,
    ROJO,
    VERDE,
    DatoInvalido,
    calcular_score,
    componentes,
    semaforo,
    validar_pesos,
)


@pytest.mark.parametrize("caso, edad, veces, saldo, valor_inicial, esperado, color", [
    ("CP-E-41", "00", 0, 0, 1000000, "0.00", VERDE),
    ("CP-E-42", "14", 5, 1000000, 1000000, "100.00", ROJO),
    ("CP-E-43", "07", 2, 500000, 1000000, "47.00", AMARILLO),
    ("CP-E-44", "01", 1, 200000, 1000000, "14.86", VERDE),
    ("CP-E-45", "12", 10, 900000, 1000000, "91.29", ROJO),
])
def test_casos_de_verificacion_con_pesos_por_defecto(caso, edad, veces, saldo, valor_inicial, esperado, color):
    score = calcular_score(edad, veces, saldo, valor_inicial)
    assert score == Decimal(esperado), caso
    assert semaforo(score) == color, caso


def test_cp_e_46_saldo_mayor_que_el_valor_inicial_cuenta_como_1():
    assert componentes("00", 0, 1500000, 1000000)["saldo"] == 100
    assert calcular_score("00", 0, 1500000, 1000000) == Decimal("30.00")


def test_cp_e_47_valor_inicial_en_cero_no_divide_por_cero():
    assert componentes("05", 1, 300000, 0)["saldo"] == 0
    assert calcular_score("05", 1, 300000, None) == calcular_score("05", 1, 0, 1000000)


def test_cp_e_50_con_otros_pesos_cambia_el_resultado():
    pesos = {"edad_mora": 50, "historial": 25, "saldo": 25}
    assert calcular_score("07", 2, 500000, 1000000, pesos) == Decimal("47.50")


def test_el_historial_se_topa_en_5_veces():
    assert componentes("00", 5, 0, 1)["historial"] == componentes("00", 40, 0, 1)["historial"] == 100


def test_acepta_la_edad_como_codigo_o_como_numero():
    assert calcular_score("07", 2, 1, 2) == calcular_score(7, 2, 1, 2)


@pytest.mark.parametrize("edad, veces, saldo", [
    ("15", 0, 0), ("-1", 0, 0), ("03", -1, 0), ("03", 0, -5), ("xx", 0, 0), (None, 0, 0), ("03", "dos", 0), ("03", 0, "abc"),
])
def test_datos_fuera_de_rango_no_dan_score(edad, veces, saldo):
    with pytest.raises(DatoInvalido):
        calcular_score(edad, veces, saldo, 1000000)


@pytest.mark.parametrize("score, color", [
    (0, VERDE), (33, VERDE), (34, AMARILLO), (66, AMARILLO), (67, ROJO), (100, ROJO),  # CP-E-53
    ("33.40", VERDE), ("33.60", AMARILLO), ("66.49", AMARILLO), ("66.50", ROJO),  # CP-E-54
])
def test_fronteras_del_semaforo(score, color):
    assert semaforo(score) == color


def test_pesos_validos():
    assert validar_pesos({"edad_mora": 40, "historial": 30, "saldo": 30}) == {}
    assert validar_pesos({"edad_mora": "33.5", "historial": "33.5", "saldo": 33}) == {}


@pytest.mark.parametrize("pesos, errores", [
    ({"edad_mora": 50, "historial": 30, "saldo": 30}, {"non_field_errors": [MSG_SUMA]}),  # CP-E-51
    ({"edad_mora": -10, "historial": 60, "saldo": 50}, {"edad_mora": [MSG_PESO]}),
    ({"edad_mora": "abc", "historial": 50, "saldo": 50}, {"edad_mora": [MSG_PESO]}),
    ({"edad_mora": 101, "historial": 0, "saldo": 0}, {"edad_mora": [MSG_PESO]}),
    ({"historial": 50, "saldo": 50}, {"edad_mora": [MSG_PESO]}),
])
def test_pesos_invalidos(pesos, errores):
    assert validar_pesos(pesos) == errores


def test_con_pesos_invalidos_no_calcula():
    with pytest.raises(DatoInvalido):
        calcular_score("07", 2, 1, 2, {"edad_mora": 10, "historial": 10, "saldo": 10})
