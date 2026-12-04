from django.http import HttpResponse
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from config.formatos import fecha_str
from config.paginacion import parsear_paginacion
from usuarios.permisos import EsAdministrador, EsAnalista, EsAnalistaOAdministrador
from ciclo import cumplimiento, reportes_complementarios, score_servicios, servicios
from ciclo.serializers import (
    AvisoPrevioCreateSerializer,
    AvisosPreviosMasivosSerializer,
    ConceptoJuridicoCreateSerializer,
    CicloCreateSerializer,
    CicloResumenSerializer,
    CicloDetalleSerializer,
    DashboardFiltrosSerializer,
    MatrizEstadosSerializer,
    ObligacionResumenSerializer,
    ObligacionDetalleSerializer,
    PlazoAvisoPrevioSerializer,
    RevisionJuridicaSerializer,
    ResumenObligacionesSerializer,
    ScoreCarteraSerializer,
)


def _descripcion_evento(evento, nombres):
    """Nombre del estado (Tabla 4b, leído de NV_ESTADO_TU) y, si hay mora, días y cuotas."""
    nombre = nombres.get(evento["estado_tu"], evento["estado_tu"])
    dias = evento.get("dias_mora")
    if dias and int(dias) > 0:
        cuotas = evento.get("cuotas_mora") or 0
        return f"{nombre} · {int(dias)} días en mora, {int(cuotas)} cuotas"
    return nombre


class MatrizEstadosView(APIView):
    permission_classes = [EsAnalista]

    def get(self, request):
        matriz = servicios.obtener_matriz()
        return Response(MatrizEstadosSerializer(matriz).data)


