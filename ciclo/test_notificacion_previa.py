from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import cumplimiento
from ciclo.views import ObligacionesViewSet
from tests.ayudas import usuario_con_rol


def _conexion(fetchone):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.side_effect = fetchone
    return conexion, cursor


def _usuario():
    usuario = usuario_con_rol("ANALISTA_CARTERA")
    usuario.pk = 7
    return usuario


def _notificar(fetchone):
    conexion, cursor = _conexion(fetchone)
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend, \
            patch("ciclo.cumplimiento.registrar_bitacora"), \
            patch("ciclo.cumplimiento.tolerar_fallo_bitacora", return_value=nullcontext()):
        backend.return_value.send_messages.return_value = 1
        resultado = cumplimiento.notificar_previa(5, usuario=_usuario())
    return resultado, cursor, backend


def test_notifica_y_registra_con_contacto_enmascarado():
    resultado, cursor, backend = _notificar([
        ("2259-1001",),
        (12,),
        ("titular@example.com", "01", 50000, "S"),
        None,
        (33,),
    ])

    assert resultado == {
        "id": 33,
        "obligacion_id": 5,
        "numero_obligacion": "2259-1001",
        "fecha": "2026-11-02",
        "medio": "CORREO",
        "contacto": "t***@example.com",
        "estado": "ENVIADO",
    }
    backend.return_value.send_messages.assert_called_once()
    inserts = [c for c in cursor.execute.call_args_list if "INSERT INTO" in c.args[0]]
    assert len(inserts) == 1
    assert "NEXOVOLT.NV_AVISO_PREVIO" in inserts[0].args[0]
    assert inserts[0].args[1][-2:] == ["titular@example.com", 7]


def test_no_envia_si_hay_aviso_vigente():
    conexion, cursor = _conexion([
        ("2259-1001",),
        (12,),
        ("titular@example.com", "01", 50000, "S"),
        (date(2026, 10, 30),),
    ])
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend:
        with pytest.raises(cumplimiento.AvisoVigente):
            cumplimiento.notificar_previa(5)
    backend.assert_not_called()
    assert not any("INSERT INTO" in c.args[0] for c in cursor.execute.call_args_list)


def test_correo_ausente_no_envia_ni_registra():
    conexion, cursor = _conexion([
        ("2259-1001",),
        (12,),
        (None, "01", 50000, "S"),
    ])
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend:
        with pytest.raises(cumplimiento.CorreoNoDisponible):
            cumplimiento.notificar_previa(5)
    backend.assert_not_called()
    assert not any("INSERT INTO" in c.args[0] for c in cursor.execute.call_args_list)


def test_falla_del_proveedor_no_registra_aviso_enviado():
    conexion, cursor = _conexion([
        ("2259-1001",),
        (12,),
        ("titular@example.com", "01", 50000, "S"),
        None,
    ])
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend:
        backend.return_value.send_messages.side_effect = OSError("sin conexión")
        with pytest.raises(cumplimiento.EnvioAvisoFallido):
            cumplimiento.notificar_previa(5)
    assert not any("INSERT INTO" in c.args[0] for c in cursor.execute.call_args_list)


def test_endpoint_mapea_aviso_vigente_a_409():
    request = APIRequestFactory().post("/api/obligaciones/5/notificar-previa/")
    force_authenticate(request, user=_usuario())
    with patch(
        "ciclo.views.cumplimiento.notificar_previa",
        side_effect=cumplimiento.AvisoVigente,
    ):
        response = ObligacionesViewSet.as_view({"post": "notificar_previa"})(
            request, pk="5"
        )
    assert response.status_code == 409
