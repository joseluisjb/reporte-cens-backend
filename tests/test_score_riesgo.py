"""Cálculo del score por deudor (RF40, contrato 0.11)."""
from decimal import Decimal

import pytest

from ciclo.score import (
    DatoInvalido,
    calcular_score,
    componentes,
    nivel_score,
    validar_pesos,
)


def test_score_aplica_las_cuatro_variables_y_pesos_por_defecto():
    assert calcular_score(6, 1500000, 0, 3) == 50


def test_score_aplica_pesos_configurados():
    pesos = {
        "veces_mora": 100,
        "monto_promedio": 0,
        "tendencia": 0,
        "pagos_parciales": 0,
    }
    assert calcular_score(6, 0, -3, 0, pesos) == 50


def test_variables_se_topan_y_tendencia_se_limita_a_menos_tres_y_tres():
    valores = componentes(15, 6000000, 8, 10)
    assert valores == {
        "veces_mora": Decimal("1"),
        "monto_promedio": Decimal("1"),
        "tendencia": Decimal("1"),
        "pagos_parciales": Decimal("1"),
    }
    assert componentes(0, 0, -8, 0)["tendencia"] == Decimal("0")


@pytest.mark.parametrize(("valor", "esperado"), [
    (60, "ALTO"),
    (59.99, "MEDIO"),
    (35, "MEDIO"),
    (34.99, "BAJO"),
])
def test_nivel_usa_umbral_y_limite_de_25_puntos(valor, esperado):
    assert nivel_score(valor, 60) == esperado


def test_nivel_usa_el_umbral_configurado():
    assert nivel_score(75, 80) == "MEDIO"
    assert nivel_score(80, 80) == "ALTO"


def test_pesos_deben_ser_enteros_y_sumar_cien():
    assert validar_pesos({
        "veces_mora": 35,
        "monto_promedio": 25,
        "tendencia": 25,
        "pagos_parciales": 15,
    }) == {}
    assert validar_pesos({
        "veces_mora": 35.5,
        "monto_promedio": 25,
        "tendencia": 25,
        "pagos_parciales": 15,
    }) == {"veces_mora": ["Ingresa un porcentaje entero entre 0 y 100."]}
    assert "non_field_errors" in validar_pesos({
        "veces_mora": 30,
        "monto_promedio": 25,
        "tendencia": 25,
        "pagos_parciales": 15,
    })


@pytest.mark.parametrize(("veces", "monto", "tendencia", "parciales"), [
    (-1, 0, 0, 0),
    (0, -1, 0, 0),
    (0, 0, 0, -1),
    (1.5, 0, 0, 0),
])
def test_variables_invalidas_no_generan_score(veces, monto, tendencia, parciales):
    with pytest.raises(DatoInvalido):
        calcular_score(veces, monto, tendencia, parciales)


def test_score_entero_con_la_mitad_hacia_arriba():
    """OBS-E-15 (CP-E-104): sin mora ni pagos parciales y tendencia estable, 25 × 0,5 = 12,5 → 13."""
    assert calcular_score(0, 0, 0, 0) == 13
    assert isinstance(calcular_score(0, 0, 0, 0), int)
