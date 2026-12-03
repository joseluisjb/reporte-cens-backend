from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from novedades import servicios


def _conexion(fetchone=(), fetchall=()):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = list(fetchone)
    cursor.fetchall.return_value = list(fetchall)
    return conexion, cursor


def test_listado_calcula_caducidad_con_fecha_cierre_y_limita_estados():
    conexion, cursor = _conexion(fetchall=[
        (5, "2259-1001", date(2022, 1, 31), date(2026, 1, 31)),
    ])
    with patch("novedades.servicios.connection", conexion):
        resultado = servicios.listar_obligaciones_caducables()
    sql = cursor.execute.call_args.args[0]
    assert "ADD_MONTHS(o.FECHA_CIERRE, 48) <= TRUNC(SYSDATE)" in sql
    assert "vu.ESTADO_TU IN ('02', '07')" in sql
    assert "e.BLOQUEADA = 'S'" in sql
    assert resultado[0]["fecha_caducidad"] == "2026-01-31"


def test_caducar_crea_novedad_y_reutiliza_el_flujo_de_rf50():
    fecha_cierre = date(2022, 1, 31)
    vencimiento = date(2026, 1, 31)
    conexion, cursor = _conexion(
        fetchone=[
            (15,),  # motivo CADUCIDAD DE LA INFORMACION
            (5,),   # bloqueo de la fila NV_OBLIGACION
            (5, "2259-1001", fecha_cierre, vencimiento),
            (80,),  # SEQ_NV_NOVEDAD
        ],
        fetchall=[(5, "2259-1001", fecha_cierre, vencimiento)],
    )
    with patch("novedades.servicios.connection", conexion), \
            patch("novedades.servicios.transaction.atomic", nullcontext), \
            patch("novedades.servicios.hoy_bogota", return_value=date(2026, 12, 3)), \
            patch("novedades.servicios._registrar_eliminacion") as registrar, \
            patch("novedades.servicios.registrar_bitacora") as bitacora:
        procesadas = servicios.caducar_obligaciones()

    assert len(procesadas) == 1
    registrar.assert_called_once_with(
        obligacion_id=5,
        novedad_id=80,
        fecha=date(2026, 12, 3),
        motivo_eliminacion={"codigo": "15"},
        numero_transaccion_tu="AUTO-CADUCIDAD-LEY2157",
    )
    bitacora.assert_called_once_with(
        "CADUCIDAD_AUTOMATICA",
        "NV_OBLIGACION",
        "5",
        "Caducidad automática Ley 2157; fecha de caducidad: 2026-01-31",
    )
    insert = next(c for c in cursor.execute.call_args_list if "INSERT INTO" in c.args[0])
    assert "NV_NOVEDAD" in insert.args[0]
    assert "'AUTOMATICA', 'GESTIONADA'" in insert.args[0]


def test_segunda_validacion_omite_obligacion_que_ya_no_es_caducable():
    conexion, cursor = _conexion(
        fetchone=[(15,), (5,), None],
        fetchall=[(5, "2259-1001", date(2022, 1, 31), date(2026, 1, 31))],
    )
    with patch("novedades.servicios.connection", conexion), \
            patch("novedades.servicios.transaction.atomic", nullcontext), \
            patch("novedades.servicios._registrar_eliminacion") as registrar:
        assert servicios.caducar_obligaciones() == []
    registrar.assert_not_called()
    assert not any("INSERT INTO" in c.args[0] for c in cursor.execute.call_args_list)


def test_comando_simular_solo_lista_y_no_ejecuta_eliminaciones():
    from django.core.management import call_command
    from io import StringIO

    salida = StringIO()
    candidatas = [{
        "obligacion_id": 5,
        "numero_obligacion": "2259-1001",
        "fecha_cierre": "2022-01-31",
        "fecha_caducidad": "2026-01-31",
    }]
    with patch("novedades.servicios.listar_obligaciones_caducables", return_value=candidatas), \
            patch("novedades.servicios.caducar_obligaciones") as caducar:
        call_command("caducar_obligaciones", simular=True, stdout=salida)
    caducar.assert_not_called()
    assert "2259-1001" in salida.getvalue()
    assert "no se guardaron cambios" in salida.getvalue()
