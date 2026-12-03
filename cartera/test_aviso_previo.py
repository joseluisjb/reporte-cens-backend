from unittest.mock import MagicMock, patch

from cartera import servicios


def test_aviso_previos_vigentes_generan_regla_correctiva_del_corte():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.return_value = (1,)
    cursor.fetchall.return_value = []
    with patch("cartera.servicios.connection", conexion), patch(
        "ciclo.cumplimiento.cumplimiento_corte",
        return_value=[{
            "en_mora": True,
            "reportada_en_negativo": False,
            "situacion_aviso": "FUERA_DE_PLAZO",
            "retencion": "AVISO_PREVIO",
            "obligacion_id": 5,
            "numero_obligacion": "2259-1001",
        }],
    ):
        reglas = servicios._evaluar_reglas(12)
    assert any(
        r["regla"] == "AVISO_PREVIO"
        and r["severidad"] == "CORRECTIVA"
        and r["obligacion_id"] == 5
        for r in reglas
    )
