from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from parametros import score_servicios
from parametros.views import HistorialScoreView, ParametrosScoreView, SimularScoreView
from tests.ayudas import usuario_con_rol


_PESOS = {
    "veces_mora": 35,
    "monto_promedio": 25,
    "tendencia": 25,
    "pagos_parciales": 15,
}
_ENTRADA = {"pesos": _PESOS, "umbral": 60}


def _conexion(fetchone=(), fetchall=()):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = list(fetchone)
    cursor.fetchall.return_value = list(fetchall)
    return conexion, cursor


def test_obtener_parametros_score_devuelve_pesos_y_usuario():
    fila = (35, 25, 25, 15, 60, "N", 4, datetime(2026, 11, 1, 12, 0))
    conexion, cursor = _conexion([fila])
    with patch("parametros.score_servicios.connection", conexion), \
            patch("parametros.score_servicios._nombres_usuarios", return_value={4: "Admin"}):
        resultado = score_servicios.obtener_parametros_score()
    assert resultado == {
        "pesos": _PESOS,
        "umbral": 60,
        "por_confirmar": False,
        "actualizado_por": "Admin",
        "fecha_actualizacion": "2026-11-01T12:00:00-05:00",
    }
    assert "NV_PARAMETRO_SCORE" in cursor.execute.call_args.args[0]


def test_falla_explicito_si_no_existe_la_fila_de_parametros():
    conexion, _ = _conexion([None])
    with patch("parametros.score_servicios.connection", conexion):
        with pytest.raises(score_servicios.ParametrosScoreNoEncontrados):
            score_servicios.obtener_parametros_score()


def test_actualiza_parametros_e_inserta_historial_en_la_misma_transaccion():
    conexion, cursor = _conexion([
        (35, 25, 25, 15, 60, "S", None, None),
    ])
    usuario = usuario_con_rol("ADMINISTRADOR")
    usuario.pk = 9
    actualizado = {
        "pesos": {"veces_mora": 40, "monto_promedio": 20, "tendencia": 25, "pagos_parciales": 15},
        "umbral": 65,
    }
    respuesta = {
        "pesos": actualizado["pesos"],
        "umbral": 65,
        "por_confirmar": False,
        "actualizado_por": "Admin",
        "fecha_actualizacion": "2026-11-01T12:00:00-05:00",
    }
    with patch("parametros.score_servicios.connection", conexion), \
            patch("parametros.score_servicios.transaction.atomic", nullcontext), \
            patch("parametros.score_servicios.obtener_parametros_score", return_value=respuesta), \
            patch("parametros.score_servicios.registrar_bitacora") as bitacora, \
            patch(
                "parametros.score_servicios.tolerar_fallo_bitacora",
                return_value=nullcontext(),
            ):
        resultado = score_servicios.guardar_parametros_score(actualizado, usuario)
    assert resultado == respuesta
    assert cursor.execute.call_count == 3
    sql_actualizar, params_actualizar = cursor.execute.call_args_list[1].args
    assert "UPDATE NEXOVOLT.NV_PARAMETRO_SCORE" in sql_actualizar
    assert "POR_CONFIRMAR = 'N'" in sql_actualizar
    assert params_actualizar == [40, 20, 25, 15, 65, 9]
    sql_historial, params_historial = cursor.execute.call_args_list[2].args
    assert "NV_PARAMETRO_SCORE_HIST" in sql_historial
    assert "SEQ_NV_PARAMETRO_SCORE_HIST.NEXTVAL" in sql_historial
    assert params_historial == [9, 40, 20, 25, 15, 65, "Parámetros de score actualizados."]
    bitacora.assert_called_once()


def test_obtener_historial_score_enmascara_nombres_por_ids_de_usuario():
    filas = [(6, datetime(2026, 11, 1), 9, 40, 20, 25, 15, 65, "Cambio")]
    conexion, _ = _conexion(fetchall=filas)
    with patch("parametros.score_servicios.connection", conexion), \
            patch("parametros.score_servicios._nombres_usuarios", return_value={9: "Admin"}):
        historial = score_servicios.obtener_historial_score()
    assert historial == [{
        "id": 6,
        "fecha": "2026-11-01T00:00:00-05:00",
        "usuario": "Admin",
        "pesos": {"veces_mora": 40, "monto_promedio": 20, "tendencia": 25, "pagos_parciales": 15},
        "umbral": 65,
        "detalle": "Cambio",
    }]


