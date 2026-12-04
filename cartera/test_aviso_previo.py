from unittest.mock import MagicMock, patch

from cartera import servicios


def test_aviso_previo_no_bloquea_validacion_global_del_corte():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.return_value = (1,)
    cursor.fetchall.return_value = []
    with patch("cartera.servicios.connection", conexion):
        reglas = servicios._evaluar_reglas(12)
    assert not any(r["regla"] == "AVISO_PREVIO" for r in reglas)
