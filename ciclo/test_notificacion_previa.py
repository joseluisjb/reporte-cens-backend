import json
from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import cumplimiento
from ciclo.views import AvisosPreviosViewSet, ParametrosAvisoPrevioView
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


def _registrar(fetchone, medio="CORREO", fecha_entrega=None, backend=None):
    conexion, cursor = _conexion(fetchone)
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as email_backend, \
            patch("ciclo.cumplimiento._enviar_sms_apps_script") as sms_sender, \
            patch("ciclo.cumplimiento.registrar_bitacora"), \
            patch("ciclo.cumplimiento.tolerar_fallo_bitacora", return_value=nullcontext()):
        email_backend.return_value.send_messages.return_value = 1
        if backend is not None:
            email_backend.return_value.send_messages.side_effect = backend
        resultado = cumplimiento.registrar_aviso_previo(
            "2259-1001",
            medio,
            fecha_entrega=fecha_entrega,
            usuario=_usuario(),
        )
    return resultado, cursor, email_backend, sms_sender


def _fila(
    correo="titular@example.com",
    celular="3001234567",
    direccion="Calle 1",
    reportada="N",
):
    return (5, "2259-1001", 900101, "01", 50000, reportada, correo, celular, direccion)


def test_correo_se_envia_y_se_registra_fuera_del_bloqueo():
    resultado, cursor, backend, _ = _registrar([
        (12,),
        _fila(),
        None,
        (33,),
    ])

    assert resultado == {
        "id": 33,
        "obligacion_id": 5,
        "numero_obligacion": "2259-1001",
        "fecha": "2026-11-02",
        "medio": "CORREO",
        "contacto": "t•••••@example.com",
        "estado": "ENVIADO",
    }
    backend.return_value.send_messages.assert_called_once()
    sql = [call.args[0] for call in cursor.execute.call_args_list]
    assert not any("FOR UPDATE" in statement for statement in sql)
    assert sql.index(next(s for s in sql if "INSERT INTO" in s)) > 0


def test_aviso_enviado_hace_menos_de_20_dias_calendario_bloquea_envio():
    conexion, cursor = _conexion([
        (12,),
        _fila(),
        (date(2026, 10, 14),),
    ])
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend:
        with pytest.raises(cumplimiento.AvisoVigente):
            cumplimiento.registrar_aviso_previo("2259-1001", "CORREO")
    backend.assert_not_called()
    assert not any("INSERT INTO" in call.args[0] for call in cursor.execute.call_args_list)


@pytest.mark.parametrize(
    "medio, fila",
    [
        ("CORREO", _fila(correo=None)),
        ("SMS", _fila(celular=None)),
        ("CARTA", _fila(direccion=None)),
    ],
)
def test_contacto_ausente_retorna_error_de_contacto(medio, fila):
    conexion, _ = _conexion([(12,), fila])
    with patch("ciclo.cumplimiento.connection", conexion):
        with pytest.raises(cumplimiento.ContactoNoDisponible) as error:
            cumplimiento.registrar_aviso_previo(
                "2259-1001",
                medio,
                fecha_entrega=date(2026, 11, 1) if medio == "CARTA" else None,
            )
    assert error.value.medio == medio


def test_fallo_de_apps_script_no_inserta_aviso():
    conexion, cursor = _conexion([
        (12,),
        _fila(),
        None,
    ])
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.plazo_aviso", return_value=20), \
            patch("ciclo.cumplimiento.hoy_bogota", return_value=date(2026, 11, 2)), \
            patch("ciclo.cumplimiento.AppsScriptEmailBackend") as backend:
        backend.return_value.send_messages.side_effect = OSError("no disponible")
        with pytest.raises(cumplimiento.EnvioAvisoFallido):
            cumplimiento.registrar_aviso_previo("2259-1001", "CORREO")
    assert not any("INSERT INTO" in call.args[0] for call in cursor.execute.call_args_list)


def test_sms_usa_el_contrato_generico_del_apps_script():
    respuesta = MagicMock()
    respuesta.read.return_value = b'{"ok": true}'
    respuesta.__enter__.return_value = respuesta
    with override_settings(
        APPS_SCRIPT_URL="https://script.example/exec",
        APPS_SCRIPT_TOKEN="token-test",
        EMAIL_TIMEOUT=4,
    ), patch("urllib.request.urlopen", return_value=respuesta) as urlopen:
        cumplimiento._enviar_sms_apps_script("3001234567", "Aviso de prueba")

    solicitud = urlopen.call_args.args[0]
    assert solicitud.get_method() == "POST"
    assert json.loads(solicitud.data) == {
        "token": "token-test",
        "medio": "SMS",
        "to": "3001234567",
        "body": "Aviso de prueba",
    }


