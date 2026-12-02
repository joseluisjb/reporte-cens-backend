"""Score de riesgo por obligación (RF40) y su semáforo (RF42). Funciones puras, sin base de datos.

El servicio que lee las obligaciones del corte y guarda el resultado (NV_SCORE_RIESGO) y los pesos
parametrizados por el Administrador (RF41, NV_PARAM_SCORE) usan estas funciones: la fórmula vive solo
aquí. Casos de verificación: CP-E-41 a CP-E-54 de docs/pruebas/plan-pruebas-iteracion3.md.

Fórmula de la distribución de la Iteración 3, con pesos en porcentaje que suman 100:
    edad      = código de edad de mora (Tabla 9, 00 a 14) / 14 × 100
    historial = min(veces en mora / 5, 1) × 100
    saldo     = saldo / valor inicial × 100, limitado a [0, 100]
    score     = (peso_edad × edad + peso_historial × historial + peso_saldo × saldo) / 100
redondeado a dos decimales (NUMBER(5,2)). Mayor score = mayor riesgo de incobro.

Por confirmar (plan de pruebas, CP-E-46, CP-E-47 y CP-E-54): el límite del saldo relativo a 1, el valor
inicial en cero y que el semáforo se evalúe sobre el score redondeado a entero.
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

EDAD_MAXIMA = 14  # código 14 de la Tabla 9: 730 días o más
VECES_TOPE = 5  # desde 5 veces en mora el historial suma el máximo

PESOS_POR_DEFECTO = {"edad_mora": Decimal("40"), "historial": Decimal("30"), "saldo": Decimal("30")}

# Semáforo sobre el score redondeado a entero: verde 0–33, amarillo 34–66, rojo 67–100.
LIMITE_VERDE = 33
LIMITE_AMARILLO = 66
VERDE, AMARILLO, ROJO = "VERDE", "AMARILLO", "ROJO"
TEXTO_SEMAFORO = {VERDE: "Riesgo bajo", AMARILLO: "Riesgo medio", ROJO: "Riesgo alto"}

MSG_PESO = "Ingresa un porcentaje entre 0 y 100."
MSG_SUMA = "Los tres pesos deben sumar 100."

_CIEN = Decimal("100")
_DOS_DECIMALES = Decimal("0.01")


class DatoInvalido(ValueError):
    """Un dato de la obligación fuera de rango: no se calcula un score engañoso."""


def _decimal(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None


def validar_pesos(pesos):
    """{campo: [mensaje]} si los pesos no sirven; {} si están bien (RF41)."""
    errores = {}
    valores = {}
    for campo in PESOS_POR_DEFECTO:
        valor = _decimal(pesos.get(campo)) if pesos else None
        if valor is None or not valor.is_finite() or valor < 0 or valor > _CIEN:
            errores[campo] = [MSG_PESO]
        else:
            valores[campo] = valor
    if not errores and sum(valores.values()) != _CIEN:
        errores["non_field_errors"] = [MSG_SUMA]
    return errores


def componentes(edad_mora, veces_en_mora, saldo, valor_inicial):
    """Las tres variables del score, cada una de 0 a 100, sin ponderar."""
    try:
        edad = int(edad_mora)  # acepta '07' o 7
        veces = int(veces_en_mora)
    except (TypeError, ValueError) as exc:
        raise DatoInvalido("La edad de mora y las veces en mora deben ser números enteros.") from exc
    if not 0 <= edad <= EDAD_MAXIMA:
        raise DatoInvalido(f"La edad de mora {edad_mora} no es un código válido (00 a 14).")
    if veces < 0:
        raise DatoInvalido("Las veces en mora no pueden ser negativas.")
    saldo = _decimal(saldo)
    valor_inicial = _decimal(valor_inicial)
    if saldo is None or saldo < 0:
        raise DatoInvalido("El saldo no puede ser negativo.")

    if valor_inicial is None or valor_inicial <= 0:
        relativo = Decimal(0)  # sin valor inicial no hay proporción (por confirmar, CP-E-47)
    else:
        relativo = min(saldo / valor_inicial, Decimal(1))  # saldo mayor al inicial cuenta como 1 (CP-E-46)
    return {
        "edad_mora": Decimal(edad) / EDAD_MAXIMA * _CIEN,
        "historial": min(Decimal(veces) / VECES_TOPE, Decimal(1)) * _CIEN,
        "saldo": relativo * _CIEN,
    }


def calcular_score(edad_mora, veces_en_mora, saldo, valor_inicial, pesos=None):
    """Score de 0,00 a 100,00 con los pesos dados (por defecto 40/30/30)."""
    pesos = PESOS_POR_DEFECTO if pesos is None else pesos
    errores = validar_pesos(pesos)
    if errores:
        raise DatoInvalido(f"Pesos del score inválidos: {errores}")
    partes = componentes(edad_mora, veces_en_mora, saldo, valor_inicial)
    total = sum(_decimal(pesos[campo]) * partes[campo] for campo in PESOS_POR_DEFECTO) / _CIEN
    return total.quantize(_DOS_DECIMALES, rounding=ROUND_HALF_UP)


def semaforo(score):
    """VERDE, AMARILLO o ROJO según el score redondeado a entero (RF42)."""
    entero = int(_decimal(score).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if entero <= LIMITE_VERDE:
        return VERDE
    if entero <= LIMITE_AMARILLO:
        return AMARILLO
    return ROJO