def test_simula_con_pesos_propuestos_sin_modificar_parametros():
    cartera = {
        "resultados": [{
            "nivel": "MEDIO",
            "variables": {
                "veces_en_mora": 6,
                "monto_promedio_adeudado": 0,
                "tendencia_cuotas": -3,
                "pagos_parciales": 0,
            },
        }],
    }
    entrada = {
        "pesos": {"veces_mora": 100, "monto_promedio": 0, "tendencia": 0, "pagos_parciales": 0},
        "umbral": 50,
    }
    with patch(
        "parametros.score_servicios.score_servicios.obtener_score_cartera",
        return_value=cartera,
    ) as obtener:
        resultado = score_servicios.simular_parametros_score(entrada)
    assert resultado == {"alto_riesgo": 1, "alto_riesgo_actual": 0}
    obtener.assert_called_once_with()


@pytest.mark.parametrize("rol", ["ANALISTA_CARTERA", "ADMINISTRADOR"])
def test_get_parametros_score_acepta_ambos_roles(rol):
    request = APIRequestFactory().get("/api/parametros/score/")
    force_authenticate(request, user=usuario_con_rol(rol))
    resultado = {
        "pesos": _PESOS,
        "umbral": 60,
        "por_confirmar": True,
        "actualizado_por": None,
        "fecha_actualizacion": None,
    }
    with patch("parametros.views.score_servicios.obtener_parametros_score", return_value=resultado):
        response = ParametrosScoreView.as_view()(request)
    assert response.status_code == 200
    assert response.data["pesos"] == _PESOS


def test_put_parametros_score_es_solo_administrador():
    request = APIRequestFactory().put("/api/parametros/score/", _ENTRADA, format="json")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    response = ParametrosScoreView.as_view()(request)
    assert response.status_code == 403


def test_put_parametros_score_guarda_y_devuelve_la_configuracion():
    request = APIRequestFactory().put("/api/parametros/score/", _ENTRADA, format="json")
    force_authenticate(request, user=usuario_con_rol("ADMINISTRADOR"))
    resultado = {
        "pesos": _PESOS,
        "umbral": 60,
        "por_confirmar": False,
        "actualizado_por": "Admin",
        "fecha_actualizacion": "2026-11-01T12:00:00-05:00",
    }
    with patch(
        "parametros.views.score_servicios.guardar_parametros_score",
        return_value=resultado,
    ) as guardar:
        response = ParametrosScoreView.as_view()(request)
    assert response.status_code == 200
    guardar.assert_called_once()
    assert response.data["por_confirmar"] is False


def test_put_parametros_score_valida_que_los_pesos_sumen_cien():
    entrada = {"pesos": {**_PESOS, "veces_mora": 34}, "umbral": 60}
    request = APIRequestFactory().put("/api/parametros/score/", entrada, format="json")
    force_authenticate(request, user=usuario_con_rol("ADMINISTRADOR"))
    response = ParametrosScoreView.as_view()(request)
    assert response.status_code == 400
    assert "pesos" in response.data


def test_simulacion_y_historial_tienen_rutas_de_lectura_compatibles():
    request = APIRequestFactory().post("/api/parametros/score/simular/", _ENTRADA, format="json")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    with patch(
        "parametros.views.score_servicios.simular_parametros_score",
        return_value={"alto_riesgo": 3, "alto_riesgo_actual": 2},
    ):
        response = SimularScoreView.as_view()(request)
    assert response.status_code == 200
    assert response.data == {"alto_riesgo": 3, "alto_riesgo_actual": 2}

    historial_request = APIRequestFactory().get("/api/parametros/score/historial/")
    force_authenticate(historial_request, user=usuario_con_rol("ADMINISTRADOR"))
    with patch("parametros.views.score_servicios.obtener_historial_score", return_value=[]):
        historial_response = HistorialScoreView.as_view()(historial_request)
    assert historial_response.status_code == 200
    assert historial_response.data == []
