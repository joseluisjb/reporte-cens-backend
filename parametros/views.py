from rest_framework import viewsets, status
from rest_framework.views import APIView
from rest_framework.response import Response

from usuarios.permisos import EsAdministrador, EsAnalistaOAdministrador
from parametros import servicios
from parametros.serializers import (
    ConceptoReportableSerializer,
    ConceptoActualizarSerializer,
    GrupoConceptoSerializer,
    GrupoConceptoCrearSerializer,
    GrupoConceptoActualizarSerializer,
    EntidadActualizarSerializer,
    EntidadSerializer,
    HomologacionActualizarSerializer,
    HomologacionSerializer,
    ParametrosScoreActualizarSerializer,
    ParametrosScoreSerializer,
    ScoreHistorialSerializer,
    SimulacionScoreSerializer,
)
from parametros import score_servicios
from ciclo import score_servicios as score_cartera_servicios


class ConceptoViewSet(viewsets.ViewSet):
    lookup_value_regex = r"\d+"

    def get_permissions(self):
        if self.action in ("create", "partial_update"):
            return [EsAdministrador()]
        return [EsAnalistaOAdministrador()]

    def list(self, request):
        param = request.query_params.get("activo")
        activo = True if param == "true" else (False if param == "false" else None)
        conceptos = servicios.listar_conceptos(activo=activo)
        return Response(ConceptoReportableSerializer(conceptos, many=True).data)

    def create(self, request):
        serializer = ConceptoReportableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            concepto = servicios.crear_concepto(serializer.validated_data)
        except servicios.ConceptoYaExiste:
            return Response(
                {"detail": "El código de concepto ya existe."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            ConceptoReportableSerializer(concepto).data,
            status=status.HTTP_201_CREATED,
        )

    def partial_update(self, request, pk=None):
        try:
            pk_int = int(pk)
        except ValueError:
            return Response(
                {"detail": "Concepto no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = ConceptoActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        concepto = servicios.actualizar_concepto(pk_int, serializer.validated_data)
        if concepto is None:
            return Response(
                {"detail": "Concepto no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ConceptoReportableSerializer(concepto).data)


class GrupoConceptoViewSet(viewsets.ViewSet):
    lookup_value_regex = r"\d+"

    def get_permissions(self):
        if self.action in ("create", "partial_update", "destroy"):
            return [EsAdministrador()]
        return [EsAnalistaOAdministrador()]

    def list(self, request):
        grupos = servicios.listar_grupos()
        return Response(GrupoConceptoSerializer(grupos, many=True).data)

    def retrieve(self, request, pk=None):
        try:
            pk_int = int(pk)
        except ValueError:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        grupo = servicios.obtener_grupo(pk_int)
        if grupo is None:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(GrupoConceptoSerializer(grupo).data)

    def create(self, request):
        serializer = GrupoConceptoCrearSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            grupo = servicios.crear_grupo(serializer.validated_data)
        except servicios.GrupoYaExiste:
            return Response(
                {"detail": "El nombre de grupo ya existe."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.ConceptoInvalido as exc:
            return Response(
                {"detail": f"El concepto {exc.codigo} no existe o no está activo."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(GrupoConceptoSerializer(grupo).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        try:
            pk_int = int(pk)
        except ValueError:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = GrupoConceptoActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            grupo = servicios.actualizar_grupo(pk_int, serializer.validated_data)
        except servicios.GrupoNoEncontrado:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except servicios.GrupoYaExiste:
            return Response(
                {"detail": "El nombre de grupo ya existe."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.ConceptoInvalido as exc:
            return Response(
                {"detail": f"El concepto {exc.codigo} no existe o no está activo."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(GrupoConceptoSerializer(grupo).data)

    def destroy(self, request, pk=None):
        try:
            pk_int = int(pk)
        except ValueError:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            servicios.eliminar_grupo(pk_int)
        except servicios.GrupoEnUso:
            return Response(
                {"detail": "El grupo está asociado a un corte en borrador."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.GrupoNoEncontrado:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class EntidadView(APIView):
    """Datos de la entidad ante TransUnion (RF57): lectura para los dos roles, escritura del Administrador."""

    def get_permissions(self):
        if self.request.method == "PUT":
            return [EsAdministrador()]
        return [EsAnalistaOAdministrador()]

    def get(self, request):
        return Response(EntidadSerializer(servicios.obtener_entidad()).data)

    def put(self, request):
        serializer = EntidadActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entidad = servicios.guardar_entidad(serializer.validated_data, usuario=request.user)
        return Response(EntidadSerializer(entidad).data)


class ParametrosScoreView(APIView):
    def get_permissions(self):
        if self.request.method == "PUT":
            return [EsAdministrador()]
        return [EsAnalistaOAdministrador()]

    def get(self, request):
        try:
            parametros_score = score_servicios.obtener_parametros_score()
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(ParametrosScoreSerializer(parametros_score).data)

    def put(self, request):
        serializer = ParametrosScoreActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            parametros_score = score_servicios.guardar_parametros_score(
                serializer.validated_data,
                usuario=request.user,
            )
        except (
            score_servicios.ParametrosScoreNoEncontrados,
            score_servicios.ParametrosScoreInvalidos,
        ):
            return Response(
                {"detail": "No se pudieron guardar los parámetros de score."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(ParametrosScoreSerializer(parametros_score).data)


class SimularScoreView(APIView):
    permission_classes = [EsAnalistaOAdministrador]

    def post(self, request):
        serializer = ParametrosScoreActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            resultado = score_servicios.simular_parametros_score(serializer.validated_data)
        except (
            score_servicios.ParametrosScoreInvalidos,
            score_cartera_servicios.ParametrosScoreInvalidos,
            score_cartera_servicios.ParametrosScoreNoEncontrados,
        ):
            return Response(
                {"detail": "No hay parámetros válidos para simular el score de riesgo."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(SimulacionScoreSerializer(resultado).data)


class HistorialScoreView(APIView):
    permission_classes = [EsAnalistaOAdministrador]

    def get(self, request):
        return Response(ScoreHistorialSerializer(
            score_servicios.obtener_historial_score(), many=True
        ).data)


class EstadosTUView(APIView):
    """Catálogo de los 10 estados de la Tabla 4b con su uso en CENS (RF48). Solo el Administrador."""

    permission_classes = [EsAdministrador]

    def get(self, request):
        return Response(servicios.listar_estados_tu())


class HomologacionEstadosView(APIView):
    """Homologación de los estados del SAC (RF48). Solo el Administrador."""

    permission_classes = [EsAdministrador]

    def get(self, request):
        return Response(HomologacionSerializer(servicios.listar_homologaciones(), many=True).data)


class CatalogoView(APIView):
    permission_classes = [EsAnalistaOAdministrador]

    def get(self, request, nombre):
        items = servicios.listar_catalogo(nombre)
        if items is None:
            return Response({"detail": "Catálogo no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        return Response(items)


class HomologacionEstadoView(APIView):
    """Actualizar la homologación de un estado del SAC (RF48). Solo el Administrador."""

    permission_classes = [EsAdministrador]

    def put(self, request, estado_sac):
        serializer = HomologacionActualizarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        datos = serializer.validated_data
        try:
            homologacion = servicios.actualizar_homologacion(
                estado_sac,
                datos.get("accion"),
                datos.get("estado_tu"),
                datos.get("confirmado", False),
                usuario=request.user,
            )
        except servicios.EstadoSacNoEncontrado:
            return Response({"detail": "Estado del sistema comercial no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.HomologacionInvalida as exc:
            return Response(exc.errores, status=status.HTTP_400_BAD_REQUEST)
        return Response(HomologacionSerializer(homologacion).data)
