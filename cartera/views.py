from django.http import HttpResponse
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response

from config.paginacion import parsear_paginacion
from usuarios.permisos import EsAnalista, EsAnalistaOAdministrador
from cartera import servicios
from cartera.serializers import (
    GenerarCorteSerializer,
    CorteResumenSerializer,
    RegistrarEnvioSerializer,
    ResultadosCargueSerializer,
)


class ExtraccionViewSet(viewsets.ViewSet):
    permission_classes = [EsAnalistaOAdministrador]
    lookup_value_regex = r"\d+"

    def list(self, request):
        cortes = servicios.listar_cortes()
        return Response(CorteResumenSerializer(cortes, many=True).data)

    def create(self, request):
        serializer = GenerarCorteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        datos = serializer.validated_data
        try:
            resumen = servicios.generar_corte(
                fecha_corte=datos["fecha_corte"],
                grupo_id=datos.get("grupo_id"),
                usuario=request.user,
            )
        except servicios.FechaInvalida as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except servicios.GrupoNoEncontrado:
            return Response(
                {"detail": "Grupo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except servicios.GrupoInactivo:
            return Response(
                {"detail": "El grupo está inactivo."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.CorteEnEstadoFijo:
            return Response(
                {"detail": "Ya existe un corte con esa fecha en un estado que no permite reemplazo."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.BorradorOtraFecha as exc:
            return Response(
                {"detail": (
                    f"Ya existe un corte en borrador con fecha {exc.fecha}. "
                    "Elimínelo o complételo antes de generar otro."
                )},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.FechaAnteriorAlUltimoEnviado:
            return Response(
                {"detail": "La fecha de corte debe ser posterior a la del último corte enviado."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.NumeroDuplicado:
            return Response(
                {"detail": "El número de obligación ya fue reportado y no puede reutilizarse."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(CorteResumenSerializer(resumen).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        try:
            corte = servicios.obtener_corte(int(pk))
        except ValueError:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        if corte is None:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        return Response(CorteResumenSerializer(corte).data)

    @action(detail=False, methods=["get"], url_path="ultima")
    def ultima(self, request):
        corte = servicios.obtener_ultimo_corte()
        if corte is None:
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response(CorteResumenSerializer(corte).data)

    @action(detail=True, methods=["get"], url_path="validaciones")
    def validaciones(self, request, pk=None):
        try:
            return Response(servicios.validaciones_corte(int(pk)))
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=["post"], url_path="validar")
    def validar(self, request, pk=None):
        try:
            resultado = servicios.validar_corte(int(pk))
        except ValueError:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEsBorrador:
            return Response(
                {"detail": "El corte no está en borrador."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.CorteConErroresCorrectivos as exc:
            return Response(
                {
                    "detail": "El corte tiene errores correctivos que deben resolverse.",
                    "errores": exc.errores,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response({
            **CorteResumenSerializer(resultado["corte"]).data,
            "advertencias": resultado["advertencias"],
        })

    @action(detail=True, methods=["post"], url_path="registrar-envio")
    def registrar_envio(self, request, pk=None):
        serializer = RegistrarEnvioSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fecha_envio = serializer.validated_data.get("fecha_envio")
        try:
            corte = servicios.registrar_envio(int(pk), fecha_envio=fecha_envio)
        except ValueError:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEsValidado:
            return Response(
                {"detail": "El corte todavía no está validado."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.SinArchivo:
            return Response(
                {"detail": "Primero genera el archivo para TransUnion del corte.", "code": "sin_archivo"},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.ArchivoNoApto:
            return Response(
                {
                    "detail": "El archivo no es apto para envío: faltan los datos de la entidad ante TransUnion.",
                    "code": "archivo_no_apto",
                },
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.SinRespaldo:
            return Response(
                {
                    "detail": "El archivo no tiene un respaldo asociado.",
                    "code": "sin_respaldo",
                },
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.FechaInvalida as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(CorteResumenSerializer(corte).data)

    @action(detail=True, methods=["post"], url_path="archivo")
    def archivo(self, request, pk=None):
        try:
            archivo = servicios.generar_archivo(int(pk), usuario=request.user)
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEsValidado:
            return Response(
                {"detail": "Valida el corte antes de generar el archivo."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.CamposInvalidos as exc:
            return Response(
                {
                    "detail": "No se generó el archivo: hay campos que no caben en su posición.",
                    "errores": exc.errores,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(archivo, status=status.HTTP_201_CREATED)

    def destroy(self, request, pk=None):
        try:
            servicios.eliminar_borrador(int(pk))
        except ValueError:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEsBorrador:
            return Response(
                {"detail": "Solo se puede eliminar un corte en borrador."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path="obligaciones")
    def obligaciones(self, request, pk=None):
        limite, desplazamiento, err = parsear_paginacion(request)
        if err is not None:
            return err
        try:
            resultado = servicios.listar_obligaciones(
                int(pk), limite=limite, desplazamiento=desplazamiento
            )
        except ValueError:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.CorteNoEncontrado:
            return Response({"detail": "Corte no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        return Response(resultado)


class TextoPlanoRenderer(BaseRenderer):
    """Deja pasar `Accept: text/plain` en la descarga; los errores salen como JSON."""
    media_type = "text/plain"
    format = "txt"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return JSONRenderer().render(data)


class ArchivoViewSet(viewsets.ViewSet):
    lookup_value_regex = r"\d+"

    def get_permissions(self):
        # Resultados del cargue: solo Analista (RF54). Lista y descarga: los dos roles (RF20).
        if self.action == "resultados":
            return [EsAnalista()]
        return [EsAnalistaOAdministrador()]

    def list(self, request):
        corte_id = request.query_params.get("corte_id")
        if corte_id is not None and not corte_id.isdigit():
            return Response(
                {"corte_id": ["Indica el id numérico del corte."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(servicios.listar_archivos(corte_id=int(corte_id) if corte_id else None))

    @action(detail=True, methods=["get"], url_path="descarga",
            renderer_classes=[JSONRenderer, TextoPlanoRenderer])
    def descarga(self, request, pk=None):
        try:
            nombre, contenido = servicios.contenido_archivo(int(pk))
        except servicios.ArchivoNoEncontrado:
            return Response({"detail": "Archivo no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        respuesta = HttpResponse(contenido, content_type="text/plain; charset=windows-1252")
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}.txt"'
        return respuesta

    @action(detail=True, methods=["get", "post"], url_path="resultados")
    def resultados(self, request, pk=None):
        if request.method == "GET":
            return self._get_resultados(pk)
        return self._post_resultados(request, pk)

    def _get_resultados(self, pk):
        try:
            resultado = servicios.obtener_resultados(int(pk))
        except (ValueError, servicios.ArchivoNoEncontrado, servicios.SinResultados):
            return Response(
                {"detail": "Este archivo todavía no tiene resultados cargados."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ResultadosCargueSerializer(resultado).data)

    def _post_resultados(self, request, pk):
        archivos = request.FILES.getlist("archivos")
        if not archivos:
            return Response(
                {"archivos": ["Se requiere al menos un archivo."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            resultado = servicios.cargar_resultados(int(pk), archivos, usuario=request.user)
        except ValueError:
            return Response({"detail": "Archivo no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.ArchivoNoEncontrado:
            return Response({"detail": "Archivo no encontrado."}, status=status.HTTP_404_NOT_FOUND)
        except servicios.ArchivoNoEnviado:
            return Response(
                {"detail": "Registra el envío del archivo antes de cargar sus resultados."},
                status=status.HTTP_409_CONFLICT,
            )
        except servicios.ArchivoDeOtroCorte as exc:
            return Response(
                {"detail": str(exc), "code": "archivo_de_otro_corte"},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except servicios.EstructuraInvalida as exc:
            return Response(
                {"detail": str(exc), "code": "estructura_invalida"},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        return Response(ResultadosCargueSerializer(resultado).data, status=status.HTTP_201_CREATED)


class RespaldoViewSet(viewsets.ViewSet):
    permission_classes = [EsAnalistaOAdministrador]
    lookup_value_regex = r"\d+"

    def list(self, request):
        return Response(servicios.listar_respaldos())

    @action(detail=True, methods=["post"], url_path="verificar")
    def verificar(self, request, pk=None):
        try:
            return Response(servicios.verificar_respaldo(int(pk), usuario=request.user))
        except servicios.RespaldoNoEncontrado:
            return Response(
                {"detail": "Respaldo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )

    @action(detail=True, methods=["get"], url_path="descarga")
    def descarga(self, request, pk=None):
        try:
            nombre, contenido, hash_sha256 = servicios.contenido_respaldo(int(pk))
        except servicios.RespaldoNoEncontrado:
            return Response(
                {"detail": "Respaldo no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        respuesta = HttpResponse(
            contenido,
            content_type="text/plain; charset=windows-1252",
        )
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}.txt"'
        respuesta["X-Hash-SHA256"] = hash_sha256
        return respuesta