def test_listado_del_corte_incluye_solo_mora_y_marca_financiaciones_nuevas():
    conexion, cursor = _conexion([(12,), (date(2026, 9, 30),)])
    cursor.fetchall.return_value = [(5,)]
    obligaciones = [
        {
            "obligacion_id": 5,
            "numero_obligacion": "2259-1001",
            "nombre_titular": "Titular",
            "estado_tu": "01",
            "valor_mora": 50000,
            "fecha_corte": date(2026, 10, 31),
            "en_mora": True,
            "situacion_aviso": "SIN_AVISO",
            "puede_reportar_desde": None,
            "retencion": "AVISO_PREVIO",
        },
        {"obligacion_id": 6, "en_mora": False},
    ]
    with patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.cumplimiento_corte", return_value=obligaciones):
        resultado = cumplimiento.avisos_previos_en_corte(date(2026, 10, 31))

    assert len(resultado) == 1
    assert resultado[0]["numero_obligacion"] == "2259-1001"
    assert resultado[0]["situacion_aviso"] == "SIN_AVISO"
    assert resultado[0]["ingresa_en_corte"] is True
    assert cursor.execute.call_args_list[-1].args[1] == [
        12, date(2026, 9, 30),
    ]


def test_envio_masivo_solo_envia_obligaciones_sin_aviso():
    filas = [
        {
            "numero_obligacion": "2259-1001",
            "situacion_aviso": "SIN_AVISO",
            "retencion": "AVISO_PREVIO",
        },
        {
            "numero_obligacion": "2259-1002",
            "situacion_aviso": "FUERA_DE_PLAZO",
            "retencion": "AVISO_PREVIO",
        },
    ]
    with patch(
        "ciclo.cumplimiento.avisos_previos_en_corte",
        return_value=filas,
    ), patch(
        "ciclo.cumplimiento.registrar_aviso_previo",
        return_value={"numero_obligacion": "2259-1001"},
    ) as registrar:
        resultado = cumplimiento.enviar_avisos_previos_masivos(date(2026, 10, 31))

    assert resultado == {
        "enviados": 1,
        "numeros_obligacion": ["2259-1001"],
        "omitidas": [],
    }
    registrar.assert_called_once_with(
        "2259-1001",
        "CORREO",
        fecha_corte=date(2026, 10, 31),
        usuario=None,
    )


def test_envio_masivo_omite_obligaciones_sin_correo():
    filas = [
        {
            "numero_obligacion": "2259-1001",
            "situacion_aviso": "SIN_AVISO",
            "retencion": "AVISO_PREVIO",
        },
        {
            "numero_obligacion": "2259-1003",
            "situacion_aviso": "SIN_AVISO",
            "retencion": "AVISO_PREVIO",
        },
        {
            "numero_obligacion": "2259-1004",
            "situacion_aviso": "SIN_AVISO",
            "retencion": "AVISO_PREVIO",
        },
    ]

    def _registrar(numero, *args, **kwargs):
        if numero == "2259-1003":
            raise cumplimiento.ContactoNoDisponible("CORREO")
        return {"numero_obligacion": numero}

    with patch(
        "ciclo.cumplimiento.avisos_previos_en_corte",
        return_value=filas,
    ), patch(
        "ciclo.cumplimiento.registrar_aviso_previo",
        side_effect=_registrar,
    ):
        resultado = cumplimiento.enviar_avisos_previos_masivos(date(2026, 10, 31))

    assert resultado == {
        "enviados": 2,
        "numeros_obligacion": ["2259-1001", "2259-1004"],
        "omitidas": ["2259-1003"],
    }


def test_carta_registra_fecha_entrega_y_contacto_enmascarado():
    resultado, cursor, backend, sms = _registrar(
        [(12,), _fila(), None, (33,)],
        medio="CARTA",
        fecha_entrega=date(2026, 11, 1),
    )
    assert resultado["estado"] == "ENTREGADO"
    assert resultado["fecha"] == "2026-11-01"
    assert resultado["contacto"] == "Dirección registrada (••• 1)"
    backend.assert_not_called()
    sms.assert_not_called()
    insert = next(
        call for call in cursor.execute.call_args_list if "INSERT INTO" in call.args[0]
    )
    assert insert.args[1][3:7] == [
        date(2026, 11, 1), "CARTA", "Calle 1", "ENTREGADO",
    ]


