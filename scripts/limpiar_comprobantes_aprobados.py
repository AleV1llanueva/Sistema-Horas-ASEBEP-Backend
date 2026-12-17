#!/usr/bin/env python -*- coding: utf-8 -*-
"""
Limpieza de comprobantes de aportaciones ya aprobadas.

Recorre las aportaciones en estado "Aprobado" que todavía tengan una ruta de
comprobante guardada, borra los archivos del disco (uploads/aportaciones) y
limpia las columnas `ruta_pdf` y `ruta_imagen`. El registro histórico de la
aportación se conserva en la base de datos.

Uso desde la raíz del backend:

    .venv/bin/python scripts/limpiar_comprobantes_aprobados.py --dry-run
    .venv/bin/python scripts/limpiar_comprobantes_aprobados.py

Con `--dry-run` no se borra nada: solo muestra qué archivos eliminaría y
cuánto espacio liberaría.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Permite ejecutar el script directamente sin PYTHONPATH=.
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")

from sqlalchemy.orm import Session  # noqa: E402

from controllers.aportacion_controller import (  # noqa: E402
    eliminar_comprobante_aportacion,
    _ruta_absoluta_comprobante,
)
from models import Aportacion, EstadoAportacion  # noqa: E402
from utils.database import SessionLocal  # noqa: E402


def _tamano_archivo(ruta_absoluta: str | None) -> int:
    if not ruta_absoluta:
        return 0
    try:
        return os.path.getsize(ruta_absoluta)
    except OSError:
        return 0


def _formatear_tamano(bytes_totales: int) -> str:
    if bytes_totales < 1024:
        return f"{bytes_totales} B"
    if bytes_totales < 1024 * 1024:
        return f"{bytes_totales / 1024:.1f} KB"
    return f"{bytes_totales / (1024 * 1024):.2f} MB"


def ejecutar_limpieza(db: Session, dry_run: bool) -> int:
    estado_aprobado = (
        db.query(EstadoAportacion)
        .filter(EstadoAportacion.nombre_estado == "Aprobado")
        .first()
    )

    if not estado_aprobado:
        print("No existe el estado 'Aprobado'; no hay nada que limpiar.")
        return 0

    aportaciones = (
        db.query(Aportacion)
        .filter(Aportacion.estado_aportacion_id == estado_aprobado.id)
        .order_by(Aportacion.id)
        .all()
    )

    # Solo interesan las que aún tienen alguna ruta registrada.
    pendientes = [
        a for a in aportaciones if (a.ruta_pdf or a.ruta_imagen)
    ]

    if not pendientes:
        print("No hay aportaciones aprobadas con comprobante pendiente de depurar.")
        return 0

    modo = "SIMULACIÓN (--dry-run)" if dry_run else "EJECUCIÓN REAL"
    print(f"Modo: {modo}")
    print(
        f"Aportaciones aprobadas con comprobante guardado: {len(pendientes)}\n"
    )

    total_bytes = 0
    total_archivos = 0
    total_aportaciones = 0

    for aportacion in pendientes:
        rutas = [r for r in (aportacion.ruta_pdf, aportacion.ruta_imagen) if r]
        vistas: set[str] = set()
        rutas_validas: list[tuple[str, str]] = []

        for ruta in rutas:
            ruta_absoluta = _ruta_absoluta_comprobante(ruta)
            if not ruta_absoluta:
                print(
                    f"  [AVISO] Aportación {aportacion.id}: ruta no válida "
                    f"(fuera de {os.path.join(str(RAIZ), 'uploads')}): {ruta}"
                )
                continue
            if ruta_absoluta in vistas:
                continue
            vistas.add(ruta_absoluta)
            rutas_validas.append((ruta, ruta_absoluta))

        existe_alguno = any(
            os.path.isfile(absoluta) for _, absoluta in rutas_validas
        )

        if not existe_alguno and not rutas_validas:
            continue

        total_aportaciones += 1
        print(
            f"Aportación {aportacion.id} "
            f"(ref. {aportacion.num_referencia}, cuenta {aportacion.num_cuenta}):"
        )

        for ruta_registrada, absoluta in rutas_validas:
            if os.path.isfile(absoluta):
                tamano = _tamano_archivo(absoluta)
                total_bytes += tamano
                total_archivos += 1
                print(
                    f"  {'[borraría]' if dry_run else '[borrado] '} "
                    f"{absoluta} ({_formatear_tamano(tamano)})"
                )
            else:
                print(
                    f"  [no existe] {absoluta} "
                    f"(la ruta registrada '{ruta_registrada}' se limpiará)"
                )

        if not dry_run:
            try:
                eliminadas = eliminar_comprobante_aportacion(aportacion)
                print(
                    f"  -> {len(eliminadas)} archivo(s) eliminado(s); rutas limpiadas"
                )
            except Exception as error:  # pragma: no cover - defensivo
                print(
                    f"  [ERROR] No se pudo depurar la aportación "
                    f"{aportacion.id}: {error}"
                )
                continue
        else:
            print(
                "  -> se borrarían los archivos existentes y se limpiarían las rutas"
            )

    if not dry_run:
        try:
            db.commit()
        except Exception as error:  # pragma: no cover - defensivo
            db.rollback()
            print(f"[ERROR] No se pudieron guardar los cambios: {error}")
            return 1

    print()
    if dry_run:
        print(
            f"Simulación completada: se borrarían {total_archivos} archivo(s) "
            f"de {total_aportaciones} aportación(es), liberando "
            f"{_formatear_tamano(total_bytes)}."
        )
        print("Ejecuta sin --dry-run para aplicar los cambios.")
    else:
        print(
            f"Limpieza completada: {total_archivos} archivo(s) eliminado(s) de "
            f"{total_aportaciones} aportación(es), "
            f"{_formatear_tamano(total_bytes)} liberados."
        )

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Elimina los comprobantes de aportaciones aprobadas y limpia sus "
            "rutas en la base de datos, conservando el registro histórico."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la limpieza sin borrar archivos ni modificar la base.",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        return ejecutar_limpieza(db, dry_run=args.dry_run)
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
