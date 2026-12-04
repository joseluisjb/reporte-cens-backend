import hashlib
from contextlib import nullcontext
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from cartera import servicios
from cartera.views import ExtraccionViewSet, RespaldoViewSet
from tests.ayudas import usuario_con_rol


def _conexion(fetchone=None, fetchall=None):
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    cursor.fetchone.return_value = fetchone
    cursor.fetchall.return_value = fetchall
    return conexion, cursor


def _respaldo_row(
    respaldo_id=8,
    archivo_id=5,
    corte_id=2,
    usuario_id=7,
    contenido=b"archivo ANSI",
    hash_sha256=None,
):
    return (
        respaldo_id,
        archivo_id,
        corte_id,
        "SSR00112320260930",
        date(2026, 9, 30),
        datetime(2026, 10, 1, 10, 0),
        hash_sha256 or hashlib.sha256(contenido).hexdigest(),
        len(contenido),
        12,
        4,
        usuario_id,
        None,
        None,
        "N",
    )


def test_archivo_incluye_metadatos_del_respaldo_mas_reciente():
    archivo = (
        5, 2, date(2026, 9, 30), "SSR00112320260930", "01",
        datetime(2026, 10, 1, 10, 0), 7, 12, 1, 1000, "S", "N",
        None, "VALIDADO", 0,
    )
    conexion, cursor = _conexion()
    cursor.fetchall.side_effect = [[archivo], [_respaldo_row()]]
    queryset = MagicMock()
    queryset.values_list.return_value = [(7, "Clara")]
    with patch("cartera.servicios.connection", conexion), \
            patch("cartera.servicios._longitud_tipo2", return_value=930), \
            patch("cartera.servicios.Usuario.objects.filter", return_value=queryset):
        resultado = servicios.listar_archivos()

    assert resultado[0]["respaldo"] == {
        "id": 8,
        "fecha_respaldo": "2026-10-01T10:00:00-05:00",
        "hash_sha256": hashlib.sha256(b"archivo ANSI").hexdigest(),
        "tamano_bytes": 12,
        "obligaciones_fuente": 12,
        "pagos_fuente": 4,
        "usuario": "Clara",
        "verificado_en": None,
        "integro": None,
    }


def test_get_respaldos_lista_metadatos_del_envio():
    conexion, _ = _conexion(fetchall=[_respaldo_row()])
    queryset = MagicMock()
    queryset.values_list.return_value = [(7, "Clara")]
    with patch("cartera.servicios.connection", conexion), \
            patch("cartera.servicios.Usuario.objects.filter", return_value=queryset):
        respuesta = servicios.listar_respaldos()

    assert respuesta[0]["nombre_archivo"] == "SSR00112320260930"
    assert respuesta[0]["fecha_corte"] == "2026-09-30"
    assert respuesta[0]["usuario"] == "Clara"
    assert respuesta[0]["archivo_enviado"] is False
    assert respuesta[0]["integro"] is None


@pytest.mark.parametrize("contenido, esperado", [
    (b"archivo ANSI", True),
    (b"contenido alterado", False),
])
def test_verificar_respaldo_persiste_resultado_y_audita(contenido, esperado):
    hash_original = hashlib.sha256(b"archivo ANSI").hexdigest()
    conexion, cursor = _conexion(
        fetchone=(hash_original, contenido),
    )
    fecha = datetime(2026, 10, 1, 11, 0)
    with patch("cartera.servicios.connection", conexion), \
            patch("cartera.servicios.transaction.atomic", nullcontext), \
            patch("cartera.servicios.ahora_para_bd", return_value=fecha), \
            patch("cartera.servicios.registrar_bitacora") as bitacora, \
            patch("cartera.servicios.tolerar_fallo_bitacora", return_value=nullcontext()):
        resultado = servicios.verificar_respaldo(8)

    assert resultado == {
        "id": 8,
        "verificado_en": "2026-10-01T11:00:00-05:00",
        "integro": esperado,
    }
    update = next(c for c in cursor.execute.call_args_list if "UPDATE NEXOVOLT.NV_RESPALDO_ARCHIVO" in c.args[0])
    assert update.args[1] == [fecha, "S" if esperado else "N", 8]
    bitacora.assert_called_once()


def test_verificar_respaldos_404_si_no_existe():
    conexion, _ = _conexion(fetchone=None)
    with patch("cartera.servicios.connection", conexion):
        with pytest.raises(servicios.RespaldoNoEncontrado):
            servicios.verificar_respaldo(999)


def test_descarga_respaldos_devuelve_bytes_hash_y_nombre():
    contenido = b"contenido binario ANSI"
    request = APIRequestFactory().get("/api/respaldos/8/descarga/")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    with patch(
        "cartera.views.servicios.contenido_respaldo",
        return_value=("SSR00112320260930", contenido, hashlib.sha256(contenido).hexdigest()),
    ):
        response = RespaldoViewSet.as_view({"get": "descarga"})(request, pk="8")

    assert response.status_code == 200
    assert response.content == contenido
    assert response["Content-Disposition"] == (
        'attachment; filename="SSR00112320260930.txt"'
    )
    assert response["X-Hash-SHA256"] == hashlib.sha256(contenido).hexdigest()


def test_get_respaldos_lista_metadatos():
    request = APIRequestFactory().get("/api/respaldos/")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    respaldos = [{"id": 8, "nombre_archivo": "SSR00112320260930"}]
    with patch("cartera.views.servicios.listar_respaldos", return_value=respaldos):
        response = RespaldoViewSet.as_view({"get": "list"})(request)

    assert response.status_code == 200
    assert response.data == respaldos


def test_post_verificar_respaldos_retorna_resultado():
    request = APIRequestFactory().post("/api/respaldos/8/verificar/")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    resultado = {
        "id": 8,
        "verificado_en": "2026-10-01T11:00:00-05:00",
        "integro": True,
    }
    with patch("cartera.views.servicios.verificar_respaldo", return_value=resultado):
        response = RespaldoViewSet.as_view({"post": "verificar"})(request, pk="8")

    assert response.status_code == 200
    assert response.data == resultado


def test_registrar_envio_requiere_respaldo_del_archivo():
    conexion, _ = _conexion()
    conexion.cursor.return_value.__enter__.return_value.fetchone.side_effect = [
        ("VALIDADO", date(2026, 9, 30)),
        (5, "S"),
        (0,),
    ]
    with patch("cartera.servicios.connection", conexion):
        with pytest.raises(servicios.SinRespaldo):
            servicios.registrar_envio(2, fecha_envio=date(2026, 10, 1))


def test_post_registrar_envio_devuelve_409_si_falta_respaldo():
    request = APIRequestFactory().post("/api/extracciones/2/registrar-envio/", {}, format="json")
    force_authenticate(request, user=usuario_con_rol("ANALISTA_CARTERA"))
    with patch(
        "cartera.views.servicios.registrar_envio",
        side_effect=servicios.SinRespaldo,
    ):
        response = ExtraccionViewSet.as_view({"post": "registrar_envio"})(request, pk="2")
    assert response.status_code == 409
    assert response.data["code"] == "sin_respaldo"
