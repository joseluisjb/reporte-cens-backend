from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import servicios
from ciclo.score_servicios import ParametrosScoreNoEncontrados
from ciclo.views import DashboardView, PanelView
from tests.ayudas import usuario_con_rol


def _conexion():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    return conexion, cursor


def test_dashboard_filtra_corte_y_evolucion_y_devuelve_montos_enteros():
    conexion, cursor = _conexion()
    cursor.fetchall.side_effect = [
        [(3, date(2026, 11, 30)), (4, date(2026, 12, 31))],
        [("01", 2, Decimal("200")), ("03", 1, Decimal("100"))],
        [("AL_DIA", 1, 0), ("01", 1, 25), ("04-05", 1, 50)],
        [("Titular", "123456789", 2, 200, 75, 120)],
        [
            ("2026-11-30", 25, 300, 2),
            ("2026-12-31", 75, 300, 3),
        ],
    ]
    cursor.fetchone.return_value = (3, Decimal("600"), Decimal("75"))

    with patch("ciclo.servicios.connection", conexion):
        resultado = servicios.obtener_dashboard(
            desde=date(2026, 11, 1),
            hasta=date(2026, 12, 31),
            rango_mora="1-29",
            orden="monto",
        )

    assert resultado["fecha_corte"] == "2026-12-31"
    assert resultado["cortes"] == [
        {"corte_id": 3, "fecha_corte": "2026-11-30"},
        {"corte_id": 4, "fecha_corte": "2026-12-31"},
    ]
    assert resultado["indicadores"] == {
        "obligaciones": 3,
        "saldo": 600,
        "valor_mora": 75,
        "porcentaje_mora": 12.5,
    }
    assert resultado["por_estado"][0]["monto_total"] == 200
    assert all(
        isinstance(item["monto_total"], int) for item in resultado["por_estado"]
    )
    assert resultado["por_edad_mora"][1] == {
        "tramo": "00",
        "cantidad": 0,
        "valor_mora": 0,
    }
    assert resultado["ranking"] == [
        {
            "nombre_deudor": "Titular",
            "numero_identificacion": "******6789",
            "obligaciones": 2,
            "saldo": 200,
            "valor_mora": 75,
            "dias_mora": 120,
        }
    ]
    assert resultado["evolucion"][-1] == {
        "fecha_corte": "2026-12-31",
        "valor_mora": 75,
        "saldo": 300,
        "obligaciones": 3,
    }
    sql = " ".join(call.args[0] for call in cursor.execute.call_args_list)
    assert "BETWEEN 1 AND 29" in sql
    assert "FETCH FIRST 8 ROWS ONLY" in sql
    assert "rd.CLIENTE_ID" not in sql


def test_dashboard_sin_cortes_devuelve_estructura_vacia_y_montos_enteros():
    conexion, cursor = _conexion()
    cursor.fetchall.side_effect = [[], []]

    with patch("ciclo.servicios.connection", conexion):
        resultado = servicios.obtener_dashboard(
            desde=date(2026, 11, 1),
            hasta=date(2026, 12, 31),
        )

    assert resultado["fecha_corte"] is None
    assert resultado["cortes"] == []
    assert resultado["indicadores"] == {
        "obligaciones": 0,
        "saldo": 0,
        "valor_mora": 0,
        "porcentaje_mora": 0.0,
    }
    assert len(resultado["por_edad_mora"]) == 9
    assert all(isinstance(item["valor_mora"], int) for item in resultado["por_edad_mora"])
    assert resultado["evolucion"] == []


def test_dashboard_rechaza_filtros_invalidos_por_campo():
    usuario = usuario_con_rol("ANALISTA_CARTERA")
    casos = [
        ("/api/dashboard/?rango_mora=30-40", "rango_mora"),
        ("/api/dashboard/?orden=saldo", "orden"),
        ("/api/dashboard/?desde=2026-12-31&hasta=2026-11-30", "hasta"),
        ("/api/dashboard/?desde=ayer", "desde"),
    ]

    for url, campo in casos:
        request = APIRequestFactory().get(url)
        force_authenticate(request, user=usuario)
        response = DashboardView.as_view()(request)
        assert response.status_code == 400
        assert campo in response.data


