from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import reportes_complementarios, score_servicios
from ciclo.views import ScoreView
from tests.ayudas import usuario_con_rol


def _conexion(parametros, corte, filas):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = [parametros, corte]
    cursor.fetchall.return_value = filas
    return conexion, cursor


@pytest.fixture
def filas_mensuales():
    return [
        ("1234567890", "Deudor A", date(2026, 8, 31), 1000000, 2000000, 1, 1, 12),
        ("1111222233", "Deudor B", date(2026, 8, 31), 3000000, 12000000, 3, 0, 12),
        ("1234567890", "Deudor A", date(2026, 10, 31), 2000000, 4000000, 3, 1, 12),
        ("1111222233", "Deudor B", date(2026, 10, 31), 0, 0, 0, 0, 12),
    ]


def test_score_cartera_consulta_solo_cortes_enviados_y_ordena_por_score(filas_mensuales):
    fecha = date(2026, 10, 31)
    conexion, cursor = _conexion((35, 25, 25, 15, 30), (20, fecha), filas_mensuales)
    with patch("ciclo.score_servicios.connection", conexion):
        resultado = score_servicios.obtener_score_cartera()

    assert resultado["fecha_corte"] == "2026-10-31"
    assert resultado["nivel"] is None
    assert resultado["umbral"] == 30
    assert resultado["total"] == 2
    assert resultado["resultados"][0] == {
        "nombre_deudor": "Deudor A",
        "numero_identificacion": "******7890",
        "score": resultado["resultados"][0]["score"],
        "nivel": "ALTO",
        "variables": {
            "veces_en_mora": 2,
            "monto_promedio_adeudado": 500000,
            "tendencia_cuotas": 2,
            "pagos_parciales": 2,
        },
    }
    assert resultado["resultados"][0]["score"] == 36  # 35,83 → entero (OBS-E-15)
    assert resultado["resultados"][1]["nombre_deudor"] == "Deudor B"
    assert resultado["resultados"][1]["nivel"] == "MEDIO"

    consultas = [call.args[0] for call in cursor.execute.call_args_list]
    assert all(not any(palabra in sql.upper() for palabra in ("INSERT", "UPDATE", "MERGE", "DELETE"))
               for sql in consultas)
    assert "CLIENTE_ID" not in consultas[-1]
    assert cursor.execute.call_args_list[-1].args[1] == [fecha, fecha]


def test_score_cartera_filtra_por_nivel(filas_mensuales):
    conexion, _ = _conexion(
        (35, 25, 25, 15, 30),
        (20, date(2026, 10, 31)),
        filas_mensuales,
    )
    with patch("ciclo.score_servicios.connection", conexion):
        resultado = score_servicios.obtener_score_cartera(nivel="ALTO")
    assert resultado["total"] == 1
    assert [deudor["nivel"] for deudor in resultado["resultados"]] == ["ALTO"]


def test_score_sin_cortes_enviados_devuelve_lista_vacia():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = [(35, 25, 25, 15, 60), None]
    with patch("ciclo.score_servicios.connection", conexion):
        resultado = score_servicios.obtener_score_cartera()
    assert resultado == {
        "fecha_corte": None,
        "nivel": None,
        "umbral": 60,
        "total": 0,
        "resultados": [],
    }
    assert cursor.execute.call_count == 2


def test_score_falla_explicito_si_no_hay_parametros():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.return_value = None
    with patch("ciclo.score_servicios.connection", conexion):
        with pytest.raises(score_servicios.ParametrosScoreNoEncontrados):
            score_servicios.obtener_score_cartera()


def test_endpoint_get_score_filtra_el_nivel():
    request = APIRequestFactory().get("/api/score/?nivel=ALTO")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    resultado = {
        "fecha_corte": "2026-10-31",
        "nivel": "ALTO",
        "umbral": 60,
        "total": 0,
        "resultados": [],
    }
    with patch("ciclo.views.score_servicios.obtener_score_cartera", return_value=resultado) as obtener:
        response = ScoreView.as_view()(request)
    assert response.status_code == 200
    assert response.data["nivel"] == "ALTO"
    obtener.assert_called_once_with(nivel="ALTO")


def test_endpoint_score_rechaza_nivel_desconocido():
    request = APIRequestFactory().get("/api/score/?nivel=URGENTE")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    with patch("ciclo.views.score_servicios.obtener_score_cartera") as obtener:
        response = ScoreView.as_view()(request)
    assert response.status_code == 400
    assert "nivel" in response.data
    obtener.assert_not_called()


def test_endpoint_score_reporta_parametros_inexistentes_como_503():
    request = APIRequestFactory().get("/api/score/")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    with patch(
        "ciclo.views.score_servicios.obtener_score_cartera",
        side_effect=score_servicios.ParametrosScoreNoEncontrados,
    ):
        response = ScoreView.as_view()(request)
    assert response.status_code == 503
    assert response.data["detail"]


def test_reporte_de_alto_riesgo_usa_el_score_del_corte_seleccionado():
    resultado = {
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
        return_value=resultado,
    ) as obtener:
        filas = reportes_complementarios._deudores_alto_riesgo(20)
    obtener.assert_called_once_with(nivel="ALTO", corte_id=20)
    assert filas[1] == [
        "Deudor A", "******7890", 75, "ALTO", 8, 1500000, 2, 4,
    ]
