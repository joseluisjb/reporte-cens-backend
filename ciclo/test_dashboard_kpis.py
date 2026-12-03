from decimal import Decimal
from unittest.mock import MagicMock, patch

from ciclo import servicios


def _conexion():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    return conexion, cursor


def test_kpis_agrega_estados_mora_mensual_y_notificaciones_pendientes():
    conexion, cursor = _conexion()
    cursor.fetchall.side_effect = [
        [("01", 3, Decimal("1000")), ("03", 2, Decimal("500"))],
        [
            ("2026-07", 1, Decimal("200")),
            ("2026-08", 0, Decimal("0")),
            ("2026-09", 2, Decimal("700")),
            ("2026-10", 0, Decimal("0")),
            ("2026-11", 1, Decimal("100")),
            ("2026-12", 3, Decimal("900")),
        ],
    ]
    cursor.fetchone.return_value = (1,)

    with patch("ciclo.servicios.connection", conexion):
        resultado = servicios._obtener_kpis_dashboard(12)

    assert resultado["total_obligaciones"] == 5
    assert resultado["por_estado"] == [
        {
            "estado": "01",
            "label": "Vigente",
            "cantidad": 3,
            "monto_total": Decimal("1000"),
        },
        {
            "estado": "03",
            "label": "Dudoso recaudo",
            "cantidad": 2,
            "monto_total": Decimal("500"),
        },
    ]
    assert len(resultado["mora_mensual"]) == 6
    assert resultado["mora_mensual"][-1] == {
        "mes": "2026-12",
        "cantidad_en_mora": 3,
        "monto_mora": Decimal("900"),
    }
    assert resultado["notificaciones_pendientes"] == 1
    sql = " ".join(call.args[0] for call in cursor.execute.call_args_list)
    assert "NV_AVISO_PREVIO" in sql
    assert "ROW_NUMBER() OVER" in sql


def test_kpis_sin_corte_devuelve_estados_vacios_y_seis_meses():
    conexion, cursor = _conexion()
    cursor.fetchall.return_value = [
        ("2026-07", 0, Decimal("0")),
        ("2026-08", 0, Decimal("0")),
        ("2026-09", 0, Decimal("0")),
        ("2026-10", 0, Decimal("0")),
        ("2026-11", 0, Decimal("0")),
        ("2026-12", 0, Decimal("0")),
    ]

    with patch("ciclo.servicios.connection", conexion):
        resultado = servicios._obtener_kpis_dashboard(None)

    assert resultado["total_obligaciones"] == 0
    assert resultado["por_estado"] == []
    assert resultado["notificaciones_pendientes"] == 0
    assert len(resultado["mora_mensual"]) == 6
    assert cursor.execute.call_count == 1
