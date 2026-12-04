from django.urls import path
from rest_framework.routers import DefaultRouter

from config.auditoria import AuditoriaView
from config.views import SaludView
from parametros.views import (
    CatalogoView,
    ConceptoViewSet,
    EntidadView,
    EstadosTUView,
    GrupoConceptoViewSet,
    HomologacionEstadosView,
    HomologacionEstadoView,
    ParametrosScoreView,
    SimularScoreView,
    HistorialScoreView,
)
from cartera.views import ArchivoViewSet, ExtraccionViewSet, RespaldosViewSet
from ciclo.views import (
    AvisosPreviosViewSet,
    CicloViewSet,
    DashboardView,
    MatrizEstadosView,
    ObligacionesViewSet,
    PanelView,
    ParametrosAvisoPrevioView,
    RevisionJuridicaDetalleView,
    RevisionJuridicaView,
    ReportesComplementariosViewSet,
    ScoreView,
)
from novedades.views import EliminacionesViewSet, NovedadesViewSet
from novedades.rectificaciones_views import RectificacionesViewSet
from novedades.reclamos_views import ReclamosViewSet
from novedades.refinanciaciones_views import RefinanciacionesViewSet
from historial.views import ReporteViewSet, DeudorViewSet
from usuarios.views import (
    CambioContrasenaView,
    CierreSesionView,
    CsrfView,
    GestionUsuarioDetalleView,
    GestionUsuariosView,
    InicioSesionView,
    RecuperarPasswordView,
    RestablecerPasswordView,
    UsuarioActualView,
)

router = DefaultRouter()
router.register("conceptos", ConceptoViewSet, basename="concepto")
router.register("grupos-conceptos", GrupoConceptoViewSet, basename="grupo-concepto")
router.register("extracciones", ExtraccionViewSet, basename="extraccion")
router.register("archivos", ArchivoViewSet, basename="archivo")
router.register("respaldos", RespaldosViewSet, basename="respaldo")
router.register("ciclos", CicloViewSet, basename="ciclo")
router.register("obligaciones", ObligacionesViewSet, basename="obligacion")
router.register("avisos-previos", AvisosPreviosViewSet, basename="aviso-previo")
router.register("historial/reportes", ReporteViewSet, basename="historial-reporte")
router.register("historial/deudores", DeudorViewSet, basename="historial-deudor")
router.register("novedades", NovedadesViewSet, basename="novedad")
router.register("eliminaciones", EliminacionesViewSet, basename="eliminacion")
router.register("rectificaciones", RectificacionesViewSet, basename="rectificacion")
router.register("reclamos", ReclamosViewSet, basename="reclamo")
router.register("refinanciaciones", RefinanciacionesViewSet, basename="refinanciacion")
router.register(
    "reportes-complementarios", ReportesComplementariosViewSet, basename="reporte-complementario"
)

urlpatterns = [
    path("salud/", SaludView.as_view(), name="salud"),
    path("auth/csrf/", CsrfView.as_view(), name="auth-csrf"),
    path("auth/login/", InicioSesionView.as_view(), name="auth-login"),
    path("auth/logout/", CierreSesionView.as_view(), name="auth-logout"),
    path("auth/me/", UsuarioActualView.as_view(), name="auth-me"),
    path("auth/change-password/", CambioContrasenaView.as_view(), name="auth-change-password"),
    path("auth/password-reset/", RecuperarPasswordView.as_view(), name="auth-password-reset"),
    path("auth/password-reset/confirm/", RestablecerPasswordView.as_view(), name="auth-password-reset-confirm"),
    path("users/", GestionUsuariosView.as_view(), name="users-list"),
    path("users/<int:pk>/", GestionUsuarioDetalleView.as_view(), name="users-detail"),
    path("auditoria/", AuditoriaView.as_view(), name="auditoria"),
    path("matriz-estados/", MatrizEstadosView.as_view(), name="matriz-estados"),
    path("entidad/", EntidadView.as_view(), name="entidad"),
    path("estados/", EstadosTUView.as_view(), name="estados"),
    path("homologacion-estados/", HomologacionEstadosView.as_view(), name="homologacion-estados"),
    path(
        "homologacion-estados/<str:estado_sac>/",
        HomologacionEstadoView.as_view(),
        name="homologacion-estado",
    ),
    path("catalogos/<str:nombre>/", CatalogoView.as_view(), name="catalogo"),
    path("revision-juridica/", RevisionJuridicaView.as_view(), name="revision-juridica"),
    path(
        "revision-juridica/<path:numero_obligacion>/",
        RevisionJuridicaDetalleView.as_view(),
        name="revision-juridica-detalle",
    ),
    path("panel/resumen/", PanelView.as_view(), name="panel-resumen"),
    path("score/", ScoreView.as_view(), name="score"),
    path("parametros/aviso-previo/", ParametrosAvisoPrevioView.as_view(), name="parametros-aviso-previo"),
    path("parametros/score/", ParametrosScoreView.as_view(), name="parametros-score"),
    path("parametros/score/simular/", SimularScoreView.as_view(), name="parametros-score-simular"),
    path("parametros/score/historial/", HistorialScoreView.as_view(), name="parametros-score-historial"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
] + router.urls
