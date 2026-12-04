"""RF34: las fechas del respaldo se guardan con AHORA_BOGOTA_SQL.

FECHA_RESPALDO y VERIFICADO_EN son TIMESTAMP WITH TIME ZONE. Con un datetime de Python sin zona, Oracle
las guardaba con la zona de la sesión ("UTC") y oracledb en modo thin no podía leerlas (DPY-3022):
GET /archivos/ y GET /respaldos/ respondían 500 en cuanto existía un respaldo. Con SYSTIMESTAMP solo
se leían, pero 5 horas adelantadas.
"""
import inspect
from datetime import datetime
from unittest.mock import MagicMock, patch

from cartera import servicios
from config.formatos import AHORA_BOGOTA_SQL


def _conexion(fetchone):
    cursor = MagicMock()
    cursor.fetchone.side_effect = fetchone
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn, cursor


def test_verificar_respaldo_marca_la_hora_de_bogota_en_oracle():
    conn, cursor = _conexion([("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", b"")])
    with patch("cartera.servicios.connection", conn), \
            patch("cartera.servicios.listar_respaldos", return_value=[{"id": 7}]):
        servicios.verificar_respaldo(7)
    sql, params = cursor.execute.call_args_list[-1].args
    assert "VERIFICADO_EN = " + AHORA_BOGOTA_SQL in sql
    assert params == ["S", 7]


def test_generar_archivo_guarda_el_respaldo_con_la_hora_de_bogota():
    fuente = inspect.getsource(servicios.generar_archivo)
    insert = fuente[fuente.index("INSERT INTO NEXOVOLT.NV_RESPALDO_ARCHIVO"):]
    insert = insert[:insert.index(")\n", insert.index("VALUES"))]
    assert "AHORA_BOGOTA_SQL" in insert
    assert "ahora_para_bd" not in insert


def test_ninguna_fecha_del_respaldo_se_envia_como_parametro():
    conn, cursor = _conexion([("abc", b"x")])
    with patch("cartera.servicios.connection", conn), \
            patch("cartera.servicios.listar_respaldos", return_value=[{"id": 1}]):
        servicios.verificar_respaldo(1)
    for llamada in cursor.execute.call_args_list:
        params = llamada.args[1] if len(llamada.args) > 1 else []
        assert not any(isinstance(p, datetime) for p in params)


def test_ahora_bogota_sql_usa_un_desfase_numerico():
    assert AHORA_BOGOTA_SQL == "SYSTIMESTAMP AT TIME ZONE '-05:00'"
