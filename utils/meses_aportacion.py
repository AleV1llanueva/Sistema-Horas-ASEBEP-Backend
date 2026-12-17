"""
Regla única de los meses cobrables de aportación.

- Cuota mensual: L 20.
- 2024 y anteriores: febrero a diciembre (11 meses cobrables).
- 2025 en adelante: febrero a noviembre (10 meses cobrables).
- Enero nunca se cobra.
- El periodo cobrable de un becario va desde el primer mes cobrable igual o
  posterior a su inicio hasta noviembre del año actual, sin tope de duración.
- El pago es lineal: se aprueba desde el primer mes pendiente en adelante.
- Se permite pagar por adelantado (los meses posteriores a hoy no bloquean).
- Un comprobante puede cruzar de año; la validación se hace sobre la lista
  cronológica completa, no por año.

Este módulo NO se usa para las horas de la beca. `calcular_meses_activos`
(hours) conserva su propia regla por ahora.
"""

from datetime import date
from typing import Iterable, NamedTuple

from models.aportacion import Aportacion
from models.becario import Becario


MONTO_POR_MES = 20

PAGADO = "pagado"
PENDIENTE = "pendiente"
NO_INICIADO = "no_iniciado"


class MesCobrable(NamedTuple):
    anio: int
    mes: int

    @property
    def clave(self) -> str:
        return f"{self.anio}-{self.mes:02d}"


def meses_cobrables(anio: int) -> list[int]:
    """Meses cobrables (1..12) de un año calendario."""
    if anio <= 2024:
        return list(range(2, 13))
    return list(range(2, 12))


def _primer_mes_cobrable(anio: int, mes: int) -> MesCobrable | None:
    """
    Primer mes cobrable en o después de (anio, mes).

    Avanza al año siguiente si el mes ya no tiene meses cobrables por delante.
    """
    cobrables = meses_cobrables(anio)

    for candidato in cobrables:
        if candidato >= mes:
            return MesCobrable(anio, candidato)

    siguiente = meses_cobrables(anio + 1)
    return MesCobrable(anio + 1, siguiente[0])


def ultimo_mes_cobrable(anio: int) -> MesCobrable:
    return MesCobrable(anio, meses_cobrables(anio)[-1])


ANIOS_POR_ADELANTADO = 1


def periodo_cobrable(
    anio_inicio: int | None,
    mes_inicio: int | None,
    hoy: date | None = None,
) -> list[MesCobrable]:
    """
    Lista cronológica de meses cobrables del becario.

    Desde el primer mes cobrable igual o posterior a su inicio hasta noviembre
    (o diciembre si es 2024 o anterior) del año actual más
    `ANIOS_POR_ADELANTADO`, para que siempre haya meses futuros que se puedan
    pagar por adelantado. Sin tope de duración. Devuelve [] si el becario no
    tiene periodo válido.
    """
    if not mes_inicio or not anio_inicio:
        return []

    if not 1 <= mes_inicio <= 12:
        return []

    fecha_hoy = hoy or date.today()
    inicio = _primer_mes_cobrable(anio_inicio, mes_inicio)
    ultimo_anio = fecha_hoy.year + ANIOS_POR_ADELANTADO
    fin = ultimo_mes_cobrable(ultimo_anio)

    if inicio > fin:
        return []

    meses: list[MesCobrable] = []
    actual = inicio

    while actual <= fin:
        meses.append(actual)

        if actual.mes >= meses_cobrables(actual.anio)[-1]:
            actual = MesCobrable(actual.anio + 1, meses_cobrables(actual.anio + 1)[0])
        else:
            actual = MesCobrable(actual.anio, actual.mes + 1)

    return meses


def _hay_periodo_valido(anio_inicio: int | None, mes_inicio: int | None) -> bool:
    return bool(
        mes_inicio
        and anio_inicio
        and 1 <= mes_inicio <= 12
    )