class CicloViewSet(viewsets.ViewSet):
    permission_classes = [EsAnalista]
    lookup_value_regex = r"\d+"

    def list(self, request):
        ciclos = servicios.listar_ciclos()
        return Response(CicloResumenSerializer(ciclos, many=True).data)

    def create(self, request):
        serializer = CicloCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fecha_corte = serializer.validated_data["fecha_corte"]

        try:
            resultado = servicios.ejecutar_ciclo(fecha_corte, usuario=request.user)
        except servicios.FechaCorteAnterior as exc:
            return Response(
                {"fecha_corte": [
                    f"La fecha de corte debe ser posterior al último corte enviado "
                    f"({exc.ultimo_enviado.strftime('%d/%m/%Y')})."
                ]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except servicios.CorteBorradorNoEncontrado:
            return Response(
                {"detail": "Primero genera la extracción de ese corte."},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(CicloDetalleSerializer(resultado).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        ciclo = servicios.obtener_ciclo(int(pk))
        if ciclo is None:
            return Response(
                {"detail": "Ese corte no tiene una actualización mensual ejecutada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(CicloDetalleSerializer(ciclo).data)


_NO_ENCONTRADA = {"detail": "Obligación no encontrada."}


class ObligacionesViewSet(viewsets.ViewSet):
    permission_classes = [EsAnalista]
    lookup_value_regex = r"\d+"

    def list(self, request):
        limite, desplazamiento, error = parsear_paginacion(request)
        if error:
            return error

        estado_tu = request.query_params.get("estado_tu")
        eliminada = request.query_params.get("eliminada", "false").lower() == "true"
        raw_abierta = request.query_params.get("abierta")
        if raw_abierta is not None and raw_abierta.lower() not in ("true", "false"):
            return Response(
                {"abierta": ["Debe ser true o false."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        abierta = raw_abierta is not None and raw_abierta.lower() == "true"
        q = request.query_params.get("q")

        if q is not None and len(q) > 60:
            return Response(
                {"q": ["La búsqueda no puede exceder 60 caracteres."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cuotas_mora_min = None
        raw_min = request.query_params.get("cuotas_mora_min")
        if raw_min is not None:
            try:
                cuotas_mora_min = int(raw_min)
                if cuotas_mora_min < 0:
                    raise ValueError()
            except ValueError:
                return Response(
                    {"cuotas_mora_min": ["Debe ser un entero no negativo."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            resultado = servicios.listar_obligaciones(
                limite, desplazamiento,
                estado_tu=estado_tu, eliminada=eliminada,
                cuotas_mora_min=cuotas_mora_min, q=q, abierta=abierta,
            )
        except ValueError:
            return Response(
                {"estado_tu": ["Estado no válido."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            "total": resultado["total"],
            "resultados": ObligacionResumenSerializer(
                resultado["resultados"], many=True
            ).data,
        })

    @action(detail=True, methods=["get"])
    def reportes(self, request, pk=None):
        """RF32: archivos para TransUnion en que se incluyó la obligación."""
        try:
            return Response(servicios.reportes_de_obligacion(int(pk)))
        except servicios.ObligacionNoEncontrada:
            return Response(_NO_ENCONTRADA, status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=["get"])
    def cumplimiento(self, request, pk=None):
        """RF32, RF36, RF37, RF56: aviso previo, revisión jurídica y retención en el último corte."""
        try:
            return Response(cumplimiento.obtener_cumplimiento(int(pk)))
        except cumplimiento.ObligacionNoEncontrada:
            return Response(_NO_ENCONTRADA, status=status.HTTP_404_NOT_FOUND)

    @action(detail=False, methods=["get"])
    def resumen(self, request):
        resultado = servicios.obtener_resumen_obligaciones()
        return Response(ResumenObligacionesSerializer(resultado).data)

    @action(detail=True, methods=["get"], url_path="linea-tiempo")
    def linea_tiempo(self, request, pk=None):
        from historial.servicios import linea_tiempo_deudor, ObligacionNoEncontrada
        from parametros.servicios import listar_estados_tu
        try:
            eventos = linea_tiempo_deudor(int(pk))
        except ObligacionNoEncontrada:
            return Response(
                {"detail": "Obligación no encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        nombres = {e["codigo"]: e["nombre"] for e in listar_estados_tu()}
        return Response([
            {
                "fecha": fecha_str(e["fecha_corte"]),
                "estado_tu": e["estado_tu"],
                "edad_mora": e["edad_mora"] or "00",
                "descripcion": _descripcion_evento(e, nombres),
            }
            for e in eventos
        ])

    def retrieve(self, request, pk=None):
        try:
            obl = servicios.obtener_obligacion(int(pk))
        except servicios.ObligacionNoEncontrada:
            return Response(
                {"detail": "Obligación no encontrada."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ObligacionDetalleSerializer(obl).data)


class AvisosPreviosViewSet(viewsets.ViewSet):
    permission_classes = [EsAnalista]

    def list(self, request):
        serializer = AvisosPreviosMasivosSerializer(
            data={"fecha_corte": request.query_params.get("fecha_corte")}
        )
        serializer.is_valid(raise_exception=True)
        avisos = cumplimiento.avisos_previos_en_corte(
            serializer.validated_data["fecha_corte"]
        )
        return Response(avisos)

    def create(self, request):
        serializer = AvisoPrevioCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        datos = serializer.validated_data
        try:
            aviso = cumplimiento.registrar_aviso_previo(
                datos["numero_obligacion"],
                datos["medio"],
                fecha_entrega=datos.get("fecha_entrega"),
                usuario=request.user,
            )
        except cumplimiento.ObligacionNoEncontrada:
            return Response(_NO_ENCONTRADA, status=status.HTTP_404_NOT_FOUND)
        except cumplimiento.AvisoNoRequerido:
            return Response(
                {
                    "detail": "La obligación no está en mora en el corte actual.",
                    "code": "aviso_no_requerido",
                },
                status=status.HTTP_409_CONFLICT,
            )
        except cumplimiento.ContactoNoDisponible as exc:
            return Response(
                {
                    "detail": f"La obligación no tiene un contacto válido para {exc.medio}.",
                    "code": "sin_contacto",
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except cumplimiento.AvisoVigente:
            return Response(
                {"detail": "Ya existe un aviso previo vigente para esta obligación."},
                status=status.HTTP_409_CONFLICT,
            )
        except cumplimiento.FechaEntregaFutura:
            return Response(
                {"fecha_entrega": ["La fecha de entrega no puede ser futura."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except cumplimiento.EnvioAvisoFallido:
            return Response(
                {
                    "detail": "No fue posible enviar la notificación. Intenta de nuevo.",
                    "code": "servicio_notificaciones",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(aviso, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="masivo")
    def masivo(self, request):
        serializer = AvisosPreviosMasivosSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            resultado = cumplimiento.enviar_avisos_previos_masivos(
                serializer.validated_data["fecha_corte"],
                usuario=request.user,
            )
        except cumplimiento.ObligacionNoEncontrada:
            return Response(
                {"detail": "Una obligación del corte ya no existe."},
                status=status.HTTP_409_CONFLICT,
            )
        except cumplimiento.AvisoNoRequerido:
            return Response(
                {"detail": "Una obligación del corte ya no requiere aviso previo."},
                status=status.HTTP_409_CONFLICT,
            )
        except cumplimiento.AvisoVigente:
            return Response(
                {"detail": "Ya existe un aviso previo vigente para una obligación del corte."},
                status=status.HTTP_409_CONFLICT,
            )
        except cumplimiento.EnvioAvisoFallido:
            return Response(
                {
                    "detail": "No fue posible enviar la notificación. Intenta de nuevo.",
                    "code": "servicio_notificaciones",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(resultado)


class RevisionJuridicaView(APIView):
    permission_classes = [EsAnalista]

    def get(self, request):
        revisiones = cumplimiento.listar_revision_juridica()
        return Response(RevisionJuridicaSerializer(revisiones, many=True).data)


class RevisionJuridicaDetalleView(APIView):
    permission_classes = [EsAnalista]

    def put(self, request, numero_obligacion):
        serializer = ConceptoJuridicoCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            revision = cumplimiento.registrar_concepto_juridico(
                numero_obligacion,
                serializer.validated_data,
                usuario=request.user,
            )
        except cumplimiento.RevisionJuridicaNoEncontrada:
            return Response(
                {"detail": "No hay una revisión jurídica vigente para la obligación."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(RevisionJuridicaSerializer(revision).data)


class PanelView(APIView):
    permission_classes = [EsAnalista]

    def get(self, request):
        try:
            resumen = servicios.obtener_panel_resumen()
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para calcular el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(resumen)


class ScoreView(APIView):
    permission_classes = [EsAnalista]

    def get(self, request):
        nivel = request.query_params.get("nivel")
        if nivel is not None and nivel not in score_servicios.score.NIVELES:
            return Response(
                {"nivel": ["Debe ser ALTO, MEDIO o BAJO."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            resultado = score_servicios.obtener_score_cartera(nivel=nivel)
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para calcular el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(ScoreCarteraSerializer(resultado).data)


class DashboardView(APIView):
    permission_classes = [EsAnalista]

    def get(self, request):
        serializer = DashboardFiltrosSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        filtros = serializer.validated_data
        return Response(servicios.obtener_dashboard(**filtros))


class ReportesComplementariosViewSet(viewsets.ViewSet):
    """RF33, pantalla 17: reportes de consulta en Excel o PDF. Solo el Analista de Cartera."""
    permission_classes = [EsAnalista]
    lookup_value_regex = r"\d+"

    @action(detail=False, methods=["get"])
    def tipos(self, request):
        corte_id = request.query_params.get("corte_id")
        if corte_id is not None and not corte_id.isdigit():
            return Response(
                {"corte_id": ["Indica el id numérico del corte."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return Response(reportes_complementarios.tipos_disponibles(
                int(corte_id) if corte_id is not None else None
            ))
        except reportes_complementarios.CorteNoEncontrado:
            return Response(_CORTE_NO_ENCONTRADO, status=status.HTTP_404_NOT_FOUND)
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para calcular el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def list(self, request):
        return Response(reportes_complementarios.listar_reportes())

    def create(self, request):
        datos = request.data if isinstance(request.data, dict) else {}
        tipo, formato = datos.get("tipo"), datos.get("formato")
        corte_id, obligacion_id = datos.get("corte_id"), datos.get("obligacion_id")
        es_historico = tipo == reportes_complementarios.HISTORICO

        errores = {}
        if tipo not in reportes_complementarios.TIPOS and not es_historico:
            errores["tipo"] = ["Elige un tipo de reporte."]
        if formato not in reportes_complementarios.FORMATOS:
            errores["formato"] = ["Elige Excel o PDF."]
        if es_historico and not _es_entero(obligacion_id):
            errores["obligacion_id"] = ["Indica la obligación."]
        if corte_id is not None and not _es_entero(corte_id):
            errores["corte_id"] = ["Indica el id numérico del corte."]
        if errores:
            return Response(errores, status=status.HTTP_400_BAD_REQUEST)

        try:
            reporte = reportes_complementarios.generar_reporte(
                tipo, formato, corte_id=corte_id, obligacion_id=obligacion_id, usuario=request.user,
            )
        except reportes_complementarios.CorteNoEncontrado:
            return Response(_CORTE_NO_ENCONTRADO, status=status.HTTP_404_NOT_FOUND)
        except (reportes_complementarios.ObligacionNoEncontrada,
                servicios.ObligacionNoEncontrada):
            return Response(_NO_ENCONTRADA, status=status.HTTP_404_NOT_FOUND)
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para calcular el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(reporte, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def descarga(self, request, pk=None):
        try:
            nombre, tipo, contenido = reportes_complementarios.contenido_reporte(int(pk))
        except reportes_complementarios.ReporteNoEncontrado:
            return Response(
                {"detail": "Reporte no encontrado."}, status=status.HTTP_404_NOT_FOUND
            )
        respuesta = HttpResponse(contenido, content_type=tipo)
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
        return respuesta


_CORTE_NO_ENCONTRADO = {"detail": "Corte no encontrado."}


def _es_entero(valor):
    return isinstance(valor, int) and not isinstance(valor, bool) and valor > 0


class ParametrosAvisoPrevioView(APIView):
    """GET /parametros/aviso-previo/ — ambos roles.  PUT — solo Administrador."""

    def get_permissions(self):
        if self.request.method == "PUT":
            return [EsAdministrador()]
        return [EsAnalistaOAdministrador()]

    def get(self, request):
        return Response({"plazo_aviso_previo": cumplimiento.plazo_aviso()})

    def put(self, request):
        serializer = PlazoAvisoPrevioSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        valor = cumplimiento.guardar_plazo_aviso(
            serializer.validated_data["plazo_aviso_previo"],
            usuario=request.user,
        )
        return Response({"plazo_aviso_previo": valor})
