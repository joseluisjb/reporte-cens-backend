from datetime import datetime
from zoneinfo import ZoneInfo

from django.utils import timezone as dj_tz

_BOGOTA = ZoneInfo("America/Bogota")


def fecha_str(valor):
    """Oracle DATE o date → 'YYYY-MM-DD', None → None."""
    if valor is None:
        return None
    if hasattr(valor, "date"):
        return valor.date().isoformat()
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    return str(valor)[:10]


def timestamp_str(valor):
    """Oracle DATE (naive datetime) → ISO 8601 con offset Bogotá, e.g. '2026-10-10T12:00:00-05:00'."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=_BOGOTA)
        else:
            valor = valor.astimezone(_BOGOTA)
        return valor.isoformat()
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    return str(valor)[:10]


def ahora_bogota():
    """Datetime actual con zona Bogotá — reemplaza SYSDATE en INSERT/UPDATE."""
    return dj_tz.localtime(dj_tz.now())


# Hora actual de Bogotá para columnas TIMESTAMP WITH TIME ZONE, calculada en Oracle. SYSTIMESTAMP solo
# queda en UTC (la base está en +00:00) y timestamp_str lo mostraría 5 horas adelantado; un datetime de
# Python sin zona se guarda con la zona de la sesión ("UTC", con nombre), que oracledb en modo thin no
# puede leer (DPY-3022). Con el desfase numérico se leen bien. Colombia no tiene horario de verano.
AHORA_BOGOTA_SQL = "SYSTIMESTAMP AT TIME ZONE '-05:00'"


def ahora_para_bd():
    """Datetime naive local Bogotá — para columnas DATE de Oracle."""
    return ahora_bogota().replace(tzinfo=None)


def hoy_bogota():
    """Fecha actual en Bogotá — reemplaza date.today()."""
    return dj_tz.localdate()


def enmascarar_correo(valor):
    """Correo con solo la primera letra del usuario y el dominio: j***@example.com. None si no hay."""
    if not valor:
        return None
    usuario, arroba, dominio = str(valor).strip().partition("@")
    if not arroba or not usuario:
        return "****"
    return f"{usuario[0]}***@{dominio}"


def enmascarar_identificacion(valor):
    # TODO: Definir si algún rol (p. ej. ADMINISTRADOR) puede consultar la identificación completa.
    if not valor:
        return "****"
    s = str(valor)
    if len(s) < 4:
        return "*" * len(s)
    return "******" + s[-4:]