def test_lista_avisos_requiere_fecha_y_devuelve_corte():
    request = APIRequestFactory().get(
        "/api/avisos-previos/?fecha_corte=2026-10-31"
    )
    force_authenticate(request, user=_usuario())
    resultado = [{"numero_obligacion": "2259-1001", "ingresa_en_corte": True}]
    with patch(
        "ciclo.views.cumplimiento.avisos_previos_en_corte",
        return_value=resultado,
    ) as listar:
        response = AvisosPreviosViewSet.as_view({"get": "list"})(request)
    assert response.status_code == 200
    assert response.data == resultado
    listar.assert_called_once_with(date(2026, 10, 31))


@pytest.mark.parametrize(
    "medio, service_error, status, code",
    [
        ("CORREO", cumplimiento.ContactoNoDisponible("CORREO"), 422, "sin_contacto"),
        ("SMS", cumplimiento.EnvioAvisoFallido(), 502, "servicio_notificaciones"),
    ],
)
def test_post_avisos_previos_expone_codigos_de_error(medio, service_error, status, code):
    request = APIRequestFactory().post(
        "/api/avisos-previos/",
        {"numero_obligacion": "2259-1001", "medio": medio},
        format="json",
    )
    force_authenticate(request, user=_usuario())
    with patch(
        "ciclo.views.cumplimiento.registrar_aviso_previo",
        side_effect=service_error,
    ):
        response = AvisosPreviosViewSet.as_view({"post": "create"})(request)
    assert response.status_code == status
    assert response.data["code"] == code


def test_carta_no_acepta_fecha_futura():
    request = APIRequestFactory().post(
        "/api/avisos-previos/",
        {
            "numero_obligacion": "2259-1001",
            "medio": "CARTA",
            "fecha_entrega": "2026-11-03",
        },
        format="json",
    )
    force_authenticate(request, user=_usuario())
    with patch(
        "ciclo.views.cumplimiento.registrar_aviso_previo",
        side_effect=cumplimiento.FechaEntregaFutura,
    ):
        response = AvisosPreviosViewSet.as_view({"post": "create"})(request)
    assert response.status_code == 400
    assert "fecha_entrega" in response.data


def test_post_masivo_retorna_conteo_enviados_y_omitidas():
    request = APIRequestFactory().post(
        "/api/avisos-previos/masivo/",
        {"fecha_corte": "2026-10-31"},
        format="json",
    )
    force_authenticate(request, user=_usuario())
    resultado = {
        "enviados": 1,
        "numeros_obligacion": ["2259-1001"],
        "omitidas": ["2259-1002"],
    }
    with patch(
        "ciclo.views.cumplimiento.enviar_avisos_previos_masivos",
        return_value=resultado,
    ):
        response = AvisosPreviosViewSet.as_view({"post": "masivo"})(request)
    assert response.status_code == 200
    assert response.data == resultado


def test_get_parametros_aviso_previo_devuelve_plazo():
    request = APIRequestFactory().get("/api/parametros/aviso-previo/")
    force_authenticate(request, user=_usuario())
    with patch("ciclo.views.cumplimiento.plazo_aviso", return_value=20):
        response = ParametrosAvisoPrevioView.as_view()(request)
    assert response.status_code == 200
    assert response.data == {"plazo_aviso_previo": 20}


def test_put_parametros_aviso_previo_guarda_y_devuelve_nuevo_valor():
    request = APIRequestFactory().put(
        "/api/parametros/aviso-previo/",
        {"plazo_aviso_previo": 15},
        format="json",
    )
    force_authenticate(request, user=usuario_con_rol("ADMINISTRADOR"))
    with patch("ciclo.views.cumplimiento.guardar_plazo_aviso", return_value=15) as guardar:
        response = ParametrosAvisoPrevioView.as_view()(request)
    assert response.status_code == 200
    assert response.data == {"plazo_aviso_previo": 15}
    guardar.assert_called_once_with(15, usuario=request.user)


def test_put_parametros_aviso_previo_rechaza_valor_fuera_de_rango():
    for valor_invalido in [0, 91]:
        request = APIRequestFactory().put(
            "/api/parametros/aviso-previo/",
            {"plazo_aviso_previo": valor_invalido},
            format="json",
        )
        force_authenticate(request, user=usuario_con_rol("ADMINISTRADOR"))
        response = ParametrosAvisoPrevioView.as_view()(request)
        assert response.status_code == 400, f"esperaba 400 para valor={valor_invalido}"
        assert "plazo_aviso_previo" in response.data


def test_put_parametros_aviso_previo_requiere_administrador():
    request = APIRequestFactory().put(
        "/api/parametros/aviso-previo/",
        {"plazo_aviso_previo": 15},
        format="json",
    )
    force_authenticate(request, user=_usuario())
    response = ParametrosAvisoPrevioView.as_view()(request)
    assert response.status_code == 403
