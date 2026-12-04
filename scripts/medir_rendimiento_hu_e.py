"""Tiempos de respuesta de HU-E contra el backend real (tarea 159, CP-E-37).

Mide GET /dashboard/ (sin filtros, con fechas y con rango de mora) y GET /score/, más tres rutas
que recorren el corte en Python (panel, avisos previos y revisión jurídica). Cada una: 1 petición
de calentamiento (descarta el arranque en frío de Render) y N mediciones; informa mínimo, mediana y
máximo en milisegundos. Es el tiempo visto por el cliente: incluye la red.

Uso (desde la raíz del repo; mismas variables que scripts/aceptacion_hu_e.py, solo el Analista):

    ACEPTACION_ANALISTA_CORREO=... ACEPTACION_ANALISTA_CLAVE=... \
    python scripts/medir_rendimiento_hu_e.py --etiqueta "sin 5.000" [--repeticiones 5] [--salida tiempos.md]

Correr una vez con los datos E19 a E31 solos y otra después de 05_datos_rendimiento_hu_e.sql.
Solo lee: no crea ni cambia datos.
"""
import argparse
import os
import statistics
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aceptacion_hu_e import API, CORTE, Sesion  # noqa: E402

RUTAS = [
    ("GET /dashboard/ sin filtros", "/dashboard/"),
    ("GET /dashboard/ con fechas (12 cortes)", "/dashboard/?desde=2025-10-01&hasta=2026-09-30"),
    ("GET /dashboard/ con rango de mora 30-89", "/dashboard/?desde=2025-10-01&hasta=2026-09-30&rango_mora=30-89"),
    ("GET /score/", "/score/"),
    ("GET /panel/resumen/", "/panel/resumen/"),
    ("GET /avisos-previos/", f"/avisos-previos/?fecha_corte={CORTE}"),
    ("GET /revision-juridica/", "/revision-juridica/"),
]


def medir(sesion, ruta, repeticiones):
    estado, _ = sesion.pedir("GET", ruta)  # calentamiento
    tiempos = []
    for _ in range(repeticiones):
        inicio = time.perf_counter()
        estado, _ = sesion.pedir("GET", ruta)
        tiempos.append((time.perf_counter() - inicio) * 1000)
    return estado, tiempos


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--etiqueta", required=True, help='por ejemplo "sin 5.000" o "con 5.000"')
    parser.add_argument("--repeticiones", type=int, default=5)
    parser.add_argument("--salida", help="archivo Markdown donde agregar la tabla")
    args = parser.parse_args()

    correo, clave = os.environ.get("ACEPTACION_ANALISTA_CORREO"), os.environ.get("ACEPTACION_ANALISTA_CLAVE")
    if not correo or not clave:
        raise SystemExit("Faltan ACEPTACION_ANALISTA_CORREO y ACEPTACION_ANALISTA_CLAVE.")
    sesion = Sesion("Analista")
    sesion.entrar(correo, clave)

    lineas = [
        f"Tiempos {args.etiqueta} · API {API} · {datetime.now():%Y-%m-%d %H:%M} · {args.repeticiones} mediciones",
        "",
        "| Ruta | Estado | Mín. (ms) | Mediana (ms) | Máx. (ms) |",
        "|---|---|---:|---:|---:|",
    ]
    for nombre, ruta in RUTAS:
        estado, tiempos = medir(sesion, ruta, args.repeticiones)
        fila = f"| {nombre} | {estado} | {min(tiempos):.0f} | {statistics.median(tiempos):.0f} | {max(tiempos):.0f} |"
        print(fila)
        lineas.append(fila)
    texto = "\n".join(lineas) + "\n"
    if args.salida:
        with open(args.salida, "a", encoding="utf-8") as archivo:
            archivo.write(texto + "\n")
        print(f"Agregado a {args.salida}")


if __name__ == "__main__":
    main()
