"""Pruebas de la regla única de meses cobrables de aportación."""

from datetime import date

import pytest

from models.becario import Becario
from utils import meses_aportacion as regla


def test_meses_cobrables_por_anio():
    assert regla.meses_cobrables(2024) == list(range(2, 13))
    assert regla.meses_cobrables(2025) == list(range(2, 12))
    assert regla.meses_cobrables(2026) == list(range(2, 12))
    # Años anteriores a 2024 siguen la regla de 11 meses.
    assert regla.meses_cobrables(2023) == list(range(2, 13))
    assert 1 not in regla.meses_cobrables(2024)
    assert 1 not in regla.meses_cobrables(2025)


def test_periodo_cobrable_feb_2024_a_nov_2026():
    # Con hoy en 2026 hay además un año de adelanto (2027).
    periodo = regla.periodo_cobrable(2024, 2, hoy=date(2026, 12, 17))

    assert len(periodo) == 31 + 10
    assert periodo[0] == (2024, 2)
    assert periodo[10] == (2024, 12)
    assert periodo[11] == (2025, 2)  # enero 2025 no se cobra
    assert (2026, 11) in periodo
    assert periodo[-1] == (2027, 11)


def test_periodo_cobrable_de_becario_que_pasa_de_2024_a_2025():
    """
    Un becario de feb 2024 que pasa a 2025:
    - incluye diciembre 2024 (2024 cobra hasta diciembre),
    - excluye enero 2025 (enero nunca),
    - en 2026 llega hasta noviembre.
    """
    claves = [m.clave for m in regla.periodo_cobrable(2024, 2, hoy=date(2026, 12, 1))]

    assert "2024-12" in claves
    assert "2025-01" not in claves
    assert "2025-02" in claves
    assert "2025-11" in claves
    assert "2026-11" in claves
    assert "2025-12" not in claves


def test_periodo_cobrable_respeta_inicio_a_mitad_de_anio():
    periodo = regla.periodo_cobrable(2025, 9, hoy=date(2026, 12, 1))

    assert [m.clave for m in periodo] == [
        "2025-09",
        "2025-10",
        "2025-11",
        "2026-02",
        "2026-03",
        "2026-04",
        "2026-05",
        "2026-06",
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
        "2027-02",
        "2027-03",
        "2027-04",
        "2027-05",
        "2027-06",
        "2027-07",
        "2027-08",
        "2027-09",
        "2027-10",
        "2027-11",
    ]


def test_periodo_cobrable_sin_inicio_devuelve_vacio():
    assert regla.periodo_cobrable(None, None) == []
    assert regla.periodo_cobrable(2025, 0) == []


def _becario(**kwargs):
    datos = {"anio_inicio": 2025, "mes_inicio": 2, "monto_acumulado": 0}
    datos.update(kwargs)
    return Becario(**datos)


def _aprobada(meses, fecha, ident):
    class A:
        meses_aprobados = meses
        fecha_subida = fecha
        id = ident

    return A()


def test_estado_meses_pagados_previos_y_aprobados():
    becario = _becario(monto_acumulado=2)
    aprobadas = [
        _aprobada(2, None, 1),
        _aprobada(1, None, 2),
    ]

    estados = regla.estado_meses(becario, aprobadas, hoy=date(2026, 12, 1))
    pagados = [m["clave"] for m in estados if m["estado"] == "pagado"]

    # 2 previos (2025-02, 2025-03) + 3 aprobados (2025-04..2025-06).
    assert pagados == ["2025-02", "2025-03", "2025-04", "2025-05", "2025-06"]
    assert regla.primero_pendiente(estados) == "2025-07"
    assert regla.cubierto_hasta(estados) == "2025-06"
    assert regla.describir_mes("2025-06") == "Junio 2025"


def test_cubierto_hasta_sin_meses_pagados():
    estados = regla.estado_meses(_becario(), [], hoy=date(2026, 12, 1))

    assert regla.cubierto_hasta(estados) is None
    assert regla.describir_mes(None) is None


