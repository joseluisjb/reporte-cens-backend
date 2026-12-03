from contextlib import nullcontext
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import score_servicios
from ciclo.views import ObligacionesViewSet
from tests.ayudas import usuario_con_rol


def _conexion(fetchone):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = list(fetchone)
    return conexion, cursor


def test_recalcula_score_con_parametros_historial_y_actualiza_sin_duplicar():
    conexion, cursor = _conexion([
        (5,),
        (12, "07", 500000, 1000000, "01", "N"),
        (2,),
        (40, 30, 30),
    ])
    with patch("ciclo.score_servicios.connection", conexion), \
            patch("ciclo.score_servicios.transaction.atomic", nullcontext), \
            patch("ciclo.score_servicios._obtener_ultimo_corte_ciclo", return_value=12), \
            patch("ciclo.score_servicios.registrar_bitacora"), \
            patch("ciclo.score_servicios.tolerar_fallo_bitacora", return_value=nullcontext()):
        resultado = score_servicios.recalcular_score_obligacion(5)

    assert resultado == {
        "corte_id": 12,
        "obligacion_id": 5,
        "score_riesgo": Decimal("47.00"),
        "semaforo": "AMARILLO",
        "semaforo_texto": "Riesgo medio",
    }
    sql_merge = cursor.execute.call_args_list[-1].args[0]
    assert "MERGE INTO NEXOVOLT.NV_SCORE_RIESGO" in sql_merge
    assert "SEQ_NV_SCORE_RIESGO.NEXTVAL" in sql_merge
    assert cursor.execute.call_args_list[-1].args[1] == [
        12, 5, Decimal("47.00"), "AMARILLO", Decimal("47.00"), "AMARILLO"
    ]


@pytest.mark.parametrize("estado, eliminada", [("02", "N"), ("07", "N"), ("01", "S")])
def test_no_calcula_score_de_obligacion_cerrada_o_eliminada(estado, eliminada):
    conexion, cursor = _conexion([(5,), (12, "07", 500000, 1000000, estado, eliminada)])
    with patch("ciclo.score_servicios.connection", conexion), \
            patch("ciclo.score_servicios.transaction.atomic", nullcontext), \
            patch("ciclo.score_servicios._obtener_ultimo_corte_ciclo", return_value=12):
        with pytest.raises(score_servicios.ScoreNoAplicable):
            score_servicios.recalcular_score_obligacion(5)
    assert cursor.execute.call_count == 2


def test_no_guarda_score_si_faltan_parametros():
    conexion, cursor = _conexion([
        (5,),
        (12, "07", 500000, 1000000, "01", "N"),
        (2,),
        None,
    ])
    with patch("ciclo.score_servicios.connection", conexion), \
            patch("ciclo.score_servicios.transaction.atomic", nullcontext), \
            patch("ciclo.score_servicios._obtener_ultimo_corte_ciclo", return_value=12):
        with pytest.raises(score_servicios.ParametrosScoreNoEncontrados):
            score_servicios.recalcular_score_obligacion(5)
    assert not any("MERGE INTO" in call.args[0] for call in cursor.execute.call_args_list)


def test_endpoint_put_recalcula_score_de_obligacion():
    request = APIRequestFactory().put("/api/obligaciones/5/score-riesgo/")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    resultado = {
        "corte_id": 12,
        "obligacion_id": 5,
        "score_riesgo": Decimal("47.00"),
        "semaforo": "AMARILLO",
        "semaforo_texto": "Riesgo medio",
    }
    with patch(
        "ciclo.views.score_servicios.recalcular_score_obligacion",
        return_value=resultado,
    ):
        response = ObligacionesViewSet.as_view({"put": "recalcular_score_riesgo"})(
            request, pk="5"
        )
    assert response.status_code == 200
    assert response.data["score_riesgo"] == Decimal("47.00")

