from django.core.management.base import BaseCommand

from novedades import servicios


class Command(BaseCommand):
    help = "Registra eliminaciones automáticas por caducidad de obligaciones (RF37)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--simular",
            action="store_true",
            help="Lista las obligaciones caducables sin guardar cambios",
        )

    def handle(self, *args, **options):
        if options["simular"]:
            candidatas = servicios.listar_obligaciones_caducables()
            self.stdout.write(f"Obligaciones caducables: {len(candidatas)}")
            for obligacion in candidatas:
                self.stdout.write(
                    f"{obligacion['numero_obligacion']} "
                    f"(caducidad: {obligacion['fecha_caducidad']})"
                )
            self.stdout.write("SIMULACIÓN completada; no se guardaron cambios.")
            return

        procesadas = servicios.caducar_obligaciones()
        self.stdout.write(f"Obligaciones caducadas: {len(procesadas)}")