def test_estado_no_iniciado_no_bloquea_y_es_pendiente_para_regla():
    estados = regla.estado_meses(_becario(), [], hoy=date(2025, 3, 10))

    por_clave = {m["clave"]: m["estado"] for m in estados}
    assert por_clave["2025-03"] == "pendiente"
    assert por_clave["2025-04"] == "no_iniciado"
    assert por_clave["2025-05"] == "no_iniciado"


def test_validar_aprobacion_respeta_limite_por_anio():
    # 2025-02..2025-11 (10) + 2026 (10) + 2027 (10) = 30 meses en total.
    # Con 10 aprobados quedan 20 disponibles.
    becario = _becario(anio_inicio=2025, mes_inicio=2)
    aprobadas = [_aprobada(10, None, 1)]
    estados = regla.estado_meses(becario, aprobadas, hoy=date(2026, 12, 1))

    assert len(regla.meses_disponibles_para_aprobar(estados)) == 20
    assert regla.validar_aprobacion(estados, 20) is None
    assert regla.validar_aprobacion(estados, 21) is not None


def test_validar_aprobacion_cruza_de_anio_en_una_sola_lista():
    """Un comprobante puede cubrir nov 2025 y feb 2026."""
    becario = _becario(anio_inicio=2025, mes_inicio=9)
    aprobadas = [
        _aprobada(3, None, 1),  # 2025-09, 2025-10, 2025-11
    ]
    estados = regla.estado_meses(becario, aprobadas, hoy=date(2026, 12, 1))

    # Siguiente pendiente: 2026-02; disponibles: 2026 y 2027 (20 meses).
    assert regla.primero_pendiente(estados) == "2026-02"
    assert len(regla.meses_disponibles_para_aprobar(estados)) == 20
    assert regla.validar_aprobacion(estados, 20) is None
    assert regla.validar_aprobacion(estados, 21) is not None


def test_todo_pagado_hasta_hoy_permite_adelantar_meses():
    """Aunque todo lo cobrable hasta hoy esté pagado, hay meses futuros."""
    becario = _becario(anio_inicio=2025, mes_inicio=2)
    aprobadas = [
        _aprobada(10, None, 1),  # 2025-02..2025-11
        _aprobada(10, None, 2),  # 2026-02..2026-11
    ]
    estados = regla.estado_meses(becario, aprobadas, hoy=date(2026, 12, 1))

    assert regla.primero_pendiente(estados) == "2027-02"
    assert len(regla.meses_disponibles_para_aprobar(estados)) == 10
    assert regla.validar_aprobacion(estados, 3) is None


def test_sin_meses_disponibles_no_permite_aprobar():
    # Con hoy en 2025, la lista llega hasta 2026; si todo 2025 está pagado,
    # todavía queda 2026 por adelantar, así que sí hay disponibles.
    becario = _becario(anio_inicio=2025, mes_inicio=2)
    aprobadas = [_aprobada(10, None, 1)]
    estados = regla.estado_meses(becario, aprobadas, hoy=date(2025, 12, 1))

    assert regla.primero_pendiente(estados) == "2026-02"
    assert regla.validar_aprobacion(estados, 1) is None


def test_2025_2026_limite_total_por_lista():
    """La lista de 2025-02 a 2027-11 tiene 30 meses cobrables."""
    becario = _becario(anio_inicio=2025, mes_inicio=2)
    estados = regla.estado_meses(becario, [], hoy=date(2026, 12, 1))

    assert len(estados) == 30
    assert regla.validar_aprobacion(estados, 30) is None
    assert regla.validar_aprobacion(estados, 31) is not None


def test_anio_2024_cobra_hasta_diciembre():
    """2024: 11 + 10 de 2025 + 10 de 2026 + 10 de 2027 = 41."""
    becario = _becario(anio_inicio=2024, mes_inicio=2)
    estados = regla.estado_meses(becario, [], hoy=date(2026, 12, 1))

    assert len(estados) == 41
    assert regla.validar_aprobacion(estados, 41) is None
    assert regla.validar_aprobacion(estados, 42) is not None
