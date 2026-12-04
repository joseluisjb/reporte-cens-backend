"""Cálculo puro del score de riesgo por deudor (RF40, contrato 0.11)."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

PESOS_POR_DEFECTO = {
    "veces_mora": Decimal("35"),
    "monto_promedio": Decimal("25"),
    "tendencia": Decimal("25"),
    "pagos_parciales": Decimal("15"),
}
MONTO_REFERENCIA = Decimal("3000000")
TOPE_MESES_MORA = 12
TOPE_PAGOS_PARCIALES = 6
UMBRAL_POR_DEFECTO = 60
NIVELES = ("ALTO", "MEDIO", "BAJO")

MSG_PESO = "Ingresa un porcentaje entero entre 0 y 100."
MSG_SUMA = "Los cuatro pesos deben sumar 100."

_CIEN = Decimal("100")
_ENTERO = Decimal("1")


class DatoInvalido(ValueError):
    """Un dato del score fuera de rango o no numérico."""


def _decimal(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None


def validar_pesos(pesos):
    """Devuelve errores por campo, o un objeto vacío si la suma es 100."""
    errores = {}
    valores = {}
    for campo in PESOS_POR_DEFECTO:
        valor = _decimal(pesos.get(campo)) if pesos else None
        if (
            valor is None
            or not valor.is_finite()
            or valor != valor.to_integral_value()
            or valor < 0
            or valor > _CIEN
        ):
            errores[campo] = [MSG_PESO]
        else:
            valores[campo] = valor
    if not errores and sum(valores.values()) != _CIEN:
        errores["non_field_errors"] = [MSG_SUMA]
    return errores


def _entero(valor, campo):
    numero = _decimal(valor)
    if numero is None or not numero.is_finite() or numero != numero.to_integral_value():
        raise DatoInvalido(f"{campo} debe ser un número entero.")
    return int(numero)


def componentes(veces_en_mora, monto_promedio, tendencia, pagos_parciales):
    """Normaliza las cuatro variables a una proporción entre 0 y 1."""
    veces = _entero(veces_en_mora, "Las veces en mora")
    tendencia = _entero(tendencia, "La tendencia")
    pagos = _entero(pagos_parciales, "Los pagos parciales")
    monto = _decimal(monto_promedio)
    if veces < 0 or pagos < 0:
        raise DatoInvalido("Las veces en mora y los pagos parciales no pueden ser negativos.")
    if monto is None or not monto.is_finite() or monto < 0:
        raise DatoInvalido("El monto promedio debe ser un número no negativo.")

    tendencia_limitada = max(Decimal("-3"), min(Decimal(tendencia), Decimal("3")))
    return {
        "veces_mora": min(Decimal(veces) / TOPE_MESES_MORA, Decimal("1")),
        "monto_promedio": min(monto / MONTO_REFERENCIA, Decimal("1")),
        "tendencia": (tendencia_limitada + Decimal("3")) / Decimal("6"),
        "pagos_parciales": min(Decimal(pagos) / TOPE_PAGOS_PARCIALES, Decimal("1")),
    }


def calcular_score(veces_en_mora, monto_promedio, tendencia, pagos_parciales, pesos=None):
    """Devuelve un score entero de 0 a 100 según los pesos configurados.

    Se redondea a entero con la mitad hacia arriba (12,5 → 13), como el mockup y el plan de pruebas
    (CP-E-104, OBS-E-15). El nivel se calcula sobre el score ya redondeado.
    """
    pesos = PESOS_POR_DEFECTO if pesos is None else pesos
    errores = validar_pesos(pesos)
    if errores:
        raise DatoInvalido(f"Pesos del score inválidos: {errores}")
    partes = componentes(veces_en_mora, monto_promedio, tendencia, pagos_parciales)
    total = sum(_decimal(pesos[campo]) * partes[campo] for campo in PESOS_POR_DEFECTO)
    return int(total.quantize(_ENTERO, rounding=ROUND_HALF_UP))


def nivel_score(valor, umbral=UMBRAL_POR_DEFECTO):
    """Clasifica el score: ALTO desde el umbral; MEDIO desde umbral menos 25."""
    score = _decimal(valor)
    try:
        limite = Decimal(_entero(umbral, "El umbral"))
    except DatoInvalido:
        raise
    if score is None or not score.is_finite() or not 0 <= score <= _CIEN:
        raise DatoInvalido("El score debe estar entre 0 y 100.")
    if not 1 <= limite <= 100:
        raise DatoInvalido("El umbral debe estar entre 1 y 100.")
    if score >= limite:
        return "ALTO"
    if score >= limite - Decimal("25"):
        return "MEDIO"
    return "BAJO"