def test_dashboard_aplica_por_defecto_el_rango_de_seis_meses():
    conexion, cursor = _conexion()
    cursor.fetchall.side_effect = [[], []]
    with patch("ciclo.servicios.connection", conexion), \
            patch("ciclo.servicios.timezone.localdate", return_value=date(2026, 12, 3)):
        resultado = servicios.obtener_dashboard()

    assert resultado["desde"] == "2026-07-01"
    assert resultado["hasta"] == "2026-12-03"
    assert resultado["rango_mora"] == "todas"
    assert resultado["orden"] == "monto"


def test_dashboard_view_pasa_filtros_validos_al_servicio():
    usuario = usuario_con_rol("ANALISTA_CARTERA")
    request = APIRequestFactory().get(
        "/api/dashboard/?desde=2026-11-01&hasta=2026-12-31&rango_mora=360%2B&orden=dias"
    )
    force_authenticate(request, user=usuario)
    with patch(
        "ciclo.views.servicios.obtener_dashboard",
        return_value={"fecha_corte": None},
    ) as dashboard:
        response = DashboardView.as_view()(request)

    assert response.status_code == 200
    dashboard.assert_called_once_with(
        desde=date(2026, 11, 1),
        hasta=date(2026, 12, 31),
        rango_mora="360+",
        orden="dias",
    )


def test_panel_usa_situacion_aviso_y_no_expone_kpis_fuera_de_contrato():
    conexion, cursor = _conexion()
    cursor.fetchall.return_value = [("01", 2), ("03", 2)]
    cursor.fetchone.side_effect = [(date(2026, 12, 31),), (1,)]
    cumplimiento = [
        {
            "en_mora": True,
            "reportada_en_negativo": False,
            "situacion_aviso": "FUERA_DE_PLAZO",
            "retencion": "AVISO_PREVIO",
        },
        {
            "en_mora": True,
            "reportada_en_negativo": False,
            "situacion_aviso": "A_TIEMPO",
            "retencion": None,
        },
        {
            "en_mora": True,
            "reportada_en_negativo": True,
            "situacion_aviso": "SIN_AVISO",
            "retencion": None,
        },
        {
            "en_mora": True,
            "reportada_en_negativo": False,
            "situacion_aviso": "SIN_AVISO",
            "retencion": "REVISION_JURIDICA",
        },
    ]
    with patch("ciclo.servicios.connection", conexion), \
            patch("ciclo.servicios._obtener_ultimo_corte_ciclo", return_value=7), \
            patch("ciclo.servicios._contar_en_reclamo", return_value=1), \
            patch("ciclo.servicios._contar_novedades_pendientes", return_value=2), \
            patch("parametros.servicios.datos_entidad", return_value={"con_marcador": False}), \
            patch("cartera.servicios.listar_archivos", return_value=[]), \
            patch("ciclo.servicios._proximo_corte", return_value="2027-01-31"), \
            patch("ciclo.cumplimiento.cumplimiento_corte", return_value=cumplimiento), \
            patch(
                "ciclo.score_servicios.obtener_score_cartera",
                return_value={"total": 7},
            ) as score:
        resultado = servicios.obtener_panel_resumen()

    score.assert_called_once_with(nivel="ALTO")
    assert resultado["avisos_pendientes"] == 2
    assert resultado["revision_juridica_pendiente"] == 1
    assert resultado["proximo_corte"] == "2027-01-31"
    assert resultado["deudores_alto_riesgo"] == 7
    assert "notificaciones_pendientes" not in resultado
    assert "mora_mensual" not in resultado
    assert "por_estado" not in resultado


def test_panel_responde_503_si_no_hay_parametros_validos_de_score():
    usuario = usuario_con_rol("ANALISTA_CARTERA")
    request = APIRequestFactory().get("/api/panel/resumen/")
    force_authenticate(request, user=usuario)
    with patch(
        "ciclo.views.servicios.obtener_panel_resumen",
        side_effect=ParametrosScoreNoEncontrados,
    ):
        response = PanelView.as_view()(request)

    assert response.status_code == 503
    assert response.data == {
        "detail": "No hay parámetros válidos para calcular el score de riesgo."
    }