def estado_meses(
    becario: Becario | None,
    aportaciones_aprobadas: Iterable[Aportacion] | None = None,
    hoy: date | None = None,
) -> list[dict]:
    """
    Estado de cada mes cobrable del becario.

    - `pagado`: cubierto por meses aprobados en el sistema (en orden
      cronológico por fecha_subida e id) o por los meses previos al sistema
      (`monto_acumulado`, que guarda MESES).
    - `no_iniciado`: posterior al mes de hoy.
    - `pendiente`: el resto.

    Cuando el becario no tiene periodo válido se devuelve [].
    """
    if not becario or not _hay_periodo_valido(becario.anio_inicio, becario.mes_inicio):
        return []

    lista = periodo_cobrable(becario.anio_inicio, becario.mes_inicio, hoy)
    if not lista:
        return []

    fecha_hoy = hoy or date.today()
    mes_actual = MesCobrable(fecha_hoy.year, fecha_hoy.month)

    # Meses pagados antes de usar el sistema: `monto_acumulado` guarda meses.
    previos = max(0, int(becario.monto_acumulado or 0))
    pagados: set[MesCobrable] = set()

    for mes in lista[:previos]:
        pagados.add(mes)

    aprobadas = sorted(
        (aportaciones_aprobadas or []),
        key=lambda a: (a.fecha_subida or date.min, a.id or 0),
    )

    indice = previos
    for aportacion in aprobadas:
        cantidad = max(0, int(aportacion.meses_aprobados or 0))

        for mes in lista[indice : indice + cantidad]:
            pagados.add(mes)

        indice += cantidad

    return [
        {
            "clave": mes.clave,
            "anio": mes.anio,
            "mes": mes.mes,
            "estado": (
                PAGADO
                if mes in pagados
                else NO_INICIADO
                if mes > mes_actual
                else PENDIENTE
            ),
        }
        for mes in lista
    ]


def primero_pendiente(estados: list[dict]) -> str | None:
    """Clave del primer mes que no está pagado, o None si no queda ninguno."""
    for mes in estados:
        if mes["estado"] != PAGADO:
            return mes["clave"]

    return None


def cubierto_hasta(estados: list[dict]) -> str | None:
    """
    Clave del último mes pagado en la lista, o None si no hay ninguno.

    Es el mes hasta el que cubren las aportaciones del becario.
    """
    cubierto = None

    for mes in estados:
        if mes["estado"] == PAGADO:
            cubierto = mes["clave"]

    return cubierto


NOMBRES_MES = (
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
)


def describir_mes(clave: str | None) -> str | None:
    """Convierte 'YYYY-MM' en 'Noviembre 2026'."""
    if not clave:
        return None

    try:
        anio, mes = clave.split("-")
        anio_num = int(anio)
        mes_num = int(mes)
    except (ValueError, AttributeError):
        return None

    if not 1 <= mes_num <= 12:
        return None

    return f"{NOMBRES_MES[mes_num - 1]} {anio_num}"


def meses_disponibles_para_aprobar(estados: list[dict]) -> list[str]:
    """
    Claves de los meses que se pueden aprobar con un comprobante hoy.

    Regla lineal: desde el primer pendiente hasta el final de la lista
    (los meses por adelantado no bloquean).
    """
    desde = primero_pendiente(estados)
    if desde is None:
        return []

    claves = []
    for mes in estados:
        if mes["clave"] == desde:
            claves.append(mes["clave"])
        elif claves:
            claves.append(mes["clave"])

    return claves


def validar_aprobacion(
    estados: list[dict],
    meses_aprobados: int,
) -> str | None:
    """
    Devuelve un mensaje de error o None si la aprobación es válida.

    Se valida contra toda la lista cronológica (puede cruzar de año). Cuando
    el becario no tiene periodo válido no se aplica la regla (datos legados).
    """
    if not estados:
        return None

    disponibles = meses_disponibles_para_aprobar(estados)

    if not disponibles:
        return "El becario ya tiene pagados todos los meses cobrables"

    if meses_aprobados <= 0:
        return "Debe especificar una cantidad válida de meses"

    if meses_aprobados > len(disponibles):
        return (
            f"La aprobación excede los meses cobrables disponibles "
            f"({len(disponibles)}). El límite depende del año: "
            f"febrero a diciembre en 2024 y anteriores, febrero a noviembre "
            f"desde 2025."
        )

    return None
