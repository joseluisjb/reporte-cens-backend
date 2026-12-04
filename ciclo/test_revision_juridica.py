from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.urls import reverse
import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from ciclo import cumplimiento
from ciclo.views import RevisionJuridicaDetalleView, RevisionJuridicaView
from tests.ayudas import usuario_con_rol


_OBLIGACION = {
    "obligacion_id": 42,
    "numero_obligacion": "2259-1001",
    "nombre_titular": "Deudor de prueba",
    "alerta_juridica": "DATO_CADUCADO",
    "fecha_exigibilidad": date(2018, 3, 8),
    "valor_mora": 540000,
    "concepto_juridico": None,
    "retencion": "REVISION_JURIDICA",
    "en_mora": True,
    "situacion_aviso": "A_TIEMPO",
    "reportada_en_negativo": True,
}
_ENTRADA = {
    "decision": "REPORTAR",
    "referencia": "Concepto CJ-204",
    "fecha": "2026-12-01",
}


def _conexion():
    conexion, cursor = MagicMock(), MagicMock()
    conexion.cursor.return_value.__enter__.return_value = cursor
    conexion.cursor.return_value.__exit__.return_value = False
    return conexion, cursor


def test_lista_solo_obligaciones_con_alerta_juridica_del_ultimo_corte():
    sin_alerta = {**_OBLIGACION, "numero_obligacion": "2259-1002", "alerta_juridica": None}
    with patch("ciclo.cumplimiento._ultimo_corte_ciclo", return_value=8), \
            patch(
                "ciclo.cumplimiento.cumplimiento_corte",
                return_value=[_OBLIGACION, sin_alerta],
            ) as cumplimiento_corte:
        resultado = cumplimiento.listar_revision_juridica()

    cumplimiento_corte.assert_called_once_with(8)
    assert resultado == [{
        "numero_obligacion": "2259-1001",
        "nombre_titular": "Deudor de prueba",
        "alerta_juridica": "DATO_CADUCADO",
        "fecha_exigibilidad": "2018-03-08",
        "valor_mora": 540000,
        "concepto_juridico": None,
        "retencion": "REVISION_JURIDICA",
    }]


@pytest.mark.parametrize(
    ("decision", "retencion_esperada"),
    [("REPORTAR", None), ("NO_REPORTAR", "REVISION_JURIDICA")],
)
def test_guarda_concepto_en_historial_y_actualiza_la_retencion(decision, retencion_esperada):
    conexion, cursor = _conexion()
    usuario = SimpleNamespace(pk=17, nombre="Analista")
    entrada = {
        "decision": decision,
        "referencia": "Concepto CJ-204",
        "fecha": date(2026, 12, 1),
    }
    with patch("ciclo.cumplimiento._ultimo_corte_ciclo", return_value=8), \
            patch("ciclo.cumplimiento.cumplimiento_corte", return_value=[_OBLIGACION]), \
            patch("ciclo.cumplimiento.connection", conexion), \
            patch("ciclo.cumplimiento.transaction.atomic", nullcontext), \
            patch("ciclo.cumplimiento.registrar_bitacora") as bitacora, \
            patch(
                "ciclo.cumplimiento.tolerar_fallo_bitacora",
                return_value=nullcontext(),
            ):
        resultado = cumplimiento.registrar_concepto_juridico(
            "2259-1001", entrada, usuario
        )

    sql, parametros = cursor.execute.call_args.args
    assert "NV_CONCEPTO_JURIDICO" in sql
    assert "SEQ_NV_CONCEPTO_JURIDICO.NEXTVAL" in sql
    assert "%s" in sql and ":1" not in sql
    assert parametros == [
        42, "2259-1001", decision, "Concepto CJ-204",
        date(2026, 12, 1), None, 17,
    ]
    assert resultado["concepto_juridico"] == {
        "decision": decision,
        "referencia": "Concepto CJ-204",
        "fecha": "2026-12-01",
        "observacion": "",
        "registrado_por": "Analista",
    }
    assert resultado["retencion"] == retencion_esperada
    bitacora.assert_called_once()


def test_no_guarda_concepto_si_no_hay_alerta_juridica_actual():
    conexion, _ = _conexion()
    obligacion = {**_OBLIGACION, "alerta_juridica": None}
    with patch("ciclo.cumplimiento._ultimo_corte_ciclo", return_value=8), \
            patch("ciclo.cumplimiento.cumplimiento_corte", return_value=[obligacion]), \
            patch("ciclo.cumplimiento.connection", conexion):
        with pytest.raises(cumplimiento.RevisionJuridicaNoEncontrada):
            cumplimiento.registrar_concepto_juridico(
                "2259-1001",
                {
                    "decision": "NO_REPORTAR",
                    "referencia": "Concepto CJ-205",
                    "fecha": date(2026, 12, 1),
                },
                SimpleNamespace(pk=17, nombre="Analista"),
            )

    conexion.cursor.assert_not_called()


def test_endpoints_revision_juridica_validan_y_delegan_al_servicio():
    assert reverse("revision-juridica") == "/api/revision-juridica/"
    assert reverse(
        "revision-juridica-detalle",
        kwargs={"numero_obligacion": "2259-1001"},
    ) == "/api/revision-juridica/2259-1001/"

    usuario = usuario_con_rol("ANALISTA_CARTERA")
    get_request = APIRequestFactory().get("/api/revision-juridica/")
    force_authenticate(get_request, user=usuario)
    with patch(
        "ciclo.views.cumplimiento.listar_revision_juridica",
        return_value=[],
    ) as listar:
        get_response = RevisionJuridicaView.as_view()(get_request)
    assert get_response.status_code == 200
    assert get_response.data == []
    listar.assert_called_once_with()

    invalid_request = APIRequestFactory().put(
        "/api/revision-juridica/2259-1001/",
        {**_ENTRADA, "decision": "PENDIENTE"},
        format="json",
    )
    force_authenticate(invalid_request, user=usuario)
    with patch("ciclo.views.cumplimiento.registrar_concepto_juridico") as registrar:
        invalid_response = RevisionJuridicaDetalleView.as_view()(
            invalid_request,
            numero_obligacion="2259-1001",
        )
    assert invalid_response.status_code == 400
    registrar.assert_not_called()

    put_request = APIRequestFactory().put(
        "/api/revision-juridica/2259-1001/",
        _ENTRADA,
        format="json",
    )
    force_authenticate(put_request, user=usuario)
    resultado = {
        "numero_obligacion": "2259-1001",
        "nombre_titular": "Deudor de prueba",
        "alerta_juridica": "DATO_CADUCADO",
        "fecha_exigibilidad": "2018-03-08",
        "valor_mora": 540000,
        "concepto_juridico": None,
        "retencion": "REVISION_JURIDICA",
    }
    with patch(
        "ciclo.views.cumplimiento.registrar_concepto_juridico",
        return_value=resultado,
    ) as registrar:
        response = RevisionJuridicaDetalleView.as_view()(
            put_request,
            numero_obligacion="2259-1001",
        )
    assert response.status_code == 200
    registrar.assert_called_once()
